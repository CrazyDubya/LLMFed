import { useState } from 'react';
import { api, type ManagerPromoResult } from '../../api/client';
import { getErrorMessage } from '../../utils/errors';
import { AlignmentBadge, RoleBadge } from '../../components/ui';
import type { Wrestler } from '../PromoterDashboard';

const MANAGER_PROMO_TYPES = [
  { value: 'in_ring', label: 'In-Ring' },
  { value: 'backstage', label: 'Backstage' },
  { value: 'interview', label: 'Interview' },
  { value: 'callout', label: 'Callout' },
] as const;

interface RelationshipsTabProps {
  worldId: string | null;
  federationId: string | null;
  roster: Wrestler[];
  managers: any[];
  managerBonds: any[];
  managerMap: Record<string, string>;
  showManagerForm: boolean;
  setShowManagerForm: (v: boolean) => void;
  showAssignForm: boolean;
  setShowAssignForm: (v: boolean) => void;
  formData: any;
  setFormData: (v: any) => void;
  loadData: () => Promise<void>;
  setError: (msg: string) => void;
}

export default function RelationshipsTab({
  worldId, federationId,
  roster, managers, managerBonds, managerMap,
  showManagerForm, setShowManagerForm,
  showAssignForm, setShowAssignForm,
  formData, setFormData,
  loadData, setError,
}: RelationshipsTabProps) {
  const [openPromoBondId, setOpenPromoBondId] = useState<string | null>(null);
  const [promoTargets, setPromoTargets] = useState<Record<string, string>>({});
  const [promoTypes, setPromoTypes] = useState<Record<string, string>>({});
  const [promoLoadingBondId, setPromoLoadingBondId] = useState<string | null>(null);
  const [promoResults, setPromoResults] = useState<Record<string, ManagerPromoResult>>({});

  return (
    <div className="space-y-6">
      {/* Action buttons */}
      <div className="flex gap-3 justify-end">
        <button
          onClick={() => { setShowManagerForm(!showManagerForm); setShowAssignForm(false); setFormData({}); }}
          className="px-4 py-2 bg-cyan-700 hover:bg-cyan-600 text-white rounded text-sm"
        >{showManagerForm ? 'Cancel' : 'Create Manager'}</button>
        <button
          onClick={() => { setShowAssignForm(!showAssignForm); setShowManagerForm(false); setFormData({}); }}
          className="px-4 py-2 bg-green-700 hover:bg-green-600 text-white rounded text-sm"
        >{showAssignForm ? 'Cancel' : 'Assign Manager'}</button>
      </div>

      {/* Create Manager Form */}
      {showManagerForm && (
        <div className="bg-panel rounded-lg border border-cyan-800/50 p-5">
          <h3 className="text-cyan-300 font-semibold mb-4">Create New Manager</h3>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-4">
            <div>
              <label htmlFor="rel-name" className="text-xs text-gray-400 block mb-1">Name</label>
              <input id="rel-name"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                placeholder="Paul Bearer"
                value={formData.mgr_name || ''}
                onChange={e => setFormData({ ...formData, mgr_name: e.target.value })}
              />
            </div>
            <div>
              <label htmlFor="rel-archetype" className="text-xs text-gray-400 block mb-1">Archetype</label>
              <select id="rel-archetype"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.mgr_archetype || 'scheming_manager'}
                onChange={e => setFormData({ ...formData, mgr_archetype: e.target.value })}
              >
                <option value="scheming_manager">Scheming Manager</option>
                <option value="corporate_suit">Corporate Suit</option>
                <option value="flamboyant_mouthpiece">Flamboyant Mouthpiece</option>
                <option value="enforcer_type">Enforcer Type</option>
                <option value="old_school">Old School</option>
              </select>
            </div>
            <div>
              <label htmlFor="rel-alignment" className="text-xs text-gray-400 block mb-1">Alignment</label>
              <select id="rel-alignment"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.mgr_alignment || 'heel'}
                onChange={e => setFormData({ ...formData, mgr_alignment: e.target.value })}
              >
                <option value="heel">Heel</option>
                <option value="face">Face</option>
                <option value="tweener">Tweener</option>
              </select>
            </div>
          </div>
          <div className="mb-4">
            <label htmlFor="rel-catchphrase" className="text-xs text-gray-400 block mb-1">Catchphrase (optional)</label>
            <input id="rel-catchphrase"
              className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
              placeholder="Oh yesss!"
              value={formData.mgr_catchphrase || ''}
              onChange={e => setFormData({ ...formData, mgr_catchphrase: e.target.value })}
            />
          </div>
          <button
            onClick={async () => {
              if (!worldId || !formData.mgr_name) { setError('Name required'); return; }
              try {
                await api.createManager(worldId, {
                  name: formData.mgr_name,
                  archetype: formData.mgr_archetype || 'scheming_manager',
                  alignment: formData.mgr_alignment || 'heel',
                  catchphrase: formData.mgr_catchphrase || undefined,
                }, federationId || undefined);
                setShowManagerForm(false);
                setFormData({});
                await loadData();
              } catch (err) { setError(getErrorMessage(err)); }
            }}
            className="px-4 py-2 bg-cyan-600 hover:bg-cyan-500 text-white rounded text-sm font-medium"
          >Create Manager</button>
        </div>
      )}

      {/* Assign Manager Form */}
      {showAssignForm && (
        <div className="bg-panel rounded-lg border border-green-800/50 p-5">
          <h3 className="text-green-300 font-semibold mb-4">Assign Manager to Client</h3>
          <div className="grid grid-cols-1 sm:grid-cols-3 gap-4 mb-4">
            <div>
              <label htmlFor="rel-manager" className="text-xs text-gray-400 block mb-1">Manager</label>
              <select id="rel-manager"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.assign_mgr || ''}
                onChange={e => setFormData({ ...formData, assign_mgr: e.target.value })}
              >
                <option value="">Select manager...</option>
                {managers.map((m: any) => (
                  <option key={m.id} value={m.id}>{m.name} ({m.archetype.replace(/_/g, ' ')})</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="rel-client-wrestler" className="text-xs text-gray-400 block mb-1">Client Wrestler</label>
              <select id="rel-client-wrestler"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.assign_client || ''}
                onChange={e => setFormData({ ...formData, assign_client: e.target.value })}
              >
                <option value="">Select wrestler...</option>
                {roster.filter(w => !managerMap[w.id]).map(w => (
                  <option key={w.id} value={w.id}>{w.name}</option>
                ))}
              </select>
            </div>
            <div>
              <label htmlFor="rel-role" className="text-xs text-gray-400 block mb-1">Role</label>
              <select id="rel-role"
                className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
                value={formData.assign_role || 'manager'}
                onChange={e => setFormData({ ...formData, assign_role: e.target.value })}
              >
                <option value="manager">Manager</option>
                <option value="valet">Valet</option>
                <option value="advocate">Advocate</option>
                <option value="handler">Handler</option>
              </select>
            </div>
          </div>
          <button
            onClick={async () => {
              if (!worldId || !formData.assign_mgr || !formData.assign_client) {
                setError('Select manager and client'); return;
              }
              try {
                await api.assignManager(worldId, {
                  manager_id: formData.assign_mgr,
                  client_wrestler_id: formData.assign_client,
                  role: formData.assign_role || 'manager',
                });
                setShowAssignForm(false);
                setFormData({});
                await loadData();
              } catch (err) { setError(getErrorMessage(err)); }
            }}
            className="px-4 py-2 bg-green-600 hover:bg-green-500 text-white rounded text-sm font-medium"
          >Assign</button>
        </div>
      )}

      {/* Manager/Valet Bonds */}
      <div>
        <h3 className="text-lg font-semibold text-amber-400 mb-3">Manager &amp; Valet Bonds</h3>
        {managerBonds.length > 0 ? (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {managerBonds.map((b: any) => {
              const isPromoOpen = openPromoBondId === b.id;
              const isPromoLoading = promoLoadingBondId === b.id;
              const promoResult = promoResults[b.id];
              const targetOptions = roster.filter(w => w.id !== b.client_wrestler_id);
              const selectedTarget = promoTargets[b.id] || '';
              const selectedPromoType = promoTypes[b.id] || 'in_ring';

              return (
              <div key={b.id} className="bg-panel rounded-lg border border-gray-800 p-4">
                <div className="flex items-center justify-between mb-2">
                  <div>
                    <span className="text-cyan-300 font-medium">{b.manager_name}</span>
                    <span className="text-gray-500 mx-2">&rarr;</span>
                    <span className="text-white font-medium">{b.client_name}</span>
                  </div>
                  <RoleBadge role={b.role} />
                </div>
                <div className="flex items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-4 text-xs text-gray-400">
                    <span>Effectiveness: {b.effectiveness}%</span>
                    <span>Specialization: {b.specialization}</span>
                    <span>+{b.charisma_bonus} CHA</span>
                    <span>+{b.heat_bonus} Heat</span>
                  </div>
                  <div className="flex items-center gap-2 shrink-0">
                    <button
                      type="button"
                      onClick={() => setOpenPromoBondId(isPromoOpen ? null : b.id)}
                      className="px-2 py-0.5 text-xs bg-cyan-900/50 hover:bg-cyan-800/50 text-cyan-300 rounded"
                    >{isPromoOpen ? 'Close' : 'Promo'}</button>
                    <button
                      onClick={async () => {
                        try {
                          await api.removeManagerBond(b.id);
                          await loadData();
                        } catch (err) { setError(getErrorMessage(err)); }
                      }}
                      className="px-2 py-0.5 text-xs bg-red-900/50 hover:bg-red-800/50 text-red-300 rounded"
                    >End</button>
                  </div>
                </div>
                {isPromoOpen && (
                  <div className="mt-3 pt-3 border-t border-gray-800 space-y-2">
                    <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                      <div>
                        <label htmlFor={`promo-target-${b.id}`} className="text-xs text-gray-400 block mb-1">
                          Target Wrestler (optional)
                        </label>
                        <select
                          id={`promo-target-${b.id}`}
                          className="w-full p-1.5 bg-surface border border-gray-700 rounded text-white text-xs"
                          value={selectedTarget}
                          onChange={e => setPromoTargets(prev => ({ ...prev, [b.id]: e.target.value }))}
                        >
                          <option value="">No specific target</option>
                          {targetOptions.map(w => (
                            <option key={w.id} value={w.id}>{w.name}</option>
                          ))}
                        </select>
                      </div>
                      <div>
                        <label htmlFor={`promo-type-${b.id}`} className="text-xs text-gray-400 block mb-1">
                          Promo Type
                        </label>
                        <select
                          id={`promo-type-${b.id}`}
                          className="w-full p-1.5 bg-surface border border-gray-700 rounded text-white text-xs"
                          value={selectedPromoType}
                          onChange={e => setPromoTypes(prev => ({ ...prev, [b.id]: e.target.value }))}
                        >
                          {MANAGER_PROMO_TYPES.map(pt => (
                            <option key={pt.value} value={pt.value}>{pt.label}</option>
                          ))}
                        </select>
                      </div>
                    </div>
                    <button
                      type="button"
                      disabled={isPromoLoading}
                      onClick={async () => {
                        setPromoLoadingBondId(b.id);
                        try {
                          const result = await api.generateManagerPromo(
                            b.manager_id,
                            b.client_wrestler_id,
                            selectedTarget || undefined,
                            selectedPromoType,
                          );
                          setPromoResults(prev => ({ ...prev, [b.id]: result }));
                        } catch (err) {
                          setError(getErrorMessage(err));
                        } finally {
                          setPromoLoadingBondId(null);
                        }
                      }}
                      className="px-3 py-1 bg-cyan-700 enabled:hover:bg-cyan-600 disabled:bg-gray-700 text-white rounded text-xs font-medium"
                    >{isPromoLoading ? 'Generating...' : 'Generate Promo'}</button>
                  </div>
                )}
                {promoResult && (
                  <div className="mt-3 p-3 rounded bg-surface/80 border border-cyan-800/50 space-y-2">
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex flex-wrap items-center gap-3 text-xs">
                        <span className="text-amber-300 font-medium">Quality: {promoResult.quality_rating}/5</span>
                        <span className="text-red-300 font-medium">Heat: +{promoResult.heat_generated}</span>
                      </div>
                      <button
                        type="button"
                        aria-label="Dismiss promo"
                        onClick={() => setPromoResults(prev => {
                          const next = { ...prev };
                          delete next[b.id];
                          return next;
                        })}
                        className="text-xs text-gray-400 hover:text-white"
                      >Dismiss</button>
                    </div>
                    <p className="text-sm text-gray-200 italic">"{promoResult.content}"</p>
                  </div>
                )}
              </div>
              );
            })}
          </div>
        ) : (
          <p className="text-gray-500 text-sm">No manager bonds. Assign managers to wrestlers to boost their presence!</p>
        )}
      </div>

      {/* Managers roster */}
      {managers.length > 0 && (
        <div>
          <h3 className="text-lg font-semibold text-amber-400 mb-3">Available Managers</h3>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            {managers.map((m: any) => (
              <div key={m.id} className="bg-panel rounded-lg border border-gray-800 p-3">
                <div className="flex items-center justify-between mb-1">
                  <span className="text-white font-medium">{m.name}</span>
                  <AlignmentBadge alignment={m.alignment} />
                </div>
                <div className="text-xs text-gray-400">
                  <span className="capitalize">{m.archetype.replace(/_/g, ' ')}</span>
                  <span className="mx-1">|</span>
                  <span>CHA: {m.charisma}</span>
                  <span className="mx-1">|</span>
                  <span>Mic: {m.mic_skill}</span>
                  <span className="mx-1">|</span>
                  <span>Pop: {m.popularity}</span>
                </div>
                {m.catchphrase && <p className="text-xs text-gray-500 italic mt-1">"{m.catchphrase}"</p>}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
