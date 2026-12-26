import { useEffect, useRef, useState } from 'react';
import type { MatchCommentary } from '../api/client';
import { pickVoices, radioScript, type RadioSpot } from '../utils/radio';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500';
const canSpeak = () => typeof window !== 'undefined' && 'speechSynthesis' in window && 'SpeechSynthesisUtterance' in window;

/** A crowd made of filtered noise. Returns how to set its level and how to stop it, or null where there's no sound. */
function crowd(): { level: (value: number) => void; stop: () => void } | null {
  if (typeof AudioContext === 'undefined') return null;
  const audio = new AudioContext();
  const buffer = audio.createBuffer(1, audio.sampleRate * 3, audio.sampleRate);
  const samples = buffer.getChannelData(0);
  let last = 0;
  for (let i = 0; i < samples.length; i++) {
    last = (last + 0.03 * (Math.random() * 2 - 1)) / 1.03;
    samples[i] = last * 4;
  }
  const source = audio.createBufferSource();
  source.buffer = buffer;
  source.loop = true;
  const filter = audio.createBiquadFilter();
  filter.type = 'bandpass';
  filter.frequency.value = 700;
  filter.Q.value = 0.5;
  const gain = audio.createGain();
  gain.gain.value = 0;
  source.connect(filter).connect(gain).connect(audio.destination);
  source.start();
  return {
    level: value => gain.gain.setTargetAtTime(value * 0.35, audio.currentTime, 0.4),
    stop: () => { void audio.close(); },
  };
}

/** The booth read aloud by the voices this device has, with a crowd under it. Nothing is sent anywhere. */
export default function RadioMode({ spots, booth }: { spots: RadioSpot[]; booth: MatchCommentary | null }) {
  const [playing, setPlaying] = useState(false);
  const [at, setAt] = useState(0);
  const noise = useRef<ReturnType<typeof crowd>>(null);
  const lines = radioScript(spots, booth);

  const stop = () => {
    window.speechSynthesis.cancel();
    noise.current?.stop();
    noise.current = null;
    setPlaying(false);
  };
  useEffect(() => () => {
    if (canSpeak()) window.speechSynthesis.cancel();
    noise.current?.stop();
  }, []);
  if (!canSpeak() || lines.length === 0) return null;

  const read = (from: number) => {
    window.speechSynthesis.cancel();
    noise.current ??= crowd();
    setPlaying(true);
    const [first, second] = pickVoices(window.speechSynthesis.getVoices());
    lines.slice(from).forEach((line, i) => {
      const words = new SpeechSynthesisUtterance(line.text);
      const pbp = line.speaker === 'pbp';
      words.voice = pbp ? first : second;
      words.pitch = pbp ? 1.1 : 0.8;  // two people even on a device with one voice
      words.rate = 1 + line.noise * 0.25;
      words.onstart = () => { setAt(from + i); noise.current?.level(line.noise); };
      if (from + i === lines.length - 1) words.onend = () => { setAt(0); stop(); };
      window.speechSynthesis.speak(words);
    });
  };
  const now = lines[at];

  return (
    <section aria-label="Radio" className="mt-2 flex flex-wrap items-center gap-2 text-xs text-gray-400">
      <button type="button" className={button} onClick={() => playing ? stop() : read(at)}>
        {playing ? 'Pause the radio' : at > 0 ? 'Carry on listening' : 'Listen on the radio'}
      </button>
      {at > 0 && <button type="button" className={button} onClick={() => { setAt(0); if (playing) read(0); }}>From the start</button>}
      {playing && now && <p><span className="font-semibold text-gray-300">{now.name}:</span> {now.text}</p>}
    </section>
  );
}
