const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const test = require("node:test");
const vm = require("node:vm");
const ts = require("typescript");

const source = fs.readFileSync(path.join(__dirname, "../src/lib/reportSalary.ts"), "utf8");
const compiled = ts.transpileModule(source, { compilerOptions: { module: ts.ModuleKind.CommonJS } }).outputText;
const moduleExports = {};
vm.runInNewContext(compiled, { exports: moduleExports });
const { calculateMinimumSalary } = moduleExports;

test("applies the user's minimum when percentage salary is lower", () => {
  const result = calculateMinimumSalary(600, 1200);
  assert.equal(result.masterSalary, 1200);
  assert.equal(result.minimumSalaryDelta, 600);
  assert.equal(result.minimumSalaryApplied, true);
});

test("does not apply the minimum when percentage salary meets or exceeds it", () => {
  for (const salary of [1200, 1500]) {
    const result = calculateMinimumSalary(salary, 1200);
    assert.equal(result.masterSalary, salary);
    assert.equal(result.minimumSalaryDelta, 0);
    assert.equal(result.minimumSalaryApplied, false);
  }
});

test("does not apply an unset minimum", () => {
  const result = calculateMinimumSalary(0, 0);
  assert.equal(result.masterSalary, 0);
  assert.equal(result.minimumSalaryDelta, 0);
  assert.equal(result.minimumSalaryApplied, false);
});
