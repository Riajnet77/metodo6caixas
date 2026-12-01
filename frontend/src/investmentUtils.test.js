import { toCents, years } from './investmentUtils';
test('money conversion preserves cents and rejects fractional cents and nonfinite values', () => {
  expect(toCents('0.29')).toBe(29); expect(toCents('1,01')).toBe(101); expect(toCents('1000')).toBe(100000);
  for (const value of ['-1','1.005','Infinity','NaN','', '1e4']) expect(() => toCents(value)).toThrow();
});
test('year selectors include future years instead of ending in 2026', () => {
  expect(years()).toContain(new Date().getFullYear()+1);
});
