"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { getGatewayBaseUrl } from "@/lib/gateway";
import { getKeycloak } from "@/lib/keycloak";

type OrderFeedNotification = {
  id: string;
  order_id: string;
  order_number: number | null;
  serial_model: string;
  event_kind: "status" | "issue" | "comment" | "photo" | "supply_reminder";
  title: string;
  body: string;
  actor_name: string;
  created_at: string;
  read_at?: string | null;
};

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "-";
  return date.toLocaleString("ru-RU");
}

export default function ProfileNotificationsPage() {
  const base = useMemo(() => getGatewayBaseUrl(), []);
  const [items, setItems] = useState<OrderFeedNotification[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const authHeaders = useCallback(async () => {
    let token = String((window as any).__hubcrmAccessToken || "").trim();
    if (!token) {
      const kc = await getKeycloak();
      await kc.updateToken(30).catch(() => undefined);
      token = kc.token || "";
      if (token) (window as any).__hubcrmAccessToken = token;
    }
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  }, []);

  const load = useCallback(async () => {
    setLoading(true);
    setError("");
    try {
      const headers = await authHeaders();
      const resp = await fetch(`${base}/orders/orders/feed-notifications/me?limit=200`, {
        cache: "no-store",
        headers,
      });
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`notifications load failed: ${resp.status} ${body}`);
      }
      setItems((await resp.json()) as OrderFeedNotification[]);
    } catch (e: any) {
      setError(e?.message || "Не удалось загрузить уведомления.");
    } finally {
      setLoading(false);
    }
  }, [authHeaders, base]);

  useEffect(() => {
    void load();
  }, [load]);

  const markRead = async (item: OrderFeedNotification) => {
    if (item.read_at) return;
    const readAt = new Date().toISOString();
    setItems((prev) => prev.map((entry) => (entry.id === item.id ? { ...entry, read_at: readAt } : entry)));
    const headers = await authHeaders();
    await fetch(`${base}/orders/orders/feed-notifications/read`, {
      method: "POST",
      headers: { "content-type": "application/json", ...headers },
      body: JSON.stringify({ id: item.id }),
    });
  };

  const buildHref = (item: OrderFeedNotification): string => {
    if (item.event_kind === "supply_reminder") {
      const supplyId = item.id.replace(/^supply_reminder:/, "");
      const query = String(item.order_number ?? "").trim() || item.serial_model || "";
      return `/modules/orders/supply/list?search=${encodeURIComponent(query)}&open_supply_id=${encodeURIComponent(supplyId)}`;
    }
    return `/modules/orders/list?order_ids=${encodeURIComponent(item.order_id)}&open_order_id=${encodeURIComponent(item.order_id)}`;
  };

  const openNotification = (item: OrderFeedNotification) => {
    window.open(buildHref(item), "_blank", "noopener,noreferrer");
    void markRead(item).catch(() => load());
  };

  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 dark:border-gray-800 dark:bg-white/[0.03] lg:p-6">
      <div className="mb-5">
        <h3 className="text-lg font-semibold text-gray-800 dark:text-white/90">Уведомления</h3>
        <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">История событий по заказам, которые вы создали.</p>
      </div>

      {loading ? (
        <div className="py-8 text-sm text-gray-500 dark:text-gray-400">Загрузка...</div>
      ) : error ? (
        <div className="py-8 text-sm text-red-600">{error}</div>
      ) : !items.length ? (
        <div className="py-8 text-sm text-gray-500 dark:text-gray-400">Уведомлений пока нет.</div>
      ) : (
        <div className="space-y-3">
          {items.map((item) => (
            <button
              key={item.id}
              onClick={() => openNotification(item)}
              className="block w-full rounded-xl border border-gray-100 p-4 text-left transition hover:bg-gray-50 dark:border-gray-800 dark:hover:bg-white/[0.03]"
            >
              <div className="flex flex-wrap items-start justify-between gap-3">
                <div>
                  <div className="font-medium text-gray-800 dark:text-white/90">
                    {item.order_number ? `Заказ #${item.order_number}` : "Заказ без номера"}: {item.title}
                  </div>
                  <div className="mt-1 text-sm text-gray-500 dark:text-gray-400">
                    {item.body || item.serial_model || "Новое событие в ленте"}
                  </div>
                </div>
                <span className={`rounded-full px-2.5 py-1 text-xs ${item.read_at ? "bg-gray-100 text-gray-500 dark:bg-white/5" : "bg-brand-50 text-brand-600 dark:bg-brand-500/15 dark:text-brand-300"}`}>
                  {item.read_at ? "Прочитано" : "Новое"}
                </span>
              </div>
              <div className="mt-2 text-xs text-gray-400">
                {item.actor_name ? `${item.actor_name} · ` : ""}
                {formatDate(item.created_at)}
              </div>
            </button>
          ))}
        </div>
      )}
    </div>
  );
}
