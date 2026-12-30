import { useEffect, useState } from 'react';
import { api, type WrestlerPersona } from '../api/client';
import { getErrorMessage } from '../utils/errors';

interface VoiceBackstoryDrawerProps {
  wrestlerId: string;
  wrestlerName?: string;
  open: boolean;
  onClose: () => void;
  onSaved?: (persona: WrestlerPersona) => void;
}

const DEFAULT_VOCABULARIES = ['simple', 'elaborate', 'street', 'academic', 'minimal'];
const DEFAULT_CADENCES = [
  'rapid_fire', 'slow_burn', 'staccato', 'conversational',
  'emotional', 'precise', 'hypnotic', 'measured', 'rallying',
];
const DEFAULT_PROMO_TEMPOS = [
  'aggressive', 'methodical', 'erratic', 'cool',
  'menacing', 'building', 'controlled', 'sparse', 'dignified',
];
const DEFAULT_SPEECH_PATTERNS = [
  'third_person', 'yelling', 'whispering', 'monotone',
  'growling', 'short_sentences', 'passionate', 'rising_intensity',
  'condescending', 'technical_references', 'whisper', 'one_liners',
  'preaching', 'self_deprecating', 'pop_culture', 'profane',
  'honest', 'respectful', 'tradition_invoking', 'inclusive',
  'motivational', 'excited', 'cavalier',
];

function formatTrait(value: string): string {
  return value.replaceAll('_', ' ').replace(/^./, c => c.toUpperCase());
}

