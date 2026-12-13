import asyncio
import hmac
import logging
import os
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, HTTPException, Request

from app import storage

log = logging.getLogger("messengers")
TELEGRAM_TOKEN = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
MAX_TOKEN = os.getenv("MAX_BOT_TOKEN", "").strip()
MAX_SECRET = os.getenv("MAX_WEBHOOK_SECRET", "").strip()
MAX_URL = os.getenv("MAX_WEBHOOK_URL", "").strip()
KEYCLOAK = os.getenv("KEYCLOAK_INTERNAL_URL", "http://keycloak:8080").rstrip("/")
REALM = os.getenv("KEYCLOAK_REALM", "hubcrm")
REGISTRY = os.getenv("REGISTRY_BASE_URL", "http://plugin-registry:8000").rstrip("/")
ORDERS = os.getenv("ORDERS_BASE_URL", "http://orders:8000").rstrip("/")
WAREHOUSES = os.getenv("WAREHOUSES_BASE_URL", "http://warehouses:8000").rstrip("/")

MENU = "Команды:\n/orders — доступные заказы\n/orders 2 — следующая страница\n/find номер — поиск заказа\n/warehouses — доступные склады\n/warehouse номер — заказы склада\n/order номер — карточка заказа\n/logout — отключить мессенджер"


def parse_telegram(update):
    message = update.get("message") or {}
    chat = message.get("chat") or {}
    sender = message.get("from") or {}
    if chat.get("type") != "private" or sender.get("is_bot") or not sender.get("id") or str(chat.get("id")) != str(sender.get("id")):
        return None
    text = message.get("text")
    return (str(sender["id"]), text.strip()) if isinstance(text, str) else None


def parse_max(update):
    if update.get("update_type") == "bot_started":
        sender = update.get("user") or {}
        if sender.get("is_bot") or not sender.get("user_id"):
            return None
        return str(sender["user_id"]), "/start"
    if update.get("update_type") != "message_created":
        return None
    message = update.get("message") or {}
    recipient = message.get("recipient") or {}
    sender = message.get("sender") or {}
    if recipient.get("chat_type") != "dialog" or sender.get("is_bot") or not sender.get("user_id"):
        return None
    text = (message.get("body") or {}).get("text")
    return (str(sender["user_id"]), text.strip()) if isinstance(text, str) else None


async def current_headers(client, user, tenant):
    token_response = await client.post(f"{KEYCLOAK}/realms/master/protocol/openid-connect/token", data={
        "client_id": "admin-cli", "grant_type": "password", "username": os.environ["KEYCLOAK_ADMIN"],
        "password": os.environ["KEYCLOAK_ADMIN_PASSWORD"],
    })
    token_response.raise_for_status()
    auth = {"Authorization": "Bearer " + token_response.json()["access_token"]}
    base = f"{KEYCLOAK}/admin/realms/{REALM}/users/{user}"
    user_response = await client.get(base, headers=auth)
    user_response.raise_for_status()
    if not user_response.json().get("enabled", False):
        raise PermissionError("disabled user")
    realm_roles = await client.get(base + "/role-mappings/realm/composite", headers=auth)
    realm_roles.raise_for_status()
    client_roles = await client.get(base + "/role-mappings", headers=auth)
    client_roles.raise_for_status()
    roles = {role["name"] for role in realm_roles.json() if role.get("name")}
    for mapping in (client_roles.json().get("clientMappings") or {}).values():
        roles.update(role["name"] for role in mapping.get("mappings", []) if role.get("name"))
    headers = {"x-user-uuid": user, "x-tenant-id": tenant, "x-user-roles": ",".join(sorted(roles))}
    membership = await client.get(REGISTRY + "/plugins/tenants/current", headers=headers)
    if membership.status_code in (401, 403):
        raise PermissionError("tenant access denied")
    membership.raise_for_status()
    if membership.json().get("tenant_id") != tenant:
        raise PermissionError("tenant access denied")
    access = await client.get(REGISTRY + "/plugins/access/check/orders", headers=headers)
    access.raise_for_status()
    if not access.json().get("allowed"):
        raise PermissionError("orders access denied")
    return headers


def order_text(order, warehouses):
    number = order.get("order_number") or "—"
    warehouse = warehouses.get(str(order.get("warehouse_id")), "—")
    return f"№{number} | {order.get('status') or '—'}\n{order.get('serial_model') or '—'} | {warehouse}\nДата: {str(order.get('created_at') or '')[:10]}"


