/** A surprise debut, return or legend on a card, as the promoter who booked it sees it. */
export interface SurpriseDetails {
  surprise_type?: 'debut' | 'return' | 'legend' | string | null;
  surprise_leaked?: boolean | null;
  surprise_pop?: number | null;
  is_completed: boolean;
  promo_speaker?: { name: string } | null;
}

const KIND_LABEL: Record<string, string> = {
  debut: 'Secret debut',
  return: 'Secret return',
  legend: 'Legend, one night only',
};

/** "Secret debut: Nova" before the show, or null when the segment isn't a surprise. */
export function formatSurprise(seg: SurpriseDetails): string | null {
  if (!seg.surprise_type) return null;
  const label = KIND_LABEL[seg.surprise_type] ?? 'Surprise';
  if (seg.is_completed) {
    return seg.surprise_pop != null ? `${label} · pop ${seg.surprise_pop}` : label;
  }
  return seg.promo_speaker ? `${label}: ${seg.promo_speaker.name}` : label;
}

/** The warning shown when the press found out before the show. */
export function surpriseLeakNote(seg: SurpriseDetails): string | null {
  if (!seg.surprise_type || !seg.surprise_leaked) return null;
  return seg.is_completed
    ? 'The press spoiled it, so the pop was half.'
    : 'The press found out. The crowd will see it coming, so the pop will be half.';
}