/** Right slide-over drawer to edit a wrestler's voice style and backstory fields. */
export default function VoiceBackstoryDrawer({
  wrestlerId,
  wrestlerName,
  open,
  onClose,
  onSaved,
}: VoiceBackstoryDrawerProps) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [options, setOptions] = useState({
    vocabularies: DEFAULT_VOCABULARIES,
    cadences: DEFAULT_CADENCES,
    promo_tempos: DEFAULT_PROMO_TEMPOS,
    speech_patterns: DEFAULT_SPEECH_PATTERNS,
  });

  const [vocabulary, setVocabulary] = useState('');
  const [cadence, setCadence] = useState('');
  const [promoTempo, setPromoTempo] = useState('');
  const [speechPatterns, setSpeechPatterns] = useState<string[]>([]);
  const [catchphrasesText, setCatchphrasesText] = useState('');
  const [motivation, setMotivation] = useState('');
  const [preCareer, setPreCareer] = useState('');
  const [originStory, setOriginStory] = useState('');
  const [familySituation, setFamilySituation] = useState('');

  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    api.getWrestlerPersona(wrestlerId, controller.signal)
      .then(data => {
        if (controller.signal.aborted) return;
        setVocabulary(data.voice_style.vocabulary || '');
        setCadence(data.voice_style.cadence || '');
        setPromoTempo(data.voice_style.promo_tempo || '');
        setSpeechPatterns(data.voice_style.speech_patterns || []);
        setCatchphrasesText((data.voice_style.catchphrases || []).join(', '));
        setMotivation(data.backstory.wrestling_motivation || '');
        setPreCareer(data.backstory.pre_wrestling_career || '');
        setOriginStory(data.backstory.origin_story || '');
        setFamilySituation(data.backstory.family_situation || '');
        if (data.options) setOptions(data.options);
      })
      .catch(err => {
        if (!controller.signal.aborted) setError(getErrorMessage(err));
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
  }, [open, wrestlerId]);

  if (!open) return null;

  const togglePattern = (pattern: string) => {
    setSpeechPatterns(prev => {
      if (prev.includes(pattern)) return prev.filter(p => p !== pattern);
      if (prev.length >= 5) return prev;
      return [...prev, pattern];
    });
  };

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (saving) return;
    setSaving(true);
    setError(null);
    const catchphrases = catchphrasesText
      .split(',')
      .map(s => s.trim())
      .filter(Boolean)
      .slice(0, 5);
    try {
      const saved = await api.updateWrestlerPersona(wrestlerId, {
        voice_style: {
          vocabulary,
          cadence,
          promo_tempo: promoTempo,
          speech_patterns: speechPatterns,
          catchphrases,
        },
        backstory: {
          wrestling_motivation: motivation.trim(),
          pre_wrestling_career: preCareer.trim(),
          origin_story: originStory.trim(),
          family_situation: familySituation.trim(),
        },
      });
      onSaved?.(saved);
      onClose();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setSaving(false);
    }
  };

  const fieldClass = 'w-full bg-surface border border-gray-700 focus:border-amber-500 focus:outline-none text-gray-100 text-sm px-3 py-2 rounded';
  const labelClass = 'block text-[11px] font-semibold uppercase tracking-wider text-gray-400 mb-1';

  return (
    <div
      className="fixed inset-0 z-50 flex justify-end bg-black/70"
      role="dialog"
      aria-modal="true"
      aria-labelledby="voice-backstory-drawer-title"
    >
      <div className="w-full max-w-md bg-panel border-l border-gray-800 h-full flex flex-col shadow-2xl">
        <div className="flex items-center justify-between px-5 py-4 border-b border-gray-800 bg-surface">
          <div>
            <h2 id="voice-backstory-drawer-title" className="text-base font-bold uppercase tracking-wide text-white">
              Voice &amp; Backstory
            </h2>
            {wrestlerName && <p className="text-xs text-gray-400">{wrestlerName}</p>}
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label="Close drawer"
            className="px-2 py-1 text-gray-400 hover:text-white border border-gray-700 rounded text-xs"
          >
            ✕
          </button>
        </div>

        <form onSubmit={handleSubmit} className="flex-1 overflow-y-auto p-5 space-y-4">
          {error && (
            <p role="alert" className="p-2.5 bg-red-900/30 border border-red-800 rounded text-xs text-red-400">
              {error}
            </p>
          )}
          {loading ? (
            <p className="text-sm text-gray-400">Loading voice &amp; backstory…</p>
          ) : (
            <>
              <div>
                <label htmlFor="vb-vocabulary" className={labelClass}>Vocabulary</label>
                <select
                  id="vb-vocabulary"
                  value={vocabulary}
                  onChange={e => setVocabulary(e.target.value)}
                  className={fieldClass}
                >
                  <option value="">Default</option>
                  {options.vocabularies.map(v => (
                    <option key={v} value={v}>{formatTrait(v)}</option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="vb-cadence" className={labelClass}>Speaking cadence</label>
                <select
                  id="vb-cadence"
                  value={cadence}
                  onChange={e => setCadence(e.target.value)}
                  className={fieldClass}
                >
                  <option value="">Default</option>
                  {options.cadences.map(c => (
                    <option key={c} value={c}>{formatTrait(c)}</option>
                  ))}
                </select>
              </div>

              <div>
                <label htmlFor="vb-promo-tempo" className={labelClass}>Promo tempo</label>
                <select
                  id="vb-promo-tempo"
                  value={promoTempo}
                  onChange={e => setPromoTempo(e.target.value)}
                  className={fieldClass}
                >
                  <option value="">Default</option>
                  {options.promo_tempos.map(t => (
                    <option key={t} value={t}>{formatTrait(t)}</option>
                  ))}
                </select>
              </div>

              <div>
                <span className={labelClass}>Speech patterns (up to 5)</span>
                <div className="flex flex-wrap gap-1.5 mt-1">
                  {options.speech_patterns.map(pattern => {
                    const selected = speechPatterns.includes(pattern);
                    return (
                      <button
                        key={pattern}
                        type="button"
                        aria-pressed={selected}
                        onClick={() => togglePattern(pattern)}
                        className={`px-2 py-0.5 text-xs rounded border transition ${
                          selected
                            ? 'bg-amber-900/50 border-amber-500 text-amber-200'
                            : 'bg-surface border-gray-700 text-gray-400 hover:border-gray-500'
                        }`}
                      >
                        {formatTrait(pattern)}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div>
                <label htmlFor="vb-catchphrases" className={labelClass}>Catchphrases (comma-separated)</label>
                <input
                  id="vb-catchphrases"
                  type="text"
                  value={catchphrasesText}
                  onChange={e => setCatchphrasesText(e.target.value)}
                  maxLength={250}
                  placeholder="No mercy in the main event"
                  className={fieldClass}
                />
              </div>

              <div className="border-t border-gray-800 pt-4 space-y-4">
                <div>
                  <label htmlFor="vb-motivation" className={labelClass}>Wrestling motivation</label>
                  <input
                    id="vb-motivation"
                    type="text"
                    value={motivation}
                    onChange={e => setMotivation(e.target.value)}
                    maxLength={50}
                    placeholder="Legacy, passion, prove doubters wrong…"
                    className={fieldClass}
                  />
                </div>

                <div>
                  <label htmlFor="vb-pre-career" className={labelClass}>Pre-wrestling career</label>
                  <input
                    id="vb-pre-career"
                    type="text"
                    value={preCareer}
                    onChange={e => setPreCareer(e.target.value)}
                    maxLength={100}
                    placeholder="Dockyard bouncer"
                    className={fieldClass}
                  />
                </div>

                <div>
                  <label htmlFor="vb-origin" className={labelClass}>Origin story</label>
                  <textarea
                    id="vb-origin"
                    rows={3}
                    value={originStory}
                    onChange={e => setOriginStory(e.target.value)}
                    maxLength={500}
                    placeholder="Where they came from before stepping into the ring…"
                    className={fieldClass}
                  />
                </div>
              </div>
            </>
          )}

          <div className="pt-4 border-t border-gray-800 flex items-center justify-end gap-2">
            <button
              type="button"
              onClick={onClose}
              className="px-4 py-2 bg-surface border border-gray-700 text-gray-300 hover:text-white text-xs font-semibold uppercase tracking-wide rounded"
            >
              Cancel
            </button>
            <button
              type="submit"
              disabled={loading || saving}
              className="px-4 py-2 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-xs font-semibold uppercase tracking-wide rounded"
            >
              {saving ? 'Saving…' : 'Save changes'}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
