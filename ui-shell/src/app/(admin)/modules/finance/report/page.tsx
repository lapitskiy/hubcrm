"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import PageBreadcrumb from "@/components/common/PageBreadCrumb";
import Button from "@/components/ui/button/Button";
import DatePicker from "@/components/form/date-picker";
import { getGatewayBaseUrl } from "@/lib/gateway";
import { getKeycloak } from "@/lib/keycloak";

type WarehouseOption = {
  id: string;
  name: string;
};

type UserLite = {
  user_uuid: string;
  username: string;
  email: string;
  full_name: string;
};

type ReportSummary = {
  date_from: string;
  date_to: string;
  reports_count: number;
  reports_orders_count: number;
  reports_revenue: number;
  total_master_salary: number;
  total_cost_price: number;
  total_cash_remainder: number;
  all_orders_count: number;
  all_orders_revenue: number;
};

type BuybackSummary = {
  date_from: string;
  date_to: string;
  deals_count: number;
  total_offered_amount: number;
  realized_count: number;
  total_realization_amount: number;
};

type SummaryFilters = {
  date_from: string;
  date_to: string;
  warehouse_id: string;
  created_by_uuid: string;
};

function getToken(): string {
  const raw = (window as any).__hubcrmAccessToken;
  if (!raw) return "";
  const token = String(raw).trim();
  if (!token || token === "undefined" || token === "null") return "";
  return token;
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

function hasAdminAccess(token: string): boolean {
  const payload = parseJwtPayload(token);
  if (!payload) return false;
  const realmRoles = Array.isArray(payload?.realm_access?.roles) ? payload.realm_access.roles : [];
  if (realmRoles.includes("superadmin") || realmRoles.includes("admin")) return true;
  const resourceAccess = payload?.resource_access || {};
  return Object.values(resourceAccess).some(
    (obj: any) => Array.isArray(obj?.roles) && (obj.roles.includes("superadmin") || obj.roles.includes("admin"))
  );
}

function creatorDisplayName(item: UserLite | null | undefined): string {
  if (!item) return "-";
  return String(item.full_name || "").trim() || String(item.username || "").trim() || String(item.email || "").trim() || "-";
}

function formatMoney(value: number | null | undefined): string {
  return `${Number(value || 0).toLocaleString("ru-RU", {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2,
  })} RUB`;
}

function toYmdLocal(d: Date): string {
  const yyyy = d.getFullYear();
  const mm = String(d.getMonth() + 1).padStart(2, "0");
  const dd = String(d.getDate()).padStart(2, "0");
  return `${yyyy}-${mm}-${dd}`;
}

export default function FinanceReportPage() {
  const base = useMemo(() => getGatewayBaseUrl(), []);
  const [accessReady, setAccessReady] = useState(false);
  const [isAdmin, setIsAdmin] = useState(false);

  const todayStr = useMemo(() => toYmdLocal(new Date()), []);
  const [draftFilters, setDraftFilters] = useState<SummaryFilters>({
    date_from: todayStr,
    date_to: todayStr,
    warehouse_id: "",
    created_by_uuid: "",
  });
  const [appliedFilters, setAppliedFilters] = useState<SummaryFilters>({
    date_from: todayStr,
    date_to: todayStr,
    warehouse_id: "",
    created_by_uuid: "",
  });

  const [warehouseOptions, setWarehouseOptions] = useState<WarehouseOption[]>([]);
  const [creatorFilterQuery, setCreatorFilterQuery] = useState("");
  const [creatorFilterOptions, setCreatorFilterOptions] = useState<UserLite[]>([]);
  const [creatorFilterOpen, setCreatorFilterOpen] = useState(false);

  const [summary, setSummary] = useState<ReportSummary | null>(null);
  const [buybackSummary, setBuybackSummary] = useState<BuybackSummary | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  const authHeaders = useCallback(async () => {
    let token = getToken();
    if (!token) {
      try {
        const kc = await getKeycloak();
        try {
          await kc.updateToken(30);
        } catch {
          // API will return 401 if refresh fails.
        }
        token = kc.token || "";
        if (token) {
          (window as any).__hubcrmAccessToken = token;
        }
      } catch {
        // Keep empty token; request will fail with a clear error.
      }
    }
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  }, []);

  useEffect(() => {
    setIsAdmin(hasAdminAccess(getToken()));
    setAccessReady(true);
  }, []);

  useEffect(() => {
    if (!accessReady || !isAdmin) return;
    (async () => {
      try {
        const resp = await fetch(`${base}/warehouses/warehouses/accessible`, {
          cache: "no-store",
          headers: await authHeaders(),
        });
        if (!resp.ok) return;
        setWarehouseOptions(((await resp.json()) as WarehouseOption[]) || []);
      } catch {
        // ignore
      }
    })();
  }, [accessReady, isAdmin, authHeaders, base]);

  useEffect(() => {
    if (!accessReady || !isAdmin) return;
    const term = creatorFilterQuery.trim();
    if (!creatorFilterOpen && term.length < 2) {
      setCreatorFilterOptions([]);
      return;
    }
    const timer = window.setTimeout(() => {
      void (async () => {
        try {
          const resp = await fetch(`${base}/orders/report/creators/options?q=${encodeURIComponent(term)}`, {
            cache: "no-store",
            headers: await authHeaders(),
          });
          if (!resp.ok) return;
          setCreatorFilterOptions(((await resp.json()) as UserLite[]) || []);
        } catch {
          setCreatorFilterOptions([]);
        }
      })();
    }, 250);
    return () => window.clearTimeout(timer);
  }, [accessReady, isAdmin, authHeaders, base, creatorFilterOpen, creatorFilterQuery]);

  const load = useCallback(
    async (filtersArg: SummaryFilters) => {
      if (!filtersArg.date_from || !filtersArg.date_to) {
        setError("Укажите дату с и по.");
        return;
      }
      setLoading(true);
      setError("");
      try {
        const qs = new URLSearchParams();
        qs.set("date_from", filtersArg.date_from);
        qs.set("date_to", filtersArg.date_to);
        if (filtersArg.warehouse_id) qs.set("warehouse_id", filtersArg.warehouse_id);
        if (filtersArg.created_by_uuid) qs.set("created_by_uuid", filtersArg.created_by_uuid);
        const headers = await authHeaders();
        const [reportResp, buybackResp] = await Promise.all([
          fetch(`${base}/orders/report/summary?${qs.toString()}`, { cache: "no-store", headers }),
          fetch(`${base}/skupka/skupka/summary?${qs.toString()}`, { cache: "no-store", headers }),
        ]);
        if (!reportResp.ok) {
          const body = await reportResp.text().catch(() => "");
          throw new Error(`Не удалось загрузить сводку: ${reportResp.status} ${body}`);
        }
        if (!buybackResp.ok) {
          const body = await buybackResp.text().catch(() => "");
          throw new Error(`Не удалось загрузить сводку по скупке: ${buybackResp.status} ${body}`);
        }
        setSummary((await reportResp.json()) as ReportSummary);
        setBuybackSummary((await buybackResp.json()) as BuybackSummary);
      } catch (e: any) {
        setSummary(null);
        setBuybackSummary(null);
        setError(e?.message || "Не удалось загрузить сводку.");
      } finally {
        setLoading(false);
      }
    },
    [authHeaders, base]
  );

  useEffect(() => {
    if (!accessReady || !isAdmin) return;
    void load(appliedFilters);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [accessReady, isAdmin]);

  const onApplyFilters = () => {
    setAppliedFilters(draftFilters);
    void load(draftFilters);
  };

  if (!accessReady) {
    return (
      <div>
        <PageBreadcrumb pageTitle="Бухгалтерия · Отчет" />
        <div className="rounded-2xl border border-gray-200 bg-white px-5 py-7 dark:border-gray-800 dark:bg-white/[0.03] xl:px-10 xl:py-12">
          <div className="text-sm text-gray-500 dark:text-gray-400">Загрузка...</div>
        </div>
      </div>
    );
  }

  if (!isAdmin) {
    return (
      <div>
        <PageBreadcrumb pageTitle="Бухгалтерия · Отчет" />
        <div className="rounded-2xl border border-gray-200 bg-white px-5 py-7 dark:border-gray-800 dark:bg-white/[0.03] xl:px-10 xl:py-12">
          <div className="text-sm text-red-600">Недостаточно прав для страницы отчетов.</div>
        </div>
      </div>
    );
  }

  return (
    <div>
      <PageBreadcrumb pageTitle="Бухгалтерия · Отчет" />
      <div className="space-y-6 rounded-2xl border border-gray-200 bg-white px-5 py-7 dark:border-gray-800 dark:bg-white/[0.03] xl:px-10 xl:py-12">
        <div className="flex flex-wrap items-end gap-3">
          <div className="min-w-[240px]">
            <label className="mb-2 block text-sm text-gray-700 dark:text-gray-300">Период (с - по)</label>
            <DatePicker
              id="finance-report-date-range"
              mode="range"
              placeholder="Выберите период"
              onChange={(dates) => {
                const list = Array.isArray(dates) ? dates : [];
                const from = list[0] ? toYmdLocal(list[0] as Date) : "";
                const to = list[1] ? toYmdLocal(list[1] as Date) : from;
                setDraftFilters((prev) => ({ ...prev, date_from: from, date_to: to }));
              }}
            />
          </div>
          <div>
            <label className="mb-2 block text-sm text-gray-700 dark:text-gray-300">Склад</label>
            <select
              className="h-10 rounded-lg border border-gray-300 bg-transparent px-3 text-sm dark:border-gray-700 dark:bg-gray-900"
              value={draftFilters.warehouse_id}
              onChange={(e) => setDraftFilters((prev) => ({ ...prev, warehouse_id: e.target.value }))}
            >
              <option value="">Все склады</option>
              {warehouseOptions.map((warehouse) => (
                <option key={warehouse.id} value={warehouse.id}>
                  {warehouse.name}
                </option>
              ))}
            </select>
          </div>
          <div className="relative">
            <label className="mb-2 block text-sm text-gray-700 dark:text-gray-300">Мастер</label>
            <input
              className="h-10 w-56 rounded-lg border border-gray-300 bg-transparent px-3 text-sm dark:border-gray-700"
              value={creatorFilterQuery}
              onFocus={() => setCreatorFilterOpen(true)}
              onBlur={() => setTimeout(() => setCreatorFilterOpen(false), 120)}
              onChange={(e) => {
                setCreatorFilterQuery(e.target.value);
                setDraftFilters((prev) => ({ ...prev, created_by_uuid: "" }));
              }}
              placeholder="Все мастера"
            />
            {creatorFilterOpen ? (
              <div className="absolute z-20 mt-1 w-56 max-h-56 overflow-auto rounded-lg border border-gray-200 bg-white shadow-theme-lg dark:border-gray-800 dark:bg-gray-900">
                {!creatorFilterOptions.length ? (
                  <div className="px-3 py-2 text-sm text-gray-500 dark:text-gray-400">Ничего не найдено</div>
                ) : (
                  creatorFilterOptions.map((item) => (
                    <button
                      key={item.user_uuid}
                      type="button"
                      className="w-full px-3 py-2 text-left text-sm text-gray-700 hover:bg-gray-100 dark:text-gray-200 dark:hover:bg-white/10"
                      onClick={() => {
                        setDraftFilters((prev) => ({ ...prev, created_by_uuid: item.user_uuid }));
                        setCreatorFilterQuery(creatorDisplayName(item));
                        setCreatorFilterOpen(false);
                      }}
                    >
                      {creatorDisplayName(item)}
                    </button>
                  ))
                )}
              </div>
            ) : null}
          </div>
          <Button size="sm" onClick={onApplyFilters} disabled={loading}>
            Показать
          </Button>
        </div>

        {error ? <div className="text-sm text-red-600">Ошибка: {error}</div> : null}

        {loading ? (
          <div className="text-sm text-gray-500 dark:text-gray-400">Загрузка...</div>
        ) : summary ? (
          <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-3">
            <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="text-sm text-gray-500 dark:text-gray-400">Отчётов сделано</div>
              <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">{summary.reports_count}</div>
            </div>
            <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="text-sm text-gray-500 dark:text-gray-400">Заказы (в отчётах / всего)</div>
              <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                {summary.reports_orders_count} / {summary.all_orders_count}
              </div>
            </div>
            <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="text-sm text-gray-500 dark:text-gray-400">Выручка (в отчётах / по всем заказам)</div>
              <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                {formatMoney(summary.reports_revenue)} / {formatMoney(summary.all_orders_revenue)}
              </div>
            </div>
            <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="text-sm text-gray-500 dark:text-gray-400">ЗП</div>
              <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                {formatMoney(summary.total_master_salary)}
              </div>
            </div>
            <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="text-sm text-gray-500 dark:text-gray-400">Себестоимость</div>
              <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                {formatMoney(summary.total_cost_price)}
              </div>
            </div>
            <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="text-sm text-gray-500 dark:text-gray-400">Остаток чистой</div>
              <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                {formatMoney(summary.total_cash_remainder)}
              </div>
            </div>
          </div>
        ) : (
          <div className="text-sm text-gray-500 dark:text-gray-400">Нет данных за выбранный период.</div>
        )}

        {!loading && buybackSummary ? (
          <div className="space-y-4">
            <div className="text-base font-semibold text-gray-800 dark:text-white/90">Скупка за период</div>
            <div className="grid gap-4 md:grid-cols-2 xl:grid-cols-4">
              <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
                <div className="text-sm text-gray-500 dark:text-gray-400">Сделок</div>
                <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                  {buybackSummary.deals_count}
                </div>
              </div>
              <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
                <div className="text-sm text-gray-500 dark:text-gray-400">Сумма выкупа</div>
                <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                  {formatMoney(buybackSummary.total_offered_amount)}
                </div>
              </div>
              <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
                <div className="text-sm text-gray-500 dark:text-gray-400">Реализовано</div>
                <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                  {buybackSummary.realized_count} / {buybackSummary.deals_count}
                </div>
              </div>
              <div className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
                <div className="text-sm text-gray-500 dark:text-gray-400">Приход от реализации</div>
                <div className="mt-2 text-2xl font-semibold text-gray-800 dark:text-white/90">
                  {formatMoney(buybackSummary.total_realization_amount)}
                </div>
              </div>
            </div>
          </div>
        ) : null}
      </div>
    </div>
  );
}
