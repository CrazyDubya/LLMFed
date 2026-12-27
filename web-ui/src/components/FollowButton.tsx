import { useEffect, useState } from 'react';
import { api } from '../api/client';
import { getErrorMessage } from '../utils/errors';

/** Follow or unfollow a wrestler. Hidden until we know which it is. */
export default function FollowButton({ wrestlerId }: { wrestlerId: string }) {
  const [following, setFollowing] = useState<boolean | null>(null);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getFollowState(wrestlerId, controller.signal)
      .then(s => { if (!controller.signal.aborted) setFollowing(s.following); })
      .catch(() => { /* no button when the state can't be read */ });
    return () => controller.abort();
  }, [wrestlerId]);

  if (following === null) return null;

  const toggle = async () => {
    setBusy(true);
    setNote(null);
    try {
      const s = await api.setFollow(wrestlerId, !following);
      setFollowing(s.following);
      if (s.following) setNote('You will get an alert when they move, win or lose a title, get hurt or retire.');
    } catch (err) {
      setNote(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="flex flex-wrap items-center gap-2">
      <button type="button" onClick={toggle} disabled={busy} aria-pressed={following}
        className={`rounded px-3 py-1 text-xs font-semibold disabled:opacity-50 ${following
          ? 'border border-gray-600 text-gray-200 hover:border-gray-400'
          : 'bg-amber-600 text-black hover:bg-amber-500'}`}>
        {following ? 'Following' : 'Follow'}
      </button>
      {note && <span role="status" className="text-xs text-gray-400">{note}</span>}
    </div>
  );
}
