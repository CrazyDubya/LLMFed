import { useState } from 'react';
import { useGame } from '../context/GameContext';
import { Link, Navigate, useNavigate, useParams } from 'react-router-dom';
import { api } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { useWorldSocket } from '../hooks/useWorldSocket';
import AdvanceJobControl from '../components/AdvanceJobControl';
import { usePromoterData } from '../hooks/usePromoterData';
import AwayDigestPanel from '../components/AwayDigestPanel';
import DayActionReceipt from '../components/DayActionReceipt';
import LiveFeed from '../components/LiveFeed';
import SchedulerControls from '../components/SchedulerControls';
import CheckpointsPanel from '../components/CheckpointsPanel';
import LLMPanel from '../components/LLMPanel';
import MultiplayerPanel from '../components/MultiplayerPanel';
import LeaguePanel from '../components/LeaguePanel';
import BotSeatsPanel from '../components/BotSeatsPanel';
import ScenarioPanel from '../components/ScenarioPanel';
import PickemPanel from '../components/PickemPanel';
import LiveShowPanel from '../components/LiveShowPanel';
import SeasonPanel from '../components/SeasonPanel';
import PitchInboxPanel from '../components/PitchInboxPanel';
import SchoolPanel from '../components/SchoolPanel';
import BrandsPanel from '../components/BrandsPanel';
import PressPanel from '../components/PressPanel';
import FirstMonthPanel from '../components/FirstMonthPanel';
import PromotionWarPanel from '../components/PromotionWarPanel';
import RivalsPanel from '../components/RivalsPanel';
import WorldSearch from '../components/WorldSearch';
import FormStrip from '../components/FormStrip';
import { useFederationForm } from '../hooks/useFederationForm';
import ExportsPanel from '../components/ExportsPanel';
import RatingsHistoryPanel from '../components/RatingsHistoryPanel';
import WarRoomTab from './promoter-tabs/WarRoomTab';
import NeedsYouPanel from '../components/NeedsYouPanel';
import FactionsTab from './promoter-tabs/FactionsTab';
import RelationshipsTab from './promoter-tabs/RelationshipsTab';
import NewsTab from './promoter-tabs/NewsTab';
import BusinessOfficePanel from '../components/BusinessOfficePanel';
import OwnerTargetsPanel from '../components/OwnerTargetsPanel';
import DebutVignettesPanel from '../components/DebutVignettesPanel';
import RepackagePanel from '../components/RepackagePanel';
import ManagerFitPanel from '../components/ManagerFitPanel';
import FeudTemplatePanel from '../components/FeudTemplatePanel';
import AchievementsPanel from '../components/AchievementsPanel';
import FollowingPanel from '../components/FollowingPanel';
import MerchPanel from '../components/MerchPanel';
import AssistantPanel from '../components/AssistantPanel';
import RankingsPanel from '../components/RankingsPanel';
import TagRankingsPanel from '../components/TagRankingsPanel';
import BriefcasePanel from '../components/BriefcasePanel';
import WorkshopPanel from '../components/WorkshopPanel';
import BookShowForm from './promoter-tabs/BookShowForm';
import ShowsList from './promoter-tabs/ShowsList';
import ReignHistory from './promoter-tabs/ReignHistory';
import AudiencePanel from './promoter-tabs/AudiencePanel';
import TalentOffersTab from './promoter-tabs/TalentOffersTab';
import BackstagePanel from '../components/BackstagePanel';
import IncidentsPanel from '../components/IncidentsPanel';
import RenewalsPanel from '../components/RenewalsPanel';
import DealsPanel from '../components/DealsPanel';
import LockerRoomTab from './promoter-tabs/LockerRoomTab';
import CreativeTab from './promoter-tabs/CreativeTab';
import { AlignmentBadge, CheckboxList, HeatBar, RoleBadge, Skeleton } from '../components/ui';
import PromoterShell from '../components/PromoterShell';
import PromoBattlePanel from '../components/PromoBattlePanel';
import HistoryPanel from '../components/HistoryPanel';
import { TAB_LABELS, tabFromSlug, tabPath, type TabKey } from './promoterScreens';
import { useLockerRoom } from '../hooks/useLockerRoom';
import { useTurnStatus } from '../hooks/useTurnStatus';
import { useCreativePlan } from '../hooks/useCreativePlan';
import NotificationBell from '../components/NotificationBell';
import WrestlerLink from '../components/WrestlerLink';
import InjuryStatus from '../components/InjuryStatus';
import StorylineEditForm from '../components/StorylineEditForm';
import StorylineResolveForm from '../components/StorylineResolveForm';
import { STORYLINE_TYPE_OPTIONS, formatStorylineType } from '../utils/storylines';
import type { Injury } from '../api/client';

