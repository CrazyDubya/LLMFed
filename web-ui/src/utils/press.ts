import type { PressView } from '../api/client';

export function isPressView(data: unknown): data is PressView {
  const v = data as PressView;
  return !!data && typeof data === 'object' && Array.isArray(v.reporters) && Array.isArray(v.conferences)
    && Array.isArray(v.scoops) && !!v.leak && typeof v.leak.available === 'boolean';
}

const SCOOP_STATUS: Record<string, string> = { pending: 'unconfirmed', true: 'came true', false: 'proved false' };
const STANCE: Record<string, string> = { denied: 'you denied it', confirmed: "you didn't deny it", leaked: 'your leak' };

/** "unconfirmed · you denied it" */
export function scoopNote(status: string, stance: string | null): string {
  return [SCOOP_STATUS[status] ?? status, stance ? STANCE[stance] ?? stance : null].filter(Boolean).join(' · ');
}
