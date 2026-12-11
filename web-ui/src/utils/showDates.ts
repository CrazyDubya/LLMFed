/** Whole days from `today` to `date`, both ISO game dates (YYYY-MM-DD). */
export function daysUntil(date: string, today: string): number | null {
  const a = Date.parse(`${date}T00:00:00Z`);
  const b = Date.parse(`${today}T00:00:00Z`);
  if (Number.isNaN(a) || Number.isNaN(b)) return null;
  return Math.round((a - b) / 86_400_000);
}

/** "Today", "Tomorrow" or "In 5 days" for an upcoming show. */
export function whenLabel(date: string, today: string): string | null {
  const days = daysUntil(date, today);
  if (days === null || days < 0) return null;
  if (days === 0) return 'Today';
  if (days === 1) return 'Tomorrow';
  return `In ${days} days`;
}
