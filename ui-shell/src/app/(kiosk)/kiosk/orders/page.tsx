"use client";

import { getGatewayBaseUrl } from "@/lib/gateway";
import { getKeycloak } from "@/lib/keycloak";
import React, { useEffect, useMemo, useState } from "react";

type ServiceCategory = {
  id: string;
  name: string;
};

type ServiceCategoryAccessSummary = {
  total_count: number;
  accessible_count: number;
};

type WorkType = {
  id: string;
  name: string;
  usage_count: number;
};

type ServiceObject = {
  id: string;
  name: string;
  usage_count: number;
};

type ContactRecord = {
  id: string;
  name?: string;
  phone?: string;
};

const orderKinds = [
  { id: "onsite", label: "Услуга на месте" },
  { id: "repair", label: "Оставляют в ремонт" },
] as const;

function getToken(): string {
  const raw = (window as any).__hubcrmAccessToken;
  if (!raw) return "";
  const token = String(raw).trim();
  if (!token || token === "undefined" || token === "null") return "";
  return token;
}

const TOTAL_STEPS = 6;
const WORK_TYPES_STEP = 3;
const SERVICE_OBJECT_STEP = 4;
const PHONE_STEP = 5;

function formatPhoneDigits(digits: string): string {
  const p1 = digits.slice(0, 3);
  const p2 = digits.slice(3, 6);
  const p3 = digits.slice(6, 8);
  const p4 = digits.slice(8, 10);
  let out = "+7";
  if (p1) out += `-${p1}`;
  if (p2) out += `-${p2}`;
  if (p3) out += `-${p3}`;
  if (p4) out += `-${p4}`;
  return out;
}

