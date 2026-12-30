import { useState } from 'react';
import { api } from '../../api/client';
import { getErrorMessage } from '../../utils/errors';
import { AlignmentBadge, CheckboxList, ConfirmButton, HeatBar } from '../../components/ui';
import WrestlerLink from '../../components/WrestlerLink';
import type { Wrestler } from '../PromoterDashboard';

const STABLE_ROLES = [
  { value: 'leader', label: 'Leader' },
  { value: 'enforcer', label: 'Enforcer' },
  { value: 'mouthpiece', label: 'Mouthpiece' },
  { value: 'lieutenant', label: 'Lieutenant' },
  { value: 'member', label: 'Member' },
  { value: 'recruit', label: 'Recruit' },
] as const;

interface StableEditDraft {
  name: string;
  short_name: string;
  alignment: 'face' | 'heel' | 'tweener';
  catchphrase: string;
  group_finisher_name: string;
}

interface FactionsTabProps {
  worldId: string | null;
  roster: Wrestler[];
  stables: any[];
  stableMemberMap: Record<string, { stableName: string; role: string }>;
  expandedStable: string | null;
  setExpandedStable: (id: string | null) => void;
  showStableForm: boolean;
  setShowStableForm: (v: boolean) => void;
  formData: any;
  setFormData: (v: any) => void;
  loadData: () => Promise<void>;
  dayActionPending: boolean;
  dissolveStable: (id: string, name: string) => Promise<void>;
  setError: (msg: string) => void;
}

