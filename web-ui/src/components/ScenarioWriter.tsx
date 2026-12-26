import { useState } from 'react';
import type { CustomScenario, ScenarioGoal } from '../api/client';
import { saveText } from '../utils/download';
import { getErrorMessage } from '../utils/errors';
import { SCENARIO_GOALS, scenarioFromFile, scenarioProblem, scenarioToFile } from '../utils/scenarioFile';

const field = 'w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none';
const small = 'block text-xs text-gray-400 mb-1';

/** Write a scenario: where you start, what counts as winning and by when. Saves to and loads from a file. */
export default function ScenarioWriter({ value, onChange }: { value: CustomScenario; onChange: (next: CustomScenario) => void }) {
  const [fileError, setFileError] = useState('');
  const set = (patch: Partial<CustomScenario>) => onChange({ ...value, ...patch });
  const goal = SCENARIO_GOALS[value.kind];
  const wrong = scenarioProblem(value);

  async function load(file: File | undefined) {
    if (!file) return;
    try {
      onChange(scenarioFromFile(await file.text()));
      setFileError('');
    } catch (err) {
      setFileError(getErrorMessage(err));
    }
  }

  return (
    <div className="mt-3 space-y-3" role="group" aria-label="Your scenario">
      <div>
        <label htmlFor="sc-title" className={small}>Title</label>
        <input id="sc-title" className={field} maxLength={80} value={value.title} placeholder="e.g. The comeback"
          onChange={e => set({ title: e.target.value })} />
      </div>
      <div>
        <label htmlFor="sc-pitch" className={small}>What the player is told</label>
        <textarea id="sc-pitch" className={`${field} h-16 resize-none`} maxLength={300} value={value.pitch}
          onChange={e => set({ pitch: e.target.value })} />
      </div>
      <div>
        <label htmlFor="sc-premise" className={small}>The world it happens in (leave empty for a random one)</label>
        <input id="sc-premise" className={field} maxLength={500} value={value.premise}
          placeholder="e.g. a dying indie in a small town" onChange={e => set({ premise: e.target.value })} />
      </div>
      <div className="grid gap-3 sm:grid-cols-3">
        <div>
          <label htmlFor="sc-budget" className={small}>Start with ($)</label>
          <input id="sc-budget" type="number" min={1000} max={10_000_000} step={1000} className={field}
            value={value.start_budget} onChange={e => set({ start_budget: Number(e.target.value) })} />
        </div>
        <div>
          <label htmlFor="sc-prestige" className={small}>Starting prestige</label>
          <input id="sc-prestige" type="number" min={1} max={90} className={field}
            value={value.start_prestige} onChange={e => set({ start_prestige: Number(e.target.value) })} />
        </div>
        <div>
          <label htmlFor="sc-weeks" className={small}>Weeks to do it</label>
          <input id="sc-weeks" type="number" min={4} max={520} className={field}
            value={value.weeks} onChange={e => set({ weeks: Number(e.target.value) })} />
        </div>
      </div>
      <div className="grid gap-3 sm:grid-cols-2">
        <div>
          <label htmlFor="sc-kind" className={small}>The goal</label>
          <select id="sc-kind" className={field} value={value.kind}
            onChange={e => {
              const kind = e.target.value as ScenarioGoal;
              set({ kind, target: SCENARIO_GOALS[kind].start });
            }}>
            {Object.entries(SCENARIO_GOALS).map(([kind, g]) => <option key={kind} value={kind}>{g.label}</option>)}
          </select>
        </div>
        <div>
          <label htmlFor="sc-target" className={small}>Target ({goal.unit})</label>
          <input id="sc-target" type="number" min={goal.min} max={goal.max} step={value.kind === 'fans_multiple' ? 0.1 : 1}
            className={field} value={value.target} onChange={e => set({ target: Number(e.target.value) })} />
        </div>
      </div>
      <label className="flex items-center gap-2 text-sm text-gray-300">
        <input type="checkbox" checked={value.bankrupt_loses} onChange={e => set({ bankrupt_loses: e.target.checked })} />
        Going broke ends it
      </label>
      <div className="flex flex-wrap items-center gap-3 text-xs">
        <button type="button" disabled={wrong !== null}
          onClick={() => saveText(scenarioToFile(value), 'scenario.json', 'application/json')}
          className="px-3 py-1.5 rounded border border-gray-700 text-gray-300 hover:border-gray-500 disabled:opacity-50">
          Save as a file
        </button>
        <label className="cursor-pointer rounded border border-gray-700 px-3 py-1.5 text-gray-300 hover:border-gray-500">
          Load a file
          <input type="file" accept="application/json,.json" className="sr-only"
            onChange={e => { void load(e.target.files?.[0]); e.target.value = ''; }} />
        </label>
        {wrong && <span className="text-gray-500">{wrong}</span>}
      </div>
      {fileError && <p role="alert" className="text-sm text-red-400">{fileError}</p>}
      <p className="text-xs text-gray-500">Scenarios are played as a promoter.</p>
    </div>
  );
}
