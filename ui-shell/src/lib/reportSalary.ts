export function calculateMinimumSalary(percentSalary: number, minimumSalary: number) {
  const minimumSalaryDelta = Math.max(0, minimumSalary - percentSalary);
  return {
    masterSalary: percentSalary + minimumSalaryDelta,
    minimumSalaryDelta,
    minimumSalaryApplied: minimumSalaryDelta > 0,
  };
}
