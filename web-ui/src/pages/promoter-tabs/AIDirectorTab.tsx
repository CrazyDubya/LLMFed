import { useEffect, useMemo, useState } from 'react';
import {
  api,
  type CommentaryBoothResponse,
  type CommentaryBoothTeam,
  type LLMAccessMode,
  type LLMMode,
  type LLMProviderTestResponse,
  type LLMSettingsResponse,
  type LLMSettingsUpdate,
  type LLMUsageReport,
  type WrestlerCreativeDirection,
} from '../../api/client';
import { getErrorMessage } from '../../utils/errors';
import {
  LLM_ALL_FEATURES,
  LLM_MODES,
  LLM_MODE_LABELS,
  featureLabel,
  formatUsd,
} from '../../utils/llm';
import ProvenanceBadge from '../../components/ProvenanceBadge';

export interface RosterEntry {
  id: string;
  name: string;
  popularity: number;
  alignment: string;
}

interface Props {
  worldId: string;
  federationId: string | null;
  roster: RosterEntry[];
}

type StudioSubtab = 'voice' | 'backstory' | 'memories' | 'booth' | 'features';

const FALLBACK_VOCABS = ['elaborate', 'streetwise', 'terse', 'theatrical', 'blue-collar', 'academic'];
const FALLBACK_CADENCES = ['slow burn', 'rapid fire', 'measured', 'staccato', 'booming'];
const FALLBACK_TEMPOS = ['methodical', 'escalating', 'explosive', 'conversational'];
const FALLBACK_PATTERNS = [
  'Third person',
  'Whispering',
  'Short sentences',
  'Rhetorical questions',
  'Crowd callouts',
  'Sarcastic applause',
];

const DEFAULT_PROVIDER_MODELS: Record<string, string[]> = {
  anthropic: ['claude-sonnet-4-20250514', 'claude-opus-4-20250514', 'claude-3-5-haiku-latest'],
  openai: ['gpt-4o-mini', 'gpt-4o', 'gpt-4.1-mini'],
  gemini: ['gemini-2.0-flash', 'gemini-2.5-pro', 'gemini-1.5-pro'],
  ollama: ['llama3.2:latest', 'qwen2.5:14b', 'mistral:latest'],
};

const PROVIDER_LABELS: Record<string, string> = {
  anthropic: 'Anthropic',
  openai: 'OpenAI',
  gemini: 'Google Gemini',
  ollama: 'Local (Ollama)',
};

const DEFAULT_BOOTH: CommentaryBoothTeam = {
  pbp: { name: 'Vince Mercer', style: 'traditional', bio: '' },
  color: { name: 'Rex Sterling', style: 'analytical', lean: 'heel', bio: '' },
};

