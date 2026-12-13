const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const source = fs.readFileSync(path.join(__dirname, "../src/lib/orderPaymentMethod.ts"), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const moduleExports = {};
vm.runInNewContext(compiled, { exports: moduleExports });
const { isOrderPaymentMethodReady, orderPaymentMethodLabel, orderPaymentMethodsForPrint, shouldShowOrderPaymentMethod } = moduleExports;

test("both methods are labeled", () => {
  assert.equal(orderPaymentMethodLabel("card"), "Безнал");
  assert.equal(orderPaymentMethodLabel("cash"), "Наличные");
  assert.equal(orderPaymentMethodLabel(null), "Не указан");
});

test("payment method is visible only for a paid order or a positive prepayment", () => {
  assert.equal(shouldShowOrderPaymentMethod("", ["100"]), false);
  assert.equal(shouldShowOrderPaymentMethod("yes", []), true);
  assert.equal(shouldShowOrderPaymentMethod("no", []), false);
  assert.equal(shouldShowOrderPaymentMethod("no", ["", "0", "0,00", "-1", "abc"]), false);
  assert.equal(shouldShowOrderPaymentMethod("no", ["", "0,50"]), true);
  assert.equal(shouldShowOrderPaymentMethod("no", ["125"]), true);
});

test("paid orders and orders with prepayment require an explicit payment method", () => {
  assert.equal(isOrderPaymentMethodReady("yes", [], ""), false);
  assert.equal(isOrderPaymentMethodReady("no", ["100"], undefined), false);
  assert.equal(isOrderPaymentMethodReady("yes", [], "invalid"), false);
  assert.equal(isOrderPaymentMethodReady("yes", [], "cash"), true);
  assert.equal(isOrderPaymentMethodReady("no", ["0,50"], "card"), true);
  assert.equal(isOrderPaymentMethodReady("no", ["0"], ""), true);
  assert.equal(isOrderPaymentMethodReady("no", [], undefined), true);
});

test("print forms distinguish missing, consistent and mixed payment methods", () => {
  assert.equal(orderPaymentMethodsForPrint([]), "");
  assert.equal(orderPaymentMethodsForPrint([{ payment_method: null }]), "");
  assert.equal(orderPaymentMethodsForPrint([{ payment_method: "card" }, { payment_method: "card" }]), "Безнал");
  assert.equal(orderPaymentMethodsForPrint([{ payment_method: "cash" }]), "Наличные");
  assert.equal(orderPaymentMethodsForPrint([{ payment_method: "card" }, { payment_method: "cash" }]), "Разные способы оплаты");
  assert.equal(orderPaymentMethodsForPrint([{ payment_method: null }, { payment_method: "cash" }]), "Разные способы оплаты");
});
