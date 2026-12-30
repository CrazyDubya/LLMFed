import { useEffect, useRef, useState } from 'react';
import { skipToken, useQuery } from '@tanstack/react-query';
import { useNavigate } from 'react-router-dom';
import { useAuth } from '../context/AuthContext';
import { useGame } from '../context/GameContext';
import { api, type CustomScenario, type ManagerStyle, type Player, type PlayerOptions, type PlayerType } from '../api/client';
import ChangePasswordForm from '../components/ChangePasswordForm';
import ContentPackPicker from '../components/ContentPackPicker';
import InviteJoin from '../components/InviteJoin';
import type { ContentPack } from '../utils/contentPack';
import { scenarioProblem } from '../utils/scenarioFile';
import WorldStartPicker, { type WorldStart } from '../components/WorldStartPicker';
import { HISTORY_CHOICES } from '../utils/history';
import { ConfirmButton, EmptyState, Tabs, tabPanelProps } from '../components/ui';
import { inviteCodeFrom } from '../utils/inviteLink';
import { getErrorMessage } from '../utils/errors';

type SetupSection = 'continue' | 'new' | 'join' | 'watch' | 'account';

const SEAT_CHOICES = [2, 3, 4, 5, 6, 7, 8] as const;
const DEFAULT_SEATS = 5;

const SECTIONS: ReadonlyArray<{ key: SetupSection; label: string }> = [
  { key: 'continue', label: 'Continue' },
  { key: 'new', label: 'New world' },
  { key: 'join', label: 'Join' },
  { key: 'watch', label: 'Watch' },
  { key: 'account', label: 'Account' },
];

/** Paste an invite link or code, then see which world it opens and join or watch it. */
function InviteLookup({ purpose }: { purpose: 'join' | 'watch' }) {
  const [text, setText] = useState('');
  const [code, setCode] = useState('');
  const fieldId = `invite-${purpose}`;
  return (
    <div className="space-y-4">
      <form
        aria-label={purpose === 'join' ? 'Join a shared world' : 'Watch a shared world'}
        className="space-y-2"
        onSubmit={e => {
          e.preventDefault();
          setCode(inviteCodeFrom(text));
        }}
      >
        <label htmlFor={fieldId} className="block text-sm text-gray-400">Invite link or code</label>
        <div className="flex flex-col gap-2 sm:flex-row">
          <input
            id={fieldId}
            type="text"
            value={text}
            onChange={e => setText(e.target.value)}
            className="min-w-0 flex-1 p-2.5 bg-surface border border-gray-700 rounded text-white text-sm focus:border-amber-500 focus:outline-none"
            placeholder="Paste what the host sent you"
          />
          <button
            type="submit"
            disabled={!inviteCodeFrom(text)}
            className="px-4 py-2 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-sm font-semibold rounded transition-colors"
          >
            Look it up
          </button>
        </div>
      </form>
      {code && <InviteJoin key={code} code={code} />}
    </div>
  );
}

