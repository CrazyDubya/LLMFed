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

export const LLM_KEY_MOMENT_FEATURES = new Set<string>([
  'promo',
  'world_builder',
  'storyline_booker',
  'match_finish',
  'match_narrative',
  'commentary',
  'fan_review',
  'backstage_talk',
  'away_digest',
  'promo_judge',
  'rival_promoter',
  'business_exec',
  'booker_assistant',
  'post_match',
  'booker_talk',
  'agent_voice',
  'press',
  'hype_package',
]);

export const LLM_ALL_FEATURES: string[] = [
  'agent_voice',
  'away_digest',
  'backstage_talk',
  'booker_assistant',
  'booker_talk',
  'business_exec',
  'character_agency',
  'commentary',
  'fan_review',
  'hype_package',
  'match_finish',
  'match_narrative',
  'memory',
  'post_match',
  'press',
  'promo',
  'promo_judge',
  'rival_promoter',
  'social',
  'storyline_booker',
  'world_builder',
];

export const LLM_FEATURE_LABELS: Record<string, string> = {
  agent_voice: 'Agent Voice',
  away_digest: 'Away Digest',
  backstage_talk: 'Backstage Talks',
  booker_assistant: "Booker's Assistant",
  booker_talk: 'Booker Talks',
  business_exec: 'Business Execs',
  character_agency: 'Daily Character Agency',
  commentary: 'Match Commentary',
  fan_review: 'Fan Reviews',
  hype_package: 'Hype Packages',
  match_finish: 'Match Finishes',
  match_narrative: 'Match Narratives',
  memory: 'Career Memories',
  post_match: 'Post-Match Interviews',
  press: 'Kayfabe Press',
  promo: 'Promos',
  promo_judge: 'Promo Judging',
  rival_promoter: 'Rival Promoters',
  social: 'Social Feed',
  storyline_booker: 'Storyline Booker',
  world_builder: 'World Builder',
};

export function featureLabel(feature: string): string {
  return LLM_FEATURE_LABELS[feature] ?? feature.replace(/_/g, ' ').replace(/\b\w/g, c => c.toUpperCase());
}

export function formatUsd(value: number): string {
  return value < 1 && value > 0 ? `$${value.toFixed(4)}` : `$${value.toFixed(2)}`;
}

/** One line saying whether this world is really using the LLM, and if not, why. */
export function llmStatusLine(report: LLMUsageReport): string {
  if (report.settings.mode === 'off') return 'Off: this world uses templates.';
  const accessMode = report.provider_config?.access_mode ?? report.provider.access_mode ?? 'server_default';
  if (accessMode === 'server_default' && !report.server_enabled) {
    return 'The LLM is switched off on the server, so this world uses templates.';
  }
  if (!report.provider.available) {
    if (accessMode === 'byok') {
      return 'BYOK provider is not configured or unreachable, so this world uses templates.';
    }
    if (accessMode === 'managed') {
      return 'Selected managed subscription tier is unavailable right now, so this world uses templates.';
    }
    return 'No LLM provider is reachable right now, so this world uses templates.';
  }
  if (report.today.budget_reached) {
    return "Today's budget is spent, so this world uses templates until midnight UTC.";
  }
  return `Live: ${LLM_MODE_LABELS[report.settings.mode].label.toLowerCase()}.`;
}
