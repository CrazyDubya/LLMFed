interface PromoWrestler {
  wrestler_id: string;
  name: string;
}

export interface PromoDetails {
  promo_speaker?: PromoWrestler | null;
  promo_target?: PromoWrestler | null;
  description: string | null;
}

export function formatPromo({ promo_speaker, promo_target, description }: PromoDetails): string {
  if (!promo_speaker) return description || 'Promo segment';

  const headline = promo_target
    ? `${promo_speaker.name} · Target: ${promo_target.name}`
    : promo_speaker.name;
  return description && description !== 'Promo segment' ? `${headline} · ${description}` : headline;
}
