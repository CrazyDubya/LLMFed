interface PromoWrestler {
  wrestler_id: string;
  name: string;
}

export interface PromoDetails {
  promo_speaker?: PromoWrestler | null;
  promo_target?: PromoWrestler | null;
  description: string | null;
  promo_turn_wrestler_id?: string | null;
  promo_turn_alignment?: 'face' | 'heel' | null;
  promo_turn_result?: string | null;
  is_completed?: boolean;
}

export function formatPromoTurn(promo: PromoDetails): string | null {
  if (promo.promo_turn_result) return promo.promo_turn_result;
  if (!promo.promo_turn_alignment) return null;
  const wrestler = [promo.promo_speaker, promo.promo_target]
    .find(person => person?.wrestler_id === promo.promo_turn_wrestler_id);
  if (!wrestler) return null;
  return promo.is_completed
    ? `Booked ${promo.promo_turn_alignment} turn for ${wrestler.name} did not happen.`
    : `Booked ${promo.promo_turn_alignment} turn for ${wrestler.name}`;
}

export function formatPromo({ promo_speaker, promo_target, description }: PromoDetails): string {
  if (!promo_speaker) return description || 'Promo segment';

  const headline = promo_target
    ? `${promo_speaker.name} · Target: ${promo_target.name}`
    : promo_speaker.name;
  return description && description !== 'Promo segment' ? `${headline} · ${description}` : headline;
}
