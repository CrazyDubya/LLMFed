import type { FeudPlan } from '../api/client';

const KIND = { angle: 'Angle', promo: 'Promo', match: 'Match' } as const;

/** A feud template's beats in order, each with the show it lands on. */
export default function FeudPlanList({ plan }: { plan: FeudPlan }) {
  return (
    <ol className="space-y-1 text-sm" aria-label={`${plan.label} feud plan`}>
      {plan.beats.map(b => (
        <li key={b.step} className="flex justify-between gap-3" data-testid="feud-plan-beat">
          <span className="text-gray-200">{b.step}. <span className="text-xs text-gray-500">{KIND[b.segment]}</span> {b.title}</span>
          <span className="shrink-0 text-xs text-gray-400">{b.date ? `${b.show ?? 'Show'}, ${b.date}` : 'needs a show'}</span>
        </li>
      ))}
    </ol>
  );
}
