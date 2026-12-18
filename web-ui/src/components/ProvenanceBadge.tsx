interface ProvenanceBadgeProps {
  /** Accepts backend source strings ('llm' | 'template' | 'edited') or boolean AI flags. */
  source?: string | boolean | null;
  className?: string;
}

/**
 * Consistent provenance indicator across all narrative surfaces
 * (commentary, memories, talks, away digests, hype packages, and previews).
 */
export default function ProvenanceBadge({ source, className = '' }: ProvenanceBadgeProps) {
  const normalized =
    typeof source === 'boolean'
      ? (source ? 'llm' : 'template')
      : (source ?? 'template').toLowerCase();

  if (normalized === 'llm' || normalized === 'ai') {
    return (
      <span
        data-testid="provenance-badge"
        data-source="ai"
        className={`inline-flex items-center px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider border border-sky-700/70 bg-sky-950/60 text-sky-300 ${className}`.trim()}
      >
        Written by AI
      </span>
    );
  }

  if (normalized === 'edited' || normalized === 'player_edited') {
    return (
      <span
        data-testid="provenance-badge"
        data-source="edited"
        className={`inline-flex items-center px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider border border-amber-700/70 bg-amber-950/50 text-amber-300 ${className}`.trim()}
      >
        Director Edited
      </span>
    );
  }

  return (
    <span
      data-testid="provenance-badge"
      data-source="template"
      className={`inline-flex items-center px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider border border-gray-700 bg-gray-900/70 text-gray-400 ${className}`.trim()}
    >
      Template
    </span>
  );
}
