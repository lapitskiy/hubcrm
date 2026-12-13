export type OrderPaymentMethod = "card" | "cash";

export function shouldShowOrderPaymentMethod(isPaid: string | undefined, prepayments: (string | undefined)[]): boolean {
  return isPaid === "yes" || (isPaid === "no" && prepayments.some((value) => {
    const amount = Number((value || "").trim().replace(",", "."));
    return Number.isFinite(amount) && amount > 0;
  }));
}

export function isOrderPaymentMethodReady(
  isPaid: string | undefined,
  prepayments: (string | undefined)[],
  method: string | undefined,
): boolean {
  return !shouldShowOrderPaymentMethod(isPaid, prepayments) || method === "card" || method === "cash";
}

export function orderPaymentMethodLabel(method: string | null | undefined): string {
  if (method === "card") return "Безнал";
  if (method === "cash") return "Наличные";
  return "Не указан";
}

export function orderPaymentMethodsForPrint(lines: { payment_method: string | null }[]): string {
  const methods = new Set(lines.map((line) => line.payment_method));
  if (!methods.size || (methods.size === 1 && methods.has(null))) return "";
  if (methods.size > 1) return "Разные способы оплаты";
  return orderPaymentMethodLabel(lines[0].payment_method);
}
