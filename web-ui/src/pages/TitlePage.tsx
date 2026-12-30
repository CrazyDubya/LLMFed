import { Link, useParams, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { useGame } from '../context/GameContext';
import WrestlerLink from '../components/WrestlerLink';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

/** A title's lineage: every reign, the longest, and who held it most. */
export default function TitlePage() {
  const { championshipId } = useParams<{ championshipId: string }>();
  const [searchParams] = useSearchParams();
  const back = backTarget(useGame().playerType, searchParams.get('watch'));
  const { data: title, error, isLoading } = useQuery({
    queryKey: ['title-page', championshipId],
    queryFn: ({ signal }) => api.getTitlePage(championshipId!, signal),
    enabled: !!championshipId,
  });
  useDocumentTitle(title?.name, 'Championship');

  if (isLoading) return <PageShell mainClassName="p-6 text-gray-400">Loading the title…</PageShell>;
  if (error || !title) {
    return (
      <PageShell mainClassName="p-6">
        <p role="alert" className="text-red-400 text-sm">{error ? getErrorMessage(error) : 'Title not found.'}</p>
      </PageShell>
    );
  }

  return (
    <PageShell>
      <div className="max-w-3xl mx-auto px-4 py-6 sm:px-6 space-y-4">
        <Link to={back.to} className="text-sm text-gray-400 hover:text-gray-200">{back.label}</Link>
        <header>
          <h1 className="text-2xl font-bold text-amber-400">{title.name}</h1>
          <p className="text-sm text-gray-400">
            {title.federation}{title.prestige != null ? ` · prestige ${title.prestige}` : ''}
            {!title.is_active && ' · retired'}
          </p>
          <p className="text-sm text-gray-200 mt-1">
            {title.current_holder ? <>Champion: <span className="text-amber-300">{title.current_holder}</span></> : 'Vacant'}
          </p>
        </header>
        {(title.longest_reign || title.most_reigns) && (
          <ul className="text-sm text-gray-300 space-y-0.5">
            {title.longest_reign && <li>Longest reign: {title.longest_reign.wrestler}, {title.longest_reign.days} days</li>}
            {title.most_reigns && <li>Most reigns: {title.most_reigns.wrestler}, {title.most_reigns.count}</li>}
          </ul>
        )}
        {title.reigns.length === 0 ? (
          <p className="text-sm text-gray-500">No reigns on record yet.</p>
        ) : (
          <ol className="space-y-1" aria-label="Reigns, newest first">
            {title.reigns.map((r, i) => (
              <li key={`${r.wrestler_id}-${r.reign_start}-${i}`}
                className="flex justify-between gap-2 border-b border-gray-800 py-1 text-sm">
                <WrestlerLink id={r.wrestler_id} name={r.wrestler} className={r.current ? 'text-amber-300' : 'text-gray-200'} />
                <span className="text-gray-400 text-xs">
                  {r.reign_start} to {r.reign_end ?? 'now'}
                  {r.days != null ? ` · ${r.days} days` : ''} · {r.defenses} defenses
                </span>
              </li>
            ))}
          </ol>
        )}
      </div>
    </PageShell>
  );
}
