import { cx } from './ui/cx';

export interface ProvenanceBadgeProps {
  /** Backend source string ('llm' | 'template'). Takes precedence if provided. */
  source?: string | null;
  /** Boolean provenance flag (voiced_by_ai / written_by_ai). */
  byAi?: boolean;
  /** Custom label when AI-authored. Defaults to "Written by AI". */
  aiLabel?: string;
  /** Custom label when template-authored. Defaults to "Template". */
  templateLabel?: string;
  className?: string;
}

/**
 * Subtle Fight-poster provenance tag indicating whether text was written by
 * an LLM or generated from deterministic templates.
 */
export default function ProvenanceBadge({
  source,
  byAi,
  aiLabel = 'Written by AI',
  templateLabel = 'Template',
  className,
}: ProvenanceBadgeProps) {
  const isPlayer = source?.toLowerCase() === 'player';
  const isAi = source !== undefined && source !== null
    ? source.toLowerCase() === 'llm'
    : Boolean(byAi);

  return (
    <span
      data-testid="provenance-badge"
      data-provenance={isPlayer ? 'player' : isAi ? 'ai' : 'template'}
      className={cx(
        'inline-block shrink-0 border px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider leading-tight',
        isAi
          ? 'border-amber-800/70 bg-inset text-amber-300'
          : 'border-line bg-inset text-gray-500',
        className,
      )}
    >
      {isPlayer ? 'Player edited' : isAi ? aiLabel : templateLabel}
    </span>
  );
}
