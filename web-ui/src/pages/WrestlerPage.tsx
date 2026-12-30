import { useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { build } from '../utils/build';
import { api, type WrestlerPageRecord } from '../api/client';
import CareerSoFar from '../components/CareerSoFar';
import VoiceBackstoryDrawer from '../components/VoiceBackstoryDrawer';
import WrestlerLink from '../components/WrestlerLink';
import Face from '../components/Face';
import MovesetPanel from '../components/MovesetPanel';
import FollowButton from '../components/FollowButton';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { useGame } from '../context/GameContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';

const STREAK_WORD = { win: 'won', loss: 'lost', draw: 'drew' } as const;

function streakText(record: WrestlerPageRecord): string | null {
  const { kind, count } = record.current_streak;
  if (!kind || count === 0) return null;
  return `${STREAK_WORD[kind]} the last ${count === 1 ? 'match' : `${count} matches`}`;
}

/** One wrestler's page: record and streaks, titles, best matches, rivals and allies. */
export default function WrestlerPage() {
  const { wrestlerId } = useParams<{ wrestlerId: string }>();
  const { playerType, wrestlerId: myWrestlerId, federationId } = useGame();
  const [searchParams] = useSearchParams();
  const back = backTarget(playerType, searchParams.get('watch'));
  const [voiceDrawerOpen, setVoiceDrawerOpen] = useState(false);
  const { data: page, error, isLoading } = useQuery({
    queryKey: ['wrestler-page', wrestlerId],
    queryFn: ({ signal }) => api.getWrestlerPage(wrestlerId!, signal),
    enabled: !!wrestlerId,
  });
  useDocumentTitle(page?.name, 'Wrestler');

  if (isLoading) return <PageShell mainClassName="p-6 text-gray-400">Loading the wrestler…</PageShell>;
  if (error || !page) {
    return (
      <PageShell mainClassName="p-6">
        <p role="alert" className="text-red-400 text-sm">{error ? getErrorMessage(error) : 'Wrestler not found.'}</p>
      </PageShell>
    );
  }

  const canEditCreative =
    (!!myWrestlerId && myWrestlerId === page.wrestler_id)
    || (playerType === 'promoter' && !!federationId && !!page.federation_id && page.federation_id === federationId);

  const r = page.record;
  const streak = streakText(r);
  return (
    <PageShell>
      <div className="max-w-3xl mx-auto px-4 py-6 sm:px-6 space-y-5">
        <div className="flex justify-between text-sm">
          <Link to={back.to} className="text-gray-400 hover:text-gray-200">{back.label}</Link>
          <Link to="/records" className="text-gray-400 hover:text-gray-200">Record book</Link>
        </div>
        <header>
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-3">
              {page.portrait && <Face who={page.portrait} size={80} />}
              <h1 className="text-2xl font-bold text-amber-400">{page.name}</h1>
            </div>
            <div className="flex flex-wrap items-center gap-2">
              <FollowButton wrestlerId={page.wrestler_id} />
              {canEditCreative && (
                <button
                  type="button"
                  onClick={() => setVoiceDrawerOpen(true)}
                  className="px-3 py-1.5 text-xs font-semibold uppercase tracking-wide border border-gray-700 bg-panel text-gray-200 hover:border-amber-500 rounded transition"
                >
                  Edit Voice &amp; Backstory
                </button>
              )}
            </div>
          </div>
          <p className="text-sm text-gray-400">
            {[page.alignment, page.federation ?? 'free agent', page.hometown, build(page.height_cm, page.weight_kg), `popularity ${page.popularity}`]
              .filter(Boolean).join(' · ')}
            {page.is_injured && ' · injured'}
            {page.is_hall_of_famer && ' · Hall of Fame'}
          </p>
          {page.second_career && (
            <p className="text-sm text-gray-300">Now {page.second_career.job} at {page.second_career.federation}, since {page.second_career.since}</p>
          )}
          {page.adopted_home && (
            <p className="text-sm text-gray-300">Adopted by the {page.adopted_home.region} crowd since {page.adopted_home.since}</p>
          )}
          {page.finisher && <p className="text-sm text-gray-300 mt-1">Finisher: {page.finisher}</p>}
          {page.signatures && page.signatures.length > 0 && (
            <p className="text-sm text-gray-400" data-testid="signature-moves">Signature moves: {page.signatures.join(', ')}</p>
          )}
          {page.market_value && (
            <p className="text-sm text-gray-400" data-testid="market-value">
              Market value {page.market_value.index}/100 ({page.market_value.band})
            </p>
          )}
          {page.promo_craft && (
            <p className="text-sm text-gray-400" data-testid="promo-craft">
              Charisma {page.promo_craft.charisma}
              {page.promo_craft.needed === null
                ? ' (as good as talking alone can make it)'
                : ` · promo craft ${page.promo_craft.points}/${page.promo_craft.needed} to the next point`}
            </p>
          )}
        </header>

        <MovesetPanel wrestlerId={page.wrestler_id} />

        <section aria-label="Record">
          <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Record</h2>
          {r.matches === 0 ? (
            <p className="text-sm text-gray-500">No matches yet.</p>
          ) : (
            <p className="text-sm text-gray-200">
              {r.wins}-{r.losses}{r.draws ? `-${r.draws}` : ''} in {r.matches} matches
              {r.avg_rating != null && `, averaging ${r.avg_rating.toFixed(2)} stars`}.
              {streak && ` They ${streak}.`}
              {r.longest_win_streak > 1 && ` Longest win streak: ${r.longest_win_streak}.`}
            </p>
          )}
        </section>

        {page.titles.length > 0 && (
          <section aria-label="Titles">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Titles</h2>
            <ul className="space-y-1 text-sm">
              {page.titles.map((t, i) => (
                <li key={`${t.championship_id}-${t.reign_start}-${i}`} className="flex justify-between gap-2">
                  <Link to={`/titles/${t.championship_id}`} className={t.current ? 'text-amber-300 hover:underline' : 'text-gray-200 hover:underline'}>
                    {t.title}
                  </Link>
                  <span className="text-xs text-gray-400">
                    {t.reign_start} to {t.reign_end ?? 'now'}{t.days != null ? ` · ${t.days} days` : ''} · {t.defenses} defenses
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {page.best_matches.length > 0 && (
          <section aria-label="Best matches">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Best matches</h2>
            <ol className="space-y-1 text-sm">
              {page.best_matches.map(m => (
                <li key={m.match_id} className="flex justify-between gap-2">
                  <span className="text-gray-200">
                    {m.result === 'win' ? 'Beat' : m.result === 'loss' ? 'Lost to' : 'Drew with'} {m.opponents.join(' & ') || 'Unknown'}
                  </span>
                  <span className="text-xs text-gray-400">
                    {m.rating.toFixed(2)} stars{m.show ? ` · ${m.show}` : ''}{m.date ? ` · ${m.date}` : ''}
                  </span>
                </li>
              ))}
            </ol>
          </section>
        )}

        {page.rivals.length > 0 && (
          <section aria-label="Rivals">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Rivals</h2>
            <ul className="space-y-1 text-sm">
              {page.rivals.map(rv => (
                <li key={rv.wrestler_id} className="flex justify-between gap-2">
                  <WrestlerLink id={rv.wrestler_id} name={rv.wrestler} className="text-gray-200" />
                  <span className="text-xs text-gray-400">
                    {rv.record.wins}-{rv.record.losses}{rv.record.draws ? `-${rv.record.draws}` : ''} · rivalry {rv.rivalry_heat}
                  </span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {page.allies.length > 0 && (
          <section aria-label="Allies">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Allies</h2>
            <ul className="space-y-1 text-sm">
              {page.allies.map(a => (
                <li key={a.wrestler_id}>
                  <WrestlerLink id={a.wrestler_id} name={a.wrestler} className="text-gray-200" />
                  <span className="text-xs text-gray-400"> · {a.kind === 'tag_partners' ? 'tag partner' : 'ally'}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {page.storylines.length > 0 && (
          <section aria-label="Storylines">
            <h2 className="heading-display text-sm font-semibold text-gray-300 mb-1">Storylines</h2>
            <ul className="space-y-1 text-sm">
              {page.storylines.map(s => (
                <li key={s.storyline_id} className="text-gray-200">
                  <Link to={`/feuds/${s.storyline_id}`} className="hover:text-amber-300 underline-offset-2 hover:underline">
                    {s.name}
                  </Link>{s.against.length ? ` with ${s.against.join(' & ')}` : ''}
                  <span className="text-xs text-gray-400"> · {s.status}</span>
                </li>
              ))}
            </ul>
          </section>
        )}

        {canEditCreative && (
          <CareerSoFar wrestlerId={page.wrestler_id} editable />
        )}
      </div>
      {canEditCreative && (
        <VoiceBackstoryDrawer
          wrestlerId={page.wrestler_id}
          wrestlerName={page.name}
          open={voiceDrawerOpen}
          onClose={() => setVoiceDrawerOpen(false)}
        />
      )}
    </PageShell>
  );
}
