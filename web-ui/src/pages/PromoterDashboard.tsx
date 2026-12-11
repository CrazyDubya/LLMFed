import { useState } from 'react';
import { useGame } from '../context/GameContext';
import { Link, useNavigate } from 'react-router-dom';
import { api } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { useWorldSocket } from '../hooks/useWorldSocket';
import { usePromoterData } from '../hooks/usePromoterData';
import DayActionReceipt from '../components/DayActionReceipt';
import LiveFeed from '../components/LiveFeed';
import SchedulerControls from '../components/SchedulerControls';
import CheckpointsPanel from '../components/CheckpointsPanel';
import LLMPanel from '../components/LLMPanel';
import MultiplayerPanel from '../components/MultiplayerPanel';
import PromotionWarPanel from '../components/PromotionWarPanel';
import WarRoomTab from './promoter-tabs/WarRoomTab';
import FactionsTab from './promoter-tabs/FactionsTab';
import RelationshipsTab from './promoter-tabs/RelationshipsTab';
import NewsTab from './promoter-tabs/NewsTab';
import BookShowForm from './promoter-tabs/BookShowForm';
import ReignHistory from './promoter-tabs/ReignHistory';
import AudiencePanel from './promoter-tabs/AudiencePanel';
import TalentOffersTab from './promoter-tabs/TalentOffersTab';
import BackstagePanel from '../components/BackstagePanel';
import RenewalsPanel from '../components/RenewalsPanel';
import LockerRoomTab from './promoter-tabs/LockerRoomTab';
import CreativeTab from './promoter-tabs/CreativeTab';
import { useLockerRoom } from '../hooks/useLockerRoom';
import { useCreativePlan } from '../hooks/useCreativePlan';

export interface Wrestler {
  id: string; name: string; popularity: number; alignment: string;
  condition: number; is_injured: boolean; is_npc: boolean;
}

export type TabKey = 'warroom' | 'lockerroom' | 'creative' | 'roster' | 'freeagents' | 'talent' | 'shows' | 'titles' | 'storylines' | 'factions' | 'relationships' | 'news';

const TAB_LABELS: Record<TabKey, string> = {
  warroom: 'War Room',
  lockerroom: 'Locker Room',
  creative: 'Creative',
  roster: 'Roster',
  freeagents: 'Free Agents',
  talent: 'Talent Offers',
  shows: 'Shows',
  titles: 'Titles',
  storylines: 'Storylines',
  factions: 'Factions',
  relationships: 'Relationships',
  news: 'News',
};

export function AlignmentBadge({ alignment }: { alignment: string }) {
  const cls = alignment === 'face' ? 'bg-blue-900/50 text-blue-300'
    : alignment === 'heel' ? 'bg-red-900/50 text-red-300'
    : 'bg-gray-800 text-gray-300';
  return <span className={`px-2 py-0.5 rounded text-xs ${cls}`}>{alignment}</span>;
}

export function HeatBar({ value, label }: { value: number; label?: string }) {
  const color = value >= 70 ? 'bg-red-500' : value >= 40 ? 'bg-amber-500' : 'bg-gray-500';
  return (
    <div className="flex items-center gap-2">
      <div className="w-20 bg-gray-800 rounded-full h-2">
        <div className={`${color} h-2 rounded-full`} style={{ width: `${value}%` }} />
      </div>
      <span className="text-xs text-gray-400">{label || value}</span>
    </div>
  );
}

export function RoleBadge({ role }: { role: string }) {
  const colors: Record<string, string> = {
    leader: 'bg-amber-900/50 text-amber-300',
    enforcer: 'bg-red-900/50 text-red-300',
    mouthpiece: 'bg-purple-900/50 text-purple-300',
    lieutenant: 'bg-cyan-900/50 text-cyan-300',
    member: 'bg-gray-800 text-gray-300',
    recruit: 'bg-gray-700 text-gray-400',
    protagonist: 'bg-blue-900/50 text-blue-300',
    antagonist: 'bg-red-900/50 text-red-300',
    ally: 'bg-green-900/50 text-green-300',
    manager: 'bg-purple-900/50 text-purple-300',
  };
  return <span className={`px-2 py-0.5 rounded text-xs ${colors[role] || 'bg-gray-800 text-gray-300'}`}>{role}</span>;
}