export default function AIDirectorTab({ worldId, federationId, roster }: Props) {
  // Provider & budget state
  const [settingsResp, setSettingsResp] = useState<LLMSettingsResponse | null>(null);
  const [usage, setUsage] = useState<LLMUsageReport | null>(null);
  const [usageWindow, setUsageWindow] = useState<7 | 30>(7);
  const [loadingProvider, setLoadingProvider] = useState(true);
  const [providerError, setProviderError] = useState<string | null>(null);
  const [providerNotice, setProviderNotice] = useState<string | null>(null);

  const [accessMode, setAccessMode] = useState<LLMAccessMode>('server_default');
  const [subscriptionTier, setSubscriptionTier] = useState<string>('pro');
  const [provider, setProvider] = useState<string>('anthropic');
  const [model, setModel] = useState<string>('claude-sonnet-4-20250514');
  const [apiBase, setApiBase] = useState<string>('');
  const [replacingKey, setReplacingKey] = useState<boolean>(false);
  const [apiKeyInput, setApiKeyInput] = useState<string>('');
  const [mode, setMode] = useState<LLMMode>('key_moments');
  const [dailyBudget, setDailyBudget] = useState<string>('2.50');
  const [overrides, setOverrides] = useState<Record<string, boolean>>({});
  const [overridesDirty, setOverridesDirty] = useState(false);

  const [savingProvider, setSavingProvider] = useState(false);
  const [testingConn, setTestingConn] = useState(false);
  const [testResult, setTestResult] = useState<LLMProviderTestResponse | null>(null);

  // Creative direction state
  const [subtab, setSubtab] = useState<StudioSubtab>('voice');
  const [selectedWrestlerId, setSelectedWrestlerId] = useState<string>(roster[0]?.id ?? '');
  const [direction, setDirection] = useState<WrestlerCreativeDirection | null>(null);
  const [loadingDirection, setLoadingDirection] = useState(false);
  const [directionError, setDirectionError] = useState<string | null>(null);
  const [directionNotice, setDirectionNotice] = useState<string | null>(null);
  const [savingDirection, setSavingDirection] = useState(false);

  // Voice form state
  const [vocabulary, setVocabulary] = useState('elaborate');
  const [cadence, setCadence] = useState('slow burn');
  const [promoTempo, setPromoTempo] = useState('methodical');
  const [speechPatterns, setSpeechPatterns] = useState<string[]>([]);
  const [catchphrases, setCatchphrases] = useState<string[]>([]);
  const [newCatchphrase, setNewCatchphrase] = useState('');

  // Backstory form state
  const [motivation, setMotivation] = useState('');
  const [preCareer, setPreCareer] = useState('');
  const [familySituation, setFamilySituation] = useState('');
  const [originStory, setOriginStory] = useState('');

  // Memories form state
  const [editingMemoryId, setEditingMemoryId] = useState<string | null>(null);
  const [editingMemoryText, setEditingMemoryText] = useState('');
  const [newMemoryPeriodStart, setNewMemoryPeriodStart] = useState('2026-01-01');
  const [newMemoryPeriodEnd, setNewMemoryPeriodEnd] = useState('2026-01-31');
  const [newMemoryTier, setNewMemoryTier] = useState<number>(2);
  const [newMemoryText, setNewMemoryText] = useState('');

  // Commentary booth state
  const [booth, setBooth] = useState<CommentaryBoothResponse | null>(null);
  const [boothTeam, setBoothTeam] = useState<CommentaryBoothTeam>(DEFAULT_BOOTH);
  const [loadingBooth, setLoadingBooth] = useState(false);

  // Effective selected wrestler (falls back to first roster entry without triggering effect setState)
  const effectiveWrestlerId = selectedWrestlerId || roster[0]?.id || '';

  // Load provider settings and usage
  useEffect(() => {
    const controller = new AbortController();
    Promise.all([
      api.getLLMSettings(worldId, controller.signal),
      api.getLLMUsage(worldId, controller.signal, usageWindow),
    ])
      .then(([s, u]) => {
        setSettingsResp(s);
        setUsage(u);
        setProviderError(null);
        const pc = s.provider_config;
        if (pc) {
          setAccessMode(pc.access_mode || 'server_default');
          if (pc.subscription_tier) setSubscriptionTier(pc.subscription_tier);
          if (pc.provider) setProvider(pc.provider);
          if (pc.model) setModel(pc.model);
          setApiBase(pc.api_base ?? '');
          setReplacingKey(pc.access_mode === 'byok' && !pc.has_api_key && pc.provider !== 'ollama');
          if (pc.last_test_ok != null) {
            setTestResult({
              ok: pc.last_test_ok,
              access_mode: pc.access_mode,
              provider: pc.provider,
              model: pc.model,
              latency_ms: pc.last_test_latency_ms ?? 0,
              detail: pc.last_test_ok
                ? `Connected in ${pc.last_test_latency_ms ?? 0} ms`
                : (pc.last_test_error ?? 'Connection check failed.'),
            });
          }
        }
        setMode(s.settings.mode);
        setDailyBudget(s.settings.daily_budget_usd != null ? s.settings.daily_budget_usd.toFixed(2) : '');
        setOverrides(s.settings.overrides ?? {});
        setOverridesDirty(false);
        setLoadingProvider(false);
      })
      .catch(err => {
        if (controller.signal.aborted) return;
        setProviderError(getErrorMessage(err));
        setLoadingProvider(false);
      });
    return () => controller.abort();
  }, [worldId, usageWindow]);

  // Load wrestler creative direction when effectiveWrestlerId changes
  useEffect(() => {
    if (!effectiveWrestlerId) return;
    const controller = new AbortController();
    api.getWrestlerCreativeDirection(worldId, effectiveWrestlerId, controller.signal)
      .then(data => {
        setDirection(data);
        setDirectionError(null);
        const vs = data.voice_style;
        setVocabulary(vs.vocabulary || 'elaborate');
        setCadence(vs.cadence || 'slow burn');
        setPromoTempo(vs.promo_tempo || 'methodical');
        setSpeechPatterns(Array.isArray(vs.speech_patterns) ? vs.speech_patterns : []);
        setCatchphrases(Array.isArray(vs.catchphrases) ? vs.catchphrases : []);
        setMotivation(data.backstory?.wrestling_motivation || '');
        setPreCareer(data.backstory?.pre_wrestling_career || '');
        setFamilySituation(data.backstory?.family_situation || '');
        setOriginStory(data.backstory?.origin_story || '');
        setLoadingDirection(false);
      })
      .catch(err => {
        if (controller.signal.aborted) return;
        setDirectionError(getErrorMessage(err));
        setLoadingDirection(false);
      });
    return () => controller.abort();
  }, [worldId, effectiveWrestlerId]);

  // Load commentary booth when federationId is available and booth tab is active
  useEffect(() => {
    if (!federationId || subtab !== 'booth') return;
    const controller = new AbortController();
    api.getCommentaryBooth(federationId, controller.signal)
      .then(data => {
        setBooth(data);
        setBoothTeam(data.commentary_team);
        setDirectionError(null);
        setLoadingBooth(false);
      })
      .catch(err => {
        if (controller.signal.aborted) return;
        setDirectionError(getErrorMessage(err));
        setLoadingBooth(false);
      });
    return () => controller.abort();
  }, [federationId, subtab]);

  const availableModels = useMemo(() => {
    const fromBackend = settingsResp?.available_providers?.find(p => p.id === provider)?.models;
    const base = fromBackend && fromBackend.length > 0 ? fromBackend : (DEFAULT_PROVIDER_MODELS[provider] ?? []);
    if (model && !base.includes(model)) return [model, ...base];
    return base;
  }, [settingsResp, provider, model]);

  const vocabOptions = useMemo(() => {
    const opts = direction?.options?.vocabularies?.length ? direction.options.vocabularies : FALLBACK_VOCABS;
    return vocabulary && !opts.includes(vocabulary) ? [vocabulary, ...opts] : opts;
  }, [direction, vocabulary]);

  const cadenceOptions = useMemo(() => {
    const opts = direction?.options?.cadences?.length ? direction.options.cadences : FALLBACK_CADENCES;
    return cadence && !opts.includes(cadence) ? [cadence, ...opts] : opts;
  }, [direction, cadence]);

  const tempoOptions = useMemo(() => {
    const opts = direction?.options?.promo_tempos?.length ? direction.options.promo_tempos : FALLBACK_TEMPOS;
    return promoTempo && !opts.includes(promoTempo) ? [promoTempo, ...opts] : opts;
  }, [direction, promoTempo]);

  const patternOptions = useMemo(() => {
    const opts = direction?.options?.speech_patterns?.length ? direction.options.speech_patterns : FALLBACK_PATTERNS;
    return opts;
  }, [direction]);

  const selectedWrestler = useMemo(
    () => roster.find(r => r.id === effectiveWrestlerId) ?? null,
    [roster, effectiveWrestlerId],
  );

  const handleProviderChange = (nextProvider: string) => {
    setProvider(nextProvider);
    const models = settingsResp?.available_providers?.find(p => p.id === nextProvider)?.models
      ?? DEFAULT_PROVIDER_MODELS[nextProvider]
      ?? [];
    if (models.length > 0) setModel(models[0]);
    if (nextProvider === 'ollama') {
      setReplacingKey(false);
      if (!apiBase) setApiBase('http://localhost:11434');
    } else if (!settingsResp?.provider_config?.has_api_key) {
      setReplacingKey(true);
    }
  };

  const handleSaveProvider = async () => {
    setSavingProvider(true);
    setProviderError(null);
    setProviderNotice(null);
    try {
      const providerPayload: Parameters<typeof api.updateLLMProvider>[1] = {
        access_mode: accessMode,
      };
      if (accessMode === 'managed') {
        providerPayload.subscription_tier = subscriptionTier;
      } else if (accessMode === 'byok') {
        providerPayload.provider = provider;
        providerPayload.model = model.trim() || undefined;
        if (apiBase.trim()) providerPayload.api_base = apiBase.trim();
        if (replacingKey && apiKeyInput.trim()) {
          providerPayload.api_key = apiKeyInput.trim();
        }
      }
      await api.updateLLMProvider(worldId, providerPayload);

      const trimmedBudget = dailyBudget.trim();
      const settingsPayload: LLMSettingsUpdate = { mode };
      if (trimmedBudget === '') {
        settingsPayload.clear_daily_budget = true;
      } else {
        const parsedBudget = Number(trimmedBudget);
        if (!Number.isFinite(parsedBudget) || parsedBudget < 0) {
          throw new Error('Daily budget must be a non-negative USD number.');
        }
        settingsPayload.daily_budget_usd = parsedBudget;
      }
      if (overridesDirty) {
        settingsPayload.overrides = overrides;
      }
      await api.updateLLMSettings(worldId, settingsPayload);
      const [freshSettings, freshUsage] = await Promise.all([
        api.getLLMSettings(worldId),
        api.getLLMUsage(worldId, undefined, usageWindow),
      ]);
      setSettingsResp(freshSettings);
      setUsage(freshUsage);
      setApiKeyInput('');
      setReplacingKey(false);
      setOverridesDirty(false);
      setProviderNotice('Provider & budget settings saved.');
    } catch (err) {
      setProviderError(getErrorMessage(err));
    } finally {
      setSavingProvider(false);
    }
  };

  const handleTestConnection = async () => {
    setTestingConn(true);
    setProviderError(null);
    setTestResult(null);
    try {
      const payload: Parameters<typeof api.testLLMProvider>[1] = {
        access_mode: accessMode,
      };
      if (accessMode === 'managed') {
        payload.subscription_tier = subscriptionTier;
      } else if (accessMode === 'byok') {
        payload.provider = provider;
        payload.model = model.trim() || undefined;
        if (apiBase.trim()) payload.api_base = apiBase.trim();
        if (replacingKey && apiKeyInput.trim()) {
          payload.api_key = apiKeyInput.trim();
        }
      }
      const res = await api.testLLMProvider(worldId, payload);
      setTestResult(res);
    } catch (err) {
      setTestResult({
        ok: false,
        access_mode: accessMode,
        provider,
        model,
        latency_ms: 0,
        detail: getErrorMessage(err),
      });
    } finally {
      setTestingConn(false);
    }
  };

  const toggleSpeechPattern = (pattern: string) => {
    setSpeechPatterns(prev =>
      prev.includes(pattern) ? prev.filter(p => p !== pattern) : [...prev, pattern],
    );
  };

  const handleAddCatchphrase = () => {
    const trimmed = newCatchphrase.trim();
    if (!trimmed) return;
    setCatchphrases(prev => [...prev, trimmed]);
    setNewCatchphrase('');
  };

  const handleSaveVoice = async () => {
    if (!effectiveWrestlerId) return;
    setSavingDirection(true);
    setDirectionError(null);
    setDirectionNotice(null);
    try {
      const updated = await api.updateWrestlerVoiceStyle(worldId, effectiveWrestlerId, {
        vocabulary,
        cadence,
        promo_tempo: promoTempo,
        speech_patterns: speechPatterns,
        catchphrases: catchphrases.map(c => c.trim()).filter(Boolean),
      });
      setDirection(updated);
      setDirectionNotice('Character voice direction saved.');
    } catch (err) {
      setDirectionError(getErrorMessage(err));
    } finally {
      setSavingDirection(false);
    }
  };

  const handleSaveBackstory = async () => {
    if (!effectiveWrestlerId) return;
    setSavingDirection(true);
    setDirectionError(null);
    setDirectionNotice(null);
    try {
      const updated = await api.updateWrestlerBackstory(worldId, effectiveWrestlerId, {
        wrestling_motivation: motivation,
        pre_wrestling_career: preCareer,
        family_situation: familySituation,
        origin_story: originStory,
      });
      setDirection(updated);
      setDirectionNotice('Wrestler backstory saved.');
    } catch (err) {
      setDirectionError(getErrorMessage(err));
    } finally {
      setSavingDirection(false);
    }
  };

  const handleSaveMemoryEdit = async (memoryId: string) => {
    if (!effectiveWrestlerId) return;
    setSavingDirection(true);
    setDirectionError(null);
    setDirectionNotice(null);
    try {
      const updated = await api.updateWrestlerMemory(worldId, effectiveWrestlerId, memoryId, editingMemoryText);
      setDirection(updated);
      setEditingMemoryId(null);
      setDirectionNotice('Memory updated.');
    } catch (err) {
      setDirectionError(getErrorMessage(err));
    } finally {
      setSavingDirection(false);
    }
  };

  const handleCreateMemory = async () => {
    if (!effectiveWrestlerId || !newMemoryText.trim()) return;
    setSavingDirection(true);
    setDirectionError(null);
    setDirectionNotice(null);
    try {
      const updated = await api.createWrestlerMemory(worldId, effectiveWrestlerId, {
        tier: newMemoryTier,
        period_start: newMemoryPeriodStart || '2026-01-01',
        period_end: newMemoryPeriodEnd || newMemoryPeriodStart || '2026-01-31',
        summary: newMemoryText.trim(),
      });
      setDirection(updated);
      setNewMemoryText('');
      setDirectionNotice('Memory added to character history.');
    } catch (err) {
      setDirectionError(getErrorMessage(err));
    } finally {
      setSavingDirection(false);
    }
  };

  const handleSaveBooth = async () => {
    if (!federationId) return;
    setSavingDirection(true);
    setDirectionError(null);
    setDirectionNotice(null);
    try {
      const updated = await api.updateCommentaryBooth(federationId, boothTeam);
      setBooth(updated);
      setBoothTeam(updated.commentary_team);
      setDirectionNotice('Commentary booth saved.');
    } catch (err) {
      setDirectionError(getErrorMessage(err));
    } finally {
      setSavingDirection(false);
    }
  };

  const spendRows = useMemo(() => {
    if (!usage) return [];
    return Object.entries(usage.today.by_feature ?? {})
      .map(([feature, stat]) => ({ feature, cost: stat.cost_usd, calls: stat.calls }))
      .sort((a, b) => b.cost - a.cost);
  }, [usage]);

  const totalWindowSpend = useMemo(() => {
    if (!usage) return 0;
    return usage.history.reduce((sum, day) => sum + day.cost_usd, 0);
  }, [usage]);

  const activePrompt = subtab === 'booth'
    ? (booth?.assembled_prompt ?? 'Select Commentary Booth to inspect the live announcer prompt.')
    : (direction?.assembled_prompt ?? 'Select a wrestler to inspect their live compiled system prompt.');

  const activeTokens = subtab === 'booth'
    ? (booth?.estimated_tokens ?? 0)
    : (direction?.estimated_tokens ?? 0);

  const isLiveAI = Boolean(usage?.provider.available && mode !== 'off');

  const sampleOutputLine = useMemo(() => {
    if (subtab === 'booth') {
      const pbp = boothTeam.pbp.name || 'Play-by-Play';
      const color = boothTeam.color.name || 'Color';
      return `${pbp}: "What an exchange right here in the center of the ring!" — ${color}: "Keep your eyes on the challenger—that's the look of someone who refuses to stay down."`;
    }
    const name = direction?.wrestler.name || selectedWrestler?.name || 'The Champion';
    const phrase = catchphrases[0] ? ` "${catchphrases[0]}."` : '';
    const whisperHint = speechPatterns.some(p => p.toLowerCase().includes('whisper'))
      ? '(leans into the mic, voice dropping low) '
      : '';
    const thirdPerson = speechPatterns.some(p => p.toLowerCase().includes('third'))
      ? `${name} does not chase applause—${name} collects gold.`
      : `I don't chase applause—I collect gold.`;
    return `${whisperHint}They mistake patience for mercy. ${thirdPerson}${phrase}`;
  }, [subtab, boothTeam, direction?.wrestler.name, selectedWrestler?.name, catchphrases, speechPatterns]);

  return (
    <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start pb-8" data-testid="ai-director-studio">
      {/* LEFT COLUMN: Provider & Budget Rail (3 cols) */}
      <aside className="lg:col-span-3 bg-panel border border-gray-800 rounded-lg p-4 flex flex-col gap-4">
        <div className="border-b border-gray-800 pb-3">
          <h2 className="text-sm font-bold uppercase tracking-wider text-gray-100">WORLD AI PROVIDER</h2>
          <p className="text-xs text-gray-400 mt-0.5">Managed tier or BYOK &amp; daily spend cap</p>
        </div>

        {loadingProvider ? (
          <p className="text-xs text-gray-500">Loading provider settings…</p>
        ) : (
          <div className="flex flex-col gap-3">
            {/* Access Mode Switcher */}
            <div>
              <span className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1.5">
                Access Mode
              </span>
              <div className="grid grid-cols-3 gap-1 bg-surface border border-gray-800 p-1 rounded">
                {([
                  { id: 'managed', label: 'Managed' },
                  { id: 'byok', label: 'BYOK' },
                  { id: 'server_default', label: 'Default' },
                ] as const).map(opt => (
                  <button
                    key={opt.id}
                    type="button"
                    onClick={() => {
                      setAccessMode(opt.id);
                      setTestResult(null);
                    }}
                    className={`px-2 py-1 text-[11px] font-semibold uppercase rounded transition ${
                      accessMode === opt.id
                        ? 'bg-amber-600 text-gray-950'
                        : 'text-gray-400 hover:text-gray-200'
                    }`}
                  >
                    {opt.label}
                  </button>
                ))}
              </div>
            </div>

            {/* Managed Subscription Tier Picker */}
            {accessMode === 'managed' && (
              <div className="space-y-2" data-testid="managed-tiers-section">
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                  Subscription Tier
                </span>
                <div className="space-y-1.5">
                  {(settingsResp?.subscription_tiers ?? []).map(tier => {
                    const active = subscriptionTier === tier.id;
                    return (
                      <button
                        key={tier.id}
                        type="button"
                        onClick={() => {
                          setSubscriptionTier(tier.id);
                          setDailyBudget(tier.recommended_daily_budget_usd.toFixed(2));
                        }}
                        className={`w-full text-left p-2.5 rounded border transition ${
                          active
                            ? 'bg-amber-950/30 border-amber-500 text-gray-100'
                            : 'bg-surface border-gray-800 text-gray-300 hover:border-gray-700'
                        }`}
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="text-xs font-semibold text-gray-100">{tier.label}</span>
                          <span className="text-[10px] font-semibold uppercase text-amber-400 shrink-0">
                            {tier.badge}
                          </span>
                        </div>
                        <p className="text-[11px] text-gray-400 mt-0.5 leading-snug">{tier.description}</p>
                        <div className="flex items-center justify-between mt-1 text-[10px] text-gray-500">
                          <span>Suggested cap: ${tier.recommended_daily_budget_usd.toFixed(2)}/day</span>
                          {!tier.available && <span className="text-amber-500">Server key needed</span>}
                        </div>
                      </button>
                    );
                  })}
                </div>
                <button
                  type="button"
                  onClick={handleTestConnection}
                  disabled={testingConn}
                  className="w-full px-2.5 py-1.5 bg-surface border border-gray-700 text-gray-200 text-[11px] font-semibold uppercase rounded hover:border-amber-500 disabled:opacity-50 transition"
                >
                  {testingConn ? 'Testing…' : 'Test tier connection'}
                </button>
              </div>
            )}

            {/* BYOK Controls */}
            {accessMode === 'byok' && (
              <div className="space-y-3" data-testid="byok-section">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-provider">
                    Provider
                  </label>
                  <select
                    id="aidir-provider"
                    value={provider}
                    onChange={e => handleProviderChange(e.target.value)}
                    className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
                  >
                    {(settingsResp?.available_providers ?? [
                      { id: 'anthropic', label: 'Anthropic', requires_key: true, models: DEFAULT_PROVIDER_MODELS.anthropic },
                      { id: 'openai', label: 'OpenAI', requires_key: true, models: DEFAULT_PROVIDER_MODELS.openai },
                      { id: 'gemini', label: 'Google Gemini', requires_key: true, models: DEFAULT_PROVIDER_MODELS.gemini },
                      { id: 'ollama', label: 'Local (Ollama)', requires_key: false, models: DEFAULT_PROVIDER_MODELS.ollama },
                    ]).map(p => (
                      <option key={p.id} value={p.id}>
                        {PROVIDER_LABELS[p.id] ?? p.label}
                      </option>
                    ))}
                  </select>
                </div>

                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-model">
                    Model
                  </label>
                  <select
                    id="aidir-model"
                    value={model}
                    onChange={e => setModel(e.target.value)}
                    className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
                  >
                    {availableModels.map(m => (
                      <option key={m} value={m}>{m}</option>
                    ))}
                  </select>
                </div>

                {(provider === 'ollama' || provider === 'openai') && (
                  <div>
                    <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-baseurl">
                      {provider === 'ollama' ? 'Ollama Base URL' : 'Custom Base URL (optional)'}
                    </label>
                    <input
                      id="aidir-baseurl"
                      type="text"
                      value={apiBase}
                      onChange={e => setApiBase(e.target.value)}
                      placeholder={provider === 'ollama' ? 'http://localhost:11434' : 'https://api.openai.com/v1'}
                      className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded focus:border-amber-500 focus:outline-none"
                    />
                  </div>
                )}

                {provider !== 'ollama' && (
                  <div>
                    <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-apikey">
                      BYOK API Key
                    </label>
                    {!replacingKey && settingsResp?.provider_config?.has_api_key ? (
                      <input
                        id="aidir-apikey"
                        type="text"
                        readOnly
                        value={settingsResp.provider_config.key_hint ?? '••••••'}
                        className="w-full bg-surface border border-gray-800 text-gray-300 text-xs font-mono px-2.5 py-2 rounded"
                      />
                    ) : (
                      <input
                        id="aidir-apikey"
                        type="password"
                        value={apiKeyInput}
                        onChange={e => setApiKeyInput(e.target.value)}
                        placeholder={`Paste ${PROVIDER_LABELS[provider] ?? provider} API key...`}
                        autoComplete="off"
                        className="w-full bg-surface border border-gray-700 text-gray-100 text-xs font-mono px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
                      />
                    )}
                    <div className="grid grid-cols-2 gap-2 mt-2">
                      <button
                        type="button"
                        onClick={() => {
                          setReplacingKey(prev => !prev);
                          setApiKeyInput('');
                        }}
                        className="px-2 py-1.5 bg-surface border border-gray-700 text-gray-200 text-[11px] font-semibold uppercase rounded hover:border-gray-500 transition"
                      >
                        {replacingKey && settingsResp?.provider_config?.has_api_key ? 'Keep key' : 'Replace key'}
                      </button>
                      <button
                        type="button"
                        onClick={handleTestConnection}
                        disabled={testingConn}
                        className="px-2 py-1.5 bg-surface border border-gray-700 text-gray-200 text-[11px] font-semibold uppercase rounded hover:border-amber-500 disabled:opacity-50 transition"
                      >
                        {testingConn ? 'Testing…' : 'Test connection'}
                      </button>
                    </div>
                  </div>
                )}

                {provider === 'ollama' && (
                  <button
                    type="button"
                    onClick={handleTestConnection}
                    disabled={testingConn}
                    className="w-full px-2.5 py-1.5 bg-surface border border-gray-700 text-gray-200 text-[11px] font-semibold uppercase rounded hover:border-amber-500 disabled:opacity-50 transition"
                  >
                    {testingConn ? 'Testing…' : 'Test connection'}
                  </button>
                )}
              </div>
            )}

            {accessMode === 'server_default' && (
              <div className="bg-surface border border-gray-800 rounded p-2.5 text-xs text-gray-400">
                Uses the server&apos;s default AI configuration, or falls back to deterministic templates when offline.
              </div>
            )}

            {/* Live Test Connection Status */}
            {testResult && (
              <div
                data-testid="conn-status"
                className={`px-2.5 py-1.5 rounded border text-xs tabular-nums ${
                  testResult.ok
                    ? 'bg-sky-950/40 border-sky-700/60 text-sky-300'
                    : 'bg-red-950/40 border-red-800/60 text-red-300'
                }`}
              >
                {testResult.ok
                  ? `Connected in ${testResult.latency_ms} ms`
                  : (testResult.detail || 'Connection test failed.')}
              </div>
            )}

            {/* Mode & Daily Budget Hard Cap */}
            <div className="border-t border-gray-800 pt-3 space-y-2.5">
              <div>
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1">
                  AI Mode
                </span>
                <div className="grid grid-cols-3 gap-1">
                  {LLM_MODES.map(m => (
                    <button
                      key={m}
                      type="button"
                      onClick={() => setMode(m)}
                      className={`px-2 py-1 text-[11px] font-medium rounded border transition ${
                        mode === m
                          ? 'bg-amber-600/20 border-amber-500 text-amber-300'
                          : 'bg-surface border-gray-800 text-gray-400 hover:text-gray-200'
                      }`}
                    >
                      {LLM_MODE_LABELS[m].label}
                    </button>
                  ))}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-1">
                  <label className="text-[11px] font-semibold uppercase tracking-wider text-gray-400" htmlFor="aidir-daily-budget">
                    Daily Budget
                  </label>
                  <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-500">
                    Hard Cap (USD)
                  </span>
                </div>
                <input
                  id="aidir-daily-budget"
                  type="text"
                  inputMode="decimal"
                  value={dailyBudget}
                  onChange={e => setDailyBudget(e.target.value)}
                  placeholder="No cap"
                  className="w-full bg-surface border border-gray-700 text-gray-100 text-sm tabular-nums px-2.5 py-1.5 rounded focus:border-amber-500 focus:outline-none"
                />
              </div>
            </div>

            {/* 7-Day / 30-Day Spend Spark-Table */}
            <div className="border-t border-gray-800 pt-3">
              <div className="flex items-center justify-between mb-2">
                <div className="flex items-center gap-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                    {usageWindow}-Day Spend
                  </span>
                  <button
                    type="button"
                    onClick={() => setUsageWindow(w => (w === 7 ? 30 : 7))}
                    className="text-[10px] text-amber-400 hover:underline"
                  >
                    Switch to {usageWindow === 7 ? '30d' : '7d'}
                  </button>
                </div>
                <span className="text-xs font-semibold text-gray-100 tabular-nums">
                  {formatUsd(totalWindowSpend)}
                </span>
              </div>
              <div className="bg-surface border border-gray-800 rounded overflow-hidden">
                {spendRows.length === 0 ? (
                  <p className="px-2.5 py-2 text-xs text-gray-500">No AI spend recorded today.</p>
                ) : (
                  <table className="w-full text-left border-collapse">
                    <tbody>
                      {spendRows.slice(0, 5).map(row => (
                        <tr key={row.feature} className="border-b border-gray-800 last:border-b-0">
                          <td className="px-2.5 py-1.5 text-xs text-gray-400">{featureLabel(row.feature)}</td>
                          <td className="px-2.5 py-1.5 text-xs text-gray-100 text-right tabular-nums">
                            {formatUsd(row.cost)}
                          </td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
              {usage && (usage.today.refused_calls ?? 0) > 0 && (
                <p className="mt-1.5 text-[11px] text-amber-400">
                  {usage.today.refused_calls} call{usage.today.refused_calls === 1 ? '' : 's'} fell back to templates today.
                </p>
              )}
            </div>

            {providerError && (
              <p role="alert" className="text-xs text-red-400">{providerError}</p>
            )}
            {providerNotice && (
              <p className="text-xs text-emerald-400">{providerNotice}</p>
            )}

            <button
              type="button"
              onClick={handleSaveProvider}
              disabled={savingProvider}
              className="w-full py-2.5 bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-gray-950 text-xs font-bold uppercase tracking-wider rounded transition"
            >
              {savingProvider ? 'Saving…' : 'Save provider'}
            </button>
          </div>
        )}
      </aside>

      {/* CENTER COLUMN: Creative Direction Editor (5 cols) */}
      <section className="lg:col-span-5 bg-panel border border-gray-800 rounded-lg p-4 flex flex-col gap-4">
        <div className="border-b border-gray-800 pb-3">
          <h1 className="text-lg font-bold uppercase tracking-wider text-gray-100">CREATIVE DIRECTION</h1>
          <div className="flex flex-wrap items-center gap-3 mt-3 -mb-3">
            {([
              { id: 'voice', label: 'Wrestler Voice' },
              { id: 'backstory', label: 'Backstory' },
              { id: 'memories', label: 'Memories' },
              { id: 'booth', label: 'Commentary Booth' },
              { id: 'features', label: 'Features' },
            ] as const).map(tabItem => (
              <button
                key={tabItem.id}
                type="button"
                onClick={() => {
                  setSubtab(tabItem.id);
                  setDirectionNotice(null);
                  setDirectionError(null);
                }}
                className={`text-xs font-semibold uppercase tracking-wide pb-2 border-b-2 transition ${
                  subtab === tabItem.id
                    ? 'border-amber-500 text-gray-100'
                    : 'border-transparent text-gray-400 hover:text-gray-200'
                }`}
              >
                {tabItem.label}
              </button>
            ))}
          </div>
        </div>

        {/* Selected Wrestler Header for wrestler-scoped subtabs */}
        {(subtab === 'voice' || subtab === 'backstory' || subtab === 'memories') && (
          <div className="bg-surface border border-gray-800 rounded px-3 py-2.5 flex items-center justify-between gap-3">
            <div className="flex-1 min-w-0">
              <label
                htmlFor="aidir-wrestler-select"
                className="text-[10px] font-semibold uppercase tracking-wider text-gray-400 block mb-1"
              >
                Active Roster Target
              </label>
              {roster.length === 0 ? (
                <p className="text-xs text-gray-500">Sign wrestlers to your roster to direct their voice.</p>
              ) : (
                <select
                  id="aidir-wrestler-select"
                  value={effectiveWrestlerId}
                  onChange={e => setSelectedWrestlerId(e.target.value)}
                  className="w-full bg-panel border border-gray-700 text-gray-100 text-sm font-semibold px-2.5 py-1.5 rounded focus:border-amber-500 focus:outline-none"
                >
                  {roster.map(w => (
                    <option key={w.id} value={w.id}>
                      {w.name} ({w.alignment})
                    </option>
                  ))}
                </select>
              )}
            </div>
            {selectedWrestler && (
              <span className="px-2 py-0.5 bg-panel border border-gray-700 text-[10px] font-semibold uppercase text-amber-400 rounded shrink-0">
                Pop {selectedWrestler.popularity}
              </span>
            )}
          </div>
        )}

        {directionError && <p role="alert" className="text-xs text-red-400">{directionError}</p>}
        {directionNotice && <p className="text-xs text-emerald-400">{directionNotice}</p>}

        {/* SUBTAB: WRESTLER VOICE */}
        {subtab === 'voice' && (
          loadingDirection ? (
            <p className="text-xs text-gray-500">Loading character voice…</p>
          ) : (
            <div className="space-y-4">
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-vocab">
                    Vocabulary
                  </label>
                  <select
                    id="aidir-vocab"
                    value={vocabulary}
                    onChange={e => setVocabulary(e.target.value)}
                    className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded capitalize focus:border-amber-500 focus:outline-none"
                  >
                    {vocabOptions.map(v => <option key={v} value={v}>{v}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-cadence">
                    Speaking Cadence
                  </label>
                  <select
                    id="aidir-cadence"
                    value={cadence}
                    onChange={e => setCadence(e.target.value)}
                    className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded capitalize focus:border-amber-500 focus:outline-none"
                  >
                    {cadenceOptions.map(c => <option key={c} value={c}>{c}</option>)}
                  </select>
                </div>
                <div>
                  <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-tempo">
                    Promo Tempo
                  </label>
                  <select
                    id="aidir-tempo"
                    value={promoTempo}
                    onChange={e => setPromoTempo(e.target.value)}
                    className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded capitalize focus:border-amber-500 focus:outline-none"
                  >
                    {tempoOptions.map(t => <option key={t} value={t}>{t}</option>)}
                  </select>
                </div>
              </div>

              <div>
                <span className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-2">
                  Speech Patterns
                </span>
                <div className="grid grid-cols-2 gap-2 bg-surface border border-gray-800 rounded p-3">
                  {patternOptions.map(pattern => {
                    const checked = speechPatterns.includes(pattern);
                    return (
                      <label key={pattern} className="flex items-center gap-2 cursor-pointer">
                        <input
                          type="checkbox"
                          checked={checked}
                          onChange={() => toggleSpeechPattern(pattern)}
                          className="w-4 h-4 rounded bg-panel border-gray-700 text-amber-500 focus:ring-0"
                        />
                        <span className={`text-xs ${checked ? 'text-gray-100' : 'text-gray-400'}`}>
                          {pattern}
                        </span>
                      </label>
                    );
                  })}
                </div>
              </div>

              <div>
                <div className="flex items-center justify-between mb-2">
                  <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                    Catchphrases
                  </span>
                  <span className="text-[10px] uppercase tracking-wider text-gray-500">
                    Injected into promos
                  </span>
                </div>
                <div className="space-y-2">
                  {catchphrases.map((phrase, idx) => (
                    <div key={`${idx}-${phrase.slice(0, 12)}`} className="flex items-center gap-2">
                      <input
                        type="text"
                        value={phrase}
                        onChange={e => {
                          const next = [...catchphrases];
                          next[idx] = e.target.value;
                          setCatchphrases(next);
                        }}
                        className="flex-1 bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded focus:border-amber-500 focus:outline-none"
                      />
                      <button
                        type="button"
                        aria-label="Remove catchphrase"
                        onClick={() => setCatchphrases(prev => prev.filter((_, i) => i !== idx))}
                        className="px-2.5 py-1.5 bg-surface border border-gray-700 text-gray-400 hover:text-gray-100 text-[11px] font-semibold uppercase rounded"
                      >
                        Remove
                      </button>
                    </div>
                  ))}
                </div>
                <div className="flex items-center gap-2 mt-2">
                  <input
                    type="text"
                    value={newCatchphrase}
                    onChange={e => setNewCatchphrase(e.target.value)}
                    onKeyDown={e => {
                      if (e.key === 'Enter') {
                        e.preventDefault();
                        handleAddCatchphrase();
                      }
                    }}
                    placeholder="Add new catchphrase..."
                    className="flex-1 bg-surface border border-gray-700 text-gray-100 placeholder:text-gray-500 text-xs px-2.5 py-1.5 rounded focus:border-amber-500 focus:outline-none"
                  />
                  <button
                    type="button"
                    onClick={handleAddCatchphrase}
                    className="px-3 py-1.5 bg-surface border border-gray-700 text-gray-200 hover:border-amber-500 text-[11px] font-semibold uppercase rounded"
                  >
                    Add
                  </button>
                </div>
              </div>

              <button
                type="button"
                onClick={handleSaveVoice}
                disabled={savingDirection || !effectiveWrestlerId}
                className="w-full py-2.5 bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-gray-950 text-xs font-bold uppercase tracking-wider rounded transition"
              >
                {savingDirection ? 'Saving…' : 'Save character direction'}
              </button>
            </div>
          )
        )}

        {/* SUBTAB: BACKSTORY */}
        {subtab === 'backstory' && (
          <div className="space-y-3">
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-motivation">
                Core Motivation
              </label>
              <input
                id="aidir-motivation"
                type="text"
                value={motivation}
                onChange={e => setMotivation(e.target.value)}
                placeholder="e.g., Prove they belong at the top without nepotism"
                className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-precareer">
                Pre-Wrestling Career
              </label>
              <input
                id="aidir-precareer"
                type="text"
                value={preCareer}
                onChange={e => setPreCareer(e.target.value)}
                placeholder="e.g., Amateur freestyle standout and dockworker"
                className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-family">
                Family / Personal Situation
              </label>
              <input
                id="aidir-family"
                type="text"
                value={familySituation}
                onChange={e => setFamilySituation(e.target.value)}
                placeholder="e.g., Supporting a younger sibling through wrestling school"
                className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1" htmlFor="aidir-origin">
                Origin Story &amp; Direction Notes
              </label>
              <textarea
                id="aidir-origin"
                rows={4}
                value={originStory}
                onChange={e => setOriginStory(e.target.value)}
                placeholder="Write a concise origin note injected into promos and backstage scenes..."
                className="w-full bg-surface border border-gray-700 text-gray-100 text-xs px-2.5 py-2 rounded focus:border-amber-500 focus:outline-none"
              />
            </div>
            <button
              type="button"
              onClick={handleSaveBackstory}
              disabled={savingDirection || !effectiveWrestlerId}
              className="w-full py-2.5 bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-gray-950 text-xs font-bold uppercase tracking-wider rounded transition"
            >
              {savingDirection ? 'Saving…' : 'Save backstory'}
            </button>
          </div>
        )}

        {/* SUBTAB: MEMORIES */}
        {subtab === 'memories' && (
          <div className="space-y-3">
            <div className="space-y-2 max-h-72 overflow-y-auto pr-1">
              {(direction?.memories ?? []).length === 0 ? (
                <p className="text-xs text-gray-500">No memories recorded yet for this wrestler.</p>
              ) : (
                (direction?.memories ?? []).map(mem => (
                  <div key={mem.id} className="bg-surface border border-gray-800 rounded p-2.5 space-y-1.5">
                    <div className="flex items-center justify-between gap-2 text-[11px] text-gray-400">
                      <span className="font-mono">{mem.label || `${mem.period_start} – ${mem.period_end}`}</span>
                      <div className="flex items-center gap-2">
                        <ProvenanceBadge source={mem.source} />
                        {editingMemoryId !== mem.id && (
                          <button
                            type="button"
                            onClick={() => {
                              setEditingMemoryId(mem.id);
                              setEditingMemoryText(mem.summary);
                            }}
                            className="text-amber-400 hover:underline"
                          >
                            Edit
                          </button>
                        )}
                      </div>
                    </div>
                    {editingMemoryId === mem.id ? (
                      <div className="space-y-2">
                        <textarea
                          rows={2}
                          value={editingMemoryText}
                          onChange={e => setEditingMemoryText(e.target.value)}
                          className="w-full bg-panel border border-gray-700 text-gray-100 text-xs p-2 rounded"
                        />
                        <div className="flex items-center justify-end gap-2">
                          <button
                            type="button"
                            onClick={() => setEditingMemoryId(null)}
                            className="px-2 py-1 text-[11px] text-gray-400 hover:text-gray-200"
                          >
                            Cancel
                          </button>
                          <button
                            type="button"
                            onClick={() => handleSaveMemoryEdit(mem.id)}
                            className="px-2.5 py-1 bg-amber-600 text-gray-950 text-[11px] font-semibold rounded"
                          >
                            Save
                          </button>
                        </div>
                      </div>
                    ) : (
                      <p className="text-xs text-gray-200">{mem.summary}</p>
                    )}
                  </div>
                ))
              )}
            </div>

            <div className="border-t border-gray-800 pt-3 space-y-2">
              <span className="block text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                Add Director Memory
              </span>
              <div className="grid grid-cols-3 gap-2">
                <input
                  type="text"
                  value={newMemoryPeriodStart}
                  onChange={e => setNewMemoryPeriodStart(e.target.value)}
                  placeholder="Start YYYY-MM-DD"
                  className="bg-surface border border-gray-700 text-gray-100 text-xs px-2 py-1.5 rounded"
                />
                <input
                  type="text"
                  value={newMemoryPeriodEnd}
                  onChange={e => setNewMemoryPeriodEnd(e.target.value)}
                  placeholder="End YYYY-MM-DD"
                  className="bg-surface border border-gray-700 text-gray-100 text-xs px-2 py-1.5 rounded"
                />
                <select
                  aria-label="Memory tier"
                  value={newMemoryTier}
                  onChange={e => setNewMemoryTier(Number(e.target.value))}
                  className="bg-surface border border-gray-700 text-gray-100 text-xs px-2 py-1.5 rounded"
                >
                  <option value={2}>Monthly</option>
                  <option value={3}>Yearly</option>
                </select>
              </div>
              <textarea
                rows={2}
                value={newMemoryText}
                onChange={e => setNewMemoryText(e.target.value)}
                placeholder="e.g., Swore revenge after losing the cage match in Chicago..."
                className="w-full bg-surface border border-gray-700 text-gray-100 text-xs p-2 rounded focus:border-amber-500 focus:outline-none"
              />
              <button
                type="button"
                onClick={handleCreateMemory}
                disabled={savingDirection || !newMemoryText.trim()}
                className="w-full py-2 bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-gray-950 text-xs font-bold uppercase tracking-wider rounded transition"
              >
                Add memory
              </button>
            </div>
          </div>
        )}

        {/* SUBTAB: COMMENTARY BOOTH */}
        {subtab === 'booth' && (
          loadingBooth ? (
            <p className="text-xs text-gray-500">Loading commentary booth…</p>
          ) : (
            <div className="space-y-3">
              {/* Play-by-Play */}
              <div className="bg-surface border border-gray-800 rounded p-3 space-y-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-amber-400 block">
                  Play-by-Play Announcer
                </span>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  <input
                    type="text"
                    value={boothTeam.pbp.name}
                    onChange={e => setBoothTeam(prev => ({ ...prev, pbp: { ...prev.pbp, name: e.target.value } }))}
                    placeholder="Announcer name"
                    className="bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded"
                  />
                  <select
                    value={boothTeam.pbp.style}
                    onChange={e => setBoothTeam(prev => ({ ...prev, pbp: { ...prev.pbp, style: e.target.value } }))}
                    className="bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded capitalize"
                  >
                    {(booth?.options.pbp_styles ?? ['traditional', 'passionate', 'deadpan', 'analytical']).map(s => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                </div>
                <input
                  type="text"
                  value={boothTeam.pbp.bio ?? ''}
                  onChange={e => setBoothTeam(prev => ({ ...prev, pbp: { ...prev.pbp, bio: e.target.value } }))}
                  placeholder="Optional booth direction / bio"
                  className="w-full bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded"
                />
              </div>

              {/* Color Commentator */}
              <div className="bg-surface border border-gray-800 rounded p-3 space-y-2.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-amber-400 block">
                  Color Commentator
                </span>
                <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                  <input
                    type="text"
                    value={boothTeam.color.name}
                    onChange={e => setBoothTeam(prev => ({ ...prev, color: { ...prev.color, name: e.target.value } }))}
                    placeholder="Color announcer name"
                    className="bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded"
                  />
                  <select
                    value={boothTeam.color.style}
                    onChange={e => setBoothTeam(prev => ({ ...prev, color: { ...prev.color, style: e.target.value } }))}
                    className="bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded capitalize"
                  >
                    {(booth?.options.color_styles ?? ['analytical', 'bombastic', 'snarky', 'passionate']).map(s => (
                      <option key={s} value={s}>{s}</option>
                    ))}
                  </select>
                  <select
                    value={boothTeam.color.lean}
                    onChange={e => setBoothTeam(prev => ({ ...prev, color: { ...prev.color, lean: e.target.value } }))}
                    className="bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded capitalize"
                  >
                    {(booth?.options.leans ?? ['neutral', 'face', 'heel', 'chaotic']).map(l => (
                      <option key={l} value={l}>{l}</option>
                    ))}
                  </select>
                </div>
                <input
                  type="text"
                  value={boothTeam.color.bio ?? ''}
                  onChange={e => setBoothTeam(prev => ({ ...prev, color: { ...prev.color, bio: e.target.value } }))}
                  placeholder="Optional booth direction / bio (e.g., former technician who hates shortcuts)"
                  className="w-full bg-panel border border-gray-700 text-gray-100 text-xs px-2.5 py-1.5 rounded"
                />
              </div>

              <button
                type="button"
                onClick={handleSaveBooth}
                disabled={savingDirection || !federationId}
                className="w-full py-2.5 bg-amber-600 hover:bg-amber-500 disabled:opacity-50 text-gray-950 text-xs font-bold uppercase tracking-wider rounded transition"
              >
                {savingDirection ? 'Saving…' : 'Save commentary booth'}
              </button>
            </div>
          )
        )}

        {/* SUBTAB: FEATURE CONTROLS & 30-DAY HISTORY */}
        {subtab === 'features' && (
          <div className="space-y-4">
            <div>
              <div className="flex items-center justify-between mb-2">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                  Per-Feature Overrides ({LLM_ALL_FEATURES.length} features)
                </span>
                <span className="text-[10px] text-gray-500">Save via left rail</span>
              </div>
              <div className="bg-surface border border-gray-800 rounded divide-y divide-gray-800 max-h-64 overflow-y-auto">
                {LLM_ALL_FEATURES.map(feat => {
                  const hasOverride = Object.prototype.hasOwnProperty.call(overrides, feat);
                  const state = !hasOverride ? 'default' : (overrides[feat] ? 'on' : 'off');
                  const spend = usage?.today.by_feature?.[feat];
                  return (
                    <div key={feat} className="px-2.5 py-1.5 flex items-center justify-between gap-2 text-xs">
                      <div className="min-w-0">
                        <span className="text-gray-200">{featureLabel(feat)}</span>
                        {spend && spend.calls > 0 && (
                          <span className="ml-2 text-[10px] text-gray-500 tabular-nums">
                            {spend.calls}× ({formatUsd(spend.cost_usd)})
                          </span>
                        )}
                      </div>
                      <select
                        aria-label={`${featureLabel(feat)} override`}
                        value={state}
                        onChange={e => {
                          const v = e.target.value;
                          setOverridesDirty(true);
                          setOverrides(prev => {
                            const next = { ...prev };
                            if (v === 'default') delete next[feat];
                            else next[feat] = v === 'on';
                            return next;
                          });
                        }}
                        className="bg-panel border border-gray-700 text-gray-200 text-[11px] px-2 py-0.5 rounded"
                      >
                        <option value="default">Default</option>
                        <option value="on">Always AI</option>
                        <option value="off">Template only</option>
                      </select>
                    </div>
                  );
                })}
              </div>
            </div>

            {/* Daily History Table */}
            <div>
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-400">
                  Recent Daily History ({usageWindow}d)
                </span>
                <span className="text-[11px] text-gray-400 tabular-nums">
                  Total: {formatUsd(totalWindowSpend)}
                </span>
              </div>
              <div className="bg-surface border border-gray-800 rounded max-h-40 overflow-y-auto">
                {!usage || usage.history.length === 0 ? (
                  <p className="p-2.5 text-xs text-gray-500">No historical AI usage recorded yet.</p>
                ) : (
                  <table className="w-full text-left border-collapse text-xs">
                    <thead>
                      <tr className="border-b border-gray-800 text-[10px] uppercase text-gray-500">
                        <th className="px-2.5 py-1.5">Date</th>
                        <th className="px-2.5 py-1.5 text-right">Calls</th>
                        <th className="px-2.5 py-1.5 text-right">Cost</th>
                      </tr>
                    </thead>
                    <tbody>
                      {usage.history.map(day => (
                        <tr key={day.date} className="border-b border-gray-800 last:border-b-0">
                          <td className="px-2.5 py-1 text-gray-400 font-mono">{day.date}</td>
                          <td className="px-2.5 py-1 text-gray-300 text-right tabular-nums">{day.calls}</td>
                          <td className="px-2.5 py-1 text-gray-100 text-right tabular-nums">{formatUsd(day.cost_usd)}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                )}
              </div>
            </div>
          </div>
        )}
      </section>

      {/* RIGHT COLUMN: Live Prompt & Provenance Preview (4 cols) */}
      <aside className="lg:col-span-4 bg-panel border border-gray-800 rounded-lg p-4 flex flex-col gap-4">
        <div className="border-b border-gray-800 pb-3 flex items-center justify-between gap-2">
          <div>
            <h2 className="text-sm font-bold uppercase tracking-wider text-gray-100">ASSEMBLED SYSTEM PROMPT</h2>
            <p className="text-xs text-gray-400 mt-0.5">Live compiled context &amp; provenance</p>
          </div>
          <span
            data-testid="prompt-token-count"
            className="px-2 py-0.5 bg-surface border border-gray-800 text-[10px] font-semibold uppercase text-gray-300 tabular-nums rounded shrink-0"
          >
            {activeTokens} tokens
          </span>
        </div>

        {/* Inset Dark Well */}
        <pre
          data-testid="assembled-prompt-preview"
          className="bg-surface border border-gray-800 rounded p-3 text-xs text-gray-200 whitespace-pre-wrap font-mono leading-relaxed max-h-80 overflow-y-auto"
        >
          {activePrompt}
        </pre>

        {/* Sample Output Box */}
        <div className="bg-surface border border-gray-800 rounded p-3 flex flex-col gap-2">
          <div className="flex items-center justify-between border-b border-gray-800 pb-2">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-gray-200">
              {subtab === 'booth' ? 'Sample Commentary Output' : 'Sample Promo Output'}
            </span>
            <ProvenanceBadge source={isLiveAI ? 'llm' : 'template'} />
          </div>
          <p className="text-xs text-gray-200 leading-relaxed italic">
            &ldquo;{sampleOutputLine}&rdquo;
          </p>
        </div>
      </aside>
    </div>
  );
}
