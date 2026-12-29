import { useEffect, useRef, useState } from 'react';
import type { SpokenDelivery } from '../api/client';

interface HeardEvent { resultIndex: number; results: ArrayLike<{ isFinal: boolean; 0: { transcript: string } }> }
interface Recognizer {
  continuous: boolean; interimResults: boolean; lang: string;
  start: () => void; stop: () => void; abort: () => void;
  onresult: ((event: HeardEvent) => void) | null; onerror: ((event: { error: string }) => void) | null; onend: (() => void) | null;
}
const PAUSE_MS = 1000;

function recognizer(): (new () => Recognizer) | null {
  const w = window as unknown as Record<string, unknown>;
  return (w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null) as (new () => Recognizer) | null;
}

/** Say the promo instead of typing it. The browser writes it down; pace and pauses are timed here. */
export default function SpeakPromo({ onHeard }: { onHeard: (text: string, delivery: SpokenDelivery) => void }) {
  const [listening, setListening] = useState(false);
  const [partial, setPartial] = useState('');
  const [error, setError] = useState('');
  const mic = useRef<Recognizer | null>(null);
  useEffect(() => () => {
    const open = mic.current;
    if (open) { open.onend = null; open.abort(); }
  }, []);
  const Mic = recognizer();
  if (!Mic) return <p className="text-xs text-gray-500">This browser can't take dictation, so type it.</p>;

  const start = () => {
    const ear = new Mic();
    ear.continuous = true;
    ear.interimResults = true;
    ear.lang = document.documentElement.lang || 'en-US';
    let text = '', first = 0, last = 0, pauses = 0;
    ear.onresult = event => {
      const now = Date.now();
      if (!first) first = now;
      else if (now - last > PAUSE_MS) pauses += 1;
      last = now;
      let unsure = '';
      for (let i = event.resultIndex; i < event.results.length; i++) {
        const said = event.results[i][0].transcript;
        if (event.results[i].isFinal) text = `${text} ${said.trim()}`.trim();
        else unsure += said;
      }
      setPartial(`${text} ${unsure}`.trim());
    };
    ear.onerror = event => setError(event.error === 'not-allowed' ? 'The microphone is switched off for this site.' : "I couldn't hear that. Try again.");
    ear.onend = () => {
      mic.current = null;
      setListening(false);
      setPartial('');
      if (text) onHeard(text, { seconds: Math.max(1, Math.round((last - first) / 1000) + 1), pauses });
    };
    mic.current = ear;
    setError('');
    setListening(true);
    ear.start();
  };

  return (
    <div className="mt-1 space-y-1 text-xs text-gray-400">
      <button type="button" aria-pressed={listening} onClick={() => listening ? mic.current?.stop() : start()}
        className={`rounded border px-2 py-1 ${listening ? 'border-red-500 text-red-300' : 'border-gray-700 text-gray-200 hover:border-gray-500'}`}>
        {listening ? 'Done talking' : 'Say it out loud'}
      </button>
      {listening
        ? <p aria-live="polite">{partial || 'Listening…'}</p>
        : <p>Your pace and pauses count a little. Your browser writes it down, and some browsers send the sound to their own speech service to do it. The game only gets the words and the timing.</p>}
      {error && <p role="alert" className="text-red-400">{error}</p>}
    </div>
  );
}
