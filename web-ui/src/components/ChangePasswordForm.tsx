import { useState } from 'react';
import { useAuth } from '../context/AuthContext';
import { getErrorMessage } from '../utils/errors';

const FIELD = 'w-full p-2 bg-surface border border-gray-700 rounded text-white placeholder-gray-500 focus:border-amber-500 focus:outline-none';

export default function ChangePasswordForm({ onClose }: { onClose: () => void }) {
  const { changePassword } = useAuth();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [state, setState] = useState<'idle' | 'saving' | 'saved'>('idle');
  const [error, setError] = useState('');

  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    if (state === 'saving') return;
    setState('saving');
    setError('');
    try {
      await changePassword(current, next);
      setCurrent('');
      setNext('');
      setState('saved');
    } catch (err) {
      setError(getErrorMessage(err));
      setState('idle');
    }
  };

  return (
    <form onSubmit={save} aria-label="Change your password" className="mb-6 max-w-sm space-y-3 rounded-lg border border-gray-800 bg-panel p-4">
      <h2 className="font-semibold text-white">Change your password</h2>
      <input type="password" aria-label="Current password" placeholder="Current password" autoComplete="current-password"
        value={current} onChange={e => setCurrent(e.target.value)} className={FIELD} required />
      <input type="password" aria-label="New password" placeholder="New password, 8 characters or more" autoComplete="new-password"
        minLength={8} value={next} onChange={e => setNext(e.target.value)} className={FIELD} required />
      <p className="text-xs text-gray-400">Your other devices will have to sign in again.</p>
      {error && <p role="alert" className="text-sm text-red-400">{error}</p>}
      {state === 'saved' && <p role="status" className="text-sm text-green-400">Your password is changed.</p>}
      <div className="flex gap-3">
        <button type="submit" disabled={state === 'saving'} className="rounded bg-amber-600 px-4 py-2 text-sm font-semibold text-white enabled:hover:bg-amber-500 disabled:opacity-50">
          {state === 'saving' ? 'Saving…' : 'Save'}
        </button>
        <button type="button" onClick={onClose} className="rounded border border-gray-700 px-4 py-2 text-sm text-gray-300 hover:bg-gray-800">Close</button>
      </div>
    </form>
  );
}
