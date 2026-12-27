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

export interface LLMFeatureMeta {
  key: string;
  label: string;
  tier: 'key_moments' | 'full';
}

export const LLM_FEATURES: readonly LLMFeatureMeta[] = [
  { key: 'agent_voice', label: 'Agent voice', tier: 'key_moments' },
  { key: 'away_digest', label: 'Away digest', tier: 'key_moments' },
  { key: 'backstage_talk', label: 'Backstage talks', tier: 'key_moments' },
  { key: 'booker_assistant', label: 'Booker assistant', tier: 'key_moments' },
  { key: 'booker_talk', label: 'Booker talks', tier: 'key_moments' },
  { key: 'business_exec', label: 'Business execs', tier: 'key_moments' },
  { key: 'commentary', label: 'Commentary booth', tier: 'key_moments' },
  { key: 'fan_review', label: 'Fan reviews', tier: 'key_moments' },
  { key: 'hype_package', label: 'Hype packages', tier: 'key_moments' },
  { key: 'match_finish', label: 'Match finishes', tier: 'key_moments' },
  { key: 'match_narrative', label: 'Match narratives', tier: 'key_moments' },
  { key: 'post_match', label: 'Post-match interviews', tier: 'key_moments' },
  { key: 'press', label: 'Press conference', tier: 'key_moments' },
  { key: 'promo', label: 'Promos', tier: 'key_moments' },
  { key: 'promo_judge', label: 'Promo battle judge', tier: 'key_moments' },
  { key: 'rival_promoter', label: 'Rival promoters', tier: 'key_moments' },
  { key: 'storyline_booker', label: 'Storyline booker', tier: 'key_moments' },
  { key: 'world_builder', label: 'World builder', tier: 'key_moments' },
  { key: 'character_agency', label: 'Daily character agency', tier: 'full' },
  { key: 'memory', label: 'Career memories', tier: 'full' },
  { key: 'social', label: 'Social media posts', tier: 'full' },
];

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