export default function FactionsTab({
  worldId, roster, stables, stableMemberMap,
  expandedStable, setExpandedStable,
  showStableForm, setShowStableForm,
  formData, setFormData,
  loadData, dayActionPending, dissolveStable, setError,
}: FactionsTabProps) {
  const [editingStableId, setEditingStableId] = useState<string | null>(null);
  const [editDraft, setEditDraft] = useState<StableEditDraft>({
    name: '',
    short_name: '',
    alignment: 'heel',
    catchphrase: '',
    group_finisher_name: '',
  });
  const [pendingActionKey, setPendingActionKey] = useState<string | null>(null);

  const availableWrestlers = roster.filter(w => !stableMemberMap[w.id]);
  const additionalWrestlers = availableWrestlers.filter(w => w.id !== formData.leader_id);
  const selectedMemberIds: string[] = formData.member_ids || [];
  const additionalMemberIds = selectedMemberIds.filter(id => additionalWrestlers.some(w => w.id === id));
  const hasEnoughFoundingMembers = !!formData.leader_id && additionalMemberIds.length > 0;

  function startEditingStable(s: any) {
    if (editingStableId === s.id) {
      setEditingStableId(null);
      return;
    }
    setEditingStableId(s.id);
    setEditDraft({
      name: s.name || '',
      short_name: s.short_name || '',
      alignment: (s.alignment === 'face' || s.alignment === 'tweener' ? s.alignment : 'heel'),
      catchphrase: s.catchphrase || '',
      group_finisher_name: s.group_finisher_name || '',
    });
  }

  return (
    <div className="space-y-4">
      {/* Form Faction Button/Form */}
      <div className="flex justify-end">
        <button
          type="button"
          aria-expanded={showStableForm}
          aria-controls="form-faction-panel"
          onClick={() => { setShowStableForm(!showStableForm); setFormData({}); }}
          className="px-4 py-2 bg-purple-700 hover:bg-purple-600 text-white rounded text-sm"
        >{showStableForm ? 'Cancel' : 'Form Faction'}</button>
      </div>
      {showStableForm && (
        <div id="form-faction-panel" className="bg-panel rounded-lg border border-purple-800/50 p-5">
          <h3 className="text-purple-300 font-semibold mb-4">Form New Faction</h3>
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-4 mb-4">
            <div>
              <label htmlFor="faction-name" className="text-xs text-gray-400 block mb-1">Name</label>
              <input id="faction-name"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                placeholder="The Wolfpack"
                value={formData.name || ''}
                onChange={e => setFormData({ ...formData, name: e.target.value })}
              />
            </div>
            <div>
              <label htmlFor="faction-alignment" className="text-xs text-gray-400 block mb-1">Alignment</label>
              <select id="faction-alignment"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.alignment || 'heel'}
                onChange={e => setFormData({ ...formData, alignment: e.target.value })}
              >
                <option value="heel">Heel</option>
                <option value="face">Face</option>
                <option value="tweener">Tweener</option>
              </select>
            </div>
            <div>
              <label htmlFor="faction-leader" className="text-xs text-gray-400 block mb-1">Leader</label>
              <select
                id="faction-leader"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.leader_id || ''}
                onChange={e => {
                  const leaderId = e.target.value;
                  setFormData({
                    ...formData,
                    leader_id: leaderId,
                    member_ids: additionalMemberIds.filter(id => id !== leaderId),
                  });
                }}
              >
                <option value="">Select leader...</option>
                {availableWrestlers.map(w => (
                  <option key={w.id} value={w.id}>{w.name} (Pop: {w.popularity})</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="faction-catchphrase" className="text-xs text-gray-400 block mb-1">Catchphrase</label>
              <input id="faction-catchphrase"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                placeholder="Optional..."
                value={formData.catchphrase || ''}
                onChange={e => setFormData({ ...formData, catchphrase: e.target.value })}
              />
            </div>
          </div>
          <div className="mb-4">
            <CheckboxList
              legend="Additional members"
              options={additionalWrestlers.map(w => ({ value: w.id, label: w.name }))}
              value={additionalMemberIds}
              onChange={ids => setFormData({ ...formData, member_ids: ids })}
              hint="A faction needs at least 2 founding members: the leader and at least one additional member."
              emptyText="No other wrestlers to add yet."
            />
          </div>
          <button
            type="button"
            disabled={!hasEnoughFoundingMembers}
            onClick={async () => {
              if (!worldId || !formData.name || !formData.leader_id) {
                setError('Name and leader required'); return;
              }
              try {
                await api.createStable(worldId, {
                  name: formData.name,
                  leader_id: formData.leader_id,
                  founding_member_ids: [formData.leader_id, ...additionalMemberIds],
                  alignment: formData.alignment || 'heel',
                  catchphrase: formData.catchphrase || undefined,
                });
                setShowStableForm(false);
                setFormData({});
                await loadData();
              } catch (err) { setError(getErrorMessage(err)); }
            }}
            className="px-4 py-2 bg-purple-600 enabled:hover:bg-purple-500 disabled:bg-gray-700 disabled:text-gray-300 disabled:cursor-not-allowed text-white rounded text-sm font-medium"
          >Create Faction</button>
        </div>
      )}

      {stables.map(s => {
        const isExpanded = expandedStable === s.id;
        const panelId = `faction-panel-${s.id}`;
        return (
          <div key={s.id} className="bg-panel rounded-lg border border-gray-800">
            <div className="relative p-4 hover:bg-gray-800/60 transition-colors">
              <div className="flex items-center justify-between">
                <div className="flex items-center gap-3">
                  <h3 className="text-white font-bold text-lg">
                    <button
                      type="button"
                      aria-expanded={isExpanded}
                      aria-controls={panelId}
                      onClick={() => setExpandedStable(isExpanded ? null : s.id)}
                      className="text-left cursor-pointer after:absolute after:inset-0"
                    >
                      {s.name}
                    </button>
                  </h3>
                  {s.short_name && <span className="text-xs text-gray-500">({s.short_name})</span>}
                  <AlignmentBadge alignment={s.alignment} />
                </div>
                <div className="flex items-center gap-4">
                  <div className="text-right">
                    <div className="flex items-center gap-3">
                      <HeatBar value={s.heat} label={`Heat: ${s.heat}`} />
                      <HeatBar value={s.prestige} label={`Prestige: ${s.prestige}`} />
                    </div>
                    <div className="flex items-center gap-2 mt-1">
                      <span className={`text-xs ${s.cohesion >= 60 ? 'text-green-400' : s.cohesion >= 40 ? 'text-yellow-400' : 'text-red-400'}`}>
                        Cohesion: {s.cohesion}%
                      </span>
                      <span className="text-xs text-gray-500">{(s.members || []).length} members</span>
                    </div>
                  </div>
                  <span aria-hidden="true" className="text-gray-500">{isExpanded ? '\u25B2' : '\u25BC'}</span>
                </div>
              </div>
              {s.catchphrase && <p className="text-sm text-gray-400 italic mt-1">"{s.catchphrase}"</p>}
              {s.manager_name && <p className="text-xs text-cyan-400 mt-1">Managed by: {s.manager_name}</p>}
            </div>

          {expandedStable === s.id && (() => {
            const members: any[] = s.members || [];
            const leaderCount = members.filter(mem => mem.role === 'leader').length;
            const willDissolveOnRemove = members.length <= 2;
            const isEditing = editingStableId === s.id;
            const isSavingEdit = pendingActionKey === `edit:${s.id}`;

            return (
            <div id={panelId} className="border-t border-gray-800 p-4">
              {isEditing && (
                <div className="mb-4 p-4 bg-surface/60 rounded border border-purple-800/40">
                  <h4 className="text-purple-300 font-semibold text-sm mb-3">Edit Faction Details</h4>
                  <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 mb-3">
                    <div>
                      <label htmlFor={`edit-faction-name-${s.id}`} className="text-xs text-gray-400 block mb-1">Name</label>
                      <input
                        id={`edit-faction-name-${s.id}`}
                        maxLength={100}
                        className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                        value={editDraft.name}
                        onChange={e => setEditDraft({ ...editDraft, name: e.target.value })}
                      />
                    </div>
                    <div>
                      <label htmlFor={`edit-faction-short-${s.id}`} className="text-xs text-gray-400 block mb-1">Short Name</label>
                      <input
                        id={`edit-faction-short-${s.id}`}
                        maxLength={20}
                        placeholder="e.g. NWO"
                        className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                        value={editDraft.short_name}
                        onChange={e => setEditDraft({ ...editDraft, short_name: e.target.value })}
                      />
                    </div>
                    <div>
                      <label htmlFor={`edit-faction-alignment-${s.id}`} className="text-xs text-gray-400 block mb-1">Alignment</label>
                      <select
                        id={`edit-faction-alignment-${s.id}`}
                        className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                        value={editDraft.alignment}
                        onChange={e => setEditDraft({ ...editDraft, alignment: e.target.value as 'face' | 'heel' | 'tweener' })}
                      >
                        <option value="heel">Heel</option>
                        <option value="face">Face</option>
                        <option value="tweener">Tweener</option>
                      </select>
                    </div>
                    <div>
                      <label htmlFor={`edit-faction-finisher-${s.id}`} className="text-xs text-gray-400 block mb-1">Group Finisher</label>
                      <input
                        id={`edit-faction-finisher-${s.id}`}
                        maxLength={100}
                        placeholder="Optional..."
                        className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                        value={editDraft.group_finisher_name}
                        onChange={e => setEditDraft({ ...editDraft, group_finisher_name: e.target.value })}
                      />
                    </div>
                    <div className="sm:col-span-2">
                      <label htmlFor={`edit-faction-catchphrase-${s.id}`} className="text-xs text-gray-400 block mb-1">Catchphrase</label>
                      <input
                        id={`edit-faction-catchphrase-${s.id}`}
                        maxLength={200}
                        placeholder="Optional..."
                        className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                        value={editDraft.catchphrase}
                        onChange={e => setEditDraft({ ...editDraft, catchphrase: e.target.value })}
                      />
                    </div>
                  </div>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      disabled={isSavingEdit || dayActionPending}
                      onClick={async () => {
                        const trimmedName = editDraft.name.trim();
                        if (!trimmedName) {
                          setError('Faction name is required');
                          return;
                        }
                        setPendingActionKey(`edit:${s.id}`);
                        try {
                          await api.updateStable(s.id, {
                            name: trimmedName,
                            short_name: editDraft.short_name.trim(),
                            alignment: editDraft.alignment,
                            catchphrase: editDraft.catchphrase.trim(),
                            group_finisher_name: editDraft.group_finisher_name.trim(),
                          });
                          setEditingStableId(null);
                          await loadData();
                        } catch (err) {
                          setError(getErrorMessage(err));
                        } finally {
                          setPendingActionKey(null);
                        }
                      }}
                      className="px-3 py-1.5 bg-purple-600 enabled:hover:bg-purple-500 disabled:bg-gray-700 text-white rounded text-xs font-medium"
                    >{isSavingEdit ? 'Saving...' : 'Save Changes'}</button>
                    <button
                      type="button"
                      disabled={isSavingEdit}
                      onClick={() => setEditingStableId(null)}
                      className="px-3 py-1.5 border border-gray-700 hover:border-gray-500 text-gray-200 rounded text-xs"
                    >Cancel</button>
                  </div>
                </div>
              )}
              <table className="w-full text-sm">
                <thead>
                  <tr className="text-gray-400 text-xs">
                    <th className="text-left pb-2">Member</th>
                    <th className="text-left pb-2">Role</th>
                    <th className="text-center pb-2">Loyalty</th>
                    <th className="text-center pb-2">Influence</th>
                    <th className="text-left pb-2">Joined</th>
                    <th className="text-right pb-2">Actions</th>
                  </tr>
                </thead>
                <tbody>
                  {members.map((m: any) => {
                    const isSoleLeader = m.role === 'leader' && leaderCount <= 1;
                    const memberBusy =
                      dayActionPending ||
                      pendingActionKey === `role:${s.id}:${m.wrestler_id}` ||
                      pendingActionKey === `remove:${s.id}:${m.wrestler_id}`;
                    return (
                    <tr key={m.wrestler_id} className="border-t border-gray-800/50">
                      <td className="py-2 text-white"> <WrestlerLink id={m.wrestler_id} name={m.wrestler_name} /></td>
                      <td className="py-2">
                        <select
                          aria-label={`Role for ${m.wrestler_name}`}
                          value={m.role}
                          disabled={isSoleLeader || memberBusy}
                          title={isSoleLeader ? 'Promote another member to leader before changing this role' : undefined}
                          onChange={async e => {
                            const newRole = e.target.value;
                            if (newRole === m.role) return;
                            setPendingActionKey(`role:${s.id}:${m.wrestler_id}`);
                            try {
                              await api.updateStableMemberRole(s.id, m.wrestler_id, newRole);
                              await loadData();
                            } catch (err) {
                              setError(getErrorMessage(err));
                            } finally {
                              setPendingActionKey(null);
                            }
                          }}
                          className="p-1 bg-surface border border-gray-700 rounded text-white text-xs disabled:opacity-60 disabled:cursor-not-allowed"
                        >
                          {STABLE_ROLES.map(r => (
                            <option key={r.value} value={r.value}>{r.label}</option>
                          ))}
                        </select>
                      </td>
                      <td className="py-2 text-center">
                        <span className={m.loyalty >= 60 ? 'text-green-400' : m.loyalty >= 30 ? 'text-yellow-400' : 'text-red-400'}>
                          {m.loyalty}
                        </span>
                      </td>
                      <td className="py-2 text-center text-gray-300">{m.influence}</td>
                      <td className="py-2 text-xs text-gray-500">{m.joined_date || '--'}</td>
                      <td className="py-2 text-right">
                        <div className="inline-flex justify-end">
                          <ConfirmButton
                            label="Remove"
                            question={
                              willDissolveOnRemove
                                ? `Remove ${m.wrestler_name}? This leaves fewer than 2 members and will dissolve ${s.name}.`
                                : `Remove ${m.wrestler_name} from ${s.name}?`
                            }
                            disabled={memberBusy}
                            onConfirm={async () => {
                              setPendingActionKey(`remove:${s.id}:${m.wrestler_id}`);
                              try {
                                await api.removeStableMember(s.id, m.wrestler_id);
                                if (willDissolveOnRemove) {
                                  setEditingStableId(prev => (prev === s.id ? null : prev));
                                  setExpandedStable(null);
                                }
                                await loadData();
                              } catch (err) {
                                setError(getErrorMessage(err));
                              } finally {
                                setPendingActionKey(null);
                              }
                            }}
                            className="px-2 py-1 bg-red-900/60 enabled:hover:bg-red-800/70 disabled:bg-gray-700 text-red-200 rounded text-xs"
                          />
                        </div>
                      </td>
                    </tr>
                    );
                  })}
                </tbody>
              </table>
              {s.group_finisher_name && (
                <p className="mt-3 text-xs text-amber-400">Group Finisher: {s.group_finisher_name}</p>
              )}
              {/* Management controls */}
              <div className="mt-4 pt-3 border-t border-gray-800 flex flex-wrap items-center gap-3">
                <select
                  aria-label={`Add a member to ${s.name}`}
                  className="p-1.5 bg-surface border border-gray-700 rounded text-white text-xs flex-1 min-w-40"
                  value={formData[`add_to_${s.id}`] || ''}
                  onChange={e => setFormData({ ...formData, [`add_to_${s.id}`]: e.target.value })}
                >
                  <option value="">Add member...</option>
                  {roster.filter(w => !stableMemberMap[w.id]).map(w => (
                    <option key={w.id} value={w.id}>{w.name}</option>
                  ))}
                </select>
                <button
                  type="button"
                  onClick={async () => {
                    const wid = formData[`add_to_${s.id}`];
                    if (!wid) return;
                    try {
                      await api.addStableMember(s.id, { wrestler_id: wid, role: 'recruit' });
                      setFormData({ ...formData, [`add_to_${s.id}`]: '' });
                      await loadData();
                    } catch (err) { setError(getErrorMessage(err)); }
                  }}
                  className="px-3 py-1.5 bg-purple-700 hover:bg-purple-600 text-white rounded text-xs"
                >Add</button>
                <button
                  type="button"
                  disabled={dayActionPending}
                  onClick={() => startEditingStable(s)}
                  className="px-3 py-1.5 bg-gray-800 enabled:hover:bg-gray-700 disabled:opacity-60 text-gray-200 rounded text-xs border border-gray-700"
                >{isEditing ? 'Close Edit' : 'Edit Faction'}</button>
                <ConfirmButton
                  label="Dissolve"
                  question={`Dissolve ${s.name}? This can't be undone.`}
                  disabled={dayActionPending}
                  onConfirm={() => { void dissolveStable(s.id, s.name); }}
                  className="px-3 py-1.5 bg-red-800 enabled:hover:bg-red-700 disabled:bg-gray-700 text-red-200 rounded text-xs"
                />
              </div>
            </div>
            );
          })()}
        </div>
      ); })}
      {stables.length === 0 && (
        <div className="text-center text-gray-500 py-8">No factions formed yet. Create stables to unlock faction warfare!</div>
      )}
    </div>
  );
}
