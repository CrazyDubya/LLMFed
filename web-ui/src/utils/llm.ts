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
