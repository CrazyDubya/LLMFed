import { useCallback, useEffect, useMemo, useState, type FormEvent } from 'react';
import { api, type TagTeam } from '../../api/client';
import type { PromoterChampionship } from '../../hooks/usePromoterData';
import { getErrorMessage } from '../../utils/errors';
import BriefcasePanel from '../../components/BriefcasePanel';
import ReignHistory from './ReignHistory';

export interface TitlesTabWrestler {
  id: string;
  name: string;
  popularity: number;
  alignment: string;
  condition: number;
  is_injured: boolean;
  is_npc: boolean;
  gender?: string;
}

interface TitlesTabProps {
  federationId: string;
  championships: PromoterChampionship[];
  roster: TitlesTabWrestler[];
  dayKey?: string;
  onChanged: () => Promise<unknown> | void;
}

function divisionFits(wrestler: TitlesTabWrestler, division?: string): boolean {
  const d = (division || 'open').toLowerCase();
  if (d === 'open') return true;
  const g = (wrestler.gender || 'male').toLowerCase();
  return d === 'men' ? g === 'male' : g === 'female';
}

function formatHolderCell(c: PromoterChampionship): string {
  if (!c.current_holder_id) return 'Vacant';
  const pair = c.holder2Name
    ? `${c.holderName ?? 'Unknown'} & ${c.holder2Name}`
    : (c.holderName ?? 'Unknown');
  return c.holderTeamName ? `${c.holderTeamName} (${pair})` : pair;
}

function formatDivisionBadge(c: PromoterChampionship): string {
  if (c.is_tag_team) {
    return c.division && c.division !== 'open' ? `Tag · ${c.division}` : 'Tag';
  }
  return c.division || 'Open';
}

