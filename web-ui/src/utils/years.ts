/** 2146, and 1,000,026. */
export const showYear = (year: number) => (year < 10_000 ? String(year) : year.toLocaleString('en-US'));
