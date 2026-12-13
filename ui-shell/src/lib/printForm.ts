import { getGatewayBaseUrl } from "@/lib/gateway";
import { orderPaymentMethodsForPrint } from "@/lib/orderPaymentMethod";
import { qzPrintRaw, qzPrintRawHex } from "@/lib/qzTray";
import {
  QZ_DEFAULT_PRINTER_NAME,
  ensureTsplPrintFooter,
  findUnknownPlaceholderKeys,
  htmlTo30x20TsplHex,
  htmlToPlainLinesForTspl,
  looksLikeTspl,
  normPrintPlaceholderKey,
  normalizeTsplPayload,
  tsplEscapeText,
} from "@/lib/printQzTspl";

/** Реестр сценариев автопечати (см. documents/app/interfaces/http/print_router.py PRINT_SCENARIOS). */
export type PrintScenarioKey = "orders.on_create";

type OrderItem = {
  id: string;
  order_number?: number | string | null;
  status: string;
  order_kind: string;
  service_category_id: string | null;
  service_object_id: string | null;
  serial_model: string;
  weight?: number | null;
  ugar?: number | null;
  work_type_ids: string[];
  warehouse_id: string | null;
  contact_uuid: string | null;
  created_at: string;
};

function pageSizeMm(value: unknown, fallback: number): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return fallback;
  return Math.max(0, Math.min(2000, Math.round(parsed)));
}

function optionalPrintNumber(value: unknown): number | null {
  if (value === null || value === undefined || value === "") return null;
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) return null;
  return Math.round(parsed);
}

function printTransformCss(form: any): string {
  const x = optionalPrintNumber(form?.page_offset_x_mm);
  const y = optionalPrintNumber(form?.page_offset_y_mm);
  const rotation = optionalPrintNumber(form?.page_rotation_deg);
  const parts: string[] = [];
  if (x !== null || y !== null) parts.push(`translate(${x ?? 0}mm, ${y ?? 0}mm)`);
  if (rotation === 90) parts.push("rotate(90deg) translateY(-100%)");
  if (rotation === 180) parts.push("rotate(180deg) translate(-100%, -100%)");
  if (rotation === 270) parts.push("rotate(270deg) translateX(-100%)");
  if (!parts.length) return "";
  return `transform:${parts.join(" ")}; transform-origin: top left;`;
}

function orderKindLabel(kind: string): string {
  if (kind === "onsite") return "Услуга на месте";
  if (kind === "repair") return "Оставили в ремонт";
  return "Не указан";
}

function formatOrderDate(value: string): string {
  return new Date(value).toLocaleDateString("ru-RU");
}

function fitSvgForPrint(rawSvg: string, targetPx = 100): string {
  const source = String(rawSvg || "").trim();
  if (!source || !source.toLowerCase().includes("<svg")) return source;
  let asBase64 = "";
  try {
    asBase64 = window.btoa(unescape(encodeURIComponent(source)));
  } catch {
    return source;
  }
  const uri = `data:image/svg+xml;base64,${asBase64}`;
  return `<img src="${uri}" width="${targetPx}" height="${targetPx}" style="display:block; width:${targetPx}px; height:${targetPx}px; object-fit:contain;" />`;
}

function renderTemplate(html: string, ctx: Record<string, string>): string {
  const source = String(html || "");
  const ctxLower: Record<string, string> = {};
  for (const [k, v] of Object.entries(ctx)) ctxLower[normPrintPlaceholderKey(k)] = String(v ?? "");
  return source.replace(/\{\{\s*([^}]+?)\s*\}\}/g, (m, keyRaw: string) => {
    const key = normPrintPlaceholderKey(String(keyRaw || ""));
    if (Object.prototype.hasOwnProperty.call(ctxLower, key)) return ctxLower[key];
    const sizedQr = key.match(/^warehouse_qr_(site|yandex|vk|telegram)_svg_(\d{1,4})$/i);
    if (sizedQr) {
      const channel = String(sizedQr[1] || "").toLowerCase();
      const px = Math.max(32, Math.min(600, Number.parseInt(String(sizedQr[2] || "100"), 10) || 100));
      const rawSvg = String(ctxLower[`warehouse_qr_${channel}_svg_raw`] || "");
      return fitSvgForPrint(rawSvg, px);
    }
    return m;
  });
}

async function fetchJson<T>(url: string, headers: Record<string, string>): Promise<T> {
  const resp = await fetch(url, { cache: "no-store", headers });
  if (!resp.ok) {
    const body = await resp.text().catch(() => "");
    throw new Error(`${url} failed: ${resp.status} ${body}`);
  }
  return (await resp.json()) as T;
}

