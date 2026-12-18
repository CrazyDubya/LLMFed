export type ProvenanceSource = 'llm' | 'template' | 'player';

interface ProvenanceBadgeProps {
  source?: ProvenanceSource | null;
  writtenByAi?: boolean;
  className?: string;
}

const LABELS: Record<ProvenanceSource, string> = {
  llm: 'Written by AI',
  template: 'Template',
  player: 'Player edited',
};

const STYLES: Record<ProvenanceSource, string> = {
  llm: 'border-sky-800/70 bg-sky-950/40 text-sky-300',
  template: 'border-gray-700 bg-surface text-gray-400',
  player: 'border-amber-700/70 bg-amber-950/40 text-amber-300',
};

/** Consistent AI / template / player-edited provenance tag across narrative views. */
export default function ProvenanceBadge({ source, writtenByAi, className = '' }: ProvenanceBadgeProps) {
  const resolved: ProvenanceSource | null =
    source ?? (writtenByAi === undefined ? null : writtenByAi ? 'llm' : 'template');
  if (!resolved) return null;
  return (
    <span
      data-testid="provenance-badge"
      data-provenance={resolved}
      className={`inline-flex items-center border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider ${STYLES[resolved]} ${className}`.trim()}
    >
      {LABELS[resolved]}
    </span>
  );
}
