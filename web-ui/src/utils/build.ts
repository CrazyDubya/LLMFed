/** Height and weight the way a ring announcer gives them, or null when neither is known. */
export function build(heightCm: number | null | undefined, weightKg: number | null | undefined): string | null {
  const parts: string[] = [];
  if (heightCm) {
    const inches = Math.round(heightCm / 2.54);
    parts.push(`${Math.floor(inches / 12)}'${inches % 12}"`);
  }
  if (weightKg) parts.push(`${Math.round(weightKg * 2.20462)} lbs`);
  return parts.length ? parts.join(', ') : null;
}