export default function PromoterDashboard() {
  const { worldId, federationId, clearGame } = useGame();
  const navigate = useNavigate();

  const {
    federation, roster, freeAgents, shows, championships, news, scoutingBoard,
    worldData, storylines, stables, managerBonds, managers, talentMarket,
    audience, retryAudience,
    advancing, dayActionPending, scoutingPending, error, setError,
    receipt, dismissReceipt,
    onTick, onShowCompleted, onReconnect,
    loadData, advanceDay, signWrestler, dissolveStable, setProspectStar, retryScoutingBoard,
    makeTalentOffer,
  } = usePromoterData(worldId, federationId);
  const prospects = scoutingBoard?.entries;
  const starredIds = new Set(prospects?.map(prospect => prospect.wrestler_id));
  const budget: number = federation?.budget ?? 0;
  const roundedBudgetMagnitude = Math.round(Math.abs(budget));
  const isNegativeBudget = budget < 0 && roundedBudgetMagnitude > 0;

  const [tab, setTab] = useState<TabKey>('warroom');
  // In a shared world only the host (or a ready check) moves the day on.
  const [canAdvance, setCanAdvance] = useState(true);
  const lockerRoom = useLockerRoom(federationId, worldData?.current_game_date);
  const pendingRequests = lockerRoom.data?.pending_count ?? 0;
  const creativePlan = useCreativePlan(federationId, worldData?.current_game_date, tab === 'creative');
  const [expandedStable, setExpandedStable] = useState<string | null>(null);
  // Form states for management actions
  const [showStableForm, setShowStableForm] = useState(false);
  const [showManagerForm, setShowManagerForm] = useState(false);
  const [showAssignForm, setShowAssignForm] = useState(false);
  const [showStorylineForm, setShowStorylineForm] = useState(false);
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

  if (!worldId || !federationId) {
    return <div className="p-8 text-center text-gray-400">No active game. <button onClick={() => navigate('/setup')} className="text-amber-400">Start a new game</button></div>;
  }

  return (
    <div className="min-h-screen bg-[#0f0f14]">
      {/* Header */}
      <header className="bg-[#1a1a24] border-b border-gray-800 px-6 py-4">
        <div className="max-w-7xl mx-auto flex flex-wrap items-center justify-between gap-y-3">
          <div>
            <h1 className="text-2xl font-bold text-amber-400">{federation?.name || 'Loading...'}</h1>
            <p className="text-sm text-gray-400">
              Promoter Mode | {worldData?.current_game_date || '...'} | Prestige: {federation?.prestige || 0}
              <span className={`ml-2 inline-flex items-center gap-1 ${wsConnected ? 'text-green-500' : 'text-red-500'}`}>
                <span className={`w-1.5 h-1.5 rounded-full ${wsConnected ? 'bg-green-500 animate-pulse' : 'bg-red-500'}`} />
                {wsConnected ? 'LIVE' : 'OFFLINE'}
              </span>
            </p>
          </div>
          <div className="flex flex-wrap items-center gap-2 sm:gap-4">
            <span className={`basis-full text-sm sm:basis-auto ${isNegativeBudget ? 'text-red-400' : 'text-green-400'}`}>
              Budget: {isNegativeBudget ? '-' : ''}${roundedBudgetMagnitude.toLocaleString()}
            </span>
            <Link to="/tournaments" className="rounded border border-amber-800 px-4 py-2 text-sm text-amber-300 hover:bg-amber-950">
              Tournaments
            </Link>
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
              </>
            )}
            <button onClick={exitGame} className="text-gray-500 hover:text-gray-300 text-sm">Exit</button>
          </div>
        </div>
      </header>

      {error && (
        <div className="max-w-7xl mx-auto px-6 mt-4">
          <div className="bg-red-900/30 border border-red-800 rounded p-3 text-red-400 text-sm">
            {error} <button onClick={() => setError('')} className="ml-2 text-red-300">dismiss</button>
          </div>
        </div>
      )}
      <DayActionReceipt receipt={receipt} onDismiss={dismissReceipt} />

      {/* Tabs */}
      <div className="max-w-7xl mx-auto px-6 mt-6">
        <div className="flex gap-1 mb-6 flex-wrap">
          {(Object.keys(TAB_LABELS) as TabKey[]).map(t => (
            <button
              key={t}
              onClick={() => setTab(t)}
              className={`px-4 py-2 rounded-t text-sm ${tab === t ? 'bg-[#1a1a24] text-amber-400 border-t border-x border-gray-800' : 'text-gray-500 hover:text-gray-300'}`}
            >
              {TAB_LABELS[t]}
              {t === 'lockerroom' && pendingRequests > 0 && (
                <span className="ml-1.5 rounded-full bg-amber-600 px-1.5 text-xs text-white" aria-label={`${pendingRequests} waiting`}>
                  {pendingRequests}
                </span>
              )}
              {t === 'roster' && ` (${roster.length})`}
              {t === 'freeagents' && ` (${freeAgents.length})`}
              {t === 'factions' && stables.length > 0 && ` (${stables.length})`}
            </button>
          ))}
        </div>

        {/* ========== WAR ROOM TAB ========== */}
        {tab === 'warroom' && (
          <AudiencePanel data={audience?.data ?? null} error={audience?.error ?? false} retry={retryAudience} />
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
          <div role="region" aria-label="Roster" className="bg-[#1a1a24] rounded-lg border border-gray-800 overflow-x-auto">
            <table className="w-full text-sm">
              <thead className="bg-[#0f0f14]">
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
                    <tr key={w.id} className="border-t border-gray-800 hover:bg-[#0f0f14]/50">
                      <td className="p-3 text-white">{w.name}</td>
                      <td className="p-3"><AlignmentBadge alignment={w.alignment} /></td>
                      <td className="p-3">
                        {faction ? (
                          <span className="text-xs text-purple-300">
                            {faction.stableName} <RoleBadge role={faction.role} />
                          </span>
                        ) : <span className="text-xs text-gray-600">--</span>}
                      </td>
                      <td className="p-3">
                        {mgr ? <span className="text-xs text-cyan-300">{mgr}</span> : <span className="text-xs text-gray-600">--</span>}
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
                        {w.is_injured ? <span className="text-red-400 text-xs">INJURED</span> : <span className="text-green-400 text-xs">Active</span>}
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

        {/* ========== FREE AGENTS TAB ========== */}
        {tab === 'freeagents' && (
          <div className="space-y-4">
            <section aria-labelledby="scouting-shortlist-heading" className="bg-[#1a1a24] rounded-lg border border-gray-800 p-4">
              <h2 id="scouting-shortlist-heading" className="font-semibold text-white">Scouting shortlist</h2>
              <p className="mt-1 text-sm text-gray-400">Star free agents to watch. This list is shared by your federation.</p>
              {scoutingBoard?.loadError && (
                <p role="alert" className="mt-3 text-sm text-red-400">
                  Could not load the scouting shortlist.{' '}
                  <button onClick={retryScoutingBoard} className="text-red-300 underline">Retry</button>
                </p>
              )}
              {!scoutingBoard && <p className="mt-3 text-sm text-gray-400">Loading shortlist…</p>}
              {prospects?.length === 0 && <p className="mt-3 text-sm text-gray-400">No wrestlers shortlisted yet.</p>}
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
            <div className="bg-[#1a1a24] rounded-lg border border-gray-800 overflow-x-auto">
              <table className="w-full text-sm">
                <thead className="bg-[#0f0f14]">
                  <tr className="text-gray-400">
                    <th className="text-left p-3">Name</th>
                    <th className="text-left p-3">Alignment</th>
                    <th className="text-center p-3">Popularity</th>
                    <th className="text-center p-3">Condition</th>
                    <th className="text-center p-3">Action</th>
                  </tr>
                </thead>
                <tbody>
                  {freeAgents.map(w => {
                    const starred = starredIds.has(w.id);
                    return (
                      <tr key={w.id} className="border-t border-gray-800 hover:bg-[#0f0f14]/50">
                        <td className="p-3 text-white">{w.name}</td>
                        <td className="p-3"><AlignmentBadge alignment={w.alignment} /></td>
                        <td className="p-3 text-center text-gray-300">{w.popularity}</td>
                        <td className="p-3 text-center text-gray-300">{w.condition}%</td>
                        <td className="p-3 text-center whitespace-nowrap">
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
            <BackstagePanel federationId={federationId} dayKey={worldData?.current_game_date} />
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
        {worldId && federationId && (
          <BookShowForm key={federationId} federationId={federationId} visible={tab === 'shows'}
            currentDate={worldData?.current_game_date || '2026-01-01'}
            defaultName={`${federation?.short_name || 'My'} Live Event`}
            defaultVenue={`${federation?.home_region || 'Local'} Arena`}
            refreshShows={loadData} />
        )}
        {tab === 'shows' && (
          <div className="space-y-3">
            {shows.map(s => (
              <div key={s.id} className="bg-[#1a1a24] rounded-lg border border-gray-800 p-4 flex items-center justify-between">
                <div>
                  <h3 className="text-white font-medium">{s.name}</h3>
                  <p className="text-sm text-gray-400">{s.game_date} | {s.venue} | {s.show_type}</p>
                </div>
                <div className="flex items-center gap-3">
                  {s.is_canceled ? (
                    <span className="text-sm text-gray-400">Canceled</span>
                  ) : s.is_completed ? (
                    <div className="text-right">
                      <div className="text-amber-400">Rating: {s.overall_rating}</div>
                      <div className="text-sm text-gray-400">Attendance: {s.attendance?.toLocaleString()}</div>
                      {s.gate_revenue && <div className="text-sm text-green-400">${s.gate_revenue.toLocaleString(undefined, { maximumFractionDigits: 0 })}</div>}
                    </div>
                  ) : (
                    <button onClick={() => navigate(`/show/${s.id}/book`)} className="px-3 py-1 bg-purple-700 hover:bg-purple-600 text-white rounded text-xs">Build Card</button>
                  )}
                  <button onClick={() => navigate(`/show/${s.id}`)} className="px-3 py-1 bg-gray-700 hover:bg-gray-600 text-white rounded text-xs">View</button>
                </div>
              </div>
            ))}
            {shows.length === 0 && <div className="text-center text-gray-500 py-8">No shows yet. Book your first show!</div>}
          </div>
        )}

        {/* ========== CHAMPIONSHIPS TAB ========== */}
        {tab === 'titles' && (
          <div className="space-y-3">
            {championships.map(c => (
              <div key={c.id} className="bg-[#1a1a24] rounded-lg border border-gray-800 p-4">
                <h3 className="text-amber-400 font-medium">{c.name}</h3>
                <p className="mt-1 text-sm text-gray-400">
                  {c.current_holder_id ? (
                    <>Champion: <span className="font-medium text-gray-100">{c.holderName ?? 'Unknown'}</span></>
                  ) : 'Vacant'}
                </p>
                <p className="mt-1 text-sm text-gray-400">
                  Prestige: {c.prestige} | Defenses: {c.defenses}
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
            {showStorylineForm && (
              <div className="bg-[#1a1a24] rounded-lg border border-amber-800/50 p-5">
                <h3 className="text-amber-300 font-semibold mb-4">Start New Storyline</h3>
                <div className="grid grid-cols-2 gap-4 mb-4">
                  <div>
                    <label className="text-xs text-gray-400 block mb-1">Name (optional)</label>
                    <input
                      className="w-full p-2 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm"
                      placeholder="Auto-generated if blank"
                      value={formData.sl_name || ''}
                      onChange={e => setFormData({ ...formData, sl_name: e.target.value })}
                    />
                  </div>
                  <div>
                    <label className="text-xs text-gray-400 block mb-1">Type</label>
                    <select
                      className="w-full p-2 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm"
                      value={formData.sl_type || 'feud'}
                      onChange={e => setFormData({ ...formData, sl_type: e.target.value })}
                    >
                      <option value="feud">Feud</option>
                      <option value="betrayal">Betrayal</option>
                      <option value="alliance">Alliance</option>
                      <option value="title_chase">Title Chase</option>
                      <option value="faction_war">Faction War</option>
                      <option value="power_struggle">Power Struggle</option>
                      <option value="manager_betrayal">Manager Betrayal</option>
                    </select>
                  </div>
                </div>
                <div className="mb-4">
                  <label className="text-xs text-gray-400 block mb-1">Wrestlers (select 2+, hold Ctrl/Cmd)</label>
                  <select
                    multiple
                    className="w-full p-2 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm h-28"
                    value={formData.sl_wrestlers || []}
                    onChange={e => setFormData({ ...formData, sl_wrestlers: Array.from(e.target.selectedOptions, o => o.value) })}
                  >
                    {roster.map(w => (
                      <option key={w.id} value={w.id}>{w.name} ({w.alignment})</option>
                    ))}
                  </select>
                </div>
                <div className="mb-4">
                  <label className="text-xs text-gray-400 block mb-1">Description (optional)</label>
                  <input
                    className="w-full p-2 bg-[#0f0f14] border border-gray-700 rounded text-white text-sm"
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

            {storylines.map(sl => (
              <div key={sl.id} className="bg-[#1a1a24] rounded-lg border border-gray-800 p-4">
                <div className="flex items-center justify-between mb-2">
                  <h3 className="text-white font-medium">{sl.name}</h3>
                  <div className="flex items-center gap-2">
                    <span className={`px-2 py-0.5 rounded text-xs ${
                      sl.storyline_type === 'faction_war' ? 'bg-purple-900/50 text-purple-300' :
                      sl.storyline_type === 'power_struggle' ? 'bg-orange-900/50 text-orange-300' :
                      sl.storyline_type === 'manager_betrayal' ? 'bg-cyan-900/50 text-cyan-300' :
                      'bg-gray-700 text-gray-300'
                    }`}>{sl.storyline_type.replace(/_/g, ' ')}</span>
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
                {sl.participants && sl.participants.length > 0 && (
                  <div className="mt-2 flex gap-2 flex-wrap">
                    {sl.participants.map((p: any, i: number) => (
                      <span key={i} className="flex items-center gap-1">
                        <span className="text-xs text-white">{p.wrestler_name || 'Unknown'}</span>
                        <RoleBadge role={p.role} />
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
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

        {tab === 'news' && <NewsTab news={news} worldId={worldId} />}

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

        {/* Live Feed & Scheduler Controls - always visible at bottom */}
        <div className="mt-8 grid grid-cols-1 lg:grid-cols-3 gap-4 pb-8">
          <div className="lg:col-span-2">
            <LiveFeed events={eventLog} connected={wsConnected} />
          </div>
          <div className="space-y-4">
            <MultiplayerPanel worldId={worldId} dayKey={worldData?.current_game_date} onTurnChange={t => setCanAdvance(!t.shared || t.can_advance)} />
            <PromotionWarPanel worldId={worldId} dayKey={worldData?.current_game_date} />
            <SchedulerControls />
            <CheckpointsPanel worldId={worldId} />
            <LLMPanel worldId={worldId} />
            <button
              onClick={() => navigate('/shows')}
              className="w-full px-4 py-2.5 bg-[#1a1a24] border border-gray-800 hover:border-amber-800 text-amber-400 rounded-lg text-sm transition"
            >
              Shows Hub - View All Results
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
