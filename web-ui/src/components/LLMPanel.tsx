import { useEffect, useRef, useState } from 'react';
import { api, type BigNights, type LLMMode, type LLMSettingsUpdate, type LLMUsageReport } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import SpendForecastLine from './SpendForecastLine';
import { LLM_FEATURES, LLM_MODES, LLM_MODE_LABELS, formatUsd, llmStatusLine } from '../utils/llm';

interface LLMPanelProps {
  worldId: string;
}

function sameOverrides(a: Record<string, boolean>, b: Record<string, boolean>): boolean {
  const keysA = Object.keys(a);
  const keysB = Object.keys(b);
  if (keysA.length !== keysB.length) return false;
  return keysA.every(k => a[k] === b[k]);
}

export default function LLMPanel({ worldId }: LLMPanelProps) {
  const [loaded, setLoaded] = useState<{
    worldId: string | null;
    report: LLMUsageReport | null;
    error: string | null;
  }>({ worldId: null, report: null, error: null });
  const [mode, setMode] = useState<LLMMode>('off');
  const [budget, setBudget] = useState('');
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const [bigNights, setBigNights] = useState<BigNights>('yours');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState(false);
  const inFlight = useRef(false);

  const loading = loaded.worldId !== worldId;
  const report = loaded.worldId === worldId ? loaded.report : null;
  const error = saveError ?? (loaded.worldId === worldId ? loaded.error : null);

  useEffect(() => {
    const controller = new AbortController();
    api.getLLMUsage(worldId, controller.signal)
      .then(next => {
        if (controller.signal.aborted) return;
        setLoaded({ worldId, report: next, error: null });
        setMode(next.settings.mode);
        setBigNights(next.settings.big_nights ?? 'yours');
        setBudget(next.settings.daily_budget_usd == null ? '' : String(next.settings.daily_budget_usd));
        setOverrides({ ...(next.settings.overrides ?? {}) });
        setSaveError(null);
      })
      .catch(err => {
        if (!controller.signal.aborted) {
          setLoaded({ worldId, report: null, error: `Could not load LLM settings: ${getErrorMessage(err)}` });
        }
      });
    return () => controller.abort();
  }, [worldId]);

  const trimmedBudget = budget.trim();
  const parsedBudget = trimmedBudget === '' ? null : Number(trimmedBudget);
  const most = report?.world_budget_max_usd ?? null;
  const budgetValid = parsedBudget === null
    ? most === null
    : Number.isFinite(parsedBudget) && parsedBudget >= 0 && (most === null || parsedBudget <= most);
  const overridesDirty = report !== null && !sameOverrides(overrides, report.settings.overrides ?? {});
  const dirty = report !== null && (
    mode !== report.settings.mode
    || parsedBudget !== report.settings.daily_budget_usd
    || bigNights !== (report.settings.big_nights ?? 'yours')
    || overridesDirty
  );
  const canSave = report !== null && dirty && budgetValid && !saving;

  const setFeatureOverride = (feature: string, value: 'default' | 'on' | 'off') => {
    setOverrides(prev => {
      const next = { ...prev };
      if (value === 'default') delete next[feature];
      else next[feature] = value === 'on';
      return next;
    });
    setSavedNote(false);
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSave || inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setSaveError(null);
    setSavedNote(false);
    try {
      const payload: LLMSettingsUpdate = parsedBudget === null
        ? { mode, clear_daily_budget: true }
        : { mode, daily_budget_usd: parsedBudget };
      if (bigNights !== (report.settings.big_nights ?? 'yours')) {
        payload.big_nights = bigNights;
      }
      if (overridesDirty) {
        payload.overrides = overrides;
      }
      await api.updateLLMSettings(worldId, payload);
      const next = await api.getLLMUsage(worldId);
      setLoaded({ worldId, report: next, error: null });
      setMode(next.settings.mode);
      setBigNights(next.settings.big_nights ?? 'yours');
      setBudget(next.settings.daily_budget_usd == null ? '' : String(next.settings.daily_budget_usd));
      setOverrides({ ...(next.settings.overrides ?? {}) });
      setSavedNote(true);
    } catch (err) {
      setSaveError(`Could not save LLM settings: ${getErrorMessage(err)}`);
    } finally {
      inFlight.current = false;
      setSaving(false);
    }
  };

  const activeOverrideCount = Object.keys(overrides).length;

  return (
    <div className="bg-inset border border-gray-800 rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <h3 className="text-sm font-semibold text-gray-300">AI Storytelling</h3>
        {report && (
          <span
            data-testid="llm-spend-today"
            className="text-xs text-gray-500"
          >
            {formatUsd(report.today.cost_usd)} today
            {report.today.budget_usd != null && ` of ${formatUsd(report.today.budget_usd)}`}
          </span>
        )}
      </div>

      {error && (
        <div role="alert" className="mb-3 p-2 bg-red-900/20 border border-red-800/50 rounded text-xs text-red-400">
          {error}
        </div>
      )}

      {loading ? (
        <p className="text-xs text-gray-500">Loading LLM settings...</p>
      ) : report && (
        <form onSubmit={handleSave} className="space-y-3">
          <p role="status" className="text-xs text-gray-400">{llmStatusLine(report)}</p>
          {(report.today.unpriced_calls ?? 0) > 0 && (
            <p data-testid="llm-price-unknown" className="text-xs text-amber-400">
              Price unknown for {(report.today.unpriced_models ?? []).join(', ') || 'this model'}.
              {' '}Those calls are counted at the highest known rate, so the spend shown may be too high.
            </p>
          )}

          <fieldset className="space-y-1.5">
            <legend className="sr-only">LLM mode</legend>
            {LLM_MODES.map(m => (
              <label key={m} className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                <input
                  type="radio"
                  name={`llm-mode-${worldId}`}
                  value={m}
                  checked={mode === m}
                  onChange={() => setMode(m)}
                  className="mt-1 accent-amber-500"
                />
                <span>
                  {LLM_MODE_LABELS[m].label}
                  <span className="block text-xs text-gray-500">{LLM_MODE_LABELS[m].help}</span>
                </span>
              </label>
            ))}
          </fieldset>

          <div>
            <label htmlFor={`llm-budget-${worldId}`} className="block text-xs text-gray-400 mb-1">
              Daily budget (USD)
            </label>
            <input
              id={`llm-budget-${worldId}`}
              type="number"
              min="0"
              step="0.01"
              inputMode="decimal"
              value={budget}
              onChange={e => { setBudget(e.target.value); setSavedNote(false); }}
              max={most ?? undefined}
              placeholder={most === null ? 'No daily cap' : undefined}
              aria-invalid={!budgetValid}
              aria-describedby={`llm-budget-help-${worldId}`}
              className="w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:border-amber-500 focus:outline-none"
            />
            <p id={`llm-budget-help-${worldId}`} className="text-xs text-gray-500 mt-1">
              {most === null
                ? budgetValid
                  ? 'Once reached, this world uses templates until midnight UTC. Leave empty for no cap.'
                  : 'Enter an amount of 0 or more, or leave it empty.'
                : budgetValid
                  ? `Once reached, this world uses templates until midnight UTC. A world here can spend up to ${formatUsd(most)} a day.`
                  : `Enter an amount from 0 to ${most.toFixed(2)}.`}
            </p>
          </div>

          {mode !== 'off' && parsedBudget !== null && (
            <div>
              <label htmlFor={`llm-big-nights-${worldId}`} className="block text-xs text-gray-400 mb-1">
                Save {Math.round((report.settings.big_night_share ?? 0.3) * 100)}% of the budget for
              </label>
              <select
                id={`llm-big-nights-${worldId}`}
                value={bigNights}
                onChange={e => { setBigNights(e.target.value as BigNights); setSavedNote(false); }}
                className="w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-gray-200"
              >
                <option value="yours">Players&apos; pay-per-views</option>
                <option value="all">Every pay-per-view</option>
                <option value="none">Nothing, spend it as it comes</option>
              </select>
              <p className="text-xs text-gray-500 mt-1">
                {report.today.big_night && (report.today.held_usd ?? 0) > 0
                  ? `Holding $${(report.today.held_usd ?? 0).toFixed(2)} for ${report.today.big_night.name} on ${report.today.big_night.date}.`
                  : 'It is held back once one is a week away in the game.'}
              </p>
            </div>
          )}

          <details className="border border-gray-800 rounded bg-surface/60 px-2.5 py-2" data-testid="llm-feature-overrides">
            <summary className="cursor-pointer text-xs font-medium text-gray-300 select-none flex items-center justify-between">
              <span>Per-feature overrides ({LLM_FEATURES.length})</span>
              {activeOverrideCount > 0 && (
                <span className="text-[11px] text-amber-400">{activeOverrideCount} custom</span>
              )}
            </summary>
            <ul className="mt-2 space-y-1.5 max-h-56 overflow-y-auto pr-1">
              {LLM_FEATURES.map(feature => {
                const current = feature.key in overrides
                  ? (overrides[feature.key] ? 'on' : 'off')
                  : 'default';
                return (
                  <li key={feature.key} className="flex items-center justify-between gap-2 text-xs">
                    <label htmlFor={`llm-override-${worldId}-${feature.key}`} className="text-gray-300 truncate">
                      {feature.label}
                      {feature.tier === 'full' && (
                        <span className="ml-1 text-[10px] text-gray-500">(full)</span>
                      )}
                    </label>
                    <select
                      id={`llm-override-${worldId}-${feature.key}`}
                      aria-label={`${feature.label} override`}
                      value={current}
                      onChange={e => setFeatureOverride(feature.key, e.target.value as 'default' | 'on' | 'off')}
                      className="bg-panel border border-gray-700 rounded px-1.5 py-0.5 text-xs text-gray-200 focus:border-amber-500 focus:outline-none"
                    >
                      <option value="default">Default</option>
                      <option value="on">On</option>
                      <option value="off">Off</option>
                    </select>
                  </li>
                );
              })}
            </ul>
          </details>

          <div className="text-xs text-gray-500">
            {report.today.calls} LLM {report.today.calls === 1 ? 'call' : 'calls'} today
          </div>
          {report.settings.mode !== 'off' && (
            <SpendForecastLine worldId={worldId}
              refreshKey={`${report.settings.mode}:${report.settings.daily_budget_usd}:${report.today.cost_usd}`} />
          )}

          <button
            type="submit"
            disabled={!canSave}
            className="w-full px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-800 disabled:text-gray-500 text-white text-sm font-medium rounded transition"
          >
            {saving ? 'Saving...' : 'Save'}
          </button>
          {savedNote && !dirty && <p className="text-xs text-green-400">Saved.</p>}
        </form>
      )}
    </div>
  );
}
