import { useEffect, useId, useMemo, useRef, useState } from 'react';
import {
  api,
  type BigNights,
  type LLMMode,
  type LLMSettingsResponse,
  type LLMTestResult,
  type LLMUsageReport,
} from '../api/client';
import { getErrorMessage } from '../utils/errors';
import SpendForecastLine from './SpendForecastLine';
import {
  DEFAULT_FULL_ONLY_FEATURES,
  DEFAULT_KEY_MOMENT_FEATURES,
  LLM_MODES,
  LLM_MODE_LABELS,
  formatFeatureLabel,
  formatProviderName,
  formatUsd,
  llmStatusLine,
  overridesEqual,
} from '../utils/llm';

interface LLMPanelProps {
  worldId: string;
}

type LLMPanelTab = 'mode' | 'features' | 'spend' | 'provider';
type OverrideChoice = 'off' | 'auto' | 'on';

const TABS: ReadonlyArray<{ key: LLMPanelTab; label: string }> = [
  { key: 'mode', label: 'Mode' },
  { key: 'features', label: 'Features' },
  { key: 'spend', label: 'Spend' },
  { key: 'provider', label: 'Provider' },
];

function overrideState(overrides: Record<string, boolean>, feature: string): OverrideChoice {
  if (!Object.prototype.hasOwnProperty.call(overrides, feature)) return 'auto';
  return overrides[feature] ? 'on' : 'off';
}

