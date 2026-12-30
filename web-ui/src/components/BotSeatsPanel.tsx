import { SectionHeading } from './ui';
import { useCallback, useEffect, useRef, useState } from 'react';
import { api, ApiError, type BotSeatList, type BotSeatToken } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { StatusBanner } from './ui';

interface BotSeatsPanelProps {
  worldId: string;
}

const panelClass = 'bg-inset border border-gray-800 rounded-lg p-4';
const smallButton = 'px-2.5 py-1 text-xs font-semibold rounded transition-colors disabled:opacity-50';

const serverUrl = () => (typeof window !== 'undefined' ? window.location.origin : 'http://localhost:8091');

function mcpConfig(token: string): string {
  const url = serverUrl();
  return JSON.stringify({
    mcpServers: {
      llmfed: {
        command: 'python',
        args: ['scripts/llmfed_mcp.py'],
        env: { LLMFED_URL: url, LLMFED_BOT_TOKEN: token },
      },
    },
  }, null, 2);
}

/**
 * The host's AI promoters: outside AI agents that each run a promotion in this world
 * through a token. Hidden from anyone who isn't the host.
 */
export default function BotSeatsPanel({ worldId }: BotSeatsPanelProps) {
  const [data, setData] = useState<BotSeatList | null>(null);
  const [hidden, setHidden] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState('');
  const [fresh, setFresh] = useState<BotSeatToken | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);
  const inFlight = useRef(false);

  const load = useCallback((signal?: AbortSignal) => {
    return api.listBots(worldId, signal)
      .then(list => {
        if (signal?.aborted) return;
        if (!list || !Array.isArray(list.bots)) {
          setHidden(true);
          return;
        }
        setData(list);
        setHidden(false);
      })
      .catch(err => {
        if (signal?.aborted) return;
        if (err instanceof ApiError && (err.status === 404 || err.status === 403)) setHidden(true);
        else setError(`AI promoters couldn't load: ${getErrorMessage(err)}`);
      });
  }, [worldId]);

  useEffect(() => {
    const controller = new AbortController();
    load(controller.signal);
    return () => controller.abort();
  }, [load]);

  const run = useCallback(async (key: string, action: () => Promise<void>) => {
    if (inFlight.current) return;
    inFlight.current = true;
    setBusy(key);
    setError(null);
    try {
      await action();
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      inFlight.current = false;
      setBusy(null);
    }
  }, [load]);

  if (hidden) return null;
  if (!data) {
    return error ? (
      <div className={panelClass}>
        <StatusBanner as="p" variant="inline" tone="error" className="text-sm">{error}</StatusBanner>
      </div>
    ) : null;
  }

  const active = data.bots.filter(b => !b.revoked_at);
  const full = active.length >= data.max_bots;

  const copy = async (text: string) => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(text);
    } catch {
      setCopied(null);
    }
  };

  return (
    <section className={panelClass} aria-labelledby="bot-seats-title">
      <div className="flex items-center justify-between mb-2">
        <SectionHeading as="h2" variant="panel" id="bot-seats-title" className="text-sm font-bold text-gray-200">AI promoters</SectionHeading>
        <span className="text-xs text-gray-500">{active.length} of {data.max_bots}</span>
      </div>
      <p className="text-xs text-gray-400 mb-3">
        Let an outside AI agent run a promotion here. It gets a token that can read this world and run only its
        own promotion. It can't advance the day, change settings or spend your AI budget unless you allow it.
      </p>

      {error && <StatusBanner as="p" variant="inline" tone="error" className="text-sm mb-2">{error}</StatusBanner>}

      {fresh && (
        <div className="mb-3 rounded border border-amber-800 bg-panel p-3" role="status">
          <p className="text-xs text-amber-300 mb-1">
            {fresh.bot.name}'s token. Copy it now; it won't be shown again.
          </p>
          <code className="block break-all text-xs text-gray-100 mb-2" data-testid="bot-token">{fresh.token}</code>
          <p className="text-xs text-gray-400 mb-1">
            An agent on the web, such as ChatGPT or Claude: add a custom connector with this address. It opens a page
            that asks for the token.
          </p>
          <code className="block break-all text-xs text-gray-100 mb-2" data-testid="bot-web-address">{`${serverUrl()}/mcp`}</code>
          <p className="text-xs text-gray-400 mb-1">An agent that runs on a computer:</p>
          <pre className="text-[11px] text-gray-300 whitespace-pre-wrap break-all mb-2">{mcpConfig(fresh.token)}</pre>
          <div className="flex flex-wrap gap-2">
            {([['Copy token', fresh.token], ['Copy address', `${serverUrl()}/mcp`],
              ['Copy setup', mcpConfig(fresh.token)]] as const).map(([label, text]) => (
              <button key={label} type="button" className={`${smallButton} bg-amber-700 hover:bg-amber-600 text-white`}
                onClick={() => copy(text)}>
                {copied === text ? 'Copied' : label}
              </button>
            ))}
            <button type="button" className={`${smallButton} bg-gray-800 hover:bg-gray-700 text-gray-200`}
              onClick={() => { setFresh(null); setCopied(null); }}>
              Done
            </button>
          </div>
        </div>
      )}

      {active.length > 0 && (
        <ul className="space-y-2 mb-3">
          {active.map(bot => (
            <li key={bot.id} className="flex items-center justify-between gap-2 text-sm">
              <div className="min-w-0">
                <p className="text-gray-100 truncate">{bot.name}</p>
                <p className="text-xs text-gray-500 truncate">
                  {bot.federation_name ?? 'No promotion'} · {bot.last_used_at ? `last seen ${bot.last_used_at.slice(0, 10)}` : 'not connected yet'}
                </p>
              </div>
              <div className="flex gap-1.5 shrink-0">
                <button type="button" disabled={busy !== null}
                  className={`${smallButton} bg-gray-800 hover:bg-gray-700 text-gray-200`}
                  aria-label={`New token for ${bot.name}`}
                  onClick={() => run(`rotate-${bot.id}`, async () => {
                    setFresh(await api.rotateBotToken(worldId, bot.id));
                    setCopied(null);
                  })}>
                  New token
                </button>
                <button type="button" disabled={busy !== null}
                  className={`${smallButton} bg-red-900/60 hover:bg-red-800 text-red-100`}
                  aria-label={`Remove ${bot.name}`}
                  onClick={() => run(`remove-${bot.id}`, async () => {
                    await api.removeBot(worldId, bot.id);
                    if (fresh?.bot.id === bot.id) setFresh(null);
                  })}>
                  Remove
                </button>
              </div>
            </li>
          ))}
        </ul>
      )}

      <form className="flex gap-2 mb-3" onSubmit={e => {
        e.preventDefault();
        const trimmed = name.trim();
        if (!trimmed || full) return;
        run('add', async () => {
          setFresh(await api.addBot(worldId, trimmed));
          setCopied(null);
          setName('');
        });
      }}>
        <label className="sr-only" htmlFor="bot-name">AI promoter name</label>
        <input id="bot-name" value={name} onChange={e => setName(e.target.value)} maxLength={60}
          placeholder={full ? 'All seats taken' : 'Name, e.g. Robo Booker'} disabled={full}
          className="flex-1 min-w-0 bg-panel border border-gray-800 rounded px-2 py-1 text-sm text-gray-100" />
        <button type="submit" disabled={busy !== null || full || !name.trim()}
          className={`${smallButton} bg-amber-700 hover:bg-amber-600 text-white`}>
          Add
        </button>
      </form>

      <label className="flex items-start gap-2 text-xs text-gray-300">
        <input type="checkbox" checked={data.uses_world_ai} disabled={busy !== null}
          onChange={e => {
            const next = e.target.checked;
            run('ai', async () => { await api.setBotsUseWorldAI(worldId, next); });
          }} />
        <span>Let AI promoters' moves use this world's AI storytelling budget. Off means their moves use the
          built-in rules; the agents think on their own model either way.</span>
      </label>
    </section>
  );
}
