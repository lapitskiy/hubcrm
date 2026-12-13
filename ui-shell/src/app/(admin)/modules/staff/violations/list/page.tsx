"use client";

import React, { useCallback, useEffect, useMemo, useState } from "react";
import PageBreadcrumb from "@/components/common/PageBreadCrumb";
import Button from "@/components/ui/button/Button";
import { getGatewayBaseUrl } from "@/lib/gateway";

type UserLite = { user_uuid: string; username: string; email: string; full_name: string };
type ViolationPoint = { id: string; chapter_no: number; article_no: number; point_no: number; description: string };
type ViolationComment = { id: string; user_uuid: string; user_name: string; comment: string; created_at: string };
type ViolationStatus = "pending" | "confirmed" | "rejected" | "closed";
type Violation = {
  id: string;
  user_uuid: string;
  user_name: string;
  created_by_uuid: string;
  created_by_name: string;
  created_at: string;
  status: ViolationStatus;
  comment: string;
  kpk_points: ViolationPoint[];
  comments: ViolationComment[];
};

function getToken(): string {
  return String((window as any).__hubcrmAccessToken || "").trim();
}

function parseTokenPayload(): any {
  try {
    const token = getToken();
    const raw = (token.split(".")[1] || "").replace(/-/g, "+").replace(/_/g, "/");
    const pad = raw.length % 4 ? "=".repeat(4 - (raw.length % 4)) : "";
    return JSON.parse(atob(raw + pad));
  } catch {
    return null;
  }
}

function currentUserUuid(): string {
  return String(parseTokenPayload()?.sub || "").trim();
}

function isAdminToken(): boolean {
  const payload = parseTokenPayload();
  const roles = Array.isArray(payload?.realm_access?.roles) ? payload.realm_access.roles : [];
  return roles.includes("admin") || roles.includes("superadmin") || roles.includes("staff_admin");
}

function statusLabel(status: ViolationStatus): string {
  if (status === "confirmed") return "Подтверждено";
  if (status === "rejected") return "Отклонено";
  if (status === "closed") return "Закрыто";
  return "Ожидает решения";
}

function statusClass(status: ViolationStatus): string {
  if (status === "closed") return "bg-gray-100 text-gray-700 dark:bg-gray-800 dark:text-gray-300";
  if (status === "confirmed") return "bg-green-50 text-green-700 dark:bg-green-500/10 dark:text-green-300";
  if (status === "rejected") return "bg-red-50 text-red-700 dark:bg-red-500/10 dark:text-red-300";
  return "bg-yellow-50 text-yellow-700 dark:bg-yellow-500/10 dark:text-yellow-300";
}

function responseDetail(resp: Response): Promise<string> {
  return resp.text().then((body) => {
    if (!body) return "";
    try {
      return String(JSON.parse(body)?.detail || body);
    } catch {
      return body;
    }
  });
}

function userLabel(user: UserLite): string {
  return user.full_name || user.email || user.username || user.user_uuid;
}

