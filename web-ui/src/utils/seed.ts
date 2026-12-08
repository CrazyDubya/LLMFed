/** A seed the player typed: empty means "pick one for me". */
export function parseSeedInput(text: string): { valid: boolean; seed?: number } {
  const trimmed = text.trim();
  if (trimmed === '') return { valid: true };
  if (!/^\d+$/.test(trimmed)) return { valid: false };
  const seed = Number(trimmed);
  return Number.isSafeInteger(seed) ? { valid: true, seed } : { valid: false };
}