export default function KioskOrdersPage() {
  const base = useMemo(() => getGatewayBaseUrl(), []);

  const [step, setStep] = useState(1);
  const [orderKind, setOrderKind] = useState("");

  const [categories, setCategories] = useState<ServiceCategory[]>([]);
  const [categoryAccessSummary, setCategoryAccessSummary] = useState<ServiceCategoryAccessSummary>({
    total_count: 0,
    accessible_count: 0,
  });
  const [categoryId, setCategoryId] = useState("");
  const [categoriesLoading, setCategoriesLoading] = useState(false);
  const [categoryAutoSelected, setCategoryAutoSelected] = useState(false);

  const [workTypeQuery, setWorkTypeQuery] = useState("");
  const [workTypeOptions, setWorkTypeOptions] = useState<WorkType[]>([]);
  const [workTypesLoading, setWorkTypesLoading] = useState(false);
  const [selectedWorkTypes, setSelectedWorkTypes] = useState<WorkType[]>([]);

  const [serviceObjectQuery, setServiceObjectQuery] = useState("");
  const [serviceObjectOptions, setServiceObjectOptions] = useState<ServiceObject[]>([]);
  const [serviceObjectsLoading, setServiceObjectsLoading] = useState(false);
  const [serviceObjectId, setServiceObjectId] = useState("");
  const [serviceObjectName, setServiceObjectName] = useState("");
  const [serialModel, setSerialModel] = useState("");

  const [phoneDigitsValue, setPhoneDigitsValue] = useState("");
  const [contactHasNoPhone, setContactHasNoPhone] = useState(false);
  const [contactSearching, setContactSearching] = useState(false);
  const [foundContacts, setFoundContacts] = useState<ContactRecord[]>([]);
  const [contactSearched, setContactSearched] = useState(false);
  const [selectedContactId, setSelectedContactId] = useState("");
  const [newContactName, setNewContactName] = useState("");

  const [error, setError] = useState<string | null>(null);

  const authHeaders = async (): Promise<Record<string, string>> => {
    let token = getToken();
    if (!token) {
      try {
        const kc = await getKeycloak();
        try {
          await kc.updateToken(30);
        } catch {
          // fall through with whatever token we have
        }
        token = kc.token || "";
        if (token) (window as any).__hubcrmAccessToken = token;
      } catch {
        // API will return 401 and surface a clear error
      }
    }
    return (token ? { authorization: `Bearer ${token}` } : {}) as Record<string, string>;
  };

  const loadCategories = async () => {
    setCategoriesLoading(true);
    setError(null);
    try {
      const headers = await authHeaders();
      const [categoriesResp, summaryResp] = await Promise.all([
        fetch(`${base}/orders/settings/service-categories/accessible`, {
          cache: "no-store",
          headers,
        }),
        fetch(`${base}/orders/settings/service-categories/accessible-summary`, {
          cache: "no-store",
          headers,
        }),
      ]);
      if (!categoriesResp.ok) {
        const body = await categoriesResp.text().catch(() => "");
        throw new Error(`load categories failed: ${categoriesResp.status} ${body}`);
      }
      if (!summaryResp.ok) {
        const body = await summaryResp.text().catch(() => "");
        throw new Error(`load categories summary failed: ${summaryResp.status} ${body}`);
      }
      setCategories((await categoriesResp.json()) as ServiceCategory[]);
      setCategoryAccessSummary((await summaryResp.json()) as ServiceCategoryAccessSummary);
    } catch (e: any) {
      setError(e?.message || "failed to load categories");
    } finally {
      setCategoriesLoading(false);
    }
  };

  const loadWorkTypeOptions = async (q: string) => {
    setWorkTypesLoading(true);
    setError(null);
    try {
      const resp = await fetch(
        `${base}/orders/settings/work-types?service_category_id=${encodeURIComponent(categoryId)}&q=${encodeURIComponent(q)}&limit=50`,
        { cache: "no-store", headers: await authHeaders() }
      );
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`load work types failed: ${resp.status} ${body}`);
      }
      setWorkTypeOptions((await resp.json()) as WorkType[]);
    } catch (e: any) {
      setError(e?.message || "failed to load work types");
    } finally {
      setWorkTypesLoading(false);
    }
  };

  const loadServiceObjectOptions = async (q: string) => {
    setServiceObjectsLoading(true);
    setError(null);
    try {
      const resp = await fetch(
        `${base}/orders/settings/service-objects?service_category_id=${encodeURIComponent(categoryId)}&q=${encodeURIComponent(q)}&limit=50`,
        { cache: "no-store", headers: await authHeaders() }
      );
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`load service objects failed: ${resp.status} ${body}`);
      }
      setServiceObjectOptions((await resp.json()) as ServiceObject[]);
    } catch (e: any) {
      setError(e?.message || "failed to load service objects");
    } finally {
      setServiceObjectsLoading(false);
    }
  };

  const searchContactsByPhone = async (digits: string) => {
    setContactSearching(true);
    setError(null);
    try {
      const resp = await fetch(`${base}/contacts/contacts/search?phone=${encodeURIComponent(digits)}&limit=20`, {
        cache: "no-store",
        headers: await authHeaders(),
      });
      if (!resp.ok) {
        const body = await resp.text().catch(() => "");
        throw new Error(`contacts search failed: ${resp.status} ${body}`);
      }
      setFoundContacts((await resp.json()) as ContactRecord[]);
      setContactSearched(true);
    } catch (e: any) {
      setError(e?.message || "failed to search contacts");
    } finally {
      setContactSearching(false);
    }
  };

  useEffect(() => {
    if (step !== 2) return;
    loadCategories();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step]);

  useEffect(() => {
    if (step !== WORK_TYPES_STEP || !categoryId) return;
    loadWorkTypeOptions("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, categoryId]);

  useEffect(() => {
    if (step !== SERVICE_OBJECT_STEP || !categoryId) return;
    loadServiceObjectOptions("");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, categoryId]);

  useEffect(() => {
    if (step !== PHONE_STEP || contactHasNoPhone) return;
    setFoundContacts([]);
    setContactSearched(false);
    setSelectedContactId("");
    if (phoneDigitsValue.length !== 10) return;
    searchContactsByPhone(phoneDigitsValue);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, phoneDigitsValue, contactHasNoPhone]);

  // Auto-skip category step when only one is accessible.
  useEffect(() => {
    if (step !== 2) return;
    if (categoriesLoading) return;
    if (categoryId) return;
    if (categories.length === 1) {
      setCategoryId(categories[0].id);
      setCategoryAutoSelected(true);
      setStep(3);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [step, categories, categoriesLoading, categoryId]);

  const onSelectOrderKind = (kindId: string) => {
    setOrderKind(kindId);
    setCategoryId("");
    setCategoryAutoSelected(false);
    setCategories([]);
    setStep(2);
  };

  const onSelectCategory = (id: string) => {
    setCategoryId(id);
    setCategoryAutoSelected(false);
    setStep(3);
  };

  const onSearchWorkTypes = (value: string) => {
    setWorkTypeQuery(value);
    loadWorkTypeOptions(value);
  };

  const onToggleWorkType = (wt: WorkType) => {
    setSelectedWorkTypes((prev) =>
      prev.some((x) => x.id === wt.id) ? prev.filter((x) => x.id !== wt.id) : [...prev, wt]
    );
  };

  const onNextFromWorkTypes = () => {
    if (!selectedWorkTypes.length) return;
    setServiceObjectQuery("");
    setServiceObjectId("");
    setServiceObjectName("");
    setSerialModel("");
    setStep(4);
  };

  const onSearchServiceObjects = (value: string) => {
    setServiceObjectQuery(value);
    setServiceObjectId("");
    setServiceObjectName("");
    loadServiceObjectOptions(value);
  };

  const onSelectServiceObject = (item: ServiceObject) => {
    setServiceObjectId(item.id);
    setServiceObjectName(item.name);
    setServiceObjectQuery(item.name);
  };

  const onNextFromServiceObject = () => {
    setPhoneDigitsValue("");
    setContactHasNoPhone(false);
    setFoundContacts([]);
    setContactSearched(false);
    setSelectedContactId("");
    setNewContactName("");
    setStep(PHONE_STEP);
  };

  const onNumpadDigit = (digit: string) => {
    setPhoneDigitsValue((prev) => (prev.length >= 10 ? prev : prev + digit));
  };

  const onNumpadBackspace = () => {
    setPhoneDigitsValue((prev) => prev.slice(0, -1));
  };

  const onToggleNoPhone = (checked: boolean) => {
    setContactHasNoPhone(checked);
    if (checked) {
      setPhoneDigitsValue("");
      setFoundContacts([]);
      setContactSearched(false);
      setSelectedContactId("");
    }
  };

  const onSelectFoundContact = (contact: ContactRecord) => {
    setSelectedContactId(contact.id);
    setNewContactName(contact.name || "");
  };

  const onNextFromPhone = () => {
    const phoneComplete =
      phoneDigitsValue.length === 10 && (Boolean(selectedContactId) || newContactName.trim().length > 0);
    if (!contactHasNoPhone && !phoneComplete) {
      // Not filled in / not taken from client — treat as "no phone".
      setContactHasNoPhone(true);
      setPhoneDigitsValue("");
      setFoundContacts([]);
      setContactSearched(false);
      setSelectedContactId("");
      setNewContactName("");
    }
    setStep(6);
  };

  const onBack = () => {
    setError(null);
    if (step === 2) {
      setOrderKind("");
      setStep(1);
      return;
    }
    if (step === 3) {
      setSelectedWorkTypes([]);
      if (categoryAutoSelected) {
        setCategoryId("");
        setCategoryAutoSelected(false);
        setOrderKind("");
        setStep(1);
        return;
      }
      setCategoryId("");
      setStep(2);
      return;
    }
    if (step === 4) {
      setServiceObjectId("");
      setServiceObjectQuery("");
      setServiceObjectName("");
      setStep(WORK_TYPES_STEP);
      return;
    }
    setStep((s) => Math.max(1, s - 1));
  };

  const hasNoCategoryAccess =
    step === 2 && !categoriesLoading && categories.length === 0 && categoryAccessSummary.total_count > 0;

  const canProceedWorkTypes = selectedWorkTypes.length > 0;
  const canProceedServiceObject = Boolean(serviceObjectId) || serviceObjectQuery.trim().length > 0;
  const showTopNextButton =
    (step === WORK_TYPES_STEP && canProceedWorkTypes) ||
    (step === SERVICE_OBJECT_STEP && canProceedServiceObject) ||
    step === PHONE_STEP;
  const onTopNextClick = () => {
    if (step === WORK_TYPES_STEP) onNextFromWorkTypes();
    else if (step === SERVICE_OBJECT_STEP) onNextFromServiceObject();
    else if (step === PHONE_STEP) onNextFromPhone();
  };

  return (
    <div className="flex min-h-screen flex-col p-8">
      <div className="sticky top-0 z-10 -mx-8 mb-6 bg-white px-8 pb-4 pt-2 dark:bg-gray-900">
        <div className="flex items-center justify-between">
          {step > 1 ? (
            <button
              type="button"
              onClick={onBack}
              className="min-h-16 min-w-32 rounded-xl border border-gray-300 px-6 text-2xl font-medium text-gray-700 active:scale-95 dark:border-gray-700 dark:text-gray-200"
            >
              Назад
            </button>
          ) : (
            <div className="min-w-32" />
          )}
          <div className="text-2xl text-gray-500">
            Шаг {step} из {TOTAL_STEPS}
          </div>
          {showTopNextButton ? (
            <button
              type="button"
              onClick={onTopNextClick}
              className="min-h-16 min-w-32 rounded-xl bg-brand-500 px-6 text-2xl font-semibold text-white active:scale-95"
            >
              Далее
            </button>
          ) : (
            <div className="min-w-32" />
          )}
        </div>
      </div>

      {error && (
        <div className="mb-6 rounded-xl bg-red-50 p-4 text-xl text-red-700 dark:bg-red-500/10 dark:text-red-400">
          {error}
        </div>
      )}

      {step === 1 && (
        <div className="flex flex-1 flex-col items-center justify-center gap-8">
          <div className="text-4xl font-semibold text-gray-900 dark:text-white">Тип заказа</div>
          <div className="grid w-full max-w-3xl grid-cols-1 gap-6 sm:grid-cols-2">
            {orderKinds.map((k) => (
              <button
                key={k.id}
                type="button"
                onClick={() => onSelectOrderKind(k.id)}
                className="min-h-40 rounded-2xl border-2 border-gray-200 bg-white px-6 py-8 text-3xl font-semibold text-gray-900 shadow-sm active:scale-95 dark:border-gray-700 dark:bg-gray-800 dark:text-white"
              >
                {k.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {step === 2 && (
        <div className="flex flex-1 flex-col items-center justify-center gap-8">
          <div className="text-4xl font-semibold text-gray-900 dark:text-white">Категория услуг</div>
          {categoriesLoading && <div className="text-2xl text-gray-500">Загрузка...</div>}
          {hasNoCategoryAccess && (
            <div className="text-2xl text-red-600">Нет доступных категорий услуг для этого пользователя.</div>
          )}
          {!categoriesLoading && categories.length > 0 && (
            <div className="grid w-full max-w-3xl grid-cols-1 gap-6 sm:grid-cols-2">
              {categories.map((c) => (
                <button
                  key={c.id}
                  type="button"
                  onClick={() => onSelectCategory(c.id)}
                  className="min-h-32 rounded-2xl border-2 border-gray-200 bg-white px-6 py-6 text-2xl font-semibold text-gray-900 shadow-sm active:scale-95 dark:border-gray-700 dark:bg-gray-800 dark:text-white"
                >
                  {c.name}
                </button>
              ))}
            </div>
          )}
        </div>
      )}

      {step === WORK_TYPES_STEP && (
        <div className="flex flex-1 flex-col items-center gap-6 pt-4">
          <div className="text-4xl font-semibold text-gray-900 dark:text-white">Виды работ</div>

          {selectedWorkTypes.length > 0 && (
            <div className="flex w-full max-w-3xl flex-wrap gap-3">
              {selectedWorkTypes.map((wt) => (
                <button
                  key={wt.id}
                  type="button"
                  onClick={() => onToggleWorkType(wt)}
                  className="min-h-14 rounded-full bg-brand-500 px-6 text-xl font-medium text-white active:scale-95"
                >
                  {wt.name} ✕
                </button>
              ))}
            </div>
          )}

          <input
            value={workTypeQuery}
            onChange={(e) => onSearchWorkTypes(e.target.value)}
            placeholder="Поиск вида работ..."
            className="min-h-16 w-full max-w-3xl rounded-xl border-2 border-gray-300 px-5 text-2xl dark:border-gray-700 dark:bg-gray-800 dark:text-white"
          />

          {workTypesLoading && <div className="text-2xl text-gray-500">Загрузка...</div>}

          <div className="grid w-full max-w-3xl grid-cols-1 gap-4 sm:grid-cols-2">
            {workTypeOptions
              .filter((wt) => !selectedWorkTypes.some((x) => x.id === wt.id))
              .map((wt) => (
                <button
                  key={wt.id}
                  type="button"
                  onClick={() => onToggleWorkType(wt)}
                  className="min-h-24 rounded-2xl border-2 border-gray-200 bg-white px-6 py-4 text-2xl font-semibold text-gray-900 shadow-sm active:scale-95 dark:border-gray-700 dark:bg-gray-800 dark:text-white"
                >
                  {wt.name}
                </button>
              ))}
          </div>

          {canProceedWorkTypes && (
            <div className="mt-auto w-full max-w-3xl pt-6">
              <button
                type="button"
                onClick={onNextFromWorkTypes}
                className="min-h-20 w-full rounded-2xl bg-brand-500 text-3xl font-semibold text-white active:scale-95"
              >
                Далее
              </button>
            </div>
          )}
        </div>
      )}

      {step === SERVICE_OBJECT_STEP && (
        <div className="flex flex-1 flex-col items-center gap-6 pt-4">
          <div className="text-4xl font-semibold text-gray-900 dark:text-white">Объект услуги</div>

          <input
            value={serviceObjectQuery}
            onChange={(e) => onSearchServiceObjects(e.target.value)}
            placeholder="Поиск объекта (например: Ноутбук)..."
            className="min-h-16 w-full max-w-3xl rounded-xl border-2 border-gray-300 px-5 text-2xl dark:border-gray-700 dark:bg-gray-800 dark:text-white"
          />

          {serviceObjectsLoading && <div className="text-2xl text-gray-500">Загрузка...</div>}

          <div className="grid w-full max-w-3xl grid-cols-1 gap-4 sm:grid-cols-2">
            {serviceObjectOptions.map((so) => (
              <button
                key={so.id}
                type="button"
                onClick={() => onSelectServiceObject(so)}
                className={`min-h-24 rounded-2xl border-2 px-6 py-4 text-2xl font-semibold shadow-sm active:scale-95 dark:text-white ${
                  serviceObjectId === so.id
                    ? "border-brand-500 bg-brand-50 text-brand-700 dark:bg-brand-500/10"
                    : "border-gray-200 bg-white text-gray-900 dark:border-gray-700 dark:bg-gray-800"
                }`}
              >
                {so.name}
              </button>
            ))}
          </div>

          <input
            value={serialModel}
            onChange={(e) => setSerialModel(e.target.value)}
            placeholder="Серийный номер / модель (необязательно)"
            className="min-h-16 w-full max-w-3xl rounded-xl border-2 border-gray-300 px-5 text-2xl dark:border-gray-700 dark:bg-gray-800 dark:text-white"
          />

          {canProceedServiceObject && (
            <div className="mt-auto w-full max-w-3xl pt-6">
              <button
                type="button"
                onClick={onNextFromServiceObject}
                className="min-h-20 w-full rounded-2xl bg-brand-500 text-3xl font-semibold text-white active:scale-95"
              >
                Далее
              </button>
            </div>
          )}
        </div>
      )}

      {step === PHONE_STEP && (
        <div className="flex flex-1 flex-col items-center gap-6 pt-4">
          <div className="text-4xl font-semibold text-gray-900 dark:text-white">Телефон клиента</div>

          <div className="w-full max-w-sm rounded-xl border-2 border-gray-300 px-5 py-4 text-center text-3xl font-semibold tracking-wide text-gray-900 dark:border-gray-700 dark:bg-gray-800 dark:text-white">
            {contactHasNoPhone ? "Без номера" : formatPhoneDigits(phoneDigitsValue)}
          </div>

          {!contactHasNoPhone && (
            <div className="grid w-full max-w-sm grid-cols-3 gap-4">
              {["1", "2", "3", "4", "5", "6", "7", "8", "9"].map((d) => (
                <button
                  key={d}
                  type="button"
                  onClick={() => onNumpadDigit(d)}
                  className="min-h-20 rounded-2xl border-2 border-gray-200 bg-white text-3xl font-semibold text-gray-900 shadow-sm active:scale-95 dark:border-gray-700 dark:bg-gray-800 dark:text-white"
                >
                  {d}
                </button>
              ))}
              <button
                type="button"
                onClick={onNumpadBackspace}
                className="min-h-20 rounded-2xl border-2 border-gray-200 bg-white text-2xl font-semibold text-gray-500 shadow-sm active:scale-95 dark:border-gray-700 dark:bg-gray-800"
              >
                ⌫
              </button>
              <button
                type="button"
                onClick={() => onNumpadDigit("0")}
                className="min-h-20 rounded-2xl border-2 border-gray-200 bg-white text-3xl font-semibold text-gray-900 shadow-sm active:scale-95 dark:border-gray-700 dark:bg-gray-800 dark:text-white"
              >
                0
              </button>
              <div />
            </div>
          )}

          <label className="flex items-center gap-3 text-2xl text-gray-700 dark:text-gray-300">
            <input
              type="checkbox"
              checked={contactHasNoPhone}
              onChange={(e) => onToggleNoPhone(e.target.checked)}
              className="h-8 w-8"
            />
            У клиента нет номера
          </label>

          {!contactHasNoPhone && phoneDigitsValue.length === 10 && (
            <div className="w-full max-w-sm">
              {contactSearching && <div className="text-2xl text-gray-500">Поиск контакта...</div>}

              {!contactSearching && contactSearched && foundContacts.length > 0 && (
                <div className="flex flex-col gap-3">
                  <div className="text-xl text-gray-500">Найден контакт:</div>
                  {foundContacts.map((c) => (
                    <button
                      key={c.id}
                      type="button"
                      onClick={() => onSelectFoundContact(c)}
                      className={`min-h-16 rounded-2xl border-2 px-5 text-2xl font-semibold active:scale-95 dark:text-white ${
                        selectedContactId === c.id
                          ? "border-brand-500 bg-brand-50 text-brand-700 dark:bg-brand-500/10"
                          : "border-gray-200 bg-white text-gray-900 dark:border-gray-700 dark:bg-gray-800"
                      }`}
                    >
                      {c.name || "Без имени"}
                    </button>
                  ))}
                </div>
              )}

              {!contactSearching && contactSearched && foundContacts.length === 0 && (
                <div className="flex flex-col gap-3">
                  <div className="text-xl text-gray-500">Новый клиент, укажите имя:</div>
                  <input
                    value={newContactName}
                    onChange={(e) => setNewContactName(e.target.value)}
                    placeholder="Имя клиента"
                    className="min-h-16 w-full rounded-xl border-2 border-gray-300 px-5 text-2xl dark:border-gray-700 dark:bg-gray-800 dark:text-white"
                  />
                </div>
              )}
            </div>
          )}

          <div className="mt-auto w-full max-w-3xl pt-6">
            <button
              type="button"
              onClick={onNextFromPhone}
              className="min-h-20 w-full rounded-2xl bg-brand-500 text-3xl font-semibold text-white active:scale-95"
            >
              Далее
            </button>
          </div>
        </div>
      )}

      {step === 6 && (
        <div className="flex flex-1 flex-col items-center justify-center gap-6">
          <div className="text-3xl text-gray-500">Дальше: подтверждение заказа (в разработке)</div>
          <div className="text-xl text-gray-400">
            work_types: {selectedWorkTypes.map((x) => x.name).join(", ") || "-"}
            <br />
            service_object: {serviceObjectName || serviceObjectQuery || "-"} / serial: {serialModel || "-"}
            <br />
            phone: {contactHasNoPhone ? "нет номера" : formatPhoneDigits(phoneDigitsValue)}
            <br />
            contact: {selectedContactId ? `existing: ${selectedContactId}` : `new: ${newContactName || "-"}`}
          </div>
        </div>
      )}
    </div>
  );
}
