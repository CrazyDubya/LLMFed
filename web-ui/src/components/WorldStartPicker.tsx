import { useQuery } from '@tanstack/react-query';
import { api, type CustomScenario, type ScenarioInfo } from '../api/client';
import { blankScenario } from '../utils/scenarioFile';
import ScenarioWriter from './ScenarioWriter';

export type WorldStart =
  | { kind: 'classic' }
  | { kind: 'premise'; premise: string }
  | { kind: 'scenario'; scenario: string }
  | { kind: 'custom'; custom: CustomScenario };

interface WorldStartPickerProps {
  value: WorldStart;
  onChange: (next: WorldStart) => void;
}

const PREMISE_IDEAS = ['1987 territory days', 'a dying indie in a small town', 'strong style Japan', 'lucha libre in the 90s'];

const optionClass = (on: boolean) =>
  `flex-1 px-3 py-2 rounded border text-sm text-left transition-colors ${
    on ? 'border-amber-500 bg-amber-950/40 text-white' : 'border-gray-700 text-gray-300 hover:border-gray-500'
  }`;

function money(n: number) {
  return `$${Math.round(n).toLocaleString()}`;
}

/** How a new world starts: random, built around a premise, a scenario with a goal, or one you write or load. */
export default function WorldStartPicker({ value, onChange }: WorldStartPickerProps) {
  const { data: scenarios = [] } = useQuery({
    queryKey: ['scenarios'],
    queryFn: ({ signal }) => api.listScenarios(signal),
    enabled: value.kind === 'scenario',
    retry: false,
  });
  const list: ScenarioInfo[] = Array.isArray(scenarios) ? scenarios : [];

  return (
    <fieldset className="mt-4">
      <legend className="text-sm text-gray-400 mb-2">Start from</legend>
      <div className="flex flex-col gap-2 sm:flex-row" role="radiogroup" aria-label="Start from">
        <button type="button" role="radio" aria-checked={value.kind === 'classic'}
          className={optionClass(value.kind === 'classic')} onClick={() => onChange({ kind: 'classic' })}>
          Random world
        </button>
        <button type="button" role="radio" aria-checked={value.kind === 'premise'}
          className={optionClass(value.kind === 'premise')}
          onClick={() => onChange({ kind: 'premise', premise: value.kind === 'premise' ? value.premise : '' })}>
          Describe it
        </button>
        <button type="button" role="radio" aria-checked={value.kind === 'scenario'}
          className={optionClass(value.kind === 'scenario')}
          onClick={() => onChange({ kind: 'scenario', scenario: value.kind === 'scenario' ? value.scenario : '' })}>
          Scenario
        </button>
        <button type="button" role="radio" aria-checked={value.kind === 'custom'}
          className={optionClass(value.kind === 'custom')}
          onClick={() => onChange({ kind: 'custom', custom: value.kind === 'custom' ? value.custom : blankScenario() })}>
          Write your own
        </button>
      </div>

      {value.kind === 'custom' && (
        <ScenarioWriter value={value.custom} onChange={custom => onChange({ kind: 'custom', custom })} />
      )}

      {value.kind === 'premise' && (
        <div className="mt-3">
          <label htmlFor="world-premise" className="block text-xs text-gray-400 mb-1">
            An era, a place or a premise. The promotions, wrestlers and rivalries are built around it.
          </label>
          <textarea
            id="world-premise"
            value={value.premise}
            maxLength={500}
            onChange={e => onChange({ kind: 'premise', premise: e.target.value })}
            className="w-full p-3 bg-surface border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none h-20 resize-none"
            placeholder="e.g. 1987 territory days"
          />
          <div className="flex flex-wrap gap-1.5 mt-1">
            {PREMISE_IDEAS.map(idea => (
              <button key={idea} type="button" onClick={() => onChange({ kind: 'premise', premise: idea })}
                className="px-2 py-0.5 text-xs rounded bg-gray-800 hover:bg-gray-700 text-gray-300">
                {idea}
              </button>
            ))}
          </div>
          <p className="text-xs text-gray-500 mt-1">
            With AI storytelling on, the AI drafts it; otherwise it's built from the words you use.
          </p>
        </div>
      )}

      {value.kind === 'scenario' && (
        <ul className="mt-3 space-y-2" aria-label="Scenarios">
          {list.map(s => {
            const on = value.scenario === s.id;
            return (
              <li key={s.id}>
                <button type="button" aria-pressed={on} onClick={() => onChange({ kind: 'scenario', scenario: s.id })}
                  className={`${optionClass(on)} w-full`}>
                  <span className="block font-semibold">{s.title}</span>
                  <span className="block text-xs text-gray-400">{s.pitch}</span>
                  <span className="block text-xs text-amber-400 mt-1">
                    {(s.chapters ?? 1) > 1 && `${s.chapters} chapters. First `}{(s.chapters ?? 1) > 1 ? 'goal' : 'Goal'}: {s.goal} in {s.weeks} weeks · start with {money(s.start_budget)}
                  </span>
                </button>
              </li>
            );
          })}
          {list.length === 0 && <li className="text-xs text-gray-500">Loading scenarios…</li>}
          <li className="text-xs text-gray-500">Scenarios are played as a promoter.</li>
        </ul>
      )}
    </fieldset>
  );
}
