import type { CustomScenario, ScenarioGoal } from '../api/client';

/** What each goal can be set to; the server checks the same limits (models.scenario_schemas). */
export const SCENARIO_GOALS: Record<ScenarioGoal, { label: string; unit: string; min: number; max: number; start: number }> = {
  budget: { label: 'Money in the bank', unit: 'dollars', min: 1000, max: 100_000_000, start: 100_000 },
  prestige: { label: 'Prestige', unit: 'points out of 100', min: 1, max: 100, start: 50 },
  prestige_rank: { label: 'Rank among promotions', unit: 'or better', min: 1, max: 10, start: 1 },
  fans_multiple: { label: 'Fan base growth', unit: 'times its size', min: 1.1, max: 20, start: 2 },
  star: { label: 'Popularity of your top star', unit: 'out of 100', min: 1, max: 100, start: 80 },
};

const FORMAT = 'llmfed-scenario';

export function blankScenario(): CustomScenario {
  return {
    title: '', pitch: '', premise: '', weeks: 26, kind: 'budget', target: SCENARIO_GOALS.budget.start,
    start_budget: 50_000, start_prestige: 20, bankrupt_loses: false,
  };
}

/** What still has to change before the scenario can be played, or null. */
export function scenarioProblem(s: CustomScenario): string | null {
  const goal = SCENARIO_GOALS[s.kind];
  if (!s.title.trim()) return 'Give your scenario a title.';
  if (!(Number.isInteger(s.weeks) && s.weeks >= 4 && s.weeks <= 520)) return 'The deadline runs from 4 to 520 weeks.';
  if (!(s.start_budget >= 1000 && s.start_budget <= 10_000_000)) return 'Start with $1,000 to $10,000,000.';
  if (!(Number.isInteger(s.start_prestige) && s.start_prestige >= 1 && s.start_prestige <= 90)) return 'Starting prestige runs from 1 to 90.';
  if (!(s.target >= goal.min && s.target <= goal.max)) {
    return `${goal.label} takes a number from ${goal.min.toLocaleString('en-US')} to ${goal.max.toLocaleString('en-US')}.`;
  }
  if (s.kind === 'budget' && s.target <= s.start_budget) return 'The goal has to be more money than you start with.';
  if (s.kind === 'prestige' && s.target <= s.start_prestige) return 'The goal has to be more prestige than you start with.';
  return null;
}

export function scenarioToFile(s: CustomScenario): string {
  return JSON.stringify({ format: FORMAT, version: 1, scenario: s }, null, 2);
}

/** Reads a shared file. Only the known fields are taken; anything else in it is dropped. */
export function scenarioFromFile(text: string): CustomScenario {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("That file isn't a scenario.");
  }
  const file = data as { format?: unknown; scenario?: Record<string, unknown> } | null;
  const raw = file && typeof file === 'object' && file.format === FORMAT ? file.scenario : null;
  if (!raw || typeof raw !== 'object') throw new Error("That file isn't a scenario.");
  const text_ = (key: string, max: number) => (typeof raw[key] === 'string' ? (raw[key] as string).slice(0, max) : '');
  const number = (key: string, fallback: number) => (typeof raw[key] === 'number' ? (raw[key] as number) : fallback);
  const blank = blankScenario();
  const kind = String(raw.kind) in SCENARIO_GOALS ? (raw.kind as ScenarioGoal) : null;
  if (!kind) throw new Error("That scenario's goal isn't one this game knows.");
  const loaded: CustomScenario = {
    title: text_('title', 80), pitch: text_('pitch', 300), premise: text_('premise', 500), kind,
    weeks: number('weeks', blank.weeks), target: number('target', SCENARIO_GOALS[kind].start),
    start_budget: number('start_budget', blank.start_budget),
    start_prestige: number('start_prestige', blank.start_prestige), bankrupt_loses: raw.bankrupt_loses === true,
  };
  const wrong = scenarioProblem(loaded);
  if (wrong) throw new Error(`That scenario can't be played: ${wrong}`);
  return loaded;
}
