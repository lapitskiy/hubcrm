"use client";

import PageBreadcrumb from "@/components/common/PageBreadCrumb";
import Button from "@/components/ui/button/Button";
import Input from "@/components/form/input/InputField";
import Label from "@/components/form/Label";
import { getGatewayBaseUrl } from "@/lib/gateway";
import React, { useEffect, useMemo, useState } from "react";

type ProblemSettings = {
  auto_problem_after_days: number;
  order_block_after_days: number;
  report_block_after_days: number;
  block_cooldown_minutes: number;
  admin_block_cooldown_minutes: number;
};

type ProblemPreset = {
  id: string;
  text: string;
};

function getToken(): string {
  return String((window as any).__hubcrmAccessToken || "").trim();
}

export default function AdminProblemsSettingsPage() {
  const base = useMemo(() => getGatewayBaseUrl(), []);
  const [form, setForm] = useState<ProblemSettings>({
    auto_problem_after_days: 4,
    order_block_after_days: 3,
    report_block_after_days: 3,
    block_cooldown_minutes: 60,
    admin_block_cooldown_minutes: 5,
  });
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");
  const [saved, setSaved] = useState(false);

  const [presets, setPresets] = useState<ProblemPreset[]>([]);
  const [presetsError, setPresetsError] = useState("");
  const [newPresetText, setNewPresetText] = useState("");
  const [presetSaving, setPresetSaving] = useState(false);
  const [presetDeletingId, setPresetDeletingId] = useState("");

  const authHeaders = () => {
    const token = getToken();
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  };

  useEffect(() => {
    (async () => {
      setLoading(true);
      setError("");
      try {
        const resp = await fetch(`${base}/orders/orders/settings/problems`, { cache: "no-store", headers: authHeaders() });
        if (!resp.ok) {
          const body = await resp.text().catch(() => "");
          throw new Error(`load failed: ${resp.status} ${body}`);
        }
        setForm((await resp.json()) as ProblemSettings);
      } catch (e: any) {
        setError(e?.message || "Не удалось загрузить настройки");
      } finally {
        setLoading(false);
      }
    })();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const loadPresets = async () => {
    setPresetsError("");
    try {
      const resp = await fetch(`${base}/orders/orders/settings/problem-presets`, { cache: "no-store", headers: authHeaders() });
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`load failed: ${resp.status} ${body}`);
      }
      setPresets((await resp.json()) as ProblemPreset[]);
    } catch (e: any) {
      setPresetsError(e?.message || "Не удалось загрузить типовые причины");
    }
  };

  useEffect(() => {
    void loadPresets();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const onAddPreset = async () => {
    const text = newPresetText.trim();
    if (!text) return;
    setPresetSaving(true);
    setPresetsError("");
    try {
      const resp = await fetch(`${base}/orders/orders/settings/problem-presets`, {
        method: "POST",
        headers: { "content-type": "application/json", ...authHeaders() },
        body: JSON.stringify({ text }),
      });
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`save failed: ${resp.status} ${body}`);
      }
      setNewPresetText("");
      await loadPresets();
    } catch (e: any) {
      setPresetsError(e?.message || "Не удалось добавить причину");
    } finally {
      setPresetSaving(false);
    }
  };

  const onDeletePreset = async (id: string) => {
    setPresetDeletingId(id);
    setPresetsError("");
    try {
      const resp = await fetch(`${base}/orders/orders/settings/problem-presets/${encodeURIComponent(id)}`, {
        method: "DELETE",
        headers: authHeaders(),
      });
      if (!resp.ok && resp.status !== 204) {
        const body = await resp.text().catch(() => "");
        throw new Error(`delete failed: ${resp.status} ${body}`);
      }
      await loadPresets();
    } catch (e: any) {
      setPresetsError(e?.message || "Не удалось удалить причину");
    } finally {
      setPresetDeletingId("");
    }
  };

  const onSave = async () => {
    setSaving(true);
    setError("");
    setSaved(false);
    try {
      const resp = await fetch(`${base}/orders/orders/settings/problems`, {
        method: "PUT",
        headers: { "content-type": "application/json", ...authHeaders() },
        body: JSON.stringify(form),
      });
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`save failed: ${resp.status} ${body}`);
      }
      setForm((await resp.json()) as ProblemSettings);
      setSaved(true);
    } catch (e: any) {
      setError(e?.message || "Не удалось сохранить настройки");
    } finally {
      setSaving(false);
    }
  };

  const field = (key: keyof ProblemSettings, label: string, hint: string) => (
    <div className="mb-5">
      <Label>{label}</Label>
      <Input
        type="number"
        min="1"
        value={String(form[key])}
        onChange={(e) => setForm((prev) => ({ ...prev, [key]: Math.max(1, Number(e.target.value) || 1) }))}
      />
      <div className="mt-1 text-xs text-gray-500 dark:text-gray-400">{hint}</div>
    </div>
  );

  return (
    <div>
      <PageBreadcrumb pageTitle="Админка · Проблемы" />
      <div className="rounded-2xl border border-gray-200 bg-white px-5 py-7 dark:border-gray-800 dark:bg-white/[0.03] xl:px-10 xl:py-12">
        {loading ? (
          <div className="text-sm text-gray-500 dark:text-gray-400">Загрузка...</div>
        ) : (
          <>
            {field(
              "auto_problem_after_days",
              "Автопроблема заказа (дней)",
              "Через сколько дней без активности заказ в ремонте сам считается проблемным (без явной отметки)."
            )}
            {field(
              "order_block_after_days",
              "Блокировка по заказам (дней)",
              "Через сколько дней просроченной проблемы заказа создателю показывается блокирующее окно."
            )}
            {field(
              "report_block_after_days",
              "Блокировка по отчётам (дней)",
              "Через сколько дней просроченной проблемы отчёта админу показывается блокирующее окно."
            )}
            {field(
              "block_cooldown_minutes",
              "Cooldown между блокировками (минут)",
              "Минимальный интервал между блокирующими окнами для одного пользователя, даже если проблем несколько."
            )}
            {field(
              "admin_block_cooldown_minutes",
              "Cooldown между блокировками для админа (минут)",
              "Отдельный, обычно короче, интервал между блокирующими окнами именно для admin/superadmin."
            )}
            {error && <div className="mb-4 text-sm text-red-600">Ошибка: {error}</div>}
            {saved && <div className="mb-4 text-sm text-green-600">Сохранено.</div>}
            <Button disabled={saving} onClick={() => void onSave()}>
              {saving ? "Сохраняю..." : "Сохранить"}
            </Button>

            <div className="mt-10 border-t border-gray-200 pt-8 dark:border-gray-800">
              <h3 className="mb-1 text-base font-semibold text-gray-800 dark:text-white/90">Типовые причины</h3>
              <p className="mb-4 text-xs text-gray-500 dark:text-gray-400">
                Список для выбора мастером в окне «Требует внимания» — подставляется в комментарий к заказу.
              </p>
              {presetsError && <div className="mb-3 text-sm text-red-600">Ошибка: {presetsError}</div>}
              <div className="mb-4 space-y-2">
                {presets.map((p) => (
                  <div key={p.id} className="flex items-center justify-between gap-3 rounded-lg border border-gray-200 px-3 py-2 dark:border-gray-700">
                    <span className="text-sm text-gray-700 dark:text-gray-200">{p.text}</span>
                    <button
                      type="button"
                      disabled={presetDeletingId === p.id}
                      onClick={() => void onDeletePreset(p.id)}
                      className="text-xs text-red-600 hover:text-red-700 disabled:opacity-60"
                    >
                      Удалить
                    </button>
                  </div>
                ))}
                {!presets.length && <div className="text-sm text-gray-500 dark:text-gray-400">Пока ничего не добавлено.</div>}
              </div>
              <div className="flex gap-2">
                <Input
                  type="text"
                  value={newPresetText}
                  onChange={(e) => setNewPresetText(e.target.value)}
                  placeholder="Например: Клиент не отвечает"
                />
                <Button disabled={presetSaving || !newPresetText.trim()} onClick={() => void onAddPreset()}>
                  {presetSaving ? "Добавляю..." : "Добавить"}
                </Button>
              </div>
            </div>
          </>
        )}
      </div>
    </div>
  );
}
