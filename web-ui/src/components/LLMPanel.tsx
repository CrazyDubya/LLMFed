import { useEffect, useRef, useState } from 'react';
import { api, type LLMMode, type LLMUsageDay, type LLMUsageReport } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import {
  LLM_ALL_FEATURES,
  LLM_KEY_MOMENT_FEATURES,
  LLM_MODES,
  LLM_MODE_LABELS,
  featureLabel,
  formatUsd,
  llmStatusLine,
} from '../utils/llm';

interface LLMPanelProps {
  worldId: string;
}

function shallowEqualOverrides(a: Record<string, boolean>, b: Record<string, boolean>): boolean {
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
  const [showFeatures, setShowFeatures] = useState(false);
  const [showHistory, setShowHistory] = useState(false);
  const [history30, setHistory30] = useState<LLMUsageDay[] | null>(null);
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
        setBudget(next.settings.daily_budget_usd == null ? '' : String(next.settings.daily_budget_usd));
        setOverrides({ ...(next.settings.overrides ?? {}) });
        setHistory30(null);
        setSaveError(null);
      })
      .catch(err => {
        if (!controller.signal.aborted) {
          setLoaded({ worldId, report: null, error: `Could not load LLM settings: ${getErrorMessage(err)}` });
        }
      });
    return () => controller.abort();
  }, [worldId]);

  const load30DayHistory = async () => {
    if (showHistory) {
      setShowHistory(false);
      return;
    }
    setShowHistory(true);
    if (history30 !== null) return;
    try {
      const full = await api.getLLMUsage(worldId, undefined, 30);
      setHistory30(full.history ?? []);
    } catch {
      setHistory30(report?.history ?? []);
    }
  };

  const trimmedBudget = budget.trim();
  const parsedBudget = trimmedBudget === '' ? null : Number(trimmedBudget);
  const budgetValid = parsedBudget === null || (Number.isFinite(parsedBudget) && parsedBudget >= 0);
  const overridesDirty = report !== null && !shallowEqualOverrides(overrides, report.settings.overrides ?? {});
  const dirty = report !== null && (
    mode !== report.settings.mode
    || parsedBudget !== report.settings.daily_budget_usd
    || overridesDirty
  );
  const canSave = report !== null && dirty && budgetValid && !saving;

  const isFeatureEffectiveOn = (feature: string): boolean => {
    if (mode === 'off') return false;
    if (feature in overrides) return overrides[feature];
    if (mode === 'full') return true;
    return LLM_KEY_MOMENT_FEATURES.has(feature);
  };

  const toggleFeature = (feature: string) => {
    const currentlyOn = isFeatureEffectiveOn(feature);
    const nextVal = !currentlyOn;
    const defaultForMode = mode === 'full' ? true : mode === 'key_moments' ? LLM_KEY_MOMENT_FEATURES.has(feature) : false;
    setOverrides(prev => {
      const next = { ...prev };
      if (nextVal === defaultForMode) {
        delete next[feature];
      } else {
        next[feature] = nextVal;
      }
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
      const payload = parsedBudget === null
        ? { mode, clear_daily_budget: true, ...(overridesDirty ? { overrides } : {}) }
        : { mode, daily_budget_usd: parsedBudget, ...(overridesDirty ? { overrides } : {}) };
      await api.updateLLMSettings(worldId, payload);
      const next = await api.getLLMUsage(worldId);
      setLoaded({ worldId, report: next, error: null });
      setMode(next.settings.mode);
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

  const byFeatureEntries = Object.entries(report?.today.by_feature ?? {})
    .sort((a, b) => b[1].cost_usd - a[1].cost_usd);
  const historyRows = history30 ?? report?.history ?? [];

  return (
    <div className="bg-inset border border-gray-800 rounded-lg p-4">
      <div className="flex items-center justify-between mb-3">
        <div>
          <h3 className="text-sm font-semibold text-gray-300">AI Storytelling</h3>
          {report?.provider_config && report.provider_config.access_mode !== 'server_default' && (
            <p className="text-[11px] text-sky-300 mt-0.5">
              {report.provider_config.access_mode === 'managed'
                ? `Managed: ${report.provider_config.tier_label ?? report.provider_config.subscription_tier}`
                : `BYOK: ${report.provider_config.provider ?? ''}${report.provider_config.model ? ` · ${report.provider_config.model}` : ''}`}
            </p>
          )}
        </div>
        {report && (
          <span
            data-testid="llm-spend-today"
            className="text-xs text-gray-500 tabular-nums"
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
          {(report.today.refused_calls ?? 0) > 0 && (
            <p data-testid="llm-refused-calls" className="text-xs text-amber-300">
              {report.today.refused_calls} {report.today.refused_calls === 1 ? 'call' : 'calls'} refused today to stay under the daily cap.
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
              placeholder="No daily cap"
              aria-invalid={!budgetValid}
              aria-describedby={`llm-budget-help-${worldId}`}
              className="w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-gray-200 placeholder-gray-500 focus:border-amber-500 focus:outline-none"
            />
            <p id={`llm-budget-help-${worldId}`} className="text-xs text-gray-500 mt-1">
              {budgetValid
                ? 'Once reached, this world uses templates until midnight UTC. Leave empty for no cap.'
                : 'Enter an amount of 0 or more, or leave it empty.'}
            </p>
          </div>

          <div className="flex items-center justify-between text-xs text-gray-500">
            <span>{report.today.calls} LLM {report.today.calls === 1 ? 'call' : 'calls'} today</span>
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setShowFeatures(v => !v)}
                className="text-amber-400 hover:text-amber-300"
              >
                {showFeatures ? 'Hide features' : `Features (${LLM_ALL_FEATURES.length})`}
              </button>
              <button
                type="button"
                onClick={() => void load30DayHistory()}
                className="text-amber-400 hover:text-amber-300"
              >
                {showHistory ? 'Hide 30d' : '30d history'}
              </button>
            </div>
          </div>

          {byFeatureEntries.length > 0 && (
            <div className="border-t border-gray-800 pt-2">
              <p className="text-[11px] uppercase tracking-wider text-gray-500 mb-1">Today by feature</p>
              <ul className="space-y-1 text-xs">
                {byFeatureEntries.map(([feat, stats]) => (
                  <li key={feat} className="flex items-center justify-between text-gray-400">
                    <span>{featureLabel(feat)}</span>
                    <span className="tabular-nums text-gray-300">
                      {stats.calls} · {formatUsd(stats.cost_usd)}
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {showFeatures && (
            <div className="border-t border-gray-800 pt-2 space-y-1.5 max-h-56 overflow-y-auto pr-1">
              <p className="text-[11px] uppercase tracking-wider text-gray-500">Per-feature overrides</p>
              {LLM_ALL_FEATURES.map(feature => {
                const enabled = isFeatureEffectiveOn(feature);
                return (
                  <label
                    key={feature}
                    className="flex items-center justify-between gap-2 text-xs text-gray-300 cursor-pointer py-0.5"
                  >
                    <span>
                      {featureLabel(feature)}
                      {!LLM_KEY_MOMENT_FEATURES.has(feature) && (
                        <span className="ml-1 text-[10px] text-gray-500">(Full)</span>
                      )}
                    </span>
                    <input
                      type="checkbox"
                      checked={enabled}
                      disabled={mode === 'off'}
                      onChange={() => toggleFeature(feature)}
                      className="accent-amber-500"
                    />
                  </label>
                );
              })}
            </div>
          )}

          {showHistory && (
            <div className="border-t border-gray-800 pt-2">
              <p className="text-[11px] uppercase tracking-wider text-gray-500 mb-1">30-day usage history</p>
              {historyRows.length === 0 ? (
                <p className="text-xs text-gray-500">No usage recorded yet.</p>
              ) : (
                <div className="max-h-40 overflow-y-auto">
                  <table className="w-full text-xs text-left">
                    <thead>
                      <tr className="text-gray-500 border-b border-gray-800">
                        <th className="py-1 font-normal">Date</th>
                        <th className="py-1 font-normal text-right">Calls</th>
                        <th className="py-1 font-normal text-right">Spend</th>
                      </tr>
                    </thead>
                    <tbody>
                      {historyRows.map(day => (
                        <tr key={day.date} className="border-b border-gray-800/60 text-gray-300">
                          <td className="py-1 tabular-nums">{day.date}</td>
                          <td className="py-1 text-right tabular-nums">{day.calls}</td>
                          <td className="py-1 text-right tabular-nums">{formatUsd(day.cost_usd)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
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
