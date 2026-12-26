import { useEffect, useState } from 'react';
import { api, type AwayDigest } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import ProvenanceBadge from './ProvenanceBadge';

interface Props {
  worldId: string;
  /** Promoters see their shows; wrestlers see their matches. */
  kind: 'promoter' | 'wrestler';
}

const HEADINGS: Record<keyof AwayDigest['sections'], { promoter: string; wrestler: string }> = {
  results: { promoter: 'Your shows', wrestler: 'Your matches' },
  done_for_you: { promoter: 'Done for you', wrestler: 'Done for you' },
  waiting: { promoter: 'Waiting on you', wrestler: 'Waiting on you' },
  lost: { promoter: 'What you lost', wrestler: 'What you lost' },
  rivals: { promoter: 'Rivals in public', wrestler: 'Around the business' },
};

/** What changed while you were away: shown once on return, until you say you've got it. */
export default function AwayDigestPanel({ worldId, kind }: Props) {
  const [digest, setDigest] = useState<AwayDigest | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    let live = true;
    api.getAwayDigest(worldId)
      .then(d => { if (live) setDigest(d); })
      .catch(() => {});
    return () => { live = false; };
  }, [worldId]);

  if (!digest?.days_away || !digest.sections) return null;

  const gotIt = async () => {
    try {
      await api.markDigestSeen(worldId);
      setDigest(null);
    } catch (err) {
      setError(getErrorMessage(err));
    }
  };

  const sections = (Object.keys(HEADINGS) as (keyof AwayDigest['sections'])[])
    .filter(key => digest.sections[key]?.lines?.length);

  return (
    <div className="max-w-7xl mx-auto px-4 sm:px-6 mt-4">
      <section aria-label="While you were away" className="rounded border border-amber-800 bg-amber-950/30 p-4 text-sm">
        <div className="flex flex-wrap items-start justify-between gap-2">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="font-semibold text-amber-300">While you were away</h2>
              <ProvenanceBadge writtenByAi={digest.written_by_ai} />
            </div>
            <p className="text-xs text-gray-400">{digest.since_date} to {digest.until_date}</p>
          </div>
          <button type="button" onClick={gotIt} className="rounded bg-amber-700 px-3 py-1 text-white hover:bg-amber-600">
            Got it
          </button>
        </div>
        <p className="mt-2 text-gray-200">{digest.opener}</p>
        {sections.map(key => (
          <div key={key} className="mt-3">
            <h3 className="text-xs uppercase tracking-wide text-gray-400">{HEADINGS[key][kind]}</h3>
            <ul className="mt-1 list-disc pl-5 text-gray-300">
              {digest.sections[key]!.lines.map(line => <li key={line}>{line}</li>)}
            </ul>
            {(digest.sections[key]!.more ?? 0) > 0 && (
              <p className="pl-5 text-xs text-gray-500">and {digest.sections[key]!.more} more</p>
            )}
          </div>
        ))}
        {error && <p role="alert" className="mt-2 text-red-400">{error}</p>}
      </section>
    </div>
  );
}