export default function TitlesTab({
  federationId,
  championships,
  roster,
  dayKey,
  onChanged,
}: TitlesTabProps) {
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [tagTeams, setTagTeams] = useState<TagTeam[]>([]);
  const [teamsError, setTeamsError] = useState('');
  const [busy, setBusy] = useState(false);
  const [actionError, setActionError] = useState('');
  const [actionNotice, setActionNotice] = useState('');
  const [confirmVacate, setConfirmVacate] = useState(false);

  // Award form state
  const [awardMode, setAwardMode] = useState<'team' | 'custom'>('team');
  const [selectedTeamId, setSelectedTeamId] = useState('');
  const [holder1Id, setHolder1Id] = useState('');
  const [holder2Id, setHolder2Id] = useState('');
  const [singlesHolderId, setSinglesHolderId] = useState('');

  // Tag team CRUD state
  const [showCreateTeam, setShowCreateTeam] = useState(false);
  const [newTeamName, setNewTeamName] = useState('');
  const [newTeamW1, setNewTeamW1] = useState('');
  const [newTeamW2, setNewTeamW2] = useState('');
  const [newTeamFinisher, setNewTeamFinisher] = useState('');
  const [editingTeamId, setEditingTeamId] = useState<string | null>(null);
  const [editTeamName, setEditTeamName] = useState('');
  const [editTeamFinisher, setEditTeamFinisher] = useState('');

  const loadTagTeams = useCallback((signal?: AbortSignal) => {
    api.getTagTeams(federationId, signal)
      .then(rows => {
        if (!signal?.aborted) {
          setTagTeams(rows);
          setTeamsError('');
        }
      })
      .catch(err => {
        if (!signal?.aborted) setTeamsError(getErrorMessage(err));
      });
  }, [federationId]);

  useEffect(() => {
    const controller = new AbortController();
    loadTagTeams(controller.signal);
    return () => controller.abort();
  }, [loadTagTeams, dayKey]);

  const selected = useMemo(
    () => championships.find(c => c.id === selectedId) ?? championships[0] ?? null,
    [championships, selectedId],
  );

  const handleSelectTitle = (id: string) => {
    setSelectedId(id);
    setConfirmVacate(false);
    setActionError('');
    setActionNotice('');
  };

  const rosterById = useMemo(
    () => new Map(roster.map(w => [w.id, w])),
    [roster],
  );

  const eligibleWrestlers = useMemo(
    () => (selected ? roster.filter(w => divisionFits(w, selected.division)) : []),
    [roster, selected],
  );

  const eligibleTagTeams = useMemo(() => {
    if (!selected?.is_tag_team) return [];
    return tagTeams.filter(t => {
      const w1 = rosterById.get(t.wrestler1_id);
      const w2 = rosterById.get(t.wrestler2_id);
      return Boolean(w1 && w2 && divisionFits(w1, selected.division) && divisionFits(w2, selected.division));
    });
  }, [tagTeams, rosterById, selected]);

  const effectiveTeamId = useMemo(() => {
    if (!selected?.is_tag_team || eligibleTagTeams.length === 0) return '';
    return eligibleTagTeams.some(t => t.id === selectedTeamId)
      ? selectedTeamId
      : eligibleTagTeams[0].id;
  }, [selected, eligibleTagTeams, selectedTeamId]);

  const effectiveHolder1Id = useMemo(() => {
    if (!selected?.is_tag_team || eligibleWrestlers.length === 0) return '';
    return eligibleWrestlers.some(w => w.id === holder1Id)
      ? holder1Id
      : eligibleWrestlers[0].id;
  }, [selected, eligibleWrestlers, holder1Id]);

  const effectiveHolder2Id = useMemo(() => {
    if (!selected?.is_tag_team || eligibleWrestlers.length < 2) return '';
    if (holder2Id && holder2Id !== effectiveHolder1Id && eligibleWrestlers.some(w => w.id === holder2Id)) {
      return holder2Id;
    }
    return eligibleWrestlers.find(w => w.id !== effectiveHolder1Id)?.id ?? '';
  }, [selected, eligibleWrestlers, holder2Id, effectiveHolder1Id]);

  const effectiveSinglesHolderId = useMemo(() => {
    if (!selected || selected.is_tag_team || eligibleWrestlers.length === 0) return '';
    return eligibleWrestlers.some(w => w.id === singlesHolderId)
      ? singlesHolderId
      : eligibleWrestlers[0].id;
  }, [selected, eligibleWrestlers, singlesHolderId]);

  const tagContenders = useMemo(() => {
    if (!selected?.is_tag_team) return [];
    const holderSet = new Set([selected.current_holder_id, selected.current_holder2_id].filter(Boolean));
    return [...eligibleTagTeams]
      .filter(t => !(holderSet.has(t.wrestler1_id) && holderSet.has(t.wrestler2_id)))
      .sort((a, b) => (b.wins - a.wins) || (b.team_chemistry - a.team_chemistry));
  }, [selected, eligibleTagTeams]);

  const runAction = async (fn: () => Promise<void>, successMessage: string) => {
    setBusy(true);
    setActionError('');
    setActionNotice('');
    try {
      await fn();
      setActionNotice(successMessage);
      await onChanged();
      loadTagTeams();
    } catch (err) {
      setActionError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  const handleVacate = () => {
    if (!selected) return;
    setConfirmVacate(false);
    void runAction(async () => {
      await api.vacateTitle(federationId, selected.id);
    }, `${selected.name} has been vacated.`);
  };

  const handleAward = (e: FormEvent) => {
    e.preventDefault();
    if (!selected) return;
    if (selected.is_tag_team) {
      if (awardMode === 'team') {
        if (!effectiveTeamId) return;
        void runAction(async () => {
          await api.awardTitle(federationId, selected.id, { tag_team_id: effectiveTeamId });
        }, `Awarded ${selected.name}.`);
      } else {
        if (!effectiveHolder1Id || !effectiveHolder2Id || effectiveHolder1Id === effectiveHolder2Id) {
          setActionError('Select two different wrestlers as co-champions.');
          return;
        }
        void runAction(async () => {
          await api.awardTitle(federationId, selected.id, {
            wrestler_id: effectiveHolder1Id,
            wrestler2_id: effectiveHolder2Id,
          });
        }, `Awarded ${selected.name} to co-champions.`);
      }
    } else {
      if (!effectiveSinglesHolderId) return;
      void runAction(async () => {
        await api.awardTitle(federationId, selected.id, { wrestler_id: effectiveSinglesHolderId });
      }, `Awarded ${selected.name}.`);
    }
  };

  const handleCreateTeam = (e: FormEvent) => {
    e.preventDefault();
    if (!newTeamName.trim() || !newTeamW1 || !newTeamW2) return;
    void runAction(async () => {
      await api.createTagTeam(federationId, {
        name: newTeamName.trim(),
        wrestler1_id: newTeamW1,
        wrestler2_id: newTeamW2,
        team_finisher_name: newTeamFinisher.trim() || null,
      });
      setNewTeamName('');
      setNewTeamW1('');
      setNewTeamW2('');
      setNewTeamFinisher('');
      setShowCreateTeam(false);
    }, `Formed tag team ${newTeamName.trim()}.`);
  };

  const handleSaveTeam = (e: FormEvent, teamId: string) => {
    e.preventDefault();
    if (!editTeamName.trim()) return;
    void runAction(async () => {
      await api.updateTagTeam(federationId, teamId, {
        name: editTeamName.trim(),
        team_finisher_name: editTeamFinisher.trim() || null,
      });
      setEditingTeamId(null);
    }, 'Tag team updated.');
  };

  const handleDisbandTeam = (team: TagTeam) => {
    void runAction(async () => {
      await api.disbandTagTeam(federationId, team.id);
    }, `Disbanded ${team.name}.`);
  };

  return (
    <div className="space-y-4">
      <BriefcasePanel federationId={federationId} dayKey={dayKey} />

      {actionError && (
        <div role="alert" className="rounded border border-red-800/70 bg-red-950/40 px-4 py-2.5 text-sm text-red-300">
          {actionError}
        </div>
      )}
      {actionNotice && (
        <div role="status" className="rounded border border-amber-700/60 bg-amber-950/30 px-4 py-2.5 text-sm text-amber-200">
          {actionNotice}
        </div>
      )}

      <div className="grid grid-cols-1 gap-6 lg:grid-cols-[minmax(0,58%)_minmax(0,42%)] items-start">
        {/* LEFT COLUMN: Championships Table + Tag Division */}
        <div className="space-y-6 min-w-0">
          {/* CHAMPIONSHIPS TABLE */}
          <section className="bg-panel border border-gray-800 rounded-lg overflow-hidden" aria-labelledby="championships-table-heading">
            <div className="px-4 py-3 border-b border-gray-800 bg-surface/60 flex items-center justify-between">
              <h2 id="championships-table-heading" className="text-sm font-semibold uppercase tracking-wider text-gray-100">
                Championships
              </h2>
              <span className="text-xs uppercase tracking-wider text-gray-400 tabular-nums">
                {championships.length} {championships.length === 1 ? 'Active Belt' : 'Active Belts'}
              </span>
            </div>
            {championships.length === 0 ? (
              <div className="p-8 text-center text-sm text-gray-500">No active championships</div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left border-collapse text-sm">
                  <thead>
                    <tr className="border-b border-gray-800 bg-surface/40 text-xs uppercase tracking-wider text-gray-400">
                      <th className="py-2.5 px-4 font-semibold">Title</th>
                      <th className="py-2.5 px-3 font-semibold">Division</th>
                      <th className="py-2.5 px-3 font-semibold">Holder</th>
                      <th className="py-2.5 px-3 font-semibold text-right">Prestige</th>
                      <th className="py-2.5 px-4 font-semibold text-right">Defenses</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-gray-800">
                    {championships.map(c => {
                      const isSelected = selected?.id === c.id;
                      const isVacant = !c.current_holder_id;
                      return (
                        <tr
                          key={c.id}
                          onClick={() => handleSelectTitle(c.id)}
                          aria-selected={isSelected}
                          className={`cursor-pointer transition-colors ${
                            isSelected
                              ? 'border-l-2 border-l-amber-500 bg-surface/80'
                              : 'hover:bg-surface/40'
                          }`}
                        >
                          <td className={`py-3 px-4 font-medium ${isSelected ? 'text-amber-300' : 'text-gray-100'}`}>
                            {c.name}
                          </td>
                          <td className="py-3 px-3 text-xs uppercase tracking-wider text-gray-400 whitespace-nowrap">
                            {formatDivisionBadge(c)}
                          </td>
                          <td className={`py-3 px-3 ${isVacant ? 'text-red-400 font-semibold' : 'text-gray-200'}`}>
                            {formatHolderCell(c)}
                          </td>
                          <td className="py-3 px-3 text-right text-gray-200 tabular-nums">{c.prestige}</td>
                          <td className="py-3 px-4 text-right text-gray-200 tabular-nums">{c.defenses}</td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </section>

          {/* TAG DIVISION PANEL */}
          <section className="bg-panel border border-gray-800 rounded-lg overflow-hidden" aria-labelledby="tag-division-heading">
            <div className="px-4 py-3 border-b border-gray-800 bg-surface/60 flex items-center justify-between gap-2">
              <h2 id="tag-division-heading" className="text-sm font-semibold uppercase tracking-wider text-gray-100">
                Tag Division
              </h2>
              <button
                type="button"
                onClick={() => setShowCreateTeam(v => !v)}
                className="px-3 py-1 bg-surface border border-gray-700 hover:border-amber-500 hover:text-amber-300 text-xs font-semibold uppercase tracking-wider text-gray-200 rounded transition-colors"
              >
                {showCreateTeam ? 'Cancel' : '+ Form Tag Team'}
              </button>
            </div>

            {showCreateTeam && (
              <form onSubmit={handleCreateTeam} className="p-4 border-b border-gray-800 bg-surface/40 space-y-3">
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
                  <label className="text-xs text-gray-400 block">
                    Team Name
                    <input
                      type="text"
                      required
                      maxLength={100}
                      placeholder="e.g. The Iron Syndicate"
                      value={newTeamName}
                      onChange={e => setNewTeamName(e.target.value)}
                      className="mt-1 w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-white"
                    />
                  </label>
                  <label className="text-xs text-gray-400 block">
                    Team Finisher (optional)
                    <input
                      type="text"
                      maxLength={100}
                      placeholder="e.g. Shatter Machine"
                      value={newTeamFinisher}
                      onChange={e => setNewTeamFinisher(e.target.value)}
                      className="mt-1 w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-white"
                    />
                  </label>
                  <label className="text-xs text-gray-400 block">
                    Partner 1
                    <select
                      required
                      value={newTeamW1}
                      onChange={e => setNewTeamW1(e.target.value)}
                      className="mt-1 w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-white"
                    >
                      <option value="">Select wrestler…</option>
                      {roster.map(w => (
                        <option key={w.id} value={w.id}>{w.name}</option>
                      ))}
                    </select>
                  </label>
                  <label className="text-xs text-gray-400 block">
                    Partner 2
                    <select
                      required
                      value={newTeamW2}
                      onChange={e => setNewTeamW2(e.target.value)}
                      className="mt-1 w-full bg-surface border border-gray-700 rounded px-2.5 py-1.5 text-sm text-white"
                    >
                      <option value="">Select partner…</option>
                      {roster.filter(w => w.id !== newTeamW1).map(w => (
                        <option key={w.id} value={w.id}>{w.name}</option>
                      ))}
                    </select>
                  </label>
                </div>
                <div className="flex justify-end gap-2">
                  <button
                    type="button"
                    onClick={() => setShowCreateTeam(false)}
                    className="px-3 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-200 rounded text-xs"
                  >
                    Cancel
                  </button>
                  <button
                    type="submit"
                    disabled={busy || !newTeamName.trim() || !newTeamW1 || !newTeamW2 || newTeamW1 === newTeamW2}
                    className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white font-semibold rounded text-xs uppercase tracking-wider"
                  >
                    Create Tag Team
                  </button>
                </div>
              </form>
            )}

            {teamsError && (
              <p role="alert" className="px-4 py-2 text-xs text-red-400">{teamsError}</p>
            )}

            {tagTeams.length === 0 ? (
              <div className="p-6 text-center text-sm text-gray-500">
                No active tag teams yet. Form a tag team to build your tag division.
              </div>
            ) : (
              <div className="divide-y divide-gray-800">
                {tagTeams.map(team => (
                  <div key={team.id} className="px-4 py-3 hover:bg-surface/40 transition-colors">
                    {editingTeamId === team.id ? (
                      <form onSubmit={e => handleSaveTeam(e, team.id)} className="space-y-2">
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                          <input
                            type="text"
                            required
                            maxLength={100}
                            aria-label="Edit team name"
                            value={editTeamName}
                            onChange={e => setEditTeamName(e.target.value)}
                            className="bg-surface border border-gray-700 rounded px-2.5 py-1 text-sm text-white"
                          />
                          <input
                            type="text"
                            maxLength={100}
                            aria-label="Edit team finisher"
                            placeholder="Team finisher"
                            value={editTeamFinisher}
                            onChange={e => setEditTeamFinisher(e.target.value)}
                            className="bg-surface border border-gray-700 rounded px-2.5 py-1 text-sm text-white"
                          />
                        </div>
                        <div className="flex gap-2">
                          <button type="submit" disabled={busy} className="px-2.5 py-1 bg-amber-600 hover:bg-amber-500 text-white rounded text-xs">
                            Save
                          </button>
                          <button type="button" onClick={() => setEditingTeamId(null)} className="px-2.5 py-1 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded text-xs">
                            Cancel
                          </button>
                        </div>
                      </form>
                    ) : (
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div>
                          <div className="text-sm font-semibold text-gray-100">{team.name}</div>
                          <div className="text-xs text-gray-400">
                            {team.wrestler1_name ?? 'Unknown'} &amp; {team.wrestler2_name ?? 'Unknown'}
                            {team.team_finisher_name ? ` · ${team.team_finisher_name}` : ''}
                          </div>
                        </div>
                        <div className="flex items-center gap-2">
                          <span className="px-2 py-0.5 bg-surface border border-gray-700 rounded text-[11px] font-semibold uppercase tracking-wider text-gray-300 tabular-nums">
                            W {team.wins} - L {team.losses}
                          </span>
                          <button
                            type="button"
                            onClick={() => {
                              setEditingTeamId(team.id);
                              setEditTeamName(team.name);
                              setEditTeamFinisher(team.team_finisher_name ?? '');
                            }}
                            className="px-2 py-0.5 text-xs text-gray-400 hover:text-amber-300 border border-gray-800 hover:border-gray-600 rounded"
                          >
                            Edit
                          </button>
                          <button
                            type="button"
                            disabled={busy}
                            onClick={() => handleDisbandTeam(team)}
                            className="px-2 py-0.5 text-xs text-red-400 hover:text-red-300 border border-gray-800 hover:border-red-800 rounded"
                          >
                            Disband
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                ))}
              </div>
            )}
          </section>
        </div>

        {/* RIGHT COLUMN: Inspection Drawer */}
        <aside className="bg-panel border border-gray-800 rounded-lg p-5 space-y-5 min-w-0" aria-label="Championship inspection drawer">
          {!selected ? (
            <p className="text-sm text-gray-500 py-8 text-center">Select a championship to inspect and manage it.</p>
          ) : (
            <>
              {/* Drawer Header */}
              <div className="border-b border-gray-800 pb-4 flex flex-wrap items-start justify-between gap-3">
                <div>
                  <h2 className="text-lg font-bold uppercase tracking-wide text-amber-300">
                    {selected.name}
                  </h2>
                  <p className="text-xs text-gray-400 mt-1 tabular-nums">
                    {formatHolderCell(selected)} · {formatDivisionBadge(selected)} Division · Prestige {selected.prestige}
                    {selected.prestige_label ? ` (${selected.prestige_label})` : ''}
                  </p>
                </div>
                {selected.current_holder_id && (
                  <div className="flex items-center gap-2">
                    {confirmVacate ? (
                      <>
                        <button
                          type="button"
                          disabled={busy}
                          onClick={handleVacate}
                          className="px-3 py-1.5 bg-red-700 hover:bg-red-600 text-white rounded text-xs font-semibold uppercase tracking-wider"
                        >
                          Confirm Vacate
                        </button>
                        <button
                          type="button"
                          onClick={() => setConfirmVacate(false)}
                          className="px-2.5 py-1.5 bg-gray-800 hover:bg-gray-700 text-gray-300 rounded text-xs"
                        >
                          Cancel
                        </button>
                      </>
                    ) : (
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => setConfirmVacate(true)}
                        className="px-3 py-1.5 bg-surface border border-red-800/70 hover:bg-red-950/60 text-red-300 rounded text-xs font-semibold uppercase tracking-wider"
                      >
                        Vacate Title
                      </button>
                    )}
                  </div>
                )}
              </div>

              {/* Award Championship Panel */}
              <section className="bg-surface/50 border border-gray-800 rounded p-4 space-y-4">
                <div className="border-b border-gray-800 pb-2">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-amber-300">
                    Award Championship
                  </h3>
                </div>

                <form onSubmit={handleAward} className="space-y-3">
                  {selected.is_tag_team ? (
                    <>
                      <div className="grid grid-cols-2 border border-gray-700 rounded overflow-hidden bg-surface">
                        <button
                          type="button"
                          onClick={() => setAwardMode('team')}
                          aria-pressed={awardMode === 'team'}
                          className={`py-2 px-2 text-xs font-semibold uppercase tracking-wider transition-colors border-r border-gray-700 ${
                            awardMode === 'team'
                              ? 'bg-amber-600 text-white'
                              : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200'
                          }`}
                        >
                          Registered Tag Team
                        </button>
                        <button
                          type="button"
                          onClick={() => setAwardMode('custom')}
                          aria-pressed={awardMode === 'custom'}
                          className={`py-2 px-2 text-xs font-semibold uppercase tracking-wider transition-colors ${
                            awardMode === 'custom'
                              ? 'bg-amber-600 text-white'
                              : 'text-gray-400 hover:bg-gray-800 hover:text-gray-200'
                          }`}
                        >
                          Custom Co-Champions
                        </button>
                      </div>

                      {awardMode === 'team' ? (
                        <div className="space-y-3">
                          <label className="block text-xs uppercase tracking-wider text-gray-400">
                            Select Registered Team
                            <select
                              value={effectiveTeamId}
                              onChange={e => setSelectedTeamId(e.target.value)}
                              className="mt-1 w-full bg-surface border border-gray-700 rounded px-3 py-2 text-sm text-white"
                            >
                              {eligibleTagTeams.length === 0 ? (
                                <option value="">No eligible tag teams</option>
                              ) : (
                                eligibleTagTeams.map(t => (
                                  <option key={t.id} value={t.id}>
                                    {t.name} ({t.wrestler1_name ?? '?'} &amp; {t.wrestler2_name ?? '?'})
                                  </option>
                                ))
                              )}
                            </select>
                          </label>
                          <button
                            type="submit"
                            disabled={busy || !effectiveTeamId}
                            className="w-full py-2 px-4 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-xs font-semibold uppercase tracking-wider rounded transition-colors"
                          >
                            Award Tag Title
                          </button>
                        </div>
                      ) : (
                        <div className="space-y-3">
                          <label className="block text-xs uppercase tracking-wider text-gray-400">
                            Co-Champion 1
                            <select
                              value={effectiveHolder1Id}
                              onChange={e => {
                                const next = e.target.value;
                                setHolder1Id(next);
                                if (next === effectiveHolder2Id) {
                                  const alt = eligibleWrestlers.find(w => w.id !== next);
                                  setHolder2Id(alt?.id ?? '');
                                }
                              }}
                              className="mt-1 w-full bg-surface border border-gray-700 rounded px-3 py-2 text-sm text-white"
                            >
                              {eligibleWrestlers.map(w => (
                                <option key={w.id} value={w.id}>{w.name}</option>
                              ))}
                            </select>
                          </label>
                          <label className="block text-xs uppercase tracking-wider text-gray-400">
                            Co-Champion 2
                            <select
                              value={effectiveHolder2Id}
                              onChange={e => setHolder2Id(e.target.value)}
                              className="mt-1 w-full bg-surface border border-gray-700 rounded px-3 py-2 text-sm text-white"
                            >
                              {eligibleWrestlers.filter(w => w.id !== effectiveHolder1Id).map(w => (
                                <option key={w.id} value={w.id}>{w.name}</option>
                              ))}
                            </select>
                          </label>
                          <p className="text-xs text-gray-400 border-l-2 border-gray-700 pl-3 py-0.5">
                            Both wrestlers are recorded as co-champions in reign history and agency talks.
                          </p>
                          <button
                            type="submit"
                            disabled={busy || !effectiveHolder1Id || !effectiveHolder2Id || effectiveHolder1Id === effectiveHolder2Id}
                            className="w-full py-2 px-4 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-xs font-semibold uppercase tracking-wider rounded transition-colors"
                          >
                            Award Tag Title
                          </button>
                        </div>
                      )}
                    </>
                  ) : (
                    <div className="space-y-3">
                      <label className="block text-xs uppercase tracking-wider text-gray-400">
                        Select Champion
                        <select
                          value={effectiveSinglesHolderId}
                          onChange={e => setSinglesHolderId(e.target.value)}
                          className="mt-1 w-full bg-surface border border-gray-700 rounded px-3 py-2 text-sm text-white"
                        >
                          {eligibleWrestlers.length === 0 ? (
                            <option value="">No eligible wrestlers</option>
                          ) : (
                            eligibleWrestlers.map(w => (
                              <option key={w.id} value={w.id}>{w.name}</option>
                            ))
                          )}
                        </select>
                      </label>
                      <button
                        type="submit"
                        disabled={busy || !effectiveSinglesHolderId}
                        className="w-full py-2 px-4 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white text-xs font-semibold uppercase tracking-wider rounded transition-colors"
                      >
                        Award Title
                      </button>
                    </div>
                  )}
                </form>
              </section>

              {/* Reign History */}
              <section className="bg-surface/50 border border-gray-800 rounded overflow-hidden">
                <div className="px-4 py-2.5 border-b border-gray-800 bg-surface/80">
                  <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-100">
                    Reign History
                  </h3>
                </div>
                <div className="p-4">
                  <ReignHistory
                    key={selected.id}
                    championshipId={selected.id}
                    titleName={selected.name}
                    refreshKey={`${selected.current_holder_id ?? ''}:${selected.current_holder2_id ?? ''}:${selected.defenses}`}
                    defaultOpen
                  />
                </div>
              </section>

              {/* Tag Contenders (for tag titles) */}
              {selected.is_tag_team && (
                <section className="bg-surface/50 border border-gray-800 rounded overflow-hidden">
                  <div className="px-4 py-2.5 border-b border-gray-800 bg-surface/80 flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-gray-100">
                      Tag Contenders
                    </h3>
                    <span className="text-[10px] font-semibold uppercase tracking-wider text-gray-400">
                      Eligible
                    </span>
                  </div>
                  {tagContenders.length === 0 ? (
                    <p className="p-4 text-xs text-gray-500">No eligible contending tag teams yet.</p>
                  ) : (
                    <div className="divide-y divide-gray-800">
                      {tagContenders.map((team, idx) => (
                        <div key={team.id} className="px-4 py-2.5 flex items-center justify-between gap-2">
                          <div>
                            <div className="text-sm text-gray-100">{team.name}</div>
                            <div className="text-xs text-gray-400">
                              {team.wrestler1_name ?? '?'} &amp; {team.wrestler2_name ?? '?'}
                            </div>
                          </div>
                          <span
                            className={`px-2 py-0.5 border border-gray-700 bg-surface rounded text-[11px] font-semibold uppercase tracking-wider ${
                              idx === 0 ? 'text-amber-300' : 'text-gray-400'
                            }`}
                          >
                            #{idx + 1} Contender
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </section>
              )}
            </>
          )}
        </aside>
      </div>
    </div>
  );
}