export default function StaffViolationsListPage() {
  const base = useMemo(() => getGatewayBaseUrl(), []);
  const [users, setUsers] = useState<UserLite[]>([]);
  const [violations, setViolations] = useState<Violation[]>([]);
  const [filterUser, setFilterUser] = useState("");
  const [filterCreatedBy, setFilterCreatedBy] = useState("");
  const [statusFilter, setStatusFilter] = useState<"open" | "all" | "closed">("open");
  const [drafts, setDrafts] = useState<Record<string, string>>({});
  const [closeDrafts, setCloseDrafts] = useState<Record<string, string>>({});
  const [commentOpenById, setCommentOpenById] = useState<Record<string, boolean>>({});
  const [closeOpenById, setCloseOpenById] = useState<Record<string, boolean>>({});
  const [busyId, setBusyId] = useState<string | null>(null);
  const [error, setError] = useState("");
  const myUuid = currentUserUuid();
  const isAdmin = isAdminToken();

  const authHeaders = useCallback(() => {
    const token = getToken();
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  }, []);

  const loadData = useCallback(async () => {
    setError("");
    try {
      const params = new URLSearchParams();
      if (filterUser) params.set("user_uuid", filterUser);
      if (filterCreatedBy) params.set("created_by_uuid", filterCreatedBy);
      params.set("status", statusFilter);
      const [usersResp, violationsResp] = await Promise.all([
        fetch(`${base}/staff/staff/users/search?q=&limit=500`, { cache: "no-store", headers: authHeaders() }),
        fetch(`${base}/staff/staff/violations?${params.toString()}`, { cache: "no-store", headers: authHeaders() }),
      ]);
      if (!usersResp.ok || !violationsResp.ok) throw new Error("Не удалось загрузить нарушения");
      setUsers((await usersResp.json()) as UserLite[]);
      setViolations((await violationsResp.json()) as Violation[]);
    } catch (e: any) {
      setError(e?.message || "Не удалось загрузить нарушения");
    }
  }, [authHeaders, base, filterCreatedBy, filterUser, statusFilter]);

  useEffect(() => {
    void loadData();
  }, [loadData]);

  const saveComment = async (violationId: string) => {
    const comment = String(drafts[violationId] || "").trim();
    if (!comment) {
      setError("Введите комментарий к нарушению");
      return;
    }
    setBusyId(violationId);
    setError("");
    try {
      const resp = await fetch(`${base}/staff/staff/violations/${encodeURIComponent(violationId)}/comments`, {
        method: "POST",
        headers: { "content-type": "application/json", ...authHeaders() },
        body: JSON.stringify({ comment }),
      });
      if (!resp.ok) throw new Error(await resp.text());
      setDrafts((prev) => ({ ...prev, [violationId]: "" }));
      setCommentOpenById((prev) => ({ ...prev, [violationId]: false }));
      await loadData();
    } catch (e: any) {
      setError(e?.message || "Не удалось сохранить комментарий");
    } finally {
      setBusyId(null);
    }
  };

  const closeViolation = async (violationId: string) => {
    const comment = String(closeDrafts[violationId] || "").trim();
    if (!comment) {
      setError("Введите комментарий к закрытию");
      return;
    }
    setBusyId(violationId);
    setError("");
    try {
      const resp = await fetch(`${base}/staff/staff/violations/${encodeURIComponent(violationId)}/close`, {
        method: "POST",
        headers: { "content-type": "application/json", ...authHeaders() },
        body: JSON.stringify({ comment }),
      });
      if (!resp.ok) throw new Error(await responseDetail(resp));
      setCloseDrafts((prev) => ({ ...prev, [violationId]: "" }));
      setCloseOpenById((prev) => ({ ...prev, [violationId]: false }));
      await loadData();
    } catch (e: any) {
      setError(e?.message || "Не удалось закрыть нарушение");
    } finally {
      setBusyId(null);
    }
  };

  return (
    <div>
      <PageBreadcrumb pageTitle="Персонал · Нарушения · Список" />
      <div className="rounded-2xl border border-gray-200 bg-white px-5 py-7 dark:border-gray-800 dark:bg-white/[0.03] xl:px-10 xl:py-12">
        <div className="mb-6">
          <h1 className="text-xl font-semibold text-gray-800 dark:text-white/90">Список нарушений</h1>
          <p className="mt-2 text-sm text-gray-600 dark:text-gray-300">Все выданные нарушения с фильтрами и ответами сотрудников.</p>
        </div>

        <div className="mb-5 grid gap-4 md:grid-cols-3">
          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-gray-300">Статус</label>
            <select value={statusFilter} onChange={(e) => setStatusFilter(e.target.value as "open" | "all" | "closed")} className="h-11 w-full rounded-lg border border-gray-300 px-4 text-sm dark:border-gray-700 dark:bg-gray-900">
              <option value="open">Открытые</option>
              <option value="all">Все</option>
              <option value="closed">Закрытые</option>
            </select>
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-gray-300">Кому выдано</label>
            <select value={filterUser} onChange={(e) => setFilterUser(e.target.value)} className="h-11 w-full rounded-lg border border-gray-300 px-4 text-sm dark:border-gray-700 dark:bg-gray-900">
              <option value="">Все</option>
              {users.map((user) => <option key={user.user_uuid} value={user.user_uuid}>{userLabel(user)}</option>)}
            </select>
          </div>
          <div>
            <label className="mb-2 block text-sm font-medium text-gray-700 dark:text-gray-300">Кто выдал</label>
            <select value={filterCreatedBy} onChange={(e) => setFilterCreatedBy(e.target.value)} className="h-11 w-full rounded-lg border border-gray-300 px-4 text-sm dark:border-gray-700 dark:bg-gray-900">
              <option value="">Все</option>
              {users.map((user) => <option key={user.user_uuid} value={user.user_uuid}>{userLabel(user)}</option>)}
            </select>
          </div>
        </div>

        {error ? <div className="mb-4 rounded-xl border border-red-200 bg-red-50 px-4 py-3 text-sm text-red-700">{error}</div> : null}

        <div className="space-y-4">
          {violations.length === 0 ? (
            <div className="rounded-xl border border-dashed border-gray-300 p-4 text-sm text-gray-500 dark:border-gray-700 dark:text-gray-400">Нарушений нет.</div>
          ) : violations.map((item) => (
            <div key={item.id} className="rounded-xl border border-gray-200 p-4 dark:border-gray-800">
              <div className="flex flex-wrap justify-between gap-2 text-sm">
                <div className="font-semibold text-gray-800 dark:text-white/90">Кому: {item.user_name}</div>
                <div className="flex flex-wrap items-center gap-2">
                  <span className={`rounded-full px-2 py-1 text-xs font-medium ${statusClass(item.status)}`}>
                    {statusLabel(item.status)}
                  </span>
                  <span className="text-gray-500">Выдал(а): {item.created_by_name}</span>
                </div>
              </div>
              <div className="mt-1 text-xs text-gray-400">{new Date(item.created_at).toLocaleString("ru-RU")}</div>
              <div className="mt-3 space-y-1 text-xs text-brand-600 dark:text-brand-400">
                {item.kpk_points.map((point) => (
                  <div key={point.id}>КПК: глава {point.chapter_no}, статья {point.article_no}, пункт {point.point_no} ({point.description})</div>
                ))}
              </div>
              <div className="mt-3 text-sm text-gray-800 dark:text-gray-200">{item.comment || "Без комментария выдавшего"}</div>
              <div className="mt-4 space-y-2">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="text-sm font-medium text-gray-700 dark:text-gray-300">Комментарии</div>
                  {(item.user_uuid === myUuid || isAdmin) ? (
                    <button
                      type="button"
                      onClick={() => setCommentOpenById((prev) => ({ ...prev, [item.id]: !prev[item.id] }))}
                      className="rounded-lg border border-gray-200 px-3 py-1.5 text-xs font-medium text-gray-700 hover:bg-gray-50 dark:border-gray-700 dark:text-gray-300"
                    >
                      Добавить комментарий
                    </button>
                  ) : null}
                </div>
                {commentOpenById[item.id] ? (
                  <div className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-800">
                    <textarea
                      value={drafts[item.id] || ""}
                      onChange={(e) => setDrafts((prev) => ({ ...prev, [item.id]: e.target.value }))}
                      rows={3}
                      placeholder="Комментарий к нарушению"
                      className="w-full rounded-lg border border-gray-300 px-4 py-3 text-sm dark:border-gray-700 dark:bg-gray-900"
                    />
                    <div className="flex flex-wrap gap-2">
                      <Button size="sm" disabled={busyId === item.id} onClick={() => void saveComment(item.id)}>
                        {busyId === item.id ? "Сохраняю..." : "Сохранить"}
                      </Button>
                      <Button size="sm" variant="outline" onClick={() => setCommentOpenById((prev) => ({ ...prev, [item.id]: false }))}>
                        Отмена
                      </Button>
                    </div>
                  </div>
                ) : null}
                {item.comments.length ? item.comments.map((comment) => (
                  <div key={comment.id} className="rounded-lg bg-gray-50 px-3 py-2 text-sm dark:bg-gray-900">
                    <div className="text-xs text-gray-500">{comment.user_name} · {new Date(comment.created_at).toLocaleString("ru-RU")}</div>
                    <div className="mt-1 text-gray-800 dark:text-gray-200">{comment.comment}</div>
                  </div>
                )) : <div className="text-sm text-gray-500">Комментариев пока нет.</div>}
              </div>
              {isAdmin && item.status !== "closed" ? (
                <div className="mt-4">
                  {!closeOpenById[item.id] ? (
                    <Button size="sm" variant="outline" onClick={() => setCloseOpenById((prev) => ({ ...prev, [item.id]: true }))}>
                      Закрыть нарушение
                    </Button>
                  ) : (
                    <div className="space-y-2 rounded-lg border border-gray-200 p-3 dark:border-gray-800">
                      <div className="text-sm font-medium text-gray-700 dark:text-gray-300">Комментарий к закрытию</div>
                      <textarea
                        value={closeDrafts[item.id] || ""}
                        onChange={(e) => setCloseDrafts((prev) => ({ ...prev, [item.id]: e.target.value }))}
                        rows={3}
                        placeholder="Почему нарушение закрывается"
                        className="w-full rounded-lg border border-gray-300 px-4 py-3 text-sm dark:border-gray-700 dark:bg-gray-900"
                      />
                      <div className="flex flex-wrap gap-2">
                        <Button size="sm" variant="outline" disabled={busyId === item.id} onClick={() => void closeViolation(item.id)}>
                          {busyId === item.id ? "Закрываю..." : "Сохранить и закрыть"}
                        </Button>
                        <Button size="sm" variant="outline" onClick={() => setCloseOpenById((prev) => ({ ...prev, [item.id]: false }))}>
                          Отмена
                        </Button>
                      </div>
                    </div>
                  )}
                </div>
              ) : null}
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
