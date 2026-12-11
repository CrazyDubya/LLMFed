/** The address a host shares so someone can join or watch their world. */
export function inviteLink(code: string, origin: string = window.location.origin): string {
  return `${origin}/join/${encodeURIComponent(code)}`;
}

/**
 * The invite code in what someone pasted: a whole invite link, a path that
 * ends in /join/<code>, or the bare code. Returns '' when nothing usable is there.
 */
export function inviteCodeFrom(input: string): string {
  const text = input.trim();
  if (!text) return '';
  const match = text.match(/\/join\/([^/?#\s]+)/);
  if (match) {
    try {
      return decodeURIComponent(match[1]).trim();
    } catch {
      return match[1].trim();
    }
  }
  return /\s/.test(text) ? '' : text;
}