/** Generate, copy once, or revoke the signed-in user's personal API key. */
function AccountApiKeyPanel() {
  const [generatedKey, setGeneratedKey] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);
  const [statusMessage, setStatusMessage] = useState('');
  const [error, setError] = useState('');
  const [generating, setGenerating] = useState(false);
  const [revoking, setRevoking] = useState(false);
  const copyTimerRef = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);

  useEffect(() => () => {
    if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
  }, []);

  const handleGenerate = async () => {
    setGenerating(true);
    setError('');
    setStatusMessage('');
    setCopied(false);
    try {
      const res = await api.generateApiKey();
      setGeneratedKey(res.api_key);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setGenerating(false);
    }
  };

  const handleCopy = async () => {
    if (!generatedKey) return;
    try {
      await navigator.clipboard?.writeText(generatedKey);
      setCopied(true);
      if (copyTimerRef.current) clearTimeout(copyTimerRef.current);
      copyTimerRef.current = setTimeout(() => setCopied(false), 1500);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const handleRevoke = async () => {
    setRevoking(true);
    setError('');
    setStatusMessage('');
    setCopied(false);
    try {
      const res = await api.revokeApiKey();
      setGeneratedKey(null);
      setStatusMessage(res.message || 'API key revoked.');
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setRevoking(false);
    }
  };

  const busy = generating || revoking;

  return (
    <section aria-labelledby="api-key-heading" className="bg-panel rounded-lg p-6 sm:p-8 border border-gray-800 mb-6">
      <h2 id="api-key-heading" className="text-2xl text-white">Personal API Key</h2>
      <p className="mt-2 text-sm text-gray-400">
        Use a personal API key to authenticate CLI tools and bot scripts.
      </p>

      {generatedKey && (
        <div className="mt-6">
          <div className="bg-inset border border-line p-4 flex items-center justify-between gap-4">
            <code className="min-w-0 flex-1 font-mono text-sm text-white truncate select-all">
              {generatedKey}
            </code>
            <button
              type="button"
              onClick={handleCopy}
              className="shrink-0 px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white text-xs font-semibold uppercase tracking-wide rounded transition-colors"
            >
              {copied ? 'Copied' : 'Copy Key'}
            </button>
          </div>
          <p className="mt-2.5 text-xs text-amber-300">
            Save this key now. It will not be shown again.
          </p>
        </div>
      )}

      {statusMessage && (
        <p role="status" className="mt-4 text-sm text-gray-300">{statusMessage}</p>
      )}

      {error && (
        <p role="alert" className="mt-4 text-sm text-red-400">{error}</p>
      )}

      <div className="mt-8 pt-6 border-t border-gray-800 flex flex-wrap items-center justify-between gap-4">
        <button
          type="button"
          onClick={handleGenerate}
          disabled={busy}
          className="px-5 py-2.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-xs font-semibold uppercase tracking-wide rounded transition-colors"
        >
          {generating ? 'Generating...' : 'Generate API Key'}
        </button>
        <ConfirmButton
          label={revoking ? 'Revoking...' : 'Revoke Key'}
          question="Revoke your current API key? Any CLI or bot using it will stop working."
          confirmLabel="Revoke Key"
          onConfirm={handleRevoke}
          disabled={busy}
          className="px-5 py-2.5 bg-transparent border border-gray-700 hover:border-red-500 text-gray-300 hover:text-red-400 disabled:opacity-50 text-xs font-semibold uppercase tracking-wide rounded transition-colors"
        />
      </div>
    </section>
  );
}

export default function GameSetupPage() {
  const { user, logout } = useAuth();
  const [changingPassword, setChangingPassword] = useState(false);
  const { savedWorldId, savedWorldIds, setGame } = useGame();
  const navigate = useNavigate();
  const { data: savedPlayer, isSuccess: canContinue, isError: saveUnavailable } = useQuery({
    queryKey: ['savedPlayer', user?.id, savedWorldId],
    queryFn: savedWorldId ? () => api.getMyPlayer(savedWorldId) : skipToken,
    retry: false,
  });
  const { data: checkpoints = [] } = useQuery({
    queryKey: ['checkpoints', user?.id],
    queryFn: user ? ({ signal }) => api.listSnapshots(undefined, signal) : skipToken,
    retry: false,
  });
  const { data: watching = [] } = useQuery({
    queryKey: ['watching', user?.id],
    queryFn: user ? ({ signal }) => api.listWatching(signal) : skipToken,
    retry: false,
  });
  const [branchingId, setBranchingId] = useState<string | null>(null);
  const [branchError, setBranchError] = useState('');
  const [openingWorldId, setOpeningWorldId] = useState<string | null>(null);
  const [reopenError, setReopenError] = useState('');
  const branchingInFlight = useRef(false);

  const otherWorldIds = savedWorldIds.filter(id => id !== savedWorldId);
  const hasSomethingToContinue = (savedWorldId && canContinue) || otherWorldIds.length > 0 || checkpoints.length > 0;
  const [picked, setPicked] = useState<SetupSection | null>(null);
  const worldLabel = (id: string) => {
    const match = checkpoints.find(c => c.world_id === id && c.world_name);
    return match ? match.world_name : `Timeline ${id.slice(0, 8)}`;
  };

  const reopenWorld = async (targetWorldId: string) => {
    if (openingWorldId !== null) return;
    setOpeningWorldId(targetWorldId);
    setReopenError('');
    try {
      const player = await api.getMyPlayer(targetWorldId);
      openGame(targetWorldId, player);
    } catch (err) {
      setReopenError(getErrorMessage(err));
    } finally {
      setOpeningWorldId(null);
    }
  };

  const [step, setStep] = useState<'mode' | PlayerType>('mode');
  const current: SetupSection = step !== 'mode' ? 'new' : picked ?? (hasSomethingToContinue ? 'continue' : 'new');
  const [worldName, setWorldName] = useState('My Wrestling World');
  const [fedName, setFedName] = useState('');
  const [fedDesc, setFedDesc] = useState('');
  const [wrestlerName, setWrestlerName] = useState('');
  const [wrestlerGimmick, setWrestlerGimmick] = useState('');
  const [wrestlerStyle, setWrestlerStyle] = useState('allrounder');
  const [managerName, setManagerName] = useState('');
  const [catchphrase, setCatchphrase] = useState('');
  const [managerStyle, setManagerStyle] = useState<ManagerStyle>('scheming_manager');
  const [managerSide, setManagerSide] = useState('heel');
  const [alignment, setAlignment] = useState('face');
  const [division, setDivision] = useState<'male' | 'female' | 'non_binary'>('male');
  const [intergender, setIntergender] = useState(false);
  const [hired, setHired] = useState(false);
  const [pack, setPack] = useState<ContentPack | null>(null);
  const [shared, setShared] = useState(false);
  const [seats, setSeats] = useState(DEFAULT_SEATS);
  const [starterRosters, setStarterRosters] = useState(true);
  const [historyYears, setHistoryYears] = useState(0);
  const [start, setStart] = useState<WorldStart>({ kind: 'classic' });
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);
  const openGame = (worldId: string, player: Player, extraWorldIds?: string[]) => {
    setGame(worldId, player, extraWorldIds);
    navigate(`/${player.player_type}`);
  };

  const openCheckpointBranch = async (snapshotId: string) => {
    if (branchingInFlight.current) return;
    branchingInFlight.current = true;
    setBranchingId(snapshotId);
    setBranchError('');
    try {
      const res = await api.branchFromSnapshot(snapshotId);
      if (!res.player) {
        setBranchError('Branch created, but no playable identity was attached.');
        return;
      }
      openGame(res.world_id, res.player, res.original_world_id ? [res.original_world_id] : undefined);
    } catch (err) {
      setBranchError(getErrorMessage(err));
    } finally {
      branchingInFlight.current = false;
      setBranchingId(null);
    }
  };

  const startGame = async (playerType: PlayerType) => {
    if (start.kind === 'scenario' && !start.scenario) {
      setError('Pick a scenario first, or choose another way to start.');
      return;
    }
    const wrong = start.kind === 'custom' ? scenarioProblem(start.custom) : null;
    if (wrong) {
      setError(wrong);
      return;
    }
    setLoading(true);
    setError('');
    try {
      const playerData: PlayerOptions = { player_type: playerType };

      if (playerType === 'promoter') {
        if (hired) playerData.hired = true;
        else {
          playerData.federation_name = fedName || 'My Wrestling Federation';
          playerData.federation_description = fedDesc;
        }
      } else if (playerType === 'manager') {
        playerData.manager_name = managerName.trim() || 'The Agent';
        playerData.manager_archetype = managerStyle;
        playerData.manager_alignment = managerSide;
        if (catchphrase.trim()) playerData.manager_catchphrase = catchphrase.trim();
      } else {
        playerData.wrestler_name = wrestlerName || 'The Rookie';
        playerData.wrestler_gimmick = wrestlerGimmick;
        playerData.wrestler_alignment = alignment;
        playerData.wrestler_style = wrestlerStyle;
        playerData.wrestler_gender = division;
      }

      const world: {
        name: string; is_multiplayer?: boolean; max_players?: number; premise?: string; scenario?: string;
        custom_scenario?: CustomScenario;
        history_years?: number; world_config?: Record<string, unknown>;
      } =
        shared ? { name: worldName, is_multiplayer: true, max_players: seats } : { name: worldName };
      const config: Record<string, unknown> = {};
      if (intergender) config.intergender = true;
      if (pack) config.content_pack = pack;
      if (shared && starterRosters) config.starter_rosters = true;
      if (Object.keys(config).length) world.world_config = config;
      if (start.kind === 'premise' && start.premise.trim()) world.premise = start.premise.trim();
      if (start.kind === 'scenario' && start.scenario) world.scenario = start.scenario;
      if (start.kind === 'custom') world.custom_scenario = start.custom;
      if (historyYears) world.history_years = historyYears;
      const player = await api.createNewGame({ world, player: playerData });
      openGame(player.world_id, player);
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="min-h-screen bg-surface p-8">
      <div className="max-w-2xl mx-auto">
        <div className="flex flex-wrap justify-between items-center gap-y-2 mb-8">
          <h1 className="text-3xl font-bold text-amber-400">Your Worlds</h1>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
            <button type="button" onClick={() => navigate('/puzzle')} className="text-sm text-gray-400 hover:text-gray-200">Booking puzzle of the day</button>
            <span className="text-gray-400">{user?.username}</span>
            <button type="button" aria-expanded={changingPassword} onClick={() => setChangingPassword(open => !open)} className="text-sm text-gray-400 hover:text-gray-200">Password</button>
            <button onClick={logout} className="text-sm text-gray-500 hover:text-gray-300">Logout</button>
          </div>
        </div>
        {changingPassword && <ChangePasswordForm onClose={() => setChangingPassword(false)} />}

        {step === 'mode' && (
          <Tabs
            tabs={SECTIONS}
            active={current}
            onChange={setPicked}
            label="What to do"
            idPrefix="setup"
            className="mb-6"
          />
        )}

        <div {...tabPanelProps(current, 'setup')} className="focus:outline-none">
        {current === 'continue' && !hasSomethingToContinue && (
          <EmptyState
            title="Nothing to continue yet"
            action={(
              <button
                type="button"
                onClick={() => setPicked('new')}
                className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white text-sm font-semibold rounded transition-colors"
              >
                Start a new world
              </button>
            )}
          >
            Start a new world, or join one with an invite from its host.
          </EmptyState>
        )}

        {current === 'continue' && savedWorldId && canContinue && (
          <div className="bg-panel rounded-lg p-6 border border-gray-800 mb-6 flex items-center justify-between">
            <h2 className="text-xl text-white">Saved Game</h2>
            <button
              onClick={() => openGame(savedWorldId, savedPlayer)}
              className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white font-semibold rounded transition-colors"
            >
              Continue
            </button>
          </div>
        )}
        {current === 'continue' && saveUnavailable && (
          <p role="status" className="text-gray-400 text-sm mb-6">Could not load your saved game.</p>
        )}

        {current === 'continue' && otherWorldIds.length > 0 && (
          <div className="bg-panel rounded-lg p-6 border border-gray-800 mb-6">
            <h2 className="text-xl text-white mb-1">Other Timelines</h2>
            <p className="text-xs text-gray-400 mb-4">
              Return to your original world or switch between previously opened branches.
            </p>
            {reopenError && (
              <p role="alert" className="text-red-400 text-sm mb-3">{reopenError}</p>
            )}
            <ul className="space-y-2">
              {otherWorldIds.map(id => (
                <li
                  key={id}
                  className="bg-surface border border-gray-800 rounded p-3 flex items-center justify-between gap-3"
                >
                  <span className="text-white font-medium truncate">{worldLabel(id)}</span>
                  <button
                    type="button"
                    onClick={() => reopenWorld(id)}
                    disabled={openingWorldId !== null}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 disabled:bg-gray-900 text-white text-sm font-semibold rounded transition-colors shrink-0"
                  >
                    {openingWorldId === id ? 'Opening...' : 'Reopen'}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {current === 'continue' && checkpoints.length > 0 && (
          <div className="bg-panel rounded-lg p-6 border border-gray-800 mb-6">
            <h2 className="text-xl text-white mb-1">Saved Checkpoints</h2>
            <p className="text-xs text-gray-400 mb-4">
              Reopen a checkpoint in a separate what-if branch without changing your original world.
            </p>
            {branchError && (
              <p role="alert" className="text-red-400 text-sm mb-3">{branchError}</p>
            )}
            <ul className="space-y-2">
              {checkpoints.map(snap => (
                <li
                  key={snap.snapshot_id}
                  className="bg-surface border border-gray-800 rounded p-3 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-white font-medium truncate">
                      {snap.name || 'Unnamed checkpoint'}
                    </div>
                    <div className="text-xs text-gray-400">
                      {snap.world_name} · {snap.game_date} · Tick {snap.tick}
                    </div>
                  </div>
                  <button
                    type="button"
                    onClick={() => openCheckpointBranch(snap.snapshot_id)}
                    disabled={branchingId !== null}
                    className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-sm font-semibold rounded transition-colors shrink-0"
                  >
                    {branchingId === snap.snapshot_id ? 'Opening...' : 'Open Branch'}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {current === 'watch' && watching.length > 0 && (
          <div className="bg-panel rounded-lg p-6 border border-gray-800 mb-6">
            <h2 className="text-xl text-white mb-4">Worlds You Watch</h2>
            <ul className="space-y-2">
              {watching.map(w => (
                <li
                  key={w.world_id}
                  className="bg-surface border border-gray-800 rounded p-3 flex items-center justify-between gap-3"
                >
                  <div className="min-w-0">
                    <div className="text-white font-medium truncate">{w.name}</div>
                    <div className="text-xs text-gray-400">{w.current_game_date}</div>
                  </div>
                  <button
                    type="button"
                    onClick={() => navigate(`/watch/${w.world_id}`)}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-white text-sm font-semibold rounded transition-colors shrink-0"
                  >
                    Watch
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}

        {current === 'join' && (
          <section aria-labelledby="join-heading" className="bg-panel rounded-lg p-6 border border-gray-800 mb-6 space-y-3">
            <div>
              <h2 id="join-heading" className="text-xl text-white">Join a Shared World</h2>
              <p className="text-xs text-gray-400">Paste the invite link or code its host sent you.</p>
            </div>
            <InviteLookup purpose="join" />
          </section>
        )}

        {current === 'watch' && (
          <section aria-labelledby="watch-heading" className="bg-panel rounded-lg p-6 border border-gray-800 mb-6 space-y-3">
            <div>
              <h2 id="watch-heading" className="text-xl text-white">Watch a World</h2>
              <p className="text-xs text-gray-400">Watchers follow the shows and news but play no part. Paste a watch invite from the host.</p>
            </div>
            <InviteLookup purpose="watch" />
          </section>
        )}

        {current === 'account' && <AccountApiKeyPanel />}

        {/* World Name */}
        {current === 'new' && (
        <div className="bg-panel rounded-lg p-6 border border-gray-800 mb-6">
          <h2 className="text-xl text-white mb-4"><label htmlFor="world-name">World Name</label></h2>
          <input
            id="world-name"
            type="text"
            value={worldName}
            onChange={e => setWorldName(e.target.value)}
            className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
            placeholder="Name your wrestling world..."
          />
          <label className="mt-3 flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
            <input
              type="checkbox"
              checked={shared}
              onChange={e => setShared(e.target.checked)}
              className="mt-1 accent-amber-500"
            />
            <span>
              Shared world
              <span className="block text-xs text-gray-500">
                Play with friends and AI agents, each running a rival promotion or a wrestler, or just watching.
              </span>
            </span>
          </label>
          {shared && (
            <div className="mt-3 ml-6 space-y-3">
              <label className="flex items-center gap-2 text-sm text-gray-300">
                Players, including you
                <select
                  value={seats}
                  onChange={e => setSeats(Number(e.target.value))}
                  className="bg-surface border border-gray-700 rounded px-2 py-1 text-white"
                >
                  {SEAT_CHOICES.map(n => <option key={n} value={n}>{n}</option>)}
                </select>
              </label>
              <p className="text-xs text-gray-500">
                Up to four of them can be AI agents. You add those from the World tab once you're in.
              </p>
              <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                <input
                  type="checkbox"
                  checked={starterRosters}
                  onChange={e => setStarterRosters(e.target.checked)}
                  className="mt-1 accent-amber-500"
                />
                <span>
                  Starter rosters
                  <span className="block text-xs text-gray-500">
                    Every promoter begins with eight evenly matched wrestlers. Off, you all start empty and share
                    a handful of free agents.
                  </span>
                </span>
              </label>
            </div>
          )}
          <label className="mt-3 flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
            <input
              type="checkbox"
              checked={intergender}
              onChange={e => setIntergender(e.target.checked)}
              className="mt-1 accent-amber-500"
            />
            <span>
              Intergender matches
              <span className="block text-xs text-gray-500">
                Let men and women wrestle each other. Off, they have their own matches and titles.
              </span>
            </span>
          </label>
          <WorldStartPicker value={start} onChange={setStart} />
          <div className="mt-4"><ContentPackPicker value={pack} onChange={setPack} /></div>
          <div className="mt-4">
            <label htmlFor="history-years" className="text-sm text-gray-300 block mb-1">Start with a past</label>
            <select
              id="history-years"
              value={historyYears}
              onChange={e => setHistoryYears(Number(e.target.value))}
              className="w-full p-2 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
            >
              {HISTORY_CHOICES.map(c => <option key={c.years} value={c.years}>{c.label}</option>)}
            </select>
            <p className="text-xs text-gray-500 mt-1">
              Retired legends, title histories, a Hall of Fame and old grudges your wrestlers remember.
            </p>
          </div>
        </div>
        )}

        {current === 'new' && step === 'mode' && (
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-6">
            <button
              onClick={() => setStep('promoter')}
              className="bg-panel rounded-lg p-8 border border-gray-800 hover:border-amber-500 transition-colors text-left group"
            >
              <div className="text-4xl mb-4">&#127919;</div>
              <h2 className="text-xl text-white mb-2 group-hover:text-amber-400">Promoter Mode</h2>
              <p className="text-gray-400 text-sm">
                Build a wrestling empire. Book shows, sign talent, create championships,
                and shape storylines. Start from a small indie promotion and grow to global dominance.
              </p>
              <div className="mt-4 text-xs text-gray-500">Management Sim / World Builder</div>
            </button>

            <button
              onClick={() => setStep('wrestler')}
              disabled={start.kind === 'scenario' || start.kind === 'custom'}
              title={start.kind === 'scenario' || start.kind === 'custom' ? 'Scenarios are played as a promoter' : undefined}
              className="bg-panel rounded-lg p-8 border border-gray-800 hover:border-amber-500 transition-colors text-left group disabled:opacity-40 disabled:hover:border-gray-800"
            >
              <div className="text-4xl mb-4">&#128170;</div>
              <h2 className="text-xl text-white mb-2 group-hover:text-amber-400">Wrestler Mode</h2>
              <p className="text-gray-400 text-sm">
                Create your character. Train skills, cut promos, form alliances,
                chase championships. Start as an unknown rookie and become a legend.
              </p>
              <div className="mt-4 text-xs text-gray-500">Character RPG / Career Mode</div>
            </button>

            <button
              onClick={() => setStep('manager')}
              disabled={start.kind === 'scenario' || start.kind === 'custom'}
              title={start.kind === 'scenario' || start.kind === 'custom' ? 'Scenarios are played as a promoter' : undefined}
              className="bg-panel rounded-lg p-8 border border-gray-800 hover:border-amber-500 transition-colors text-left group disabled:opacity-40 disabled:hover:border-gray-800"
            >
              <div className="text-4xl mb-4">&#128188;</div>
              <h2 className="text-xl text-white mb-2 group-hover:text-amber-400">Manager Mode</h2>
              <p className="text-gray-400 text-sm">
                Sign wrestlers from any promotion, do their talking, push the bookers for title shots
                and live off your cut of their pay.
              </p>
              <div className="mt-4 text-xs text-gray-500">Talent Agency / Mouthpiece</div>
            </button>
          </div>
        )}

        {step === 'promoter' && (
          <div className="bg-panel rounded-lg p-6 border border-gray-800">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-xl text-white">{hired ? 'Get Hired' : 'Create Your Federation'}</h2>
              <button onClick={() => setStep('mode')} className="text-gray-500 hover:text-gray-300 text-sm">Back</button>
            </div>
            <div className="space-y-4">
              <label className="flex items-start gap-2 text-sm text-gray-300 cursor-pointer">
                <input type="checkbox" className="mt-1 accent-amber-500" checked={hired} disabled={start.kind === 'scenario' || start.kind === 'custom'}
                  onChange={e => setHired(e.target.checked)} />
                <span>
                  Get hired instead
                  <span className="block text-xs text-gray-500">
                    Run somebody else's promotion. Its owner judges you each quarter and can sack you, and then you look for the next job.
                  </span>
                </span>
              </label>
              {!hired && <div>
                <label htmlFor="setup-federation-name" className="text-sm text-gray-400 block mb-1">Federation Name</label>
                <input id="setup-federation-name"
                  type="text"
                  value={fedName}
                  onChange={e => setFedName(e.target.value)}
                  className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  placeholder="e.g. Apex Pro Wrestling"
                />
              </div>}
              {!hired && <div>
                <label htmlFor="setup-description" className="text-sm text-gray-400 block mb-1">Description</label>
                <textarea id="setup-description"
                  value={fedDesc}
                  onChange={e => setFedDesc(e.target.value)}
                  className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none h-24 resize-none"
                  placeholder="A new indie promotion focused on..."
                />
              </div>}
              {error && <p className="text-red-400 text-sm">{error}</p>}
              <button
                onClick={() => startGame('promoter')}
                disabled={loading}
                className="w-full py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white font-semibold rounded transition-colors"
              >
                {loading ? 'Creating World...' : 'Start as Promoter'}
              </button>
            </div>
          </div>
        )}

        {step === 'manager' && (
          <form
            className="bg-panel rounded-lg p-6 border border-gray-800 space-y-4"
            onSubmit={e => { e.preventDefault(); void startGame('manager'); }}
          >
            <div className="flex items-center justify-between">
              <h2 className="text-xl text-white">Create Your Manager</h2>
              <button type="button" onClick={() => setStep('mode')} className="text-gray-500 hover:text-gray-300 text-sm">Back</button>
            </div>
            <div>
              <label htmlFor="setup-manager-name" className="text-sm text-gray-400 block mb-1">Your Name</label>
              <input id="setup-manager-name" value={managerName} maxLength={100} onChange={e => setManagerName(e.target.value)}
                className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                placeholder="e.g. Max Vane" />
            </div>
            <div>
              <label htmlFor="setup-catchphrase" className="text-sm text-gray-400 block mb-1">Catchphrase</label>
              <input id="setup-catchphrase" value={catchphrase} maxLength={200} onChange={e => setCatchphrase(e.target.value)}
                className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none" />
            </div>
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
              <div>
                <label htmlFor="setup-manager-style" className="text-sm text-gray-400 block mb-1">Style</label>
                <select id="setup-manager-style" value={managerStyle} onChange={e => setManagerStyle(e.target.value as ManagerStyle)}
                  className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none">
                  <option value="scheming_manager">Schemer</option>
                  <option value="corporate_suit">Suit</option>
                  <option value="flamboyant_mouthpiece">Loudmouth</option>
                  <option value="enforcer_type">Enforcer</option>
                  <option value="old_school">Old school</option>
                </select>
              </div>
              <div>
                <label htmlFor="setup-manager-side" className="text-sm text-gray-400 block mb-1">Alignment</label>
                <select id="setup-manager-side" value={managerSide} onChange={e => setManagerSide(e.target.value)}
                  className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none">
                  <option value="heel">Heel (Villain)</option>
                  <option value="face">Face (Fan Favorite)</option>
                  <option value="tweener">Tweener</option>
                </select>
              </div>
            </div>
            {error && <p className="text-red-400 text-sm">{error}</p>}
            <button type="submit" disabled={loading}
              className="w-full py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white font-semibold rounded transition-colors">
              {loading ? 'Creating World...' : 'Start as Manager'}
            </button>
          </form>
        )}

        {step === 'wrestler' && (
          <div className="bg-panel rounded-lg p-6 border border-gray-800">
            <div className="flex items-center justify-between mb-6">
              <h2 className="text-xl text-white">Create Your Wrestler</h2>
              <button onClick={() => setStep('mode')} className="text-gray-500 hover:text-gray-300 text-sm">Back</button>
            </div>
            <div className="space-y-4">
              <div>
                <label htmlFor="setup-ring-name" className="text-sm text-gray-400 block mb-1">Ring Name</label>
                <input id="setup-ring-name"
                  type="text"
                  value={wrestlerName}
                  onChange={e => setWrestlerName(e.target.value)}
                  className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  placeholder="e.g. Thunder Rose"
                />
              </div>
              <div>
                <label htmlFor="setup-gimmick-character" className="text-sm text-gray-400 block mb-1">Gimmick / Character</label>
                <textarea id="setup-gimmick-character"
                  value={wrestlerGimmick}
                  onChange={e => setWrestlerGimmick(e.target.value)}
                  className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none h-20 resize-none"
                  placeholder="A fierce competitor who..."
                />
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-4">
                <div>
                  <label htmlFor="setup-wrestling-style" className="text-sm text-gray-400 block mb-1">Wrestling Style</label>
                  <select id="setup-wrestling-style"
                    value={wrestlerStyle}
                    onChange={e => setWrestlerStyle(e.target.value)}
                    className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  >
                    <option value="allrounder">All-Rounder</option>
                    <option value="technical">Technical</option>
                    <option value="brawler">Brawler</option>
                    <option value="highflyer">High-Flyer</option>
                    <option value="powerhouse">Powerhouse</option>
                    <option value="showman">Showman</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="setup-alignment" className="text-sm text-gray-400 block mb-1">Alignment</label>
                  <select id="setup-alignment"
                    value={alignment}
                    onChange={e => setAlignment(e.target.value)}
                    className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  >
                    <option value="face">Face (Fan Favorite)</option>
                    <option value="heel">Heel (Villain)</option>
                    <option value="tweener">Tweener</option>
                  </select>
                </div>
                <div>
                  <label htmlFor="setup-division" className="text-sm text-gray-400 block mb-1">Division</label>
                  <select id="setup-division"
                    value={division}
                    onChange={e => setDivision(e.target.value as 'male' | 'female' | 'non_binary')}
                    className="w-full p-3 bg-surface border border-gray-700 rounded text-white focus:border-amber-500 focus:outline-none"
                  >
                    <option value="male">Men's</option>
                    <option value="female">Women's</option>
                    <option value="non_binary">Open (non-binary)</option>
                  </select>
                </div>
              </div>
              {error && <p className="text-red-400 text-sm">{error}</p>}
              <button
                onClick={() => startGame('wrestler')}
                disabled={loading}
                className="w-full py-3 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white font-semibold rounded transition-colors"
              >
                {loading ? 'Creating World...' : 'Start as Wrestler'}
              </button>
            </div>
          </div>
        )}
        </div>
      </div>
    </div>
  );
}
