export interface StorylineTypeOption {
  value: string;
  label: string;
}

export const STORYLINE_TYPE_OPTIONS: StorylineTypeOption[] = [
  { value: 'feud', label: 'Feud' },
  { value: 'betrayal', label: 'Betrayal' },
  { value: 'alliance', label: 'Alliance' },
  { value: 'championship_chase', label: 'Title Chase' },
  { value: 'faction_war', label: 'Faction War' },
  { value: 'power_struggle', label: 'Power Struggle' },
  { value: 'manager_betrayal', label: 'Manager Betrayal' },
];

const TYPE_LABELS: Record<string, string> = {
  feud: 'Feud',
  betrayal: 'Betrayal',
  alliance: 'Alliance',
  championship_chase: 'Title Chase',
  title_chase: 'Title Chase',
  faction_war: 'Faction War',
  power_struggle: 'Power Struggle',
  manager_betrayal: 'Manager Betrayal',
  debut: 'Debut',
  return: 'Return',
  retirement: 'Retirement',
  mystery: 'Mystery',
};

export function normalizeStorylineType(storylineType: string): string {
  const cleaned = (storylineType || '').trim().toLowerCase();
  if (cleaned === 'title_chase') return 'championship_chase';
  return cleaned || 'feud';
}

export function formatStorylineType(storylineType: string): string {
  const key = (storylineType || '').trim().toLowerCase();
  return TYPE_LABELS[key] ?? key.replace(/_/g, ' ');
}
