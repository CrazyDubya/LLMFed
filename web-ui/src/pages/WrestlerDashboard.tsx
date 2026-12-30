import { SectionHeading } from '../components/ui';
import { useState, useCallback, useRef } from 'react';
import { useGame } from '../context/GameContext';
import { Link, useNavigate } from 'react-router';
import { api, type CareerHubResponse, type World, type WrestlerGoal } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { useWorldSocket, type WorldEvent } from '../hooks/useWorldSocket';
import { useWrestlerRefresh } from '../hooks/useWrestlerRefresh';
import { useDayActionReceipt } from '../hooks/useDayActionReceipt';
import AwayDigestPanel from '../components/AwayDigestPanel';
import DayActionReceipt from '../components/DayActionReceipt';
import LiveFeed from '../components/LiveFeed';
import CareerDossierPanel from '../components/CareerDossierPanel';
import UpcomingSchedulePanel from '../components/UpcomingSchedulePanel';
import PromoStudioPanel from '../components/PromoStudioPanel';
import CareerSoFar from '../components/CareerSoFar';
import CareerModePanel from '../components/CareerModePanel';
import BookerTalkPanel from '../components/BookerTalkPanel';
import PlayerTeamPanel from '../components/PlayerTeamPanel';
import FanMailPanel from '../components/FanMailPanel';
import ManagerOffersPanel from '../components/ManagerOffersPanel';
import MyRequestsPanel from '../components/MyRequestsPanel';
import ContractTalksPanel from '../components/ContractTalksPanel';
import SchedulerControls from '../components/SchedulerControls';
import CheckpointsPanel from '../components/CheckpointsPanel';
import LLMPanel from '../components/LLMPanel';
import MultiplayerPanel from '../components/MultiplayerPanel';
import PromotionWarPanel from '../components/PromotionWarPanel';
import ContestPanel from '../components/ContestPanel';
import HistoryPanel from '../components/HistoryPanel';
import FantasyPanel from '../components/FantasyPanel';
import YearInMotion from '../components/YearInMotion';
import MagazinePanel from '../components/MagazinePanel';
import { Button, StatusBanner, Boundary, PageShell, Tabs, cx, inputClass, tabPanelProps } from '../components/ui';
import NotificationBell from '../components/NotificationBell';
import VoiceBackstoryDrawer from '../components/VoiceBackstoryDrawer';
import DreamMatchDrawer from '../components/DreamMatchDrawer';
import { useDocumentTitle } from '../hooks/useDocumentTitle';


type WrestlerTab = 'stats' | 'train' | 'career' | 'world';
const WRESTLER_TABS: ReadonlyArray<{ key: WrestlerTab; label: string }> = [
  { key: 'stats', label: 'Stats' },
  { key: 'train', label: 'Train' },
  { key: 'career', label: 'Career' },
  { key: 'world', label: 'World' },
];

function isCareerHub(value: unknown): value is CareerHubResponse {
  return !!value && typeof value === 'object' && 'wrestler_id' in (value as CareerHubResponse);
}

type CareerGoals = { wrestlerId: string; goals: WrestlerGoal[] | null };

