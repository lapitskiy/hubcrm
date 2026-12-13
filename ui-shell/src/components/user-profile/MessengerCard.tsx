"use client";

import { useCallback, useEffect, useState } from "react";
import { adminUsersFetch } from "@/lib/adminUsers";

type Platform = "telegram" | "max";

export default function MessengerCard() {
  const [linked, setLinked] = useState<Platform[]>([]);
  const [pin, setPin] = useState<{ platform: Platform; value: string } | null>(null);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const response = await adminUsersFetch("/messengers/links", { cache: "no-store" });
    if (!response.ok) throw new Error("Не удалось загрузить подключения.");
    const data = await response.json();
    setLinked(data.platforms || []);
  }, []);

  useEffect(() => {
    load().catch(() => setError("Не удалось загрузить подключения."));
  }, [load]);

  async function createPin(platform: Platform) {
    setBusy(true);
    setError("");
    setPin(null);
    try {
      const response = await adminUsersFetch("/messengers/pin", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ platform }),
      });
      if (!response.ok) throw new Error();
      const data = await response.json();
      setPin({ platform, value: data.pin });
    } catch {
      setError("Не удалось получить PIN.");
    } finally {
      setBusy(false);
    }
  }

  async function unlink(platform: Platform) {
    setBusy(true);
    setError("");
    try {
      const response = await adminUsersFetch(`/messengers/links/${platform}`, { method: "DELETE" });
      if (!response.ok) throw new Error();
      setPin(null);
      await load();
    } catch {
      setError("Не удалось отключить мессенджер.");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="rounded-2xl border border-gray-200 p-5 dark:border-gray-800 lg:p-6">
      <h4 className="mb-3 text-lg font-semibold text-gray-800 dark:text-white/90">Мессенджеры</h4>
      <p className="mb-4 text-sm text-gray-500 dark:text-gray-400">Получите одноразовый PIN и отправьте его боту в личном чате командой /link PIN. Код действует 5 минут.</p>
      <div className="flex flex-wrap gap-3">
        {(["telegram", "max"] as Platform[]).map((platform) => (
          <div key={platform} className="flex items-center gap-2">
            <span className="text-sm text-gray-700 dark:text-gray-300">{platform === "telegram" ? "Telegram" : "MAX"}: {linked.includes(platform) ? "подключён" : "не подключён"}</span>
            <button type="button" disabled={busy} onClick={() => linked.includes(platform) ? unlink(platform) : createPin(platform)} className="rounded-lg border border-gray-300 px-3 py-2 text-sm disabled:opacity-50 dark:border-gray-700 dark:text-white">
              {linked.includes(platform) ? "Отключить" : "Получить PIN"}
            </button>
          </div>
        ))}
        <button type="button" disabled={busy} onClick={() => load().catch(() => setError("Не удалось обновить подключения."))} className="rounded-lg border border-gray-300 px-3 py-2 text-sm disabled:opacity-50 dark:border-gray-700 dark:text-white">Обновить</button>
      </div>
      {pin && <p className="mt-4 text-sm text-gray-800 dark:text-white">Для {pin.platform === "telegram" ? "Telegram" : "MAX"} отправьте боту: <strong className="select-all">/link {pin.value}</strong></p>}
      {error && <p className="mt-3 text-sm text-red-600" role="alert">{error}</p>}
    </div>
  );
}
