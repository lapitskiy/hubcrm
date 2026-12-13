"use client";

import { getGatewayBaseUrl } from "@/lib/gateway";
import { clearPersistedKeycloakTokens, getKeycloak } from "@/lib/keycloak";
import { usePathname, useRouter } from "next/navigation";
import React, { useCallback, useEffect, useState } from "react";

type OrderProblem = {
  order_id: string;
  order_number: number | null;
  serial_model?: string;
  issue_kind?: "return" | "problem" | null;
  problem_since: string;
  days_overdue: number;
};

type ReportProblem = {
  report_id: string;
  report_number: number;
  report_date: string;
  warehouse_name?: string;
  problem_since: string;
  days_overdue: number;
};

type ProblemPreset = {
  id: string;
  text: string;
};

type OrderContext = {
  order_number: number | null;
  order_kind: string;
  serial_model: string;
  service_object_name: string;
  status: string;
  created_at: string;
  work_type_names: string;
  contact_name: string;
  contact_phone: string;
  warehouse_name: string;
  comments: Array<{ id: string; comment: string; created_by_name: string; created_at: string }>;
  can_issue: boolean;
};

function formatDateTime(value: string): string {
  if (!value) return "-";
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "-";
  return date.toLocaleString("ru-RU");
}

function getToken(): string {
  return String((window as any).__hubcrmAccessToken || "").trim();
}

function parseJwtPayload(token: string): any {
  try {
    const parts = token.split(".");
    if (parts.length < 2) return null;
    const payload = parts[1].replace(/-/g, "+").replace(/_/g, "/");
    const pad = payload.length % 4 ? "=".repeat(4 - (payload.length % 4)) : "";
    return JSON.parse(atob(payload + pad));
  } catch {
    return null;
  }
}

function isAdminToken(): boolean {
  const payload = parseJwtPayload(getToken());
  const roles = Array.isArray(payload?.realm_access?.roles) ? payload.realm_access.roles : [];
  return roles.includes("admin") || roles.includes("superadmin");
}

const MARK_ISSUED_OPTION = "__mark_issued__";

function orderKindLabel(kind: string): string {
  if (kind === "onsite") return "Услуга на месте";
  if (kind === "repair") return "Оставили в ремонт";
  return kind || "-";
}