export default function LLMPanel({ worldId }: LLMPanelProps) {
  const idPrefix = useId();
  const [activeTab, setActiveTab] = useState<LLMPanelTab>('mode');
  const [historyDays, setHistoryDays] = useState<7 | 30>(7);
  const [loaded, setLoaded] = useState<{
    worldId: string | null;
    report: LLMUsageReport | null;
    settingsMeta: LLMSettingsResponse | null;
    error: string | null;
  }>({ worldId: null, report: null, settingsMeta: null, error: null });

  const [mode, setMode] = useState<LLMMode>('off');
  const [budget, setBudget] = useState('');
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const [bigNights, setBigNights] = useState<BigNights>('yours');
  const [saving, setSaving] = useState(false);
  const [saveError, setSaveError] = useState<string | null>(null);
  const [savedNote, setSavedNote] = useState(false);
  const [loadingHistory, setLoadingHistory] = useState(false);

  const [testing, setTesting] = useState(false);
  const [testResult, setTestResult] = useState<LLMTestResult | null>(null);
  const [testError, setTestError] = useState<string | null>(null);

  const inFlight = useRef(false);

  const loading = loaded.worldId !== worldId;
  const report = loaded.worldId === worldId ? loaded.report : null;
  const settingsMeta = loaded.worldId === worldId ? loaded.settingsMeta : null;
  const error = saveError ?? (loaded.worldId === worldId ? loaded.error : null);

  useEffect(() => {
    const controller = new AbortController();
    const usagePromise = api.getLLMUsage(worldId, controller.signal);
    const settingsPromise = api.getLLMSettings(worldId, controller.signal).catch(() => null);

    Promise.all([usagePromise, settingsPromise])
      .then(([nextReport, nextSettings]) => {
        if (controller.signal.aborted) return;
        setLoaded({ worldId, report: nextReport, settingsMeta: nextSettings, error: null });
        setMode(nextReport.settings.mode);
        setBigNights(nextReport.settings.big_nights ?? 'yours');
        setBudget(
          nextReport.settings.daily_budget_usd == null
            ? ''
            : String(nextReport.settings.daily_budget_usd),
        );
        setOverrides({ ...(nextReport.settings.overrides ?? {}) });
        setHistoryDays(7);
        setSaveError(null);
        setSavedNote(false);
        setTestResult(null);
        setTestError(null);
      })
      .catch(err => {
        if (!controller.signal.aborted) {
          setLoaded({
            worldId,
            report: null,
            settingsMeta: null,
            error: `Could not load LLM settings: ${getErrorMessage(err)}`,
          });
        }
      });
    return () => controller.abort();
  }, [worldId]);

  const keyMomentFeatures = useMemo(() => {
    if (Array.isArray(settingsMeta?.key_moment_features) && settingsMeta.key_moment_features.length > 0) {
      return settingsMeta.key_moment_features;
    }
    return DEFAULT_KEY_MOMENT_FEATURES;
  }, [settingsMeta]);

  const fullOnlyFeatures = useMemo(() => {
    if (
      Array.isArray(settingsMeta?.features)
      && settingsMeta.features.length > 0
      && Array.isArray(settingsMeta?.key_moment_features)
    ) {
      const km = new Set(settingsMeta.key_moment_features);
      return settingsMeta.features.filter(f => !km.has(f));
    }
    return DEFAULT_FULL_ONLY_FEATURES;
  }, [settingsMeta]);

  const trimmedBudget = budget.trim();
  const parsedBudget = trimmedBudget === '' ? null : Number(trimmedBudget);
  const most = report?.world_budget_max_usd ?? null;
  const budgetValid = parsedBudget === null
    ? most === null
    : Number.isFinite(parsedBudget) && parsedBudget >= 0 && (most === null || parsedBudget <= most);
  const overridesDirty = report !== null && !overridesEqual(overrides, report.settings.overrides ?? {});
  const dirty = report !== null && (
    mode !== report.settings.mode
    || parsedBudget !== report.settings.daily_budget_usd
    || bigNights !== (report.settings.big_nights ?? 'yours')
    || overridesDirty
  );
  const canSave = report !== null && dirty && budgetValid && !saving;

  const setFeatureOverride = (feature: string, choice: OverrideChoice) => {
    setSavedNote(false);
    setOverrides(prev => {
      const next = { ...prev };
      if (choice === 'auto') {
        delete next[feature];
      } else {
        next[feature] = choice === 'on';
      }
      return next;
    });
  };

  const handleHistoryWindow = async (days: 7 | 30) => {
    if (days === historyDays || loadingHistory) return;
    setHistoryDays(days);
    setLoadingHistory(true);
    try {
      const nextReport = await api.getLLMUsage(worldId, undefined, days === 7 ? undefined : days);
      setLoaded(prev => (prev.worldId === worldId ? { ...prev, report: nextReport, error: null } : prev));
    } catch (err) {
      setSaveError(`Could not load usage history: ${getErrorMessage(err)}`);
    } finally {
      setLoadingHistory(false);
    }
  };

  const handleSave = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!canSave || inFlight.current) return;
    inFlight.current = true;
    setSaving(true);
    setSaveError(null);
    setSavedNote(false);
    try {
      const saveFor = bigNights !== (report.settings.big_nights ?? 'yours') ? { big_nights: bigNights } : {};
      const payload = {
        mode,
        ...(parsedBudget === null
          ? { clear_daily_budget: true }
          : { daily_budget_usd: parsedBudget }),
        ...saveFor,
        ...(overridesDirty ? { overrides } : {}),
      };
      await api.updateLLMSettings(worldId, payload);
      const next = await api.getLLMUsage(worldId, undefined, historyDays === 7 ? undefined : historyDays);
      setLoaded(prev => ({ worldId, report: next, settingsMeta: prev.settingsMeta, error: null }));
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

  const handleTestConnection = async () => {
    if (testing) return;
    setTesting(true);
    setTestError(null);
    try {
      const result = await api.testLLMConnection(worldId);
      setTestResult(result);
    } catch (err) {
      setTestError(`Connection test failed: ${getErrorMessage(err)}`);
    } finally {
      setTesting(false);
    }
  };

  const refusedCalls = report?.today.refused_calls ?? 0;

  const featureBreakdown = useMemo(() => {
    if (!report) return [];
    return Object.entries(report.today.by_feature ?? {}).sort((a, b) => {
      if (b[1].cost_usd !== a[1].cost_usd) return b[1].cost_usd - a[1].cost_usd;
      return a[0].localeCompare(b[0]);
    });
  }, [report]);

  const renderFeatureRow = (feature: string) => {
    const choice = overrideState(overrides, feature);
    const featureCost = report?.today.by_feature?.[feature]?.cost_usd ?? 0;
    const label = formatFeatureLabel(feature);
    return (
      <div key={feature} className="flex items-center justify-between gap-2 py-2">
        <span className="text-xs text-gray-200 truncate">{label}</span>
        <div className="flex items-center gap-2 shrink-0">
          <span className="text-[11px] text-gray-500 tabular-nums w-12 text-right">
            {formatUsd(featureCost)}
          </span>
          <div
            className="inline-flex border border-line bg-inset"
            role="group"
            aria-label={`${label} override`}
          >
            {(['off', 'auto', 'on'] as const).map((opt, idx) => {
              const active = choice === opt;
              return (
                <button
                  key={opt}
                  type="button"
                  aria-pressed={active}
                  onClick={() => setFeatureOverride(feature, opt)}
                  className={[
                    'px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider transition-colors',
                    idx > 0 ? 'border-l border-line' : '',
                    active
                      ? 'bg-amber-600 text-white'
                      : 'text-gray-400 hover:text-gray-200',
                  ].join(' ')}
                >
                  {opt}
                </button>
              );
            })}
          </div>
        </div>
      </div>
    );
  };

  return (
    <section
      aria-label="AI Storytelling"
      className="bg-panel border border-line flex flex-col"
    >
      {/* Header */}
      <div className="flex items-baseline justify-between gap-2 px-4 pt-4 pb-3">
        <h2 className="text-lg uppercase text-gray-100 leading-none">AI Storytelling</h2>
        {report && (
          <span
            data-testid="llm-spend-today"
            className="text-xs font-semibold tabular-nums text-gray-300"
          >
            {formatUsd(report.today.cost_usd)} today
            {report.today.budget_usd != null && ` of ${formatUsd(report.today.budget_usd)}`}
          </span>
        )}
      </div>

      {/* Horizontal Square Tabs */}
      {report && (
        <div
          role="tablist"
          aria-label="AI Storytelling views"
          className="grid grid-cols-4 border-b border-line px-4 gap-1"
        >
          {TABS.map(tab => {
            const selected = activeTab === tab.key;
            return (
              <button
                key={tab.key}
                type="button"
                role="tab"
                id={`${idPrefix}-tab-${tab.key}`}
                aria-selected={selected}
                aria-controls={`${idPrefix}-panel-${tab.key}`}
                onClick={() => setActiveTab(tab.key)}
                className={[
                  'pb-2 text-[11px] font-semibold uppercase tracking-wider text-center transition-colors',
                  selected
                    ? 'border-b-2 border-amber-600 text-gray-100'
                    : 'text-gray-400 hover:text-gray-200',
                ].join(' ')}
              >
                {tab.label}
              </button>
            );
          })}
        </div>
      )}

      <div className="p-4">
        {error && (
          <div role="alert" className="mb-3 p-2 bg-red-900/20 border border-red-800/50 text-xs text-red-400">
            {error}
          </div>
        )}

        {loading ? (
          <p className="text-xs text-gray-500">Loading LLM settings...</p>
        ) : report && (
          <>
            {/* Mode & Features share the settings form */}
            {(activeTab === 'mode' || activeTab === 'features') && (
              <form onSubmit={handleSave} className="space-y-3">
                {/* Status Bar */}
                <div className="flex items-center justify-between gap-2 bg-inset border border-line px-3 py-2">
                  <p role="status" className="text-xs text-gray-300">
                    {llmStatusLine(report)}
                  </p>
                  {activeTab === 'features' && (
                    <button
                      type="button"
                      onClick={() => {
                        setActiveTab('provider');
                        void handleTestConnection();
                      }}
                      className="shrink-0 bg-panel border border-line px-2 py-1 text-[10px] font-semibold uppercase tracking-wider text-gray-200 hover:border-amber-500 transition-colors"
                    >
                      Test connection
                    </button>
                  )}
                </div>

                {(report.today.unpriced_calls ?? 0) > 0 && (
                  <p data-testid="llm-price-unknown" className="text-xs text-amber-400">
                    Price unknown for {(report.today.unpriced_models ?? []).join(', ') || 'this model'}.
                    {' '}Those calls are counted at the highest known rate, so the spend shown may be too high.
                  </p>
                )}

                {activeTab === 'mode' && (
                  <div
                    role="tabpanel"
                    id={`${idPrefix}-panel-mode`}
                    aria-labelledby={`${idPrefix}-tab-mode`}
                    className="space-y-3"
                  >
                    <fieldset className="space-y-1.5">
                      <legend className="sr-only">LLM mode</legend>
                      {LLM_MODES.map(m => (
                        <label key={m} className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                          <input
                            type="radio"
                            name={`llm-mode-${worldId}`}
                            value={m}
                            checked={mode === m}
                            onChange={() => { setMode(m); setSavedNote(false); }}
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
                        className="w-full bg-inset border border-line px-2.5 py-1.5 text-sm text-gray-200 placeholder-gray-500 tabular-nums focus:border-amber-500 focus:outline-none"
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
                          className="w-full bg-inset border border-line px-2.5 py-1.5 text-sm text-gray-200 focus:border-amber-500 focus:outline-none"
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
                  </div>
                )}

                {activeTab === 'features' && (
                  <div
                    role="tabpanel"
                    id={`${idPrefix}-panel-features`}
                    aria-labelledby={`${idPrefix}-tab-features`}
                    className="space-y-4 max-h-96 overflow-y-auto pr-1"
                  >
                    <div>
                      <div className="flex items-center justify-between pb-1.5 border-b border-line">
                        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                          Key Moments ({keyMomentFeatures.length})
                        </h3>
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500">
                          Today
                        </span>
                      </div>
                      <div className="divide-y divide-line">
                        {keyMomentFeatures.map(renderFeatureRow)}
                      </div>
                    </div>

                    <div>
                      <div className="flex items-center justify-between pb-1.5 border-b border-line">
                        <h3 className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                          Full Only ({fullOnlyFeatures.length})
                        </h3>
                        <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500">
                          Today
                        </span>
                      </div>
                      <div className="divide-y divide-line">
                        {fullOnlyFeatures.map(renderFeatureRow)}
                      </div>
                    </div>
                  </div>
                )}

                {/* Footer summary & Save */}
                <div className="pt-2 border-t border-line space-y-2.5">
                  <div className="flex items-center justify-between text-xs text-gray-500 tabular-nums">
                    <span>
                      {report.today.calls} LLM {report.today.calls === 1 ? 'call' : 'calls'} today
                    </span>
                    <span className={refusedCalls > 0 ? 'text-amber-400' : 'text-gray-500'}>
                      {refusedCalls} refused
                    </span>
                  </div>

                  {report.settings.mode !== 'off' && (
                    <SpendForecastLine
                      worldId={worldId}
                      refreshKey={`${report.settings.mode}:${report.settings.daily_budget_usd}:${report.today.cost_usd}`}
                    />
                  )}

                  <button
                    type="submit"
                    disabled={!canSave}
                    className="w-full px-3 py-2 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-800 disabled:text-gray-500 text-white text-xs font-semibold uppercase tracking-wider transition"
                  >
                    {saving ? 'Saving...' : 'Save'}
                  </button>
                  {savedNote && !dirty && <p className="text-xs text-green-400">Saved.</p>}
                </div>
              </form>
            )}

            {/* Spend Tab */}
            {activeTab === 'spend' && (
              <div
                role="tabpanel"
                id={`${idPrefix}-panel-spend`}
                aria-labelledby={`${idPrefix}-tab-spend`}
                className="space-y-4"
              >
                <div className="grid grid-cols-2 gap-2 bg-inset border border-line p-3 text-xs">
                  <div>
                    <span className="block text-[10px] uppercase tracking-wider text-gray-500">Spent today</span>
                    <span className="font-semibold text-gray-100 tabular-nums">{formatUsd(report.today.cost_usd)}</span>
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase tracking-wider text-gray-500">Remaining</span>
                    <span className="font-semibold text-gray-100 tabular-nums">
                      {report.today.remaining_usd != null ? formatUsd(report.today.remaining_usd) : 'No cap'}
                    </span>
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase tracking-wider text-gray-500">Calls today</span>
                    <span className="font-semibold text-gray-100 tabular-nums">{report.today.calls}</span>
                  </div>
                  <div>
                    <span className="block text-[10px] uppercase tracking-wider text-gray-500">Refused calls</span>
                    <span
                      data-testid="llm-refused-calls"
                      className={`font-semibold tabular-nums ${refusedCalls > 0 ? 'text-amber-400' : 'text-gray-100'}`}
                    >
                      {refusedCalls}
                    </span>
                  </div>
                </div>

                {/* Today by feature */}
                <div>
                  <h3 className="text-[11px] font-semibold uppercase tracking-wider text-gray-400 pb-1.5 border-b border-line">
                    Today by feature
                  </h3>
                  {featureBreakdown.length === 0 ? (
                    <p className="text-xs text-gray-500 py-2">No AI calls recorded today.</p>
                  ) : (
                    <table className="w-full text-xs mt-1">
                      <thead>
                        <tr className="text-[10px] uppercase tracking-wider text-gray-500 border-b border-line">
                          <th className="py-1 text-left font-semibold">Feature</th>
                          <th className="py-1 text-right font-semibold">Calls</th>
                          <th className="py-1 text-right font-semibold">Cost</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-line">
                        {featureBreakdown.map(([feature, stats]) => (
                          <tr key={feature}>
                            <td className="py-1.5 text-gray-200">{formatFeatureLabel(feature)}</td>
                            <td className="py-1.5 text-right text-gray-400 tabular-nums">{stats.calls}</td>
                            <td className="py-1.5 text-right text-gray-200 tabular-nums">{formatUsd(stats.cost_usd)}</td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  )}
                </div>

                {/* History table */}
                <div>
                  <div className="flex items-center justify-between pb-1.5 border-b border-line">
                    <h3 className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                      Spend history
                    </h3>
                    <div className="inline-flex border border-line bg-inset" role="group" aria-label="History window">
                      {([7, 30] as const).map((days, idx) => (
                        <button
                          key={days}
                          type="button"
                          aria-pressed={historyDays === days}
                          disabled={loadingHistory}
                          onClick={() => void handleHistoryWindow(days)}
                          className={[
                            'px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider transition-colors',
                            idx > 0 ? 'border-l border-line' : '',
                            historyDays === days
                              ? 'bg-amber-600 text-white'
                              : 'text-gray-400 hover:text-gray-200',
                          ].join(' ')}
                        >
                          {days}d
                        </button>
                      ))}
                    </div>
                  </div>

                  {loadingHistory ? (
                    <p className="text-xs text-gray-500 py-2">Loading history...</p>
                  ) : report.history.length === 0 ? (
                    <p className="text-xs text-gray-500 py-2">No usage history yet.</p>
                  ) : (
                    <div className="max-h-56 overflow-y-auto">
                      <table className="w-full text-xs mt-1">
                        <thead>
                          <tr className="text-[10px] uppercase tracking-wider text-gray-500 border-b border-line">
                            <th className="py-1 text-left font-semibold">Date</th>
                            <th className="py-1 text-right font-semibold">Calls</th>
                            <th className="py-1 text-right font-semibold">Refused</th>
                            <th className="py-1 text-right font-semibold">Cost</th>
                          </tr>
                        </thead>
                        <tbody className="divide-y divide-line">
                          {report.history.map(day => (
                            <tr key={day.date}>
                              <td className="py-1.5 text-gray-300 tabular-nums">{day.date}</td>
                              <td className="py-1.5 text-right text-gray-400 tabular-nums">{day.calls}</td>
                              <td className="py-1.5 text-right text-gray-400 tabular-nums">{day.refused_calls ?? 0}</td>
                              <td className="py-1.5 text-right text-gray-200 tabular-nums">{formatUsd(day.cost_usd)}</td>
                            </tr>
                          ))}
                        </tbody>
                      </table>
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* Provider Tab */}
            {activeTab === 'provider' && (
              <div
                role="tabpanel"
                id={`${idPrefix}-panel-provider`}
                aria-labelledby={`${idPrefix}-tab-provider`}
                className="space-y-3"
              >
                <div className="bg-inset border border-line p-3 space-y-1.5 text-xs">
                  <div className="flex items-center justify-between">
                    <span className="text-gray-400">Server AI ceiling</span>
                    <span className={report.server_enabled ? 'text-green-400 font-semibold' : 'text-gray-400'}>
                      {report.server_enabled ? 'Enabled' : 'Disabled'}
                    </span>
                  </div>
                  <div className="flex items-center justify-between">
                    <span className="text-gray-400">Active provider</span>
                    <span className="text-gray-200 font-semibold">
                      {report.provider.available
                        ? formatProviderName(report.provider.provider)
                        : 'Unavailable'}
                    </span>
                  </div>
                  <p className="text-[11px] text-gray-500 pt-1">
                    API keys stay server-side. Connection checks verify provider reachability without spending tokens.
                  </p>
                </div>

                <button
                  type="button"
                  disabled={testing}
                  onClick={() => void handleTestConnection()}
                  className="w-full px-3 py-2 bg-inset border border-line hover:border-amber-500 disabled:opacity-50 text-gray-100 text-xs font-semibold uppercase tracking-wider transition"
                >
                  {testing ? 'Testing connection...' : 'Test connection'}
                </button>

                {testError && (
                  <div role="alert" className="p-2 bg-red-900/20 border border-red-800/50 text-xs text-red-400">
                    {testError}
                  </div>
                )}

                {testResult && (
                  <div className="space-y-2" data-testid="llm-test-results">
                    <div
                      role="status"
                      className={[
                        'px-3 py-2 border text-xs',
                        testResult.ok
                          ? 'border-green-800/60 bg-green-950/30 text-green-300'
                          : 'border-amber-800/60 bg-amber-950/30 text-amber-300',
                      ].join(' ')}
                    >
                      {testResult.ok
                        ? `Connected via ${formatProviderName(testResult.active_provider)}.`
                        : 'No reachable LLM provider found.'}
                    </div>

                    <ul className="divide-y divide-line border border-line bg-inset">
                      {testResult.providers.map(p => (
                        <li key={p.provider} className="px-3 py-2 text-xs space-y-0.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-gray-200">
                              {formatProviderName(p.provider)}
                              {p.model && <span className="ml-1.5 font-normal text-gray-500">{p.model}</span>}
                            </span>
                            <span
                              className={[
                                'text-[10px] font-semibold uppercase tracking-wider px-1.5 py-0.5 border',
                                p.reachable
                                  ? 'border-green-800/70 text-green-300'
                                  : p.configured
                                    ? 'border-red-800/70 text-red-300'
                                    : 'border-line text-gray-500',
                              ].join(' ')}
                            >
                              {p.reachable ? 'Reachable' : p.configured ? 'Unreachable' : 'Not configured'}
                            </span>
                          </div>
                          <div className="flex items-center justify-between gap-2 text-[11px] text-gray-500">
                            <span className="truncate">{p.detail ?? (p.reachable ? 'OK' : '')}</span>
                            {p.latency_ms != null && (
                              <span className="shrink-0 tabular-nums">{p.latency_ms} ms</span>
                            )}
                          </div>
                        </li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}
          </>
        )}
      </div>
    </section>
  );
}