async def answer(client, user, tenant, text):
    headers = await current_headers(client, user, tenant)
    command, _, arg = text.partition(" ")
    command = command.lower().split("@", 1)[0]
    arg = arg.strip()
    if command in ("/start", "/help", "/menu"):
        return MENU
    if command not in ("/orders", "/find", "/order", "/warehouses", "/warehouse"):
        return MENU
    warehouses_response = await client.get(WAREHOUSES + "/warehouses", headers=headers)
    warehouses_response.raise_for_status()
    warehouses = warehouses_response.json()
    names = {str(item["id"]): item["name"] for item in warehouses}
    if command == "/warehouses":
        if not warehouses:
            return "Нет доступных складов."
        return "Доступные склады:\n" + "\n".join(f"{i}. {item['name']}" for i, item in enumerate(warehouses, 1)) + "\n\nВведите /warehouse номер"
    params = {"page": 1, "page_size": 100 if command == "/order" else 10}
    if command == "/orders" and arg:
        if not arg.isdigit() or not 1 <= int(arg) <= 10000:
            return "Укажите номер страницы: /orders 2"
        params["page"] = int(arg)
    elif command == "/warehouse":
        if not arg.isdigit() or not 1 <= int(arg) <= len(warehouses):
            return "Укажите номер склада из списка /warehouses."
        params["warehouse_id"] = warehouses[int(arg) - 1]["id"]
    elif command in ("/find", "/order"):
        if not arg or len(arg) > 100 or (command == "/order" and not arg.isdigit()):
            return "Укажите номер заказа: /order 123" if command == "/order" else "Укажите поисковый запрос: /find 123"
        params["search"] = arg
    response = await client.get(ORDERS + "/orders", headers=headers, params=params)
    response.raise_for_status()
    data = response.json()
    items = data.get("items", [])
    if command == "/order":
        items = [item for item in items if str(item.get("order_number")) == arg]
    if not items:
        return "Заказы не найдены или недоступны."
    result = "\n\n".join(order_text(item, names) for item in items)
    if command != "/order":
        result += f"\n\nСтраница {data.get('page', 1)} из {data.get('total_pages', 1)}. Для карточки: /order номер"
    return result


async def send(client, platform, external_id, text):
    if platform == "telegram":
        response = await client.post(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/sendMessage", json={"chat_id": external_id, "text": text})
    else:
        response = await client.post("https://platform-api2.max.ru/messages", params={"user_id": external_id}, headers={"Authorization": MAX_TOKEN}, json={"text": text})
    response.raise_for_status()


async def respond(client, platform, external_id, text):
    try:
        command, _, arg = text.partition(" ")
        command = command.lower().split("@", 1)[0]
        if command == "/link":
            result = await asyncio.to_thread(storage.consume_pin, platform, external_id, arg.strip())
            return {"ok": "Мессенджер подключён.\n\n" + MENU, "invalid": "Неверный или просроченный PIN.", "limited": "Слишком много попыток. Попробуйте позже.", "linked": "Аккаунт уже подключён. Сначала отключите его в профиле CRM."}[result]
        link = await asyncio.to_thread(storage.get_link, platform, external_id)
        if not link:
            return "Откройте профиль CRM, получите PIN и отправьте /link PIN в личном диалоге."
        if command == "/logout":
            await asyncio.to_thread(storage.unlink, platform, *link)
            return "Мессенджер отключён."
        return await answer(client, *link, text)
    except PermissionError:
        return "Доступ к заказам отсутствует. Обратитесь к администратору CRM."
    except Exception:
        log.exception("Request failed for %s", platform)
        return "Сервис временно недоступен. Попробуйте позже."


async def handle(platform, external_id, text):
    async with httpx.AsyncClient(timeout=30) as client:
        response = await respond(client, platform, external_id, text)
        try:
            await send(client, platform, external_id, response)
        except Exception:
            log.exception("Failed to deliver %s reply", platform)


async def telegram_poll():
    offset = None
    async with httpx.AsyncClient(timeout=40) as client:
        while True:
            try:
                params = {"timeout": 25, "allowed_updates": '["message"]'}
                if offset is not None:
                    params["offset"] = offset
                response = await client.get(f"https://api.telegram.org/bot{TELEGRAM_TOKEN}/getUpdates", params=params)
                response.raise_for_status()
                data = response.json()
                if not data.get("ok"):
                    raise RuntimeError("Telegram getUpdates failed")
                for update in data.get("result", []):
                    parsed = parse_telegram(update)
                    if parsed:
                        await handle("telegram", *parsed)
                    offset = update["update_id"] + 1
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                log.error("Telegram polling failed: %s", type(exc).__name__)
                await asyncio.sleep(5)


async def register_max():
    if not (MAX_TOKEN and MAX_SECRET and MAX_URL):
        log.warning("MAX webhook is not configured")
        return
    if len(MAX_SECRET) < 32 or not all(c.isascii() and (c.isalnum() or c in "_-") for c in MAX_SECRET):
        raise RuntimeError("MAX_WEBHOOK_SECRET must be at least 32 ASCII letters, digits, _ or -")
    if not MAX_URL.startswith("https://"):
        raise RuntimeError("MAX_WEBHOOK_URL must use HTTPS")
    async with httpx.AsyncClient(timeout=30) as client:
        response = await client.post("https://platform-api2.max.ru/subscriptions", headers={"Authorization": MAX_TOKEN}, json={"url": MAX_URL, "secret": MAX_SECRET, "update_types": ["message_created", "bot_started"]})
        response.raise_for_status()
        if not response.json().get("success"):
            raise RuntimeError("MAX webhook subscription failed")


@asynccontextmanager
async def lifespan(app: FastAPI):
    storage.init_db()
    if MAX_TOKEN:
        await register_max()
    task = asyncio.create_task(telegram_poll()) if TELEGRAM_TOKEN else None
    yield
    if task:
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass


app = FastAPI(lifespan=lifespan)


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.post("/max/webhook")
async def max_webhook(request: Request):
    if not MAX_TOKEN or not MAX_SECRET or not hmac.compare_digest(request.headers.get("x-max-bot-api-secret", ""), MAX_SECRET):
        raise HTTPException(403, "Forbidden")
    parsed = parse_max(await request.json())
    if parsed:
        await handle("max", *parsed)
    return {"success": True}
