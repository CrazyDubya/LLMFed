import { useMemo, useState } from 'react';
import type { StorylineParticipant, StorylineUpdateRequest } from '../api/client';
import { CheckboxList } from './ui';
import { STORYLINE_TYPE_OPTIONS, normalizeStorylineType } from '../utils/storylines';

export interface RosterOption {
  id: string;
  name: string;
  alignment?: string;
}

interface StorylineEditFormProps {
  initial: {
    name: string;
    storyline_type: string;
    description?: string | null;
    planned_blowoff?: string | null;
    participants: StorylineParticipant[];
  };
  roster: RosterOption[];
  saving?: boolean;
  onSave: (payload: StorylineUpdateRequest) => Promise<void>;
  onCancel: () => void;
}

export default function StorylineEditForm({
  initial,
  roster,
  saving = false,
  onSave,
  onCancel,
}: StorylineEditFormProps) {
  const [name, setName] = useState(initial.name);
  const [storylineType, setStorylineType] = useState(normalizeStorylineType(initial.storyline_type));
  const [description, setDescription] = useState(initial.description ?? '');
  const [plannedBlowoff, setPlannedBlowoff] = useState(initial.planned_blowoff ?? '');
  const [selectedIds, setSelectedIds] = useState<string[]>(
    initial.participants.map(p => p.wrestler_id),
  );
  const [validationError, setValidationError] = useState('');

  const existingRoleMap = useMemo(() => {
    const map: Record<string, string> = {};
    for (const p of initial.participants) {
      map[p.wrestler_id] = p.role;
    }
    return map;
  }, [initial.participants]);

  const wrestlerOptions = useMemo(() => {
    const seen = new Set<string>();
    const options: { value: string; label: string }[] = [];
    for (const w of roster) {
      seen.add(w.id);
      options.push({
        value: w.id,
        label: w.alignment ? `${w.name} (${w.alignment})` : w.name,
      });
    }
    // Keep any existing participants not on the current roster so they can be preserved or removed cleanly
    for (const p of initial.participants) {
      if (!seen.has(p.wrestler_id)) {
        seen.add(p.wrestler_id);
        options.push({
          value: p.wrestler_id,
          label: `${p.wrestler_name || p.wrestler_id} (current)`,
        });
      }
    }
    return options;
  }, [roster, initial.participants]);

  const typeOptions = useMemo(() => {
    if (STORYLINE_TYPE_OPTIONS.some(opt => opt.value === storylineType)) {
      return STORYLINE_TYPE_OPTIONS;
    }
    return [
      ...STORYLINE_TYPE_OPTIONS,
      { value: storylineType, label: storylineType.replace(/_/g, ' ') },
    ];
  }, [storylineType]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    const trimmedName = name.trim();
    if (!trimmedName) {
      setValidationError('Storyline name is required.');
      return;
    }
    if (selectedIds.length < 2) {
      setValidationError('Select at least 2 wrestlers.');
      return;
    }
    setValidationError('');
    await onSave({
      name: trimmedName,
      storyline_type: storylineType,
      description,
      planned_blowoff: plannedBlowoff,
      participants: selectedIds.map(wrestler_id =>
        existingRoleMap[wrestler_id]
          ? { wrestler_id, role: existingRoleMap[wrestler_id] }
          : { wrestler_id },
      ),
    });
  };

  return (
    <form onSubmit={handleSubmit} className="mt-3 rounded border border-amber-800/50 bg-surface/60 p-4 space-y-3">
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
        <div>
          <label htmlFor="edit-storyline-name" className="text-xs text-gray-400 block mb-1">Name</label>
          <input
            id="edit-storyline-name"
            className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
            value={name}
            onChange={e => setName(e.target.value)}
            required
          />
        </div>
        <div>
          <label htmlFor="edit-storyline-type" className="text-xs text-gray-400 block mb-1">Type</label>
          <select
            id="edit-storyline-type"
            className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
            value={storylineType}
            onChange={e => setStorylineType(e.target.value)}
          >
            {typeOptions.map(opt => (
              <option key={opt.value} value={opt.value}>{opt.label}</option>
            ))}
          </select>
        </div>
      </div>

      <div>
        <label htmlFor="edit-storyline-description" className="text-xs text-gray-400 block mb-1">Description</label>
        <input
          id="edit-storyline-description"
          className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
          value={description}
          onChange={e => setDescription(e.target.value)}
        />
      </div>

      <div>
        <label htmlFor="edit-storyline-blowoff" className="text-xs text-gray-400 block mb-1">Planned Blowoff</label>
        <input
          id="edit-storyline-blowoff"
          className="w-full p-2 bg-surface border border-gray-700 rounded text-white text-sm"
          placeholder="e.g., Steel Cage match at Clash"
          value={plannedBlowoff}
          onChange={e => setPlannedBlowoff(e.target.value)}
        />
      </div>

      <CheckboxList
        legend="Participants (pick 2 or more)"
        options={wrestlerOptions}
        value={selectedIds}
        onChange={setSelectedIds}
        emptyText="No wrestlers available."
      />

      {validationError && (
        <p role="alert" className="text-xs text-red-400">{validationError}</p>
      )}

      <div className="flex gap-2">
        <button
          type="submit"
          disabled={saving}
          className="px-3 py-1.5 bg-amber-600 hover:bg-amber-500 disabled:bg-gray-700 text-white rounded text-xs font-medium"
        >
          {saving ? 'Saving...' : 'Save Changes'}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          className="px-3 py-1.5 bg-gray-700 hover:bg-gray-600 text-gray-200 rounded text-xs"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
