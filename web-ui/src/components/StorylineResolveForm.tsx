import { useState } from 'react';

interface StorylineResolveFormProps {
  storylineName: string;
  initialNote?: string | null;
  saving?: boolean;
  onConfirm: (resolution: string) => Promise<void>;
  onCancel: () => void;
}

export default function StorylineResolveForm({
  storylineName,
  initialNote,
  saving = false,
  onConfirm,
  onCancel,
}: StorylineResolveFormProps) {
  const [note, setNote] = useState(initialNote ?? '');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    await onConfirm(note.trim());
  };

  return (
    <form onSubmit={handleSubmit} className="mt-2 rounded border border-gray-700 bg-surface/70 p-3 space-y-2">
      <label className="block text-xs text-gray-300">
        Resolution note for <span className="text-white font-medium">{storylineName}</span> (optional)
        <input
          type="text"
          className="mt-1 w-full p-1.5 bg-surface border border-gray-700 rounded text-white text-sm"
          placeholder="How did this storyline end?"
          value={note}
          onChange={e => setNote(e.target.value)}
        />
      </label>
      <div className="flex gap-2">
        <button
          type="submit"
          disabled={saving}
          className="px-3 py-1 bg-amber-700 hover:bg-amber-600 disabled:bg-gray-700 text-white rounded text-xs font-medium"
        >
          {saving ? 'Resolving...' : 'Confirm Resolve'}
        </button>
        <button
          type="button"
          onClick={onCancel}
          disabled={saving}
          className="px-3 py-1 bg-gray-700 hover:bg-gray-600 text-gray-200 rounded text-xs"
        >
          Cancel
        </button>
      </div>
    </form>
  );
}