export interface Wrestler {
  id: string; name: string; popularity: number; alignment: string;
  condition: number; is_injured: boolean; is_npc: boolean;
  injury_return_date?: string | null; injury?: Injury | null;
}

export type { TabKey } from './promoterScreens';

export default function PromoterDashboard() {
  const { worldId, federationId, clearGame } = useGame();
  const navigate = useNavigate();

  const {
    federation, roster, freeAgents, shows, championships, news, scoutingBoard,
    worldData, storylines, stables, managerBonds, managers, talentMarket,
    audience, retryAudience, loadOlderAudience,
    advancing, dayActionPending, scoutingPending, error, setError,
    receipt, dismissReceipt,
    onTick, onShowCompleted, onReconnect,
    loadData, advanceDay, signWrestler, dissolveStable, setProspectStar, retryScoutingBoard,
    makeTalentOffer,
  } = usePromoterData(worldId, federationId);
  const form = useFederationForm(federationId, worldData?.current_game_date);
  const prospects = scoutingBoard?.entries;
  const starredIds = new Set(prospects?.map(prospect => prospect.wrestler_id));
  const budget: number = federation?.budget ?? 0;
  const roundedBudgetMagnitude = Math.round(Math.abs(budget));
  const isNegativeBudget = budget < 0 && roundedBudgetMagnitude > 0;

  const { screen } = useParams<{ screen?: string }>();
  const tab: TabKey = tabFromSlug(screen) ?? 'warroom';
  const setTab = (next: TabKey) => navigate(tabPath(next));
  // In a shared world only the host (or a ready check) moves the day on.
  const { turn, setTurn } = useTurnStatus(worldId, worldData?.current_game_date);
  const canAdvance = !turn?.shared || turn.can_advance;
  const lockerRoom = useLockerRoom(federationId, worldData?.current_game_date);
  const pendingRequests = lockerRoom.data?.pending_count ?? 0;
  const creativePlan = useCreativePlan(federationId, worldData?.current_game_date, tab === 'creative');
  const [expandedStable, setExpandedStable] = useState<string | null>(null);
  // Form states for management actions
  const [showStableForm, setShowStableForm] = useState(false);
  const [showManagerForm, setShowManagerForm] = useState(false);
  const [showAssignForm, setShowAssignForm] = useState(false);
  const [showStorylineForm, setShowStorylineForm] = useState(false);
  const [editingStorylineId, setEditingStorylineId] = useState<string | null>(null);
  const [resolvingStorylineId, setResolvingStorylineId] = useState<string | null>(null);
  const [storylineActionPending, setStorylineActionPending] = useState<string | null>(null);
  const [formData, setFormData] = useState<any>({});

  const { connected: wsConnected, eventLog } = useWorldSocket(worldId, {
    onTick,
    onShowCompleted,
    onReconnect,
  });

  const exitGame = () => {
    clearGame();
    navigate('/setup');
  };

  // Build lookup maps for roster enrichment
  const stableMemberMap: Record<string, { stableName: string; role: string }> = {};
  for (const s of stables) {
    for (const m of (s.members || [])) {
      stableMemberMap[m.wrestler_id] = { stableName: s.name, role: m.role };
    }
  }
  const managerMap: Record<string, string> = {};
  for (const b of managerBonds) {
    managerMap[b.client_wrestler_id] = b.manager_name;
  }

  if (screen && !tabFromSlug(screen)) {
    return <Navigate to="/promoter" replace />;
  }

  if (!worldId || !federationId) {
    return <div className="p-8 text-center text-gray-400">No active game. <button onClick={() => navigate('/setup')} className="text-amber-400">Start a new game</button></div>;
  }

  const header = (
      <header className="bg-panel border-b border-gray-800 px-4 py-3 sm:px-6 sm:py-4">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-y-3">
          <div>
            <h1 className="text-xl font-bold text-amber-400 sm:text-2xl">{federation?.name || <span className="inline-block h-6 w-48 animate-pulse rounded bg-gray-800 align-middle"><span className="sr-only">Loading</span></span>}</h1>
            <p className="text-sm text-gray-400">
              Promoter Mode | {worldData?.current_game_date || '...'} | Prestige: {federation?.prestige || 0}
              <span className={`ml-2 inline-flex items-center gap-1 ${wsConnected ? 'text-green-500' : 'text-red-500'}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-green-500 animate-pulse' : 'bg-red-500'}`} />
                {wsConnected ? 'LIVE' : 'OFFLINE'}
              </span>
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 sm:gap-4">
            <WorldSearch worldId={worldId} />
            <span className={`basis-full text-sm sm:basis-auto ${isNegativeBudget ? 'text-red-400' : 'text-green-400'}`}>
              Budget: {isNegativeBudget ? '-' : ''}${roundedBudgetMagnitude.toLocaleString()}
            </span>
            {!canAdvance && (
              <Link to={tabPath('world')} className="text-sm text-amber-300 underline-offset-2 hover:underline">
                {turn?.tick_mode === 'ready' ? 'Ready check: mark yourself ready' : 'Waiting on the host to move the day'}
              </Link>
            )}
            {canAdvance && (
              <>
                <button
                  onClick={() => advanceDay(1)}
                  disabled={dayActionPending}
                  className="px-4 py-2 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white rounded text-sm transition-colors"
                >
                  {advancing ? 'Advancing...' : 'Next Day'}
                </button>
                <button
                  onClick={() => advanceDay(7)}
                  disabled={dayActionPending}
                  className="px-4 py-2 bg-amber-700 hover:bg-amber-600 disabled:bg-gray-700 text-white rounded text-sm transition-colors"
                >
                  Next Week
                </button>
                <AdvanceJobControl worldId={worldId} events={eventLog} disabled={dayActionPending} />
              </>
            )}
            <NotificationBell />
            <button onClick={exitGame} className="text-gray-500 hover:text-gray-300 text-sm">Exit</button>
          </div>
        </div>
      </header>
  );

  return (
    <PromoterShell
      tab={tab}
      header={header}
      groupBadge={{ roster: pendingRequests }}
      renderLabel={t => (
        <>
          {TAB_LABELS[t]}
          {t === 'lockerroom' && pendingRequests > 0 && (
            <span className="ml-1.5 rounded-full bg-amber-600 px-1.5 text-xs text-white" aria-label={`${pendingRequests} waiting`}>
              {pendingRequests}
            </span>
          )}
          {t === 'roster' && ` (${roster.length})`}
          {t === 'freeagents' && ` (${freeAgents.length})`}
          {t === 'factions' && stables.length > 0 && ` (${stables.length})`}
        </>
      )}
    >

      {error && (
        <div className="max-w-7xl mx-auto px-6 mt-4">
          <div className="bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm">
            {error} <button onClick={() => setError('')} className="ml-2 text-red-300">dismiss</button>
          </div>
        </div>
      )}
      <DayActionReceipt receipt={receipt} onDismiss={dismissReceipt} />
      {worldId && <AwayDigestPanel worldId={worldId} kind="promoter" />}

      {/* Screen content */}
      <div className="max-w-7xl mx-auto px-6 mt-6">

        {/* ========== WAR ROOM TAB ========== */}
        {tab === 'warroom' && worldId && (
          <NeedsYouPanel worldId={worldId} dayKey={worldData?.current_game_date} onOpen={setTab} />
        )}
        {tab === 'warroom' && federationId && (
          <FirstMonthPanel worldId={worldId} dayKey={worldData?.current_game_date} onOpen={setTab} />
        )}
        {tab === 'warroom' && federationId && (
          <AchievementsPanel federationId={federationId} dayKey={worldData?.current_game_date} />
        )}
        {tab === 'warroom' && (
          <FollowingPanel worldId={worldId} dayKey={worldData?.current_game_date} />
        )}
        {tab === 'warroom' && (
          <AudiencePanel
            data={audience?.data ?? null}
            error={audience?.error}
            pending={audience?.pending}
            retry={retryAudience}
            loadOlder={loadOlderAudience}
          />
        )}
        {tab === 'warroom' && (
          <WarRoomTab
            roster={roster}
            stables={stables}
            managerBonds={managerBonds}
            storylines={storylines}
            stableMemberMap={stableMemberMap}
            managerMap={managerMap}
            loadData={loadData}
            setError={setError}
            setShowStableForm={setShowStableForm}
            setShowManagerForm={setShowManagerForm}
            setShowStorylineForm={setShowStorylineForm}
            setShowAssignForm={setShowAssignForm}
            setFormData={setFormData}
            setTab={setTab}
          />
        )}

        {/* ========== ROSTER TAB ========== */}
        {tab === 'roster' && (
          <div role="region" aria-label="Roster" className="bg-panel rounded-lg border border-gray-800 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-surface">
                <tr className="text-gray-400">
                  <th className="text-left p-3">Name</th>
                  <th className="text-left p-3">Alignment</th>
                  <th className="text-left p-3">Faction</th>
                  <th className="text-left p-3">Manager</th>
                  <th className="text-center p-3">Popularity</th>
                  <th className="text-center p-3">Condition</th>
                  <th className="text-center p-3">Status</th>
                </tr>
              </thead>
              <tbody>
                {roster.map(w => {
                  const faction = stableMemberMap[w.id];
                  const mgr = managerMap[w.id];
                  return (
                    <tr key={w.id} className="border-t border-gray-800 hover:bg-surface/50">
                      <td className="p-3 text-white"><WrestlerLink id={w.id} name={w.name} /><FormStrip entry={form[w.id]} /></td>
                      <td className="p-3"><AlignmentBadge alignment={w.alignment} /></td>
                      <td className="p-3">
                        {faction ? (
                          <span className="text-xs text-purple-300">
                            {faction.stableName} <RoleBadge role={faction.role} />
                          </span>
                        ) : <span className="text-xs text-gray-500">--</span>}
                      </td>
                      <td className="p-3">
                        {mgr ? <span className="text-xs text-cyan-300">{mgr}</span> : <span className="text-xs text-gray-500">--</span>}
                      </td>
                      <td className="p-3 text-center">
                        <div className="w-16 mx-auto bg-gray-800 rounded-full h-2">
                          <div className="bg-amber-500 h-2 rounded-full" style={{ width: `${w.popularity}%` }} />
                        </div>
                        <span className="text-xs text-gray-400">{w.popularity}</span>
                      </td>
                      <td className="p-3 text-center">
                        <span className={w.condition > 70 ? 'text-green-400' : w.condition > 40 ? 'text-yellow-400' : 'text-red-400'}>
                          {w.condition}%
                        </span>
                      </td>
                      <td className="p-3 text-center">
                        <InjuryStatus federationId={federationId} wrestler={w} roster={roster} onChanged={loadData} onError={setError} />
                      </td>
                    </tr>
                  );
                })}
                {roster.length === 0 && (
                  <tr><td colSpan={7} className="p-8 text-center text-gray-500">No wrestlers on roster. Sign some free agents!</td></tr>
                )}
              </tbody>
            </table>
          </div>
        )}
        {tab === 'roster' && federationId && (
          <div className="mt-4 space-y-4">
            <DebutVignettesPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <RepackagePanel federationId={federationId} roster={roster} onDone={loadData} />
            <ManagerFitPanel worldId={worldId} federationId={federationId} dayKey={worldData?.current_game_date} />
          </div>
        )}

        {/* ========== FREE AGENTS TAB ========== */}
        {tab === 'freeagents' && (
          <div className="space-y-4">
            <section aria-labelledby="scouting-shortlist-heading" className="bg-panel rounded-lg border border-gray-800 p-4">
              <h2 id="scouting-shortlist-heading" className="font-semibold text-white">Scouting shortlist</h2>
              <p className="mt-1 text-sm text-gray-400">Star free agents to watch. This list is shared by your federation.</p>
              {scoutingBoard?.loadError && (
                <p role="alert" className="mt-3 text-sm text-red-400">
                  Could not load the scouting shortlist.{' '}
                  <button onClick={retryScoutingBoard} className="text-red-300 underline">Retry</button>
                </p>
              )}
              {!scoutingBoard && <Skeleton lines={2} className="mt-3" label="Loading shortlist" />}
              {prospects?.length === 0 && <p className="mt-3 text-sm text-gray-400">No wrestlers shortlisted yet. Star a free agent below to add them.</p>}
              {!!prospects?.length && (
                <ul className="mt-3 divide-y divide-gray-800 border-t border-gray-800">
                  {prospects.map(({ wrestler_id, wrestler_name, status, signed_federation_name }) => (
                    <li key={wrestler_id} className="flex flex-wrap items-center justify-between gap-2 py-2 text-sm">
                      <div>
                        <p className="text-white">{wrestler_name}</p>
                        {status === 'free_agent' ? <p className="text-green-300">Free agent</p> : (
                          <p className="text-amber-300">
                            Unavailable · {status === 'inactive' ? 'Inactive' : `Signed by ${signed_federation_name}`}
                          </p>
                        )}
                      </div>
                      <button
                        type="button"
                        onClick={() => setProspectStar(wrestler_id, false)}
                        disabled={scoutingPending || scoutingBoard?.loadError}
                        aria-label={`Unstar ${wrestler_name}`}
                        className="rounded border border-gray-700 px-3 py-1 text-xs text-gray-300 enabled:hover:border-amber-400 disabled:opacity-50"
                      >
                        Unstar
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </section>
            <div className="bg-panel rounded-lg border border-gray-800 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-surface">
                  <tr className="text-gray-400">
                    <th className="text-left p-2 sm:p-3">Name</th>
                    <th className="text-left p-2 sm:p-3">Alignment</th>
                    <th className="text-center p-2 sm:p-3">Popularity</th>
                    <th className="hidden text-center p-3 sm:table-cell">Condition</th>
                    <th className="text-center p-2 sm:p-3">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {freeAgents.map(w => {
                    const starred = starredIds.has(w.id);
                    return (
                      <tr key={w.id} className="border-t border-gray-800 hover:bg-surface/50">
                        <td className="p-2 text-white sm:p-3"><WrestlerLink id={w.id} name={w.name} /></td>
                        <td className="p-2 sm:p-3"><AlignmentBadge alignment={w.alignment} /></td>
                        <td className="p-2 text-center text-gray-300 sm:p-3">{w.popularity}</td>
                        <td className="hidden p-3 text-center text-gray-300 sm:table-cell">{w.condition}%</td>
                        <td className="p-2 text-center whitespace-nowrap sm:p-3">
                          <button
                            type="button"
                            onClick={() => setProspectStar(w.id, !starred)}
                            disabled={!prospects || scoutingBoard?.loadError || scoutingPending}
                            aria-label={`Star ${w.name}`}
                            aria-pressed={starred}
                            className={`mr-2 rounded border border-gray-700 px-2 py-0.5 text-lg leading-5 enabled:hover:border-amber-400 disabled:opacity-50 ${starred ? 'text-amber-400' : 'text-gray-300'}`}
                          >
                            {starred ? '★' : '☆'}
                          </button>
                          <button onClick={() => signWrestler(w.id, w.name)} disabled={dayActionPending} className="px-3 py-1 bg-green-700 enabled:hover:bg-green-600 disabled:bg-gray-700 text-white rounded text-xs transition-colors">Sign</button>
                        </td>
                      </tr>
                    );
                  })}
                  {freeAgents.length === 0 && (
                    <tr><td colSpan={5} className="p-8 text-center text-gray-500">No free agents available</td></tr>
                  )}
                </tbody>
              </table>
            </div>
          </div>
        )}

        {tab === 'talent' && federationId && (
          <>
            <RenewalsPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <DealsPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <IncidentsPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <BackstagePanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <PitchInboxPanel worldId={worldId} dayKey={worldData?.current_game_date} />
            <SchoolPanel worldId={worldId} dayKey={worldData?.current_game_date} />
            <BrandsPanel worldId={worldId} dayKey={worldData?.current_game_date} />
            <PromoBattlePanel
              worldId={worldId}
              speakers={roster.map(w => ({ id: w.id, name: w.name }))}
              dayKey={worldData?.current_game_date}
            />
          </>
        )}
        {tab === 'talent' && (
          <TalentOffersTab
            market={talentMarket?.data}
            error={talentMarket?.error}
            budget={budget}
            busy={dayActionPending}
            onSubmit={makeTalentOffer}
            onRetry={loadData}
          />
        )}

        {/* ========== SHOWS TAB ========== */}
        {tab === 'shows' && (
          <ShowsList shows={shows} today={worldData?.current_game_date || '2026-01-01'} bookFormId="book-show" />
        )}
        {worldId && federationId && (
          <BookShowForm key={federationId} id="book-show" federationId={federationId} worldId={worldId}
            visible={tab === 'shows'}
            currentDate={worldData?.current_game_date || '2026-01-01'}
            defaultName={`${federation?.short_name || 'My'} Live Event`}
            defaultVenue={`${federation?.home_region || 'Local'} Arena`}
            refreshShows={loadData} />
        )}

        {/* ========== CHAMPIONSHIPS TAB ========== */}
        {tab === 'titles' && (
          <div className="space-y-3">
            {federationId && <RankingsPanel federationId={federationId} dayKey={worldData?.current_game_date} />}
            {federationId && <TagRankingsPanel federationId={federationId} dayKey={worldData?.current_game_date} />}
            {federationId && <BriefcasePanel federationId={federationId} dayKey={worldData?.current_game_date} />}
            {championships.map(c => (
              <div key={c.id} className="bg-panel rounded-lg border border-gray-800 p-4">
                <h3 className="text-amber-400 font-medium">{c.name}</h3>
                <p className="mt-1 text-sm text-gray-400">
                  {c.current_holder_id ? (
                    <>Champion: <span className="font-medium text-gray-100">{c.holderName ?? 'Unknown'}</span></>
                  ) : 'Vacant'}
                </p>
                <p className="mt-1 text-sm text-gray-400">
                  Prestige: {c.prestige}{c.prestige_label ? ` (${c.prestige_label})` : ''} | Defenses: {c.defenses}
                </p>
                <ReignHistory
                  championshipId={c.id}
                  titleName={c.name}
                  refreshKey={`${c.current_holder_id ?? ''}:${c.defenses}`}
                />
              </div>
            ))}
            {championships.length === 0 && <div className="text-center text-gray-500 py-8">No championships</div>}
          </div>
        )}

        {/* ========== STORYLINES TAB ========== */}
        {tab === 'storylines' && (
          <div className="space-y-3">
            <div className="flex justify-end">
              <button
                onClick={() => { setShowStorylineForm(!showStorylineForm); setFormData({}); }}
                className="px-4 py-2 bg-amber-700 hover:bg-amber-600 text-white rounded text-sm"
              >{showStorylineForm ? 'Cancel' : 'Start Storyline'}</button>
            </div>
            {federationId && <FeudTemplatePanel federationId={federationId} roster={roster} onStarted={loadData} />}
            {showStorylineForm && (
              <div className="bg-panel rounded-lg border border-amber-800/50 p-5">
                <h3 className="text-amber-300 font-semibold mb-4">Start New Storyline</h3>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
                  <div>
                    <label htmlFor="storyline-name" className="text-xs text-gray-400 block mb-1">Name (optional)</label>
                    <input id="storyline-name"
                      className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                      placeholder="Auto-generated if blank"
                      value={formData.sl_name || ''}
                      onChange={e => setFormData({ ...formData, sl_name: e.target.value })}
                    />
                  </div>
                  <div>
                    <label htmlFor="storyline-type" className="text-xs text-gray-400 block mb-1">Type</label>
                    <select id="storyline-type"
                      className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                      value={formData.sl_type || 'feud'}
                      onChange={e => setFormData({ ...formData, sl_type: e.target.value })}
                    >
                      {STORYLINE_TYPE_OPTIONS.map(opt => (
                        <option key={opt.value} value={opt.value}>{opt.label}</option>
                      ))}
                    </select>
                  </div>
                </div>
                <div className="mb-4">
                  <CheckboxList
                    legend="Wrestlers (pick 2 or more)"
                    options={roster.map(w => ({ value: w.id, label: `${w.name} (${w.alignment})` }))}
                    value={formData.sl_wrestlers || []}
                    onChange={ids => setFormData({ ...formData, sl_wrestlers: ids })}
                    emptyText="Sign some wrestlers first."
                  />
                </div>
                <div className="mb-4">
                  <label htmlFor="storyline-description" className="text-xs text-gray-400 block mb-1">Description (optional)</label>
                  <input id="storyline-description"
                    className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                    placeholder="Auto-generated if blank"
                    value={formData.sl_desc || ''}
                    onChange={e => setFormData({ ...formData, sl_desc: e.target.value })}
                  />
                </div>
                <button
                  onClick={async () => {
                    if (!worldId || !formData.sl_wrestlers || formData.sl_wrestlers.length < 2) {
                      setError('Select at least 2 wrestlers'); return;
                    }
                    try {
                      await api.createStoryline(worldId, {
                        wrestler_ids: formData.sl_wrestlers,
                        storyline_type: formData.sl_type || 'feud',
                        name: formData.sl_name || undefined,
                        description: formData.sl_desc || undefined,
                      });
                      setShowStorylineForm(false);
                      setFormData({});
                      await loadData();
                    } catch (err) { setError(getErrorMessage(err)); }
                  }}
                  className="px-4 py-2 bg-amber-600 hover:bg-amber-500 text-white rounded text-sm font-medium"
                >Create Storyline</button>
              </div>
            )}

            {storylines.map(sl => {
              const isBusy = storylineActionPending === sl.id;
              return (
              <div key={sl.id} className="bg-panel rounded-lg border border-gray-800 p-4">
                <div className="flex flex-wrap items-center justify-between gap-2 mb-2">
                  <div className="flex items-center gap-2">
                    <Link to={`/feuds/${sl.id}`} className="text-white font-medium hover:text-amber-300 hover:underline">
                      {sl.name}
                    </Link>
                    <Link to={`/feuds/${sl.id}`} className="text-xs text-amber-400 hover:text-amber-300 hover:underline">
                      Feud Page
                    </Link>
                  </div>
                  <div className="flex flex-wrap items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-xs ${
                      sl.storyline_type === 'faction_war' ? 'bg-purple-900/50 text-purple-300' :
                      sl.storyline_type === 'power_struggle' ? 'bg-orange-900/50 text-orange-300' :
                      sl.storyline_type === 'manager_betrayal' ? 'bg-cyan-900/50 text-cyan-300' :
                      'bg-gray-700 text-gray-300'
                    }`}>{formatStorylineType(sl.storyline_type)}</span>
                    <span className={`px-2 py-0.5 rounded text-xs ${
                      sl.status === 'climax' ? 'bg-red-900/50 text-red-300' :
                      sl.status === 'active' ? 'bg-green-900/50 text-green-300' :
                      sl.status === 'brewing' ? 'bg-yellow-900/50 text-yellow-300' :
                      'bg-gray-800 text-gray-300'
                    }`}>{sl.status}</span>
                    <HeatBar value={sl.heat} label={`Heat: ${sl.heat}`} />
                  </div>
                </div>
                {sl.description && <p className="text-sm text-gray-300 mb-2">{sl.description}</p>}
                {sl.status !== 'resolved' && sl.planned_blowoff && (
                  <p className="text-xs text-gray-400 mb-2">Planned blowoff: {sl.planned_blowoff}</p>
                )}
                {sl.status === 'resolved' && (sl.resolution || sl.end_date) && (
                  <p className="text-sm text-amber-300 mb-2" data-testid="storyline-resolution">
                    Ended{sl.end_date ? ` ${sl.end_date}` : ''}: {sl.resolution || 'Resolved'}
                    {sl.blowoff?.loser_protected ? ' (the loser kept their standing after a great match)' : ''}
                  </p>
                )}
                {sl.participants && sl.participants.length > 0 && (
                  <div className="mt-2 flex gap-2 flex-wrap">
                    {sl.participants.map((p: any, i: number) => (
                      <span key={p.wrestler_id || i} className="flex items-center gap-1">
                        <span className="text-xs text-white">{p.wrestler_name || 'Unknown'}</span>
                        <RoleBadge role={p.role} />
                      </span>
                    ))}
                  </div>
                )}
                {sl.status !== 'resolved' && (
                  <div className="mt-3 flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={async () => {
                        setStorylineActionPending(sl.id);
                        try {
                          await api.advanceStoryline(sl.id, { heat_boost: 10 });
                          await loadData();
                        } catch (err) { setError(getErrorMessage(err)); }
                        finally { setStorylineActionPending(null); }
                      }}
                      className="px-2.5 py-1 text-xs bg-amber-800 hover:bg-amber-700 disabled:bg-gray-700 text-amber-100 rounded"
                      title="Boost heat +10"
                    >+Heat</button>
                    {sl.status === 'brewing' && (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={async () => {
                          setStorylineActionPending(sl.id);
                          try {
                            await api.advanceStoryline(sl.id, { status: 'active' });
                            await loadData();
                          } catch (err) { setError(getErrorMessage(err)); }
                          finally { setStorylineActionPending(null); }
                        }}
                        className="px-2.5 py-1 text-xs bg-green-800 hover:bg-green-700 disabled:bg-gray-700 text-green-100 rounded"
                      >Activate</button>
                    )}
                    {sl.status === 'active' && (
                      <button
                        type="button"
                        disabled={isBusy}
                        onClick={async () => {
                          setStorylineActionPending(sl.id);
                          try {
                            await api.advanceStoryline(sl.id, { status: 'climax' });
                            await loadData();
                          } catch (err) { setError(getErrorMessage(err)); }
                          finally { setStorylineActionPending(null); }
                        }}
                        className="px-2.5 py-1 text-xs bg-red-800 hover:bg-red-700 disabled:bg-gray-700 text-red-100 rounded"
                      >Climax</button>
                    )}
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        setEditingStorylineId(null);
                        setResolvingStorylineId(resolvingStorylineId === sl.id ? null : sl.id);
                      }}
                      className="px-2.5 py-1 text-xs bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-amber-200 rounded"
                    >Resolve</button>
                    <button
                      type="button"
                      disabled={isBusy}
                      onClick={() => {
                        setResolvingStorylineId(null);
                        setEditingStorylineId(editingStorylineId === sl.id ? null : sl.id);
                      }}
                      className="px-2.5 py-1 text-xs bg-gray-700 hover:bg-gray-600 disabled:bg-gray-800 text-gray-100 rounded"
                    >{editingStorylineId === sl.id ? 'Close Edit' : 'Edit'}</button>
                  </div>
                )}
                {resolvingStorylineId === sl.id && sl.status !== 'resolved' && (
                  <StorylineResolveForm
                    storylineName={sl.name}
                    initialNote={sl.planned_blowoff}
                    saving={isBusy}
                    onCancel={() => setResolvingStorylineId(null)}
                    onConfirm={async (resolution) => {
                      setStorylineActionPending(sl.id);
                      try {
                        await api.advanceStoryline(sl.id, {
                          status: 'resolved',
                          ...(resolution ? { resolution } : {}),
                        });
                        setResolvingStorylineId(null);
                        await loadData();
                      } catch (err) { setError(getErrorMessage(err)); }
                      finally { setStorylineActionPending(null); }
                    }}
                  />
                )}
                {editingStorylineId === sl.id && sl.status !== 'resolved' && (
                  <StorylineEditForm
                    initial={{
                      name: sl.name,
                      storyline_type: sl.storyline_type,
                      description: sl.description,
                      planned_blowoff: sl.planned_blowoff,
                      participants: sl.participants || [],
                    }}
                    roster={roster}
                    saving={isBusy}
                    onCancel={() => setEditingStorylineId(null)}
                    onSave={async (payload) => {
                      setStorylineActionPending(sl.id);
                      try {
                        await api.advanceStoryline(sl.id, payload);
                        setEditingStorylineId(null);
                        await loadData();
                      } catch (err) { setError(getErrorMessage(err)); }
                      finally { setStorylineActionPending(null); }
                    }}
                  />
                )}
              </div>
              );
            })}
            {storylines.length === 0 && (
              <div className="text-center text-gray-500 py-8">No storylines yet. Advance time for feuds to develop!</div>
            )}
          </div>
        )}

        {/* ========== FACTIONS TAB ========== */}
        {tab === 'factions' && (
          <FactionsTab
            worldId={worldId}
            roster={roster}
            stables={stables}
            stableMemberMap={stableMemberMap}
            expandedStable={expandedStable}
            setExpandedStable={setExpandedStable}
            showStableForm={showStableForm}
            setShowStableForm={setShowStableForm}
            formData={formData}
            setFormData={setFormData}
            loadData={loadData}
            dayActionPending={dayActionPending}
            dissolveStable={dissolveStable}
            setError={setError}
          />
        )}

        {/* ========== RELATIONSHIPS TAB ========== */}
        {tab === 'relationships' && (
          <RelationshipsTab
            worldId={worldId}
            federationId={federationId}
            roster={roster}
            managers={managers}
            managerBonds={managerBonds}
            managerMap={managerMap}
            showManagerForm={showManagerForm}
            setShowManagerForm={setShowManagerForm}
            showAssignForm={showAssignForm}
            setShowAssignForm={setShowAssignForm}
            formData={formData}
            setFormData={setFormData}
            loadData={loadData}
            setError={setError}
          />
        )}

        {tab === 'news' && (
          <div className="space-y-4">
            {federationId && <PressPanel worldId={worldId} dayKey={worldData?.current_game_date} />}
            <NewsTab news={news} worldId={worldId} />
          </div>
        )}

        {tab === 'assistant' && federationId && <AssistantPanel federationId={federationId} />}

        {tab === 'workshop' && federationId && (
          <WorkshopPanel federationId={federationId} dayKey={worldData?.current_game_date} />
        )}

        {tab === 'business' && federationId && (
          <div className="space-y-4">
            <OwnerTargetsPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <BusinessOfficePanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <RatingsHistoryPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <MerchPanel federationId={federationId} dayKey={worldData?.current_game_date} />
            <ExportsPanel federationId={federationId} federationName={federation?.short_name || federation?.name} />
          </div>
        )}

        {tab === 'creative' && (
          <CreativeTab
            plan={creativePlan.data}
            error={creativePlan.error}
            saving={creativePlan.saving}
            onSave={creativePlan.save}
            onRegenerate={creativePlan.regenerate}
            onRetry={creativePlan.reload}
          />
        )}

        {tab === 'lockerroom' && (
          <LockerRoomTab
            data={lockerRoom.data}
            error={lockerRoom.error}
            busyId={lockerRoom.busyId}
            onResolve={lockerRoom.resolve}
            onRetry={lockerRoom.reload}
          />
        )}

        {/* ========== WORLD: the shared world, once, instead of under every screen ========== */}
        {tab === 'world' && (
          <div className="grid grid-cols-1 gap-4 pb-8 lg:grid-cols-3">
            <div className="space-y-4 lg:col-span-2">
              <ScenarioPanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <LiveShowPanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <PickemPanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <SeasonPanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <HistoryPanel worldId={worldId} />
              <MultiplayerPanel worldId={worldId} dayKey={worldData?.current_game_date} onTurnChange={setTurn} />
              <LeaguePanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <BotSeatsPanel worldId={worldId} />
              <RivalsPanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <PromotionWarPanel worldId={worldId} dayKey={worldData?.current_game_date} />
              <LiveFeed events={eventLog} connected={wsConnected} />
            </div>
            <div className="space-y-4">
              <SchedulerControls />
              <CheckpointsPanel worldId={worldId} />
              <LLMPanel worldId={worldId} />
              <Link
                to="/shows"
                className="block w-full px-4 py-2.5 bg-panel border border-gray-800 hover:border-amber-800 text-amber-400 rounded-lg text-sm text-center transition"
              >
                Shows Hub - View All Results
              </Link>
            </div>
          </div>
        )}
      </div>
    </PromoterShell>
  );
}