/** Резолвит id формы, привязанной к сценарию. null — сценарий не настроен, автопечать не выполняется. */
export async function resolveScenarioFormId(
  headers: Record<string, string>,
  scenarioKey: PrintScenarioKey,
): Promise<string | null> {
  const base = getGatewayBaseUrl();
  const data = await fetchJson<{ form_id: string | null }>(
    `${base}/documents/print/scenario-bindings/${encodeURIComponent(scenarioKey)}/resolve`,
    headers,
  );
  return data.form_id || null;
}

/**
 * Автопечать заказа по сценарию "orders.on_create".
 * Ничего не делает, если сценарий не привязан к форме (formId === null у вызывающего).
 * Форма с qz_enabled=true печатает сразу на QZ-принтер, иначе открывается окно печати браузера.
 * Бросает Error с понятным текстом при любой проблеме — без тихих фоллбеков.
 */
export async function autoPrintOrder(headers: Record<string, string>, formId: string, orderId: string): Promise<void> {
  const base = getGatewayBaseUrl();

  const [form, order, financeLines, categories, serviceObjects, workTypes, warehouses, creator] = await Promise.all([
    fetchJson<any>(`${base}/documents/print/forms/${encodeURIComponent(formId)}`, headers),
    fetchJson<{ items: OrderItem[] }>(`${base}/orders/orders?order_ids=${encodeURIComponent(orderId)}&page_size=1`, headers).then(
      (p) => p.items[0],
    ),
    fetchJson<any[]>(`${base}/finance/finance/orders/${encodeURIComponent(orderId)}/lines`, headers).catch(() => []),
    fetchJson<Array<{ id: string; name: string }>>(`${base}/orders/settings/service-categories`, headers).catch(() => []),
    fetchJson<Array<{ id: string; name: string }>>(`${base}/orders/settings/service-objects?limit=500`, headers).catch(() => []),
    fetchJson<Array<{ id: string; name: string }>>(`${base}/orders/settings/work-types?limit=500`, headers).catch(() => []),
    fetchJson<Array<{ id: string; name: string; address?: string; point_phone?: string; qr_site_svg?: string; qr_yandex_svg?: string; qr_vk_svg?: string; qr_telegram_svg?: string }>>(
      `${base}/warehouses/warehouses/accessible`,
      headers,
    ).catch(() => []),
    fetchJson<{ username?: string; email?: string; full_name?: string }>(`${base}/orders/orders/${encodeURIComponent(orderId)}/creator`, headers).catch(
      () => null,
    ),
  ]);

  if (!order) throw new Error("Автопечать: заказ не найден после создания.");

  const categoryName = categories.find((c) => c.id === order.service_category_id)?.name || "-";
  const serviceObjectName = serviceObjects.find((o) => o.id === order.service_object_id)?.name || "-";
  const workTypeNameById: Record<string, string> = {};
  for (const wt of workTypes) workTypeNameById[wt.id] = wt.name;
  const warehouse = warehouses.find((w) => w.id === order.warehouse_id) || null;

  let contact: { name?: string; phone?: string; email?: string } | null = null;
  if (order.contact_uuid) {
    contact = await fetchJson<any>(`${base}/contacts/contacts/${encodeURIComponent(order.contact_uuid)}`, headers).catch(() => null);
  }

  const workTypesText = (order.work_type_ids || []).map((id) => workTypeNameById[id] || id).join(", ") || "-";
  const paymentMethod = orderPaymentMethodsForPrint(financeLines || []);
  const isPaid = financeLines?.some((x: any) => x.is_paid) ? "Да" : "Нет";
  const totalAmount = (financeLines || []).reduce((sum: number, x: any) => sum + Number(x.amount || 0), 0);
  const linesText = (financeLines || [])
    .map(
      (l: any) =>
        `${workTypeNameById[l.work_type_uuid] || l.work_type_uuid}: ${l.amount} ${l.currency || "RUB"} | предоплата: ${l.prepayment ?? "-"} ${
          l.prepayment != null ? l.currency || "RUB" : ""
        }`,
    )
    .join("\n")
    .replace(/\n/g, "<br/>");

  const ctx: Record<string, string> = {
    contact_name: String(contact?.name || "-"),
    contact_phone: String(contact?.phone || "-"),
    contact_email: String(contact?.email || ""),
    order_id: String(order.id || ""),
    order_number: String(order.order_number ?? ""),
    order_status: String(order.status),
    order_kind: orderKindLabel(order.order_kind),
    order_created_at: formatOrderDate(order.created_at),
    user_name: String(creator?.full_name || creator?.username || creator?.email || "-"),
    user_login: String(creator?.username || creator?.email || "-"),
    service_category_name: categoryName,
    service_object_name: serviceObjectName,
    serial_model: String(order.serial_model || ""),
    weight: order.weight != null ? String(order.weight) : "",
    ugar: order.ugar != null ? String(order.ugar) : "",
    work_types: workTypesText,
    warehouse_name: String(warehouse?.name || "-"),
    warehouse_address: String(warehouse?.address || "-"),
    warehouse_point_phone: String(warehouse?.point_phone || "-"),
    warehouse_qr_site_svg_raw: String(warehouse?.qr_site_svg || ""),
    warehouse_qr_yandex_svg_raw: String(warehouse?.qr_yandex_svg || ""),
    warehouse_qr_vk_svg_raw: String(warehouse?.qr_vk_svg || ""),
    warehouse_qr_telegram_svg_raw: String(warehouse?.qr_telegram_svg || ""),
    warehouse_qr_site_svg: fitSvgForPrint(String(warehouse?.qr_site_svg || ""), 100),
    warehouse_qr_yandex_svg: fitSvgForPrint(String(warehouse?.qr_yandex_svg || ""), 100),
    warehouse_qr_vk_svg: fitSvgForPrint(String(warehouse?.qr_vk_svg || ""), 100),
    warehouse_qr_telegram_svg: fitSvgForPrint(String(warehouse?.qr_telegram_svg || ""), 100),
    payment_method: paymentMethod,
    is_paid: isPaid,
    total_amount: String(totalAmount),
    lines_text: linesText,
  };

  if (form?.qz_enabled) {
    const tpl = String(form?.content_html || "").trim();
    if (!tpl) throw new Error("Автопечать: в форме пустое тело печати.");
    const qzCtx = Object.fromEntries(Object.entries(ctx).map(([key, value]) => [key, tsplEscapeText(value, 200)]));
    const unknownPh = findUnknownPlaceholderKeys(tpl, qzCtx);
    if (unknownPh.length > 0) throw new Error(`Автопечать: в шаблоне неизвестные имена: ${unknownPh.join(", ")}`);
    const renderedRaw = renderTemplate(tpl, qzCtx);
    const rendered = htmlToPlainLinesForTspl(renderedRaw);
    if (!rendered.trim()) throw new Error("Автопечать: после очистки HTML шаблон пуст.");
    const commands = looksLikeTspl(rendered) ? [ensureTsplPrintFooter(normalizeTsplPayload(rendered))] : null;
    if (commands) await qzPrintRaw(QZ_DEFAULT_PRINTER_NAME, commands);
    else await qzPrintRawHex(QZ_DEFAULT_PRINTER_NAME, htmlTo30x20TsplHex(renderedRaw));
    return;
  }

  const printTitle = String(form?.title || "Документ").trim() || "Документ";
  const widthMm = pageSizeMm(form?.page_width_mm, 200);
  const heightMm = pageSizeMm(form?.page_height_mm, 300);
  const marginMm = pageSizeMm(form?.page_margin_mm, 0);
  const autoHeight = Boolean(form?.page_auto_height);
  const pageHeight = autoHeight ? "auto" : `${heightMm}mm`;
  const transformCss = printTransformCss(form);
  const html = renderTemplate(String(form?.content_html || ""), ctx);
  const w = window.open("about:blank", "_blank");
  if (!w) throw new Error("Автопечать: всплывающее окно печати блокировано браузером.");
  w.document.open();
  w.document.write(`<!doctype html><html><head><meta charset="utf-8"/><title>${printTitle}</title>
    <style>
      body{font-family:Arial, sans-serif; margin:0; padding:0;}
      .print-root{width:100%; margin:0; padding:0;${transformCss}}
      .print-root table{width:100% !important; table-layout:fixed !important; border-collapse:collapse !important;}
      .print-root td,.print-root th{overflow:hidden; vertical-align:top; word-break:break-word;}
      .print-root p{margin:0;}
      .print-root img{display:block; max-width:100%; height:auto;}
      .print-root svg{display:block; width:100% !important; max-width:100% !important; height:auto !important;}
      @page { size: ${widthMm}mm ${pageHeight}; margin: ${marginMm}mm; }
      @media print {
        html, body { margin: 0 !important; padding: 0 !important; }
        .print-root { width: 100%; margin: 0 !important; padding: 0 !important; }
      }
      @media screen { html, body, .print-root { width: ${widthMm}mm; ${autoHeight ? "" : `min-height: ${heightMm}mm;`} } }
    </style>
  </head><body><div class="print-root">${html}</div></body></html>`);
  w.document.close();
  try {
    w.history.replaceState({}, "", "/print-preview");
  } catch {
    // ignore
  }
  w.focus();
  setTimeout(() => w.print(), 300);
}
