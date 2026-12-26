import { useEffect, useState } from 'react';
import { api, type ChatChannel } from '../api/client';
import { getErrorMessage } from '../utils/errors';

const button = 'rounded border border-gray-700 px-2 py-1 text-xs text-gray-200 hover:border-gray-500 disabled:opacity-40';
const KINDS = [['results', 'Show results'], ['titles', 'New champions'], ['deadlines', 'When the world is about to move']] as const;

/** The host connects the world to a Discord or Slack channel. Everyone else sees whether one is connected. */
export default function ChatChannelPanel({ worldId }: { worldId: string }) {
  const [data, setData] = useState<ChatChannel | null>(null);
  const [url, setUrl] = useState('');
  const [kinds, setKinds] = useState<string[]>(KINDS.map(k => k[0]));
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [note, setNote] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    api.getChatChannel(worldId, controller.signal)
      .then(found => {
        if (controller.signal.aborted || !Array.isArray(found?.kinds)) return;
        setData(found);
        if (found.connected) setKinds(found.kinds);
      })
      .catch(() => { /* the page is fine without it */ });
    return () => controller.abort();
  }, [worldId]);

  if (!data || (!data.host && !data.connected)) return null;
  const act = async (fn: () => Promise<ChatChannel>, said: (d: ChatChannel) => string) => {
    setBusy(true);
    setError('');
    setNote('');
    try {
      const now = await fn();
      setData(now);
      setUrl('');
      setNote(said(now));
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  return (
    <section aria-labelledby="chat-channel" className="space-y-2 rounded-lg border border-gray-800 bg-panel p-4 text-sm text-gray-300">
      <h3 id="chat-channel" className="font-medium text-white">Group chat</h3>
      {!data.host && <p className="text-xs text-gray-400">This world posts to a {data.service} channel its host connected.</p>}
      {data.host && (
        <>
          <p className="text-xs text-gray-400">
            {data.connected ? `Posting to your ${data.service} channel.` : 'Post what happens here to a Discord or Slack channel. It goes outside the game, so nothing is sent until you connect one.'}
            {' '}Everyone in that channel will see this world's name, its results and its players' promotions.
          </p>
          {data.stopped && <p role="alert" className="text-xs text-red-300">Stopped. {data.stopped}</p>}
          <form className="space-y-2" onSubmit={e => {
            e.preventDefault();
            void act(() => api.connectChatChannel(worldId, url.trim() || null, kinds), () => 'Saved.');
          }}>
            <label className="block text-xs text-gray-400">{data.connected ? 'A new webhook address, if you want to change it' : 'Webhook address'}
              <input type="password" autoComplete="off" value={url} onChange={e => setUrl(e.target.value)} maxLength={300}
                className="mt-1 block w-full rounded border border-gray-700 bg-surface px-2 py-1 text-gray-200" />
            </label>
            <div className="flex flex-wrap gap-3">
              {KINDS.map(([key, label]) => (
                <label key={key} className="flex items-center gap-1 text-xs">
                  <input type="checkbox" checked={kinds.includes(key)} onChange={e => setKinds(e.target.checked ? [...kinds, key] : kinds.filter(k => k !== key))} />{label}
                </label>
              ))}
            </div>
            <div className="flex flex-wrap gap-2">
              <button type="submit" className={button} disabled={busy || kinds.length === 0 || (!data.connected && !url.trim())}>{data.connected ? 'Save' : 'Connect'}</button>
              {data.connected && (
                <>
                  <button type="button" className={button} disabled={busy}
                    onClick={() => void act(() => api.testChatChannel(worldId), d => (d.sent ? 'Sent. Look in the channel.' : "That didn't get through."))}>Send a test message</button>
                  <button type="button" className={button} disabled={busy} onClick={() => void act(() => api.disconnectChatChannel(worldId), () => 'Disconnected.')}>Disconnect</button>
                </>
              )}
            </div>
          </form>
          {note && <p role="status" className="text-xs text-gray-400">{note}</p>}
        </>
      )}
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}
    </section>
  );
}
