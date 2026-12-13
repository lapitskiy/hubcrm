import hashlib
import hmac
import os
import secrets
from contextlib import contextmanager
from uuid import UUID

import psycopg

DATABASE_URL = os.environ["DATABASE_URL"]
PIN_SECRET = os.environ["MESSENGERS_PIN_SECRET"]
if len(PIN_SECRET) < 32:
    raise RuntimeError("MESSENGERS_PIN_SECRET must contain at least 32 characters")


def pin_digest(pin: str) -> str:
    return hmac.new(PIN_SECRET.encode(), pin.encode(), hashlib.sha256).hexdigest()


@contextmanager
def db():
    with psycopg.connect(DATABASE_URL) as conn:
        yield conn


def init_db():
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            CREATE TABLE IF NOT EXISTS messenger_pins (
                digest text PRIMARY KEY, platform text NOT NULL,
                user_uuid uuid NOT NULL, tenant_id uuid NOT NULL,
                expires_at timestamptz NOT NULL, created_at timestamptz NOT NULL DEFAULT now()
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS messenger_links (
                platform text NOT NULL, external_id text NOT NULL,
                user_uuid uuid NOT NULL, tenant_id uuid NOT NULL,
                created_at timestamptz NOT NULL DEFAULT now(),
                PRIMARY KEY (platform, external_id),
                UNIQUE (platform, user_uuid, tenant_id)
            )
        """)
        cur.execute("""
            CREATE TABLE IF NOT EXISTS messenger_attempts (
                platform text NOT NULL, external_id text NOT NULL,
                window_start timestamptz NOT NULL DEFAULT now(), attempts integer NOT NULL DEFAULT 0,
                PRIMARY KEY (platform, external_id)
            )
        """)


def create_pin(platform: str, user_uuid: str, tenant_id: str) -> str:
    UUID(user_uuid)
    UUID(tenant_id)
    pin = f"{secrets.randbelow(100000000):08d}"
    with db() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM messenger_pins WHERE expires_at < now() OR (platform=%s AND user_uuid=%s AND tenant_id=%s)", (platform, user_uuid, tenant_id))
        cur.execute("INSERT INTO messenger_pins (digest, platform, user_uuid, tenant_id, expires_at) VALUES (%s,%s,%s,%s,now() + interval '5 minutes')", (pin_digest(pin), platform, user_uuid, tenant_id))
    return pin


def links(user_uuid: str, tenant_id: str) -> list[str]:
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT platform FROM messenger_links WHERE user_uuid=%s AND tenant_id=%s ORDER BY platform", (user_uuid, tenant_id))
        return [row[0] for row in cur.fetchall()]


def unlink(platform: str, user_uuid: str, tenant_id: str):
    with db() as conn, conn.cursor() as cur:
        cur.execute("DELETE FROM messenger_links WHERE platform=%s AND user_uuid=%s AND tenant_id=%s", (platform, user_uuid, tenant_id))
        cur.execute("DELETE FROM messenger_pins WHERE platform=%s AND user_uuid=%s AND tenant_id=%s", (platform, user_uuid, tenant_id))


def consume_pin(platform: str, external_id: str, pin: str) -> str:
    if len(pin) != 8 or not pin.isascii() or not pin.isdigit():
        return "invalid"
    with db() as conn, conn.cursor() as cur:
        cur.execute("""
            INSERT INTO messenger_attempts (platform, external_id, attempts) VALUES (%s,%s,1)
            ON CONFLICT (platform, external_id) DO UPDATE SET
              attempts = CASE WHEN messenger_attempts.window_start < now() - interval '10 minutes' THEN 1 ELSE messenger_attempts.attempts + 1 END,
              window_start = CASE WHEN messenger_attempts.window_start < now() - interval '10 minutes' THEN now() ELSE messenger_attempts.window_start END
            RETURNING attempts
        """, (platform, external_id))
        if cur.fetchone()[0] > 5:
            return "limited"
        cur.execute("SELECT user_uuid, tenant_id FROM messenger_pins WHERE digest=%s AND platform=%s AND expires_at > now() FOR UPDATE", (pin_digest(pin), platform))
        row = cur.fetchone()
        if not row:
            return "invalid"
        cur.execute("SELECT user_uuid, tenant_id FROM messenger_links WHERE platform=%s AND external_id=%s", (platform, external_id))
        existing = cur.fetchone()
        if existing and existing != row:
            return "linked"
        cur.execute("SELECT external_id FROM messenger_links WHERE platform=%s AND user_uuid=%s AND tenant_id=%s", (platform, *row))
        other = cur.fetchone()
        if other and other[0] != external_id:
            return "linked"
        cur.execute("INSERT INTO messenger_links (platform, external_id, user_uuid, tenant_id) VALUES (%s,%s,%s,%s) ON CONFLICT (platform, external_id) DO NOTHING", (platform, external_id, *row))
        cur.execute("DELETE FROM messenger_pins WHERE digest=%s", (pin_digest(pin),))
        cur.execute("DELETE FROM messenger_attempts WHERE platform=%s AND external_id=%s", (platform, external_id))
        return "ok"


def get_link(platform: str, external_id: str):
    with db() as conn, conn.cursor() as cur:
        cur.execute("SELECT user_uuid, tenant_id FROM messenger_links WHERE platform=%s AND external_id=%s", (platform, external_id))
        row = cur.fetchone()
        return (str(row[0]), str(row[1])) if row else None