export default function WrestlerDashboard() {
  const { worldId, wrestlerId, clearGame } = useGame();
  const navigate = useNavigate();

  const [wrestler, setWrestler] = useState<any>(null);
  const wrestlerName = wrestler?.name?.trim();
  useDocumentTitle(wrestlerName || 'Wrestler Dashboard', wrestlerName ? 'Wrestler' : null);
  const [career, setCareer] = useState<any>(null);
  const [careerHub, setCareerHub] = useState<CareerHubResponse | null>(null);
  const [careerGoals, setCareerGoals] = useState<CareerGoals | null>(null);
  const latestGoalsRequest = useRef(0);
  const [stats, setStats] = useState<any>(null);
  const [worldData, setWorldData] = useState<World | null>(null);
  // The date is known before the rest has loaded, so panels that follow it can load once instead of twice.
  const [openedOn, setOpenedOn] = useState<{ worldId: string; date?: string } | null>(null);
  const [narrative, setNarrative] = useState<any[]>([]);
  const [federations, setFederations] = useState<any[]>([]);
  const [stableInfo, setStableInfo] = useState<any>(null);
  const [managerInfo, setManagerInfo] = useState<any>(null);
  const [tab, setTab] = useState<WrestlerTab>('stats');
  const [trainingStat, setTrainingStat] = useState('stamina');
  const [trainingPending, setTrainingPending] = useState(false);
  const [voiceDrawerOpen, setVoiceDrawerOpen] = useState(false);
  // In a shared world only the host (or a ready check) moves the day on.
  const [canAdvance, setCanAdvance] = useState(true);
  const trainingInFlight = useRef(false);
  const [error, setError] = useState('');
  const { receipt, dismissReceipt, trackAction, refreshReceipt } = useDayActionReceipt(worldId, wrestlerId);

  const loadGoals = useCallback(async (wrestlerId: string) => {
    const request = ++latestGoalsRequest.current;
    const goals = await api.getWrestlerGoals(wrestlerId).catch(() => null);
    if (request === latestGoalsRequest.current) setCareerGoals({ wrestlerId, goals });
  }, []);

  const loadData = useCallback(async (worldId: string, wrestlerId: string) => {
    const opened = (date?: string) => setOpenedOn(previous => previous?.worldId === worldId ? previous : { worldId, date });
    const requests = [
      api.getWorld(worldId).then(
        world => { opened(world.current_game_date); return world; },
        err => { opened(); throw err; },
      ),
      api.getWrestler(wrestlerId),
      api.getNarrative(worldId, 20),
      api.listFederations(worldId),
      api.getWrestlerStable(wrestlerId).catch(() => null),
      api.getWrestlerManager(wrestlerId).catch(() => null),
      api.getWrestlerHub(worldId, wrestlerId).catch(() => null),
      loadGoals(wrestlerId),
    ] as const;
    const [wd, wData, narr, feds, stbl, mgr, hubData] = await Promise.all(requests).catch(async err => {
      await Promise.allSettled(requests);
      throw err;
    });
    return () => {
      setWorldData(wd);
      setWrestler(wData.wrestler);
      setCareer(wData);
      setCareerHub(isCareerHub(hubData) ? hubData : null);
      setStats(wData.stats);
      setNarrative(narr);
      setFederations(feds);
      setStableInfo(stbl);
      setManagerInfo(mgr);
    };
  }, [loadGoals]);

  const { advancing, advanceDay, onTick, onShowCompleted, onReconnect } =
    useWrestlerRefresh(worldId, wrestlerId, loadData, setError);
  const { connected: wsConnected, eventStore } = useWorldSocket(worldId, {
    onTick: (event: WorldEvent) => {
      if (event.world_id && event.world_id !== worldId) return;
      onTick(event);
      void refreshReceipt();
    },
    onShowCompleted,
    onReconnect,
  });
  const dayActionPending = advancing || trainingPending;

  const advanceManually = async (days: number) => {
    if (!trainingInFlight.current && !advancing && await advanceDay(days)) void refreshReceipt();
  };

  const trainStat = async () => {
    if (!worldId || !wrestlerId || advancing || trainingInFlight.current) return;
    trainingInFlight.current = true;
    setTrainingPending(true);
    try {
      const action = await api.submitAction(worldId, 'train', {
        wrestler_id: wrestlerId,
        stat: trainingStat,
      });
      trackAction(action, `Training ${trainingStat.replaceAll('_', ' ')}`);
      // A guest in a shared world can't move the day on; the training happens when the day does.
      if (canAdvance) await advanceDay(1);
      void refreshReceipt();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      trainingInFlight.current = false;
      setTrainingPending(false);
    }
  };

  const [dreaming, setDreaming] = useState(false);
  const closeDream = useCallback(() => setDreaming(false), []);

  const today = worldData?.current_game_date ?? (openedOn?.worldId === worldId ? openedOn.date : undefined);
  // Panels that follow the date wait for the first read of the world, whatever it says, so they load once.
  const wait = worldData === null && openedOn?.worldId !== worldId;
  const exitGame = () => { clearGame(); navigate('/setup'); };

  const statBar = (label: string, value: number, color = 'amber') => (
    <div className="flex items-center gap-3 py-1">
      <span className="text-gray-400 text-sm w-24 text-right">{label}</span>
      <div className="flex-1 bg-gray-800 rounded-full h-3">
        <div className={`bg-${color}-500 h-3 rounded-full transition-all`} style={{ width: `${value}%` }} />
      </div>
      <span className="text-white text-sm w-8">{value}</span>
    </div>
  );

  if (!worldId || !wrestlerId) {
    return (
      <PageShell mainClassName="p-8 text-center text-gray-400">
        No active game. <button onClick={() => navigate('/setup')} className="text-amber-400">Start a new game</button>
      </PageShell>
    );
  }

  const goals = careerGoals?.wrestlerId === wrestlerId ? careerGoals.goals : undefined;

  const header = (
    <header className="bg-panel border-b border-gray-800 px-4 sm:px-6 py-4">
      <div className="max-w-7xl mx-auto flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
        <div>
          <h1 className="text-2xl font-bold text-amber-400">{wrestler?.name || <span className="inline-block h-6 w-48 animate-pulse rounded bg-gray-800 align-middle"><span className="sr-only">Loading</span></span>}</h1>
          <p className="text-sm text-gray-400">
            Wrestler Mode | {worldData?.current_game_date || '...'} |
            Popularity: {wrestler?.popularity || 0} |
            {wrestler?.alignment && <span className={wrestler.alignment === 'face' ? ' text-blue-400' : wrestler.alignment === 'heel' ? ' text-red-400' : ' text-gray-400'}> {wrestler.alignment.toUpperCase()}</span>}
            <span className={`ml-2 inline-flex items-center gap-1 ${wsConnected ? 'text-green-500' : 'text-red-500'}`}>
              <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-green-500 animate-pulse' : 'bg-red-500'}`} />
              {wsConnected ? 'LIVE' : 'OFFLINE'}
            </span>
          </p>
        </div>
        <div className="flex flex-wrap items-center gap-2">
            <Link
              to={`/wrestlers/${encodeURIComponent(wrestlerId)}`}
              className="px-2.5 py-1.5 border border-gray-700 hover:border-amber-600 text-gray-200 rounded text-sm transition-colors"
            >
              Profile
            </Link>
            <Link
              to="/records"
              className="px-2.5 py-1.5 border border-gray-700 hover:border-amber-600 text-amber-300 rounded text-sm transition-colors"
            >
              Record Book
            </Link>
            <button
              type="button"
              onClick={() => setDreaming(true)}
              className="px-2.5 py-1.5 border border-gray-700 hover:border-amber-600 text-gray-200 rounded text-sm transition-colors"
            >
              Dream Match
            </button>
            {canAdvance && (
              <>
                <Button
                  variant="primary"
                  onClick={() => advanceManually(1)}
                  disabled={dayActionPending}
                >
                  {advancing ? 'Advancing...' : 'Next Day'}
                </Button>
                <button
                  onClick={() => advanceManually(7)}
                  disabled={dayActionPending}
                  className="px-3 sm:px-4 py-2 bg-amber-700 hover:bg-amber-600 disabled:bg-gray-700 text-white rounded text-sm transition-colors"
                >
                  Next Week
                </button>
              </>
            )}
            <NotificationBell />
            <button
              type="button"
              onClick={() => setVoiceDrawerOpen(true)}
              className="px-3 py-1.5 bg-surface border border-gray-700 hover:border-amber-500 text-gray-200 rounded text-xs font-semibold uppercase tracking-wide transition-colors"
            >
              Edit Voice &amp; Backstory
            </button>
            <button onClick={exitGame} className="px-2 py-2 text-gray-500 hover:text-gray-300 text-sm sm:px-0 sm:py-0">Exit</button>
          <span className={`basis-full text-sm sm:basis-auto ${wrestler?.condition > 70 ? 'text-green-400' : wrestler?.condition > 40 ? 'text-yellow-400' : 'text-red-400'}`}>
            Condition: {wrestler?.condition || 0}%
          </span>
        </div>
      </div>
    </header>
  );

  return (
    <PageShell header={header}>

      {error && (
        <div className="max-w-7xl mx-auto px-4 sm:px-6 mt-4">
          <StatusBanner tone="error" onDismiss={() => setError('')}>
            {error}
          </StatusBanner>
        </div>
      )}
      <DayActionReceipt receipt={receipt} onDismiss={dismissReceipt} />
      {worldId && <Boundary name="away digest"><AwayDigestPanel worldId={worldId} kind="wrestler" /></Boundary>}

      <div className="max-w-7xl mx-auto px-4 sm:px-6 mt-6">
        <Tabs
          label="Wrestler screens"
          idPrefix="wrestler"
          className="mb-6"
          tabs={WRESTLER_TABS}
          active={tab}
          onChange={setTab}
        />

        <div {...tabPanelProps(tab, 'wrestler')}>
        {/* Stats Tab */}
        {tab === 'stats' && stats && (
          <div className="grid grid-cols-1 gap-4 sm:gap-6 md:grid-cols-2">
            <div className="bg-panel rounded-lg border border-gray-800 p-4 sm:p-6">
              <SectionHeading as="h2" variant="panel" className="text-white font-medium mb-4">In-Ring Abilities</SectionHeading>
              {statBar('Power', stats.power)}
              {statBar('Speed', stats.speed)}
              {statBar('Technical', stats.technical)}
              {statBar('Aerial', stats.aerial)}
              {statBar('Brawling', stats.brawling)}
              {statBar('Submission', stats.submission)}
              {statBar('Stamina', stats.stamina)}
              {statBar('Toughness', stats.toughness)}
            </div>
            <div className="bg-panel rounded-lg border border-gray-800 p-4 sm:p-6">
              <SectionHeading as="h2" variant="panel" className="text-white font-medium mb-4">Character & Presence</SectionHeading>
              {statBar('Charisma', stats.charisma)}
              {statBar('Mic Skill', stats.mic_skill)}
              {statBar('Psychology', stats.psychology)}
              {statBar('Selling', stats.selling)}

              <div className="mt-6 pt-4 border-t border-gray-800">
                <SectionHeading as="h3" variant="panel" className="text-white font-medium mb-2">Character Info</SectionHeading>
                <div className="space-y-2 text-sm">
                  <p className="text-gray-400">Gimmick: <span className="text-gray-300">{wrestler?.gimmick}</span></p>
                  <p className="text-gray-400">Finisher: <span className="text-gray-300">{wrestler?.finisher_name}</span></p>
                  <p className="text-gray-400">Weight: <span className="text-gray-300">{wrestler?.weight_class}</span></p>
                  <p className="text-gray-400">Age: <span className="text-gray-300">{wrestler?.age}</span></p>
                  {wrestler?.is_injured && <p className="text-red-400 font-medium">INJURED - Return: {wrestler.injury_return_date}</p>}
                </div>
              </div>

              {/* Faction & Manager Info */}
              {(stableInfo?.in_stable || managerInfo?.has_manager) && (
                <div className="mt-6 pt-4 border-t border-gray-800">
                  <SectionHeading as="h3" variant="panel" className="text-white font-medium mb-2">Alliances</SectionHeading>
                  <div className="space-y-3">
                    {stableInfo?.in_stable && (
                      <div className="bg-purple-900/20 border border-purple-800/30 rounded p-3">
                        <div className="flex items-center gap-2 mb-1">
                          <span className="text-purple-300 font-medium">{stableInfo.stable_name}</span>
                          <span className="px-2 py-0.5 rounded text-xs bg-purple-900/50 text-purple-300">{stableInfo.role}</span>
                        </div>
                        <div className="flex gap-4 text-xs text-gray-400">
                          <span>Loyalty: <span className={stableInfo.loyalty >= 60 ? 'text-green-400' : stableInfo.loyalty >= 30 ? 'text-yellow-400' : 'text-red-400'}>{stableInfo.loyalty}</span></span>
                          <span>Influence: {stableInfo.influence}</span>
                        </div>
                      </div>
                    )}
                    {managerInfo?.has_manager && (
                      <div className="bg-cyan-900/20 border border-cyan-800/30 rounded p-3">
                        <div className="flex items-center gap-2 mb-1">
                          <span className="text-cyan-300 font-medium">{managerInfo.manager_name}</span>
                          <span className="px-2 py-0.5 rounded text-xs bg-cyan-900/50 text-cyan-300">{managerInfo.role}</span>
                        </div>
                        <div className="flex gap-4 text-xs text-gray-400">
                          <span>Effectiveness: {managerInfo.effectiveness}%</span>
                          <span>+{managerInfo.charisma_bonus} CHA</span>
                          <span>+{managerInfo.heat_bonus} Heat</span>
                        </div>
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}

        {/* Training Tab */}
        {tab === 'train' && (
          <div className="bg-panel rounded-lg border border-gray-800 p-6 max-w-lg">
            <SectionHeading as="h2" variant="panel" className="text-white font-medium mb-4">Training Session</SectionHeading>
            <p className="text-gray-400 text-sm mb-4">
              Choose a stat to train. Training improves the stat but costs condition.
              Higher stats are harder to improve.
            </p>
            <select
              aria-label="Stat to train"
              value={trainingStat}
              onChange={e => setTrainingStat(e.target.value)}
              className={cx(inputClass, 'py-3 mb-4')}
            >
              <optgroup label="In-Ring">
                <option value="power">Power</option>
                <option value="speed">Speed</option>
                <option value="technical">Technical</option>
                <option value="aerial">Aerial</option>
                <option value="brawling">Brawling</option>
                <option value="submission">Submission</option>
                <option value="stamina">Stamina</option>
                <option value="toughness">Toughness</option>
              </optgroup>
              <optgroup label="Character">
                <option value="charisma">Charisma</option>
                <option value="mic_skill">Mic Skill</option>
                <option value="psychology">Psychology</option>
                <option value="selling">Selling</option>
              </optgroup>
            </select>
            <Button
              variant="primary"
              size="lg"
              onClick={trainStat}
              disabled={dayActionPending || (wrestler?.condition || 0) < 10}
            >
              {wrestler?.condition < 10 ? 'Too Tired to Train' : 'Train!'}
            </Button>
            {stats && (
              <p className="text-gray-500 text-xs mt-2">
                Current {trainingStat}: {stats[trainingStat] ?? '?'} | Condition: {wrestler?.condition}%
              </p>
            )}
          </div>
        )}

        {/* Career Tab */}
        {tab === 'career' && (
          <div className="space-y-6">
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 items-start">
              <div className="lg:col-span-4">
                <Boundary name="career dossier">
                  <CareerDossierPanel
                    wrestlerId={wrestlerId}
                    wrestler={wrestler}
                    career={career}
                    hub={careerHub}
                    goals={goals}
                    onRetryGoals={() => {
                      setCareerGoals(null);
                      void loadGoals(wrestlerId);
                    }}
                  />
                </Boundary>
              </div>
              <div className="lg:col-span-8 flex flex-col gap-4">
                <Boundary name="upcoming schedule" wait={wait}>
                  <UpcomingSchedulePanel
                    worldId={worldId}
                    wrestlerId={wrestlerId}
                    dayKey={today}
                    federationName={careerHub?.federation?.name ?? null}
                    shows={careerHub?.upcoming_shows ?? []}
                    isSigned={Boolean(careerHub?.contract || careerHub?.federation || career?.current_federation)}
                    onActionSubmitted={(action, label) => trackAction(action, label)}
                  />
                </Boundary>
                <Boundary name="promo studio" wait={wait}>
                  <PromoStudioPanel
                    worldId={worldId}
                    wrestlerId={wrestlerId}
                    wrestlerName={wrestler?.name ?? 'You'}
                    dayKey={today}
                    storylines={careerHub?.active_storylines ?? []}
                    recentPromos={careerHub?.recent_promos ?? []}
                    onActionSubmitted={(action, label) => trackAction(action, label)}
                  />
                </Boundary>
              </div>
            </div>

            <div className="bg-panel rounded-lg border border-gray-800 p-6">
              <Boundary name="career so far" wait={wait}><CareerSoFar wrestlerId={wrestlerId} dayKey={today} /></Boundary>
              <Boundary name="contest" wait={wait}><ContestPanel worldId={worldId} dayKey={today} /></Boundary>
              {worldId && <Boundary name="fantasy teams" wait={wait}><FantasyPanel worldId={worldId} dayKey={today} /></Boundary>}
              <Boundary name="year in motion" wait={wait}><YearInMotion worldId={worldId} dayKey={today} /></Boundary>
              <Boundary name="magazine" wait={wait}><MagazinePanel worldId={worldId} dayKey={today} /></Boundary>
              <Boundary name="history"><HistoryPanel worldId={worldId} /></Boundary>
              <Boundary name="career mode" wait={wait}><CareerModePanel worldId={worldId} wrestlerId={wrestlerId} dayKey={today} /></Boundary>
              <Boundary name="tag team" wait={wait}><PlayerTeamPanel worldId={worldId} wrestlerId={wrestlerId} dayKey={today} /></Boundary>
              <Boundary name="booker talk" wait={wait}><BookerTalkPanel worldId={worldId} wrestlerId={wrestlerId} dayKey={today} /></Boundary>
            </div>
          </div>
        )}

        {/* World Tab */}
        {tab === 'world' && (
          <div className="space-y-4">
            <div className="bg-panel rounded-lg border border-gray-800 p-6">
              <SectionHeading as="h2" variant="panel" className="text-white font-medium mb-3">Federations</SectionHeading>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                {federations.map(f => (
                  <div key={f.id} className="bg-surface rounded p-3">
                    <div className="text-amber-400 font-medium">{f.name}</div>
                    <div className="text-xs text-gray-400">
                      Prestige: {f.prestige} | {f.style} | {f.home_region}
                    </div>
                  </div>
                ))}
              </div>
            </div>

            <div className="bg-panel rounded-lg border border-gray-800 p-6">
              <SectionHeading as="h2" variant="panel" className="text-white font-medium mb-3">Recent Events</SectionHeading>
              {narrative.map(n => (
                <div key={n.id} className="py-2 border-b border-gray-800 last:border-0">
                  <span className="text-xs text-gray-500">{n.game_date}</span>
                  <span className={`ml-2 px-1.5 py-0.5 rounded text-xs ${
                    n.event_type === 'show' ? 'bg-amber-900/50 text-amber-300' :
                    n.event_type === 'injury' ? 'bg-red-900/50 text-red-300' :
                    'bg-gray-800 text-gray-300'
                  }`}>{n.event_type}</span>
                  <p className="text-gray-300 text-sm mt-1">{n.description}</p>
                </div>
              ))}
              {narrative.length === 0 && <p className="text-gray-500 text-sm">No events yet. They show up here as the days go by.</p>}
            </div>
          </div>
        )}
        </div>

        {/* Live Feed & Scheduler Controls */}
        <div className="mt-8 grid grid-cols-1 lg:grid-cols-3 gap-4 pb-8">
          <div className="lg:col-span-2 space-y-4">
            <Boundary name="contract talks" wait={wait}><ContractTalksPanel wrestlerId={wrestlerId} dayKey={today} /></Boundary>
            <Boundary name="manager offers" wait={wait}><ManagerOffersPanel worldId={worldId} wrestlerId={wrestlerId} dayKey={today} /></Boundary>
            <Boundary name="my requests" wait={wait}><MyRequestsPanel worldId={worldId} wrestlerId={wrestlerId} dayKey={today} /></Boundary>
            <Boundary name="fan mail" wait={wait}><FanMailPanel worldId={worldId} wrestlerId={wrestlerId} dayKey={today} /></Boundary>
            <Boundary name="live feed"><LiveFeed eventStore={eventStore} connected={wsConnected} /></Boundary>
          </div>
          <div className="space-y-4">
            <Boundary name="multiplayer" wait={wait}><MultiplayerPanel worldId={worldId} dayKey={today} onTurnChange={t => setCanAdvance(!t.shared || t.can_advance)} /></Boundary>
            {worldData?.is_multiplayer && <Boundary name="promotion war" wait={wait}><PromotionWarPanel worldId={worldId} dayKey={today} /></Boundary>}
            <Boundary name="scheduler controls"><SchedulerControls /></Boundary>
            <Boundary name="checkpoints"><CheckpointsPanel worldId={worldId} /></Boundary>
            <Boundary name="AI settings"><LLMPanel worldId={worldId} /></Boundary>
            <button
              onClick={() => navigate('/shows')}
              className="w-full px-4 py-2.5 bg-panel border border-gray-800 hover:border-amber-800 text-amber-400 rounded-lg text-sm transition"
            >
              Shows Hub - View All Results
            </button>
          </div>
        </div>
      </div>
      <VoiceBackstoryDrawer
        wrestlerId={wrestlerId}
        wrestlerName={wrestler?.name}
        open={voiceDrawerOpen}
        onClose={() => setVoiceDrawerOpen(false)}
      />
      {dreaming && <DreamMatchDrawer worldId={worldId} onClose={closeDream} />}
    </PageShell>
  );
}