export default function ProblemBlockModal() {
  const base = getGatewayBaseUrl();
  const pathname = usePathname();
  const router = useRouter();
  const [orderItem, setOrderItem] = useState<OrderProblem | null>(null);
  const [reportItem, setReportItem] = useState<ReportProblem | null>(null);
  const [orderContext, setOrderContext] = useState<OrderContext | null>(null);
  const [contextLoading, setContextLoading] = useState(false);
  const [comment, setComment] = useState("");
  const [issuedSelected, setIssuedSelected] = useState(false);
  const [presets, setPresets] = useState<ProblemPreset[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const authHeaders = useCallback(async () => {
    let token = getToken();
    if (!token) {
      try {
        const kc = await getKeycloak();
        await kc.updateToken(30).catch(() => undefined);
        token = kc.token || "";
        if (token) (window as any).__hubcrmAccessToken = token;
      } catch {
        // будет 401 от backend
      }
    }
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  }, []);

  const load = useCallback(async () => {
    try {
      const headers = await authHeaders();
      const admin = isAdminToken();
      const [orderResp, reportResp] = await Promise.all([
        fetch(`${base}/orders/orders/problem-reminders/blocking`, { cache: "no-store", headers }),
        admin
          ? fetch(`${base}/orders/report/problem-reminders/blocking`, { cache: "no-store", headers })
          : Promise.resolve(null),
      ]);
      const orders = orderResp.ok ? ((await orderResp.json()) as OrderProblem[]) : [];
      const reports = reportResp && reportResp.ok ? ((await reportResp.json()) as ReportProblem[]) : [];
      // Показываем одну проблему за раз: приоритет — заказ (блокирует конкретно этого юзера),
      // отчёт — только если нет своей просроченной проблемы заказа.
      setOrderItem(orders[0] || null);
      setReportItem(orders[0] ? null : reports[0] || null);
      setError("");
    } catch (e: any) {
      setError(e?.message || "Не удалось проверить отметки");
    }
  }, [authHeaders, base]);

  useEffect(() => {
    void load();
  }, [load, pathname]);

  useEffect(() => {
    const timer = window.setInterval(() => void load(), 2 * 60 * 1000);
    return () => window.clearInterval(timer);
  }, [load]);

  useEffect(() => {
    setComment("");
    setIssuedSelected(false);
    setOrderContext(null);
    if (!orderItem || orderItem.issue_kind !== "problem" || isAdminToken()) return;
    (async () => {
      setContextLoading(true);
      try {
        const headers = await authHeaders();
        const [orderResp, commentsResp, presetsResp, financeResp] = await Promise.all([
          fetch(`${base}/orders/orders?order_ids=${encodeURIComponent(orderItem.order_id)}&page_size=1`, {
            cache: "no-store",
            headers,
          }),
          fetch(`${base}/orders/orders/${encodeURIComponent(orderItem.order_id)}/comments`, {
            cache: "no-store",
            headers,
          }),
          fetch(`${base}/orders/orders/settings/problem-presets`, { cache: "no-store", headers }),
          fetch(`${base}/finance/finance/orders/statuses?order_ids=${encodeURIComponent(orderItem.order_id)}`, {
            cache: "no-store",
            headers,
          }).catch(() => null),
        ]);
        setPresets(presetsResp.ok ? ((await presetsResp.json()) as ProblemPreset[]) : []);
        let canIssue = false;
        if (financeResp && financeResp.ok) {
          const financeStatuses = (await financeResp.json()) as Array<{ order_uuid: string; can_issue?: boolean }>;
          canIssue = !!financeStatuses?.[0]?.can_issue;
        }
        const orderPayload = orderResp.ok ? await orderResp.json() : null;
        const order = orderPayload?.items?.[0] || null;
        const comments = commentsResp.ok ? await commentsResp.json() : [];
        let contactName = "-";
        let contactPhone = "-";
        if (order?.contact_uuid) {
          const contactResp = await fetch(`${base}/contacts/contacts/${encodeURIComponent(order.contact_uuid)}`, {
            cache: "no-store",
            headers,
          }).catch(() => null);
          if (contactResp && contactResp.ok) {
            const contact = await contactResp.json();
            contactName = contact?.name || "-";
            contactPhone = contact?.phone || "-";
          }
        }
        let warehouseName = "-";
        if (order?.warehouse_id) {
          const whResp = await fetch(`${base}/warehouses/warehouses/accessible`, { cache: "no-store", headers }).catch(
            () => null
          );
          if (whResp && whResp.ok) {
            const warehouses = (await whResp.json()) as Array<{ id: string; name: string }>;
            warehouseName = warehouses.find((w) => w.id === order.warehouse_id)?.name || "-";
          }
        }
        let workTypeNames = "-";
        if (Array.isArray(order?.work_type_ids) && order.work_type_ids.length > 0) {
          const wtResp = await fetch(`${base}/orders/settings/work-types?limit=500`, {
            cache: "no-store",
            headers,
          }).catch(() => null);
          if (wtResp && wtResp.ok) {
            const workTypes = (await wtResp.json()) as Array<{ id: string; name: string }>;
            workTypeNames =
              order.work_type_ids.map((id: string) => workTypes.find((w) => w.id === id)?.name || id).join(", ") ||
              "-";
          }
        }
        let serviceObjectName = "-";
        if (order?.service_object_id) {
          const soResp = await fetch(`${base}/orders/settings/service-objects?limit=500`, {
            cache: "no-store",
            headers,
          }).catch(() => null);
          if (soResp && soResp.ok) {
            const serviceObjects = (await soResp.json()) as Array<{ id: string; name: string }>;
            serviceObjectName = serviceObjects.find((s) => s.id === order.service_object_id)?.name || "-";
          }
        }
        setOrderContext({
          order_number: order?.order_number ?? null,
          order_kind: order?.order_kind || "",
          serial_model: order?.serial_model || "",
          service_object_name: serviceObjectName,
          status: order?.status || "",
          created_at: order?.created_at || "",
          work_type_names: workTypeNames,
          contact_name: contactName,
          contact_phone: contactPhone,
          warehouse_name: warehouseName,
          comments: Array.isArray(comments) ? comments : [],
          can_issue: canIssue,
        });
      } catch (e: any) {
        setError(e?.message || "Не удалось загрузить содержание заказа");
      } finally {
        setContextLoading(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [orderItem?.order_id]);

  const ackOrder = async () => {
    try {
      await fetch(`${base}/orders/orders/problem-reminders/blocking/ack`, { method: "POST", headers: await authHeaders() });
    } catch {
      // не критично — следующая проверка просто повторит cooldown-логику
    }
  };

  const onLogout = async () => {
    const kc = await getKeycloak();
    clearPersistedKeycloakTokens();
    await kc.logout({ redirectUri: `${window.location.origin}/signin` });
  };

  const ackReport = async () => {
    try {
      await fetch(`${base}/orders/report/problem-reminders/blocking/ack`, { method: "POST", headers: await authHeaders() });
    } catch {
      // не критично
    }
  };

  const onGoToOrder = async (orderId: string) => {
    setBusy(true);
    setError("");
    try {
      await ackOrder();
      setOrderItem(null);
      router.push(
        `/modules/orders/list?order_ids=${encodeURIComponent(orderId)}&open_order_id=${encodeURIComponent(orderId)}`
      );
    } catch (e: any) {
      setError(e?.message || "Не удалось перейти к заказу");
    } finally {
      setBusy(false);
    }
  };

  const onClearOrder = async (orderId: string) => {
    setBusy(true);
    setError("");
    try {
      const resp = await fetch(`${base}/orders/orders/${encodeURIComponent(orderId)}/issue-kind`, {
        method: "PUT",
        headers: { "content-type": "application/json", ...(await authHeaders()) },
        body: JSON.stringify({ issue_kind: null }),
      });
      if (!resp.ok) throw new Error(await resp.text());
      await ackOrder();
      await load();
    } catch (e: any) {
      setError(e?.message || "Не удалось закрыть вопрос");
    } finally {
      setBusy(false);
    }
  };

  const onMarkIssued = async (orderId: string) => {
    setBusy(true);
    setError("");
    try {
      const resp = await fetch(`${base}/orders/orders/${encodeURIComponent(orderId)}/mark-issued`, {
        method: "POST",
        headers: await authHeaders(),
      });
      if (!resp.ok) {
        let detail = "";
        try {
          detail = (await resp.json())?.detail || "";
        } catch {
          detail = await resp.text();
        }
        if (detail === "order is not paid") {
          setIssuedSelected(false);
          throw new Error(
            "Заказ не оплачен — выдать нельзя. Опишите в комментарии, что мешает завершить финансы."
          );
        }
        throw new Error(detail || "Не удалось отметить заказ выданным");
      }
      await ackOrder();
      await load();
    } catch (e: any) {
      setError(e?.message || "Не удалось отметить заказ выданным");
    } finally {
      setBusy(false);
    }
  };

  const onSubmitOrder = async (orderId: string) => {
    if (issuedSelected) {
      await onMarkIssued(orderId);
      return;
    }
    await onRespondOrder(orderId);
  };

  const onRespondOrder = async (orderId: string) => {
    const text = comment.trim();
    if (!text) {
      setError("Укажите комментарий к заказу.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      const resp = await fetch(`${base}/orders/orders/${encodeURIComponent(orderId)}/issue-response`, {
        method: "POST",
        headers: { "content-type": "application/json", ...(await authHeaders()) },
        body: JSON.stringify({ comment: text }),
      });
      if (!resp.ok) throw new Error(await resp.text());
      await ackOrder();
      await load();
    } catch (e: any) {
      setError(e?.message || "Не удалось сохранить ответ");
    } finally {
      setBusy(false);
    }
  };

  const onGoToReport = async (reportId: string) => {
    setBusy(true);
    setError("");
    try {
      await ackReport();
      setReportItem(null);
      router.push(
        `/modules/orders/report/list?report_ids=${encodeURIComponent(reportId)}&open_report_id=${encodeURIComponent(reportId)}`
      );
    } catch (e: any) {
      setError(e?.message || "Не удалось перейти к отчёту");
    } finally {
      setBusy(false);
    }
  };

  if (!orderItem && !reportItem) return null;

  const canClearOrder = orderItem && (orderItem.issue_kind === "return" || isAdminToken());

  return (
    <div className="fixed inset-0 z-[99999] flex items-center justify-center bg-black/80 p-4">
      <div className="max-h-[90vh] w-full max-w-xl overflow-auto rounded-2xl bg-white p-6 dark:bg-gray-900">
        <div className="mb-1 flex items-center justify-between gap-3">
          <h2 className="text-lg font-semibold text-gray-800 dark:text-white/90">Требует внимания</h2>
          <button
            type="button"
            onClick={() => void onLogout()}
            className="text-xs text-gray-400 underline hover:text-gray-700 dark:hover:text-gray-200"
          >
            Выйти из аккаунта
          </button>
        </div>
        <p className="mb-4 text-sm text-gray-500 dark:text-gray-400">
          Пока этот момент не закрыт, работа в CRM приостановлена. Остальные отметки «Внимание» можно посмотреть
          на главной странице.
        </p>
        {error && <div className="mb-4 text-sm text-red-600">Ошибка: {error}</div>}

        {orderItem && (
          <div className="rounded-xl border border-red-200 bg-red-50 p-4 dark:border-red-500/30 dark:bg-red-500/10">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <div className="font-medium text-gray-800 dark:text-white/90">
                Заказ {orderItem.order_number ? `#${orderItem.order_number}` : ""}{" "}
                {orderItem.serial_model ? `· ${orderItem.serial_model}` : ""}
              </div>
              <div className="text-red-700 dark:text-red-300">Просрочено: {orderItem.days_overdue} дн.</div>
            </div>

            {canClearOrder ? (
              <div className="mt-3 flex flex-wrap gap-2">
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => void onGoToOrder(orderItem.order_id)}
                  className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
                >
                  Перейти к заказу
                </button>
                {!isAdminToken() && (
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onClearOrder(orderItem.order_id)}
                    className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
                  >
                    Закрыть вопрос
                  </button>
                )}
              </div>
            ) : (
              <div className="mt-3 space-y-3">
                {contextLoading ? (
                  <div className="text-sm text-gray-500 dark:text-gray-400">Загрузка содержания заказа...</div>
                ) : orderContext ? (
                  <div className="space-y-1 rounded-lg bg-white p-3 text-sm dark:bg-gray-800">
                    <div>Принят: {formatDateTime(orderContext.created_at)}</div>
                    <div>Тип: {orderKindLabel(orderContext.order_kind)}</div>
                    <div>Вид ремонта: {orderContext.work_type_names}</div>
                    <div>Объект ремонта: {orderContext.service_object_name}</div>
                    <div>Серийный: {orderContext.serial_model || "-"}</div>
                    <div>Склад: {orderContext.warehouse_name}</div>
                    <div>
                      Клиент: {orderContext.contact_name}
                      {orderContext.contact_phone !== "-" ? ` · ${orderContext.contact_phone}` : ""}
                    </div>
                    {orderContext.comments.length ? (
                      <div className="mt-2 space-y-1 border-t border-gray-200 pt-2 dark:border-gray-700">
                        <div className="text-xs uppercase tracking-wide text-gray-500 dark:text-gray-400">
                          Комментарии
                        </div>
                        {orderContext.comments.slice(0, 5).map((c) => (
                          <div key={c.id} className="text-xs text-gray-600 dark:text-gray-300">
                            {c.created_by_name}: {c.comment}
                          </div>
                        ))}
                      </div>
                    ) : null}
                  </div>
                ) : null}

                <div>
                  {orderContext && (orderContext.can_issue || presets.length > 0) && (
                    <select
                      value=""
                      onChange={(e) => {
                        const value = e.target.value;
                        if (!value) return;
                        if (value === MARK_ISSUED_OPTION) {
                          setIssuedSelected(true);
                          setComment("");
                          return;
                        }
                        setIssuedSelected(false);
                        setComment((prev) => (prev ? `${prev}\n${value}` : value));
                      }}
                      className="mb-2 w-full rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-900"
                    >
                      <option value="">Выбрать типовую причину...</option>
                      {orderContext.can_issue && (
                        <option value={MARK_ISSUED_OPTION}>Заказ выдан</option>
                      )}
                      {presets.map((p) => (
                        <option key={p.id} value={p.text}>
                          {p.text}
                        </option>
                      ))}
                    </select>
                  )}
                  {issuedSelected ? (
                    <div className="rounded-lg border border-green-300 bg-green-50 p-3 text-sm text-green-800 dark:border-green-500/40 dark:bg-green-500/10 dark:text-green-300">
                      Заказ будет отмечен как выданный.{" "}
                      <button type="button" className="underline" onClick={() => setIssuedSelected(false)}>
                        Отменить выбор
                      </button>
                    </div>
                  ) : (
                    <textarea
                      value={comment}
                      onChange={(e) => setComment(e.target.value)}
                      rows={3}
                      placeholder="Что происходит с заказом? Комментарий уберёт отметку «Внимание» и продлит время."
                      className="w-full rounded-lg border border-gray-300 px-3 py-2 text-sm dark:border-gray-700 dark:bg-gray-900"
                    />
                  )}
                  <button
                    type="button"
                    disabled={busy}
                    onClick={() => void onSubmitOrder(orderItem.order_id)}
                    className="mt-2 rounded-lg bg-brand-500 px-3 py-1.5 text-sm text-white hover:bg-brand-600"
                  >
                    Отправить
                  </button>
                </div>
              </div>
            )}
          </div>
        )}

        {reportItem && (
          <div className="rounded-xl border border-amber-200 bg-amber-50 p-4 dark:border-amber-500/30 dark:bg-amber-500/10">
            <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
              <div className="font-medium text-gray-800 dark:text-white/90">
                Отчёт #{reportItem.report_number} {reportItem.warehouse_name ? `· ${reportItem.warehouse_name}` : ""}
              </div>
              <div className="text-amber-700 dark:text-amber-300">Просрочено: {reportItem.days_overdue} дн.</div>
            </div>
            <div className="mt-3 flex flex-wrap gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => void onGoToReport(reportItem.report_id)}
                className="rounded-lg border border-gray-300 bg-white px-3 py-1.5 text-sm text-gray-700 hover:bg-gray-50 dark:border-gray-700 dark:bg-gray-800 dark:text-gray-200"
              >
                Перейти к отчёту
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
}
