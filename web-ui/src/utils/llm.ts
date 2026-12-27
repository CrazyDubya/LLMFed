import type { LLMMode, LLMUsageReport } from '../api/client';

export const LLM_MODE_LABELS: Record<LLMMode, { label: string; help: string }> = {
  off: { label: 'Off', help: 'Templates only. Nothing is spent.' },
  key_moments: {
    label: 'Key moments',
    help: 'Promos, storyline booking, match finishes and narratives.',
  },
  full: {
    label: 'Full',
    help: 'Key moments plus daily character decisions and social posts.',
  },
};

export const LLM_MODES: LLMMode[] = ['off', 'key_moments', 'full'];

export const LLM_FEATURE_LABELS: Record<string, string> = {
  commentary: 'Commentary',
  promo: 'Promos',
  storyline_booker: 'Storyline Booker',
  match_finish: 'Match Finish',
  match_narrative: 'Match Narrative',
  backstage_talk: 'Backstage Talk',
  booker_talk: 'Booker Talk',
  booker_assistant: "Booker's Assistant",
  fan_review: 'Fan Reviews',
  away_digest: 'Away Digest',
  promo_judge: 'Promo Judge',
  rival_promoter: 'Rival Promoters',
  business_exec: 'Business Office',
  post_match: 'Post-Match Interviews',
  agent_voice: 'Agent Voice',
  press: 'Press Conferences',
  world_builder: 'World Builder',
  hype_package: 'Hype Packages',
  character_agency: 'Character Agency',
  social: 'Social',
  memory: 'Memory',
};

export const DEFAULT_KEY_MOMENT_FEATURES: string[] = [
  'agent_voice',
  'away_digest',
  'backstage_talk',
  'booker_assistant',
  'booker_talk',
  'business_exec',
  'commentary',
  'fan_review',
  'hype_package',
  'match_finish',
  'match_narrative',
  'post_match',
  'press',
  'promo',
  'promo_judge',
  'rival_promoter',
  'storyline_booker',
  'world_builder',
];

export const DEFAULT_FULL_ONLY_FEATURES: string[] = [
  'character_agency',
  'memory',
  'social',
];

export function formatFeatureLabel(feature: string): string {
  if (LLM_FEATURE_LABELS[feature]) return LLM_FEATURE_LABELS[feature];
  return feature
    .split('_')
    .map(part => (part ? part[0].toUpperCase() + part.slice(1) : ''))
    .join(' ');
}

export function formatProviderName(provider?: string | null): string {
  if (!provider) return 'None';
  const normalized = provider.toLowerCase().replace(/provider$/, '');
  const map: Record<string, string> = {
    openai: 'OpenAI',
    anthropic: 'Anthropic',
    gemini: 'Gemini',
    ollama: 'Ollama',
    fake: 'Fake (offline)',
    auto: 'Auto',
  };
  return map[normalized] ?? provider;
}

export function overridesEqual(
  a: Record<string, boolean>,
  b: Record<string, boolean>,
): boolean {
  const keysA = Object.keys(a);
  const keysB = Object.keys(b);
  if (keysA.length !== keysB.length) return false;
  return keysA.every(k => Object.prototype.hasOwnProperty.call(b, k) && a[k] === b[k]);
}

export function formatUsd(value: number): string {
  return value < 1 && value > 0 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;
}

/** One line saying whether this world is really using the LLM, and if not, why. */
export function llmStatusLine(report: LLMUsageReport): string {
  if (report.settings.mode === 'off') return 'Off: this world uses templates.';
  if (!report.server_enabled) {
    return 'The LLM is switched off on the server, so this world uses templates.';
  }
  if (!report.provider.available) {
    return 'No LLM provider is reachable right now, so this world uses templates.';
  }
  if (report.server_budget_reached) {
    return 'The server has spent its AI budget for today, so every world uses templates until midnight UTC.';
  }
  if (report.today.budget_reached) {
    return "Today's budget is spent, so this world uses templates until midnight UTC.";
  }
  return `Live: ${LLM_MODE_LABELS[report.settings.mode].label.toLowerCase()}.`;
}
