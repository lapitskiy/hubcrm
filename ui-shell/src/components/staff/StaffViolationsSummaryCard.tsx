"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import { getGatewayBaseUrl } from "@/lib/gateway";
import { getKeycloak } from "@/lib/keycloak";

type StaffViolation = {
  id: string;
  comment: string;
  created_at: string;
  created_by_name: string;
  reviewed_by_name: string | null;
  reviewed_at: string | null;
  kpk_chapter_no: number | null;
  kpk_article_no: number | null;
  kpk_point_no: number | null;
  kpk_point_description: string | null;
  kpk_points: Array<{
    id: string;
    chapter_no: number;
    article_no: number;
    point_no: number;
    description: string;
  }>;
};

type StaffViolationSummary = {
  total_count: number;
  month_count: number;
  violations: StaffViolation[];
};

export default function StaffViolationsSummaryCard() {
  const base = useMemo(() => getGatewayBaseUrl(), []);
  const [summary, setSummary] = useState<StaffViolationSummary | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");

  const authHeaders = useCallback(async () => {
    let token = String((window as any).__hubcrmAccessToken || "").trim();
    if (!token || token === "undefined" || token === "null") {
      const kc = await getKeycloak();
      await kc.updateToken(30).catch(() => undefined);
      token = kc.token || "";
      if (token) (window as any).__hubcrmAccessToken = token;
    }
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  }, []);

  useEffect(() => {
    (async () => {
      setLoading(true);
      setError("");
      try {
        const resp = await fetch(`${base}/staff/staff/violations/me/summary?limit=10`, {
          cache: "no-store",
          headers: await authHeaders(),
        });
        if (!resp.ok) {
          const body = await resp.text().catch(() => "");
          throw new Error(`staff violations summary failed: ${resp.status} ${body}`);
        }
        setSummary((await resp.json()) as StaffViolationSummary);
      } catch (e: any) {
        setSummary(null);
        setError(e?.message || "Не удалось загрузить предупреждения");
      } finally {
        setLoading(false);
      }
    })();
  }, [authHeaders, base]);

  return (
    <div className="rounded-2xl border border-gray-200 bg-white p-5 dark:border-gray-800 dark:bg-white/[0.03]">
      <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-gray-800 dark:text-white/90">Мои предупреждения</h2>
          <p className="mt-1 text-sm text-gray-500 dark:text-gray-400">
            Подтверждённые предупреждения, которые были выданы вам.
          </p>
        </div>
        <div className="flex gap-2">
          <div className="rounded-xl bg-gray-50 px-3 py-2 text-sm dark:bg-white/[0.04]">
            Всего: <span className="font-semibold">{summary?.total_count ?? 0}</span>
          </div>
          <div className="rounded-xl bg-yellow-50 px-3 py-2 text-sm text-yellow-800 dark:bg-yellow-500/10 dark:text-yellow-300">
            За месяц: <span className="font-semibold">{summary?.month_count ?? 0}</span>
          </div>
        </div>
      </div>

      {loading ? (
        <div className="text-sm text-gray-500 dark:text-gray-400">Загрузка...</div>
      ) : error ? (
        <div className="text-sm text-red-600">{error}</div>
      ) : !summary?.violations.length ? (
        <div className="text-sm text-gray-500 dark:text-gray-400">Подтверждённых предупреждений нет.</div>
      ) : (
        <div className="space-y-3">
          {summary.violations.map((item) => (
            <div key={item.id} className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="mb-2 flex flex-wrap items-center justify-between gap-2 text-sm">
                <div className="font-medium text-gray-800 dark:text-white/90">
                  {item.kpk_points.length
                    ? item.kpk_points.map(point => (
                        <div key={point.id}>
                          КПК: глава {point.chapter_no}, статья {point.article_no}, пункт {point.point_no}
                        </div>
                      ))
                    : "Предупреждение без пункта КПК"}
                </div>
                <span className="text-xs text-gray-400">{new Date(item.created_at).toLocaleString("ru-RU")}</span>
              </div>
              {item.kpk_points.map(point => (
                <div key={point.id} className="mb-2 text-xs text-brand-600 dark:text-brand-400">{point.description}</div>
              ))}
              <div className="text-sm text-gray-700 dark:text-gray-300">{item.comment || "Без описания"}</div>
              <div className="mt-2 text-xs text-gray-400">
                Выдал(а): {item.created_by_name}
                {item.reviewed_by_name ? ` · подтвердил(а): ${item.reviewed_by_name}` : ""}
              </div>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
