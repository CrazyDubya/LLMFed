import { Fragment, useRef, useState } from 'react';
import { Link, useParams, useSearchParams } from 'react-router';
import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import EventPoster from '../components/EventPoster';
import WrestlerLink from '../components/WrestlerLink';
import Face from '../components/Face';
import MomentCards from '../components/MomentCards';
import {
  CrowdReactionBadge,
  HypePackagesSection,
  MatchStoryNotes,
  PostShowStorytelling,
  SegmentChantMeter,
} from '../components/ShowStorytelling';
import { savePicture } from '../utils/poster';
import { getErrorMessage } from '../utils/errors';
import { backTarget } from '../utils/backTarget';
import { saveText } from '../utils/download';
import { useGame } from '../context/GameContext';
import { useDocumentTitle } from '../hooks/useDocumentTitle';
import { PageShell } from '../components/ui';
import { Button } from '../components/ui';

function slug(name: string): string {
  return name.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '') || 'show';
}

/** One show to share: its poster, the results once it has run, and any title changes. */
export default function ShowPage() {
  const { showId } = useParams<{ showId: string }>();
  const [searchParams] = useSearchParams();
  const posterRef = useRef<SVGSVGElement>(null);
  const back = backTarget(useGame().playerType, searchParams.get('watch'));
  const [note, setNote] = useState('');
  const { data: page, error, isLoading } = useQuery({
    queryKey: ['show-page', showId],
    queryFn: ({ signal }) => api.getShowPage(showId!, signal),
    enabled: !!showId,
  });
  useDocumentTitle(page?.name, 'Show Poster');

  const copyLink = async () => {
    try {
      await navigator.clipboard.writeText(window.location.href);
      setNote('Link copied. Anyone signed in to LLMFed can open it.');
    } catch {
      setNote('Copying is blocked here. The address bar has the link.');
    }
  };

  const download = async () => {
    if (!posterRef.current || !page) return;
    try {
      await savePicture(posterRef.current, `${slug(page.name)}-poster.png`);
    } catch (err) {
      setNote(getErrorMessage(err));
    }
  };

  const saveSheet = async () => {
    if (!page) return;
    try {
      const text = await api.getResultsSheet(page.show_id);
      saveText(text, `${slug(page.name)}-${page.status === 'completed' ? 'results' : 'card'}.txt`, 'text/plain');
    } catch (err) {
      setNote(getErrorMessage(err));
    }
  };

  if (isLoading) return <PageShell mainClassName="p-6 text-gray-400">Loading the show…</PageShell>;
  if (error || !page) {
    return (
      <PageShell mainClassName="p-6">
        <p role="alert" className="text-red-400 text-sm">{error ? getErrorMessage(error) : 'Show not found.'}</p>
      </PageShell>
    );
  }

  const played = page.status === 'completed';
  return (
    <PageShell>
      <div className="max-w-4xl mx-auto px-4 py-6 sm:px-6 grid gap-6 md:grid-cols-2">
        <div className="space-y-3">
          <EventPoster ref={posterRef} poster={page.poster} />
          <div className="flex flex-wrap gap-2">
            <Button variant="primary" onClick={download}>
              Download poster
            </Button>
            <button type="button" onClick={copyLink}
              className="px-3 py-2 rounded border border-gray-700 text-gray-200 text-sm hover:border-gray-500">
              Copy link
            </button>
            <button type="button" onClick={saveSheet}
              className="px-3 py-2 rounded border border-gray-700 text-gray-200 text-sm hover:border-gray-500">
              {page.status === 'completed' ? 'Results as text' : 'Card as text'}
            </button>
          </div>
          {note && <p className="text-xs text-gray-400" role="status">{note}</p>}
        </div>

        <div className="space-y-4">
          <header>
            <h1 className="text-2xl font-bold text-amber-400">{page.name}</h1>
            <p className="text-sm text-gray-400">
              {page.federation} · {page.game_date}{page.venue ? ` · ${page.venue}` : ''}
            </p>
            {played && (
              <p className="text-sm text-amber-300 mt-1">
                {page.overall_rating?.toFixed(1)} stars · {page.attendance?.toLocaleString()} fans
              </p>
            )}
            {page.status === 'canceled' && <p className="text-sm text-gray-400 mt-1">This show was called off.</p>}
            {page.status === 'upcoming' && <p className="text-sm text-gray-400 mt-1">Coming up. Results appear once it runs.</p>}
          </header>

          {page.star_of_the_night && (
            <p className="text-sm text-gray-200">
              Star of the night:{' '}
              {page.star_of_the_night.names.map((name, i) => {
                const wid = page.star_of_the_night?.wrestler_ids?.[i];
                return (
                  <Fragment key={wid ?? `${name}-${i}`}>
                    {i > 0 && ' & '}
                    {wid ? (
                      <WrestlerLink id={wid} name={name} className="text-amber-300" />
                    ) : (
                      <span className="text-amber-300">{name}</span>
                    )}
                  </Fragment>
                );
              })}
              {' '}({page.star_of_the_night.rating.toFixed(1)} stars)
            </p>
          )}

          {page.title_changes.length > 0 && (
            <ul className="text-sm space-y-1">
              {page.title_changes.map(t => (
                <li key={t.championship_id} className="text-gray-200">
                  New champion:{' '}
                  {t.new_champion_id ? (
                    <WrestlerLink id={t.new_champion_id} name={t.new_champion} className="text-amber-300" />
                  ) : (
                    <span className="text-amber-300">{t.new_champion}</span>
                  )},{' '}
                  <Link to={`/titles/${t.championship_id}`} className="underline hover:text-white">{t.championship}</Link>
                </li>
              ))}
            </ul>
          )}

          <HypePackagesSection packages={page.hype} />

          <ol className="space-y-2">
            {page.segments.map(s => (
              <li key={s.segment_id} className="border border-gray-800 rounded p-2">
                {s.faces && s.faces.length > 0 && (
                  <div className="flex flex-wrap gap-1 mb-1">{s.faces.map(f => <Face key={f.seed} who={f} size={36} />)}</div>
                )}
                <div className="flex justify-between gap-2 text-sm">
                  <span className="text-gray-200">{s.title}</span>
                  <div className="flex items-center gap-2 shrink-0">
                    {played && <CrowdReactionBadge reaction={s.crowd_reaction} className="text-xs" />}
                    {played && s.rating != null && <span className="text-amber-300">{s.rating.toFixed(1)}★</span>}
                  </div>
                </div>
                {s.championship_id && s.championship && (
                  <Link to={`/titles/${s.championship_id}`} className="text-xs text-gray-400 underline hover:text-gray-200">
                    {s.championship}
                  </Link>
                )}
                {s.stakes && <p className="text-xs text-red-300" data-testid="segment-stakes">On the line: {s.stakes}</p>}
                {played && s.winners && s.winners.length > 0 && (
                  <p className="text-xs text-gray-300">
                    {s.winners.map((name, i) => {
                      const wid = s.winner_ids?.[i];
                      return (
                        <Fragment key={wid ?? `${name}-${i}`}>
                          {i > 0 && ' & '}
                          {wid ? <WrestlerLink id={wid} name={name} /> : name}
                        </Fragment>
                      );
                    })}
                    {' '}won.{s.finish ? ` ${s.finish}` : ''}
                  </p>
                )}
                {played && s.stakes_result && <p className="text-xs text-gray-200">{s.stakes_result}</p>}
                {played && s.controversy && (
                  <p className="text-xs text-amber-300" data-testid="segment-controversy">Controversial: {s.controversy}</p>
                )}
                {played && (
                  <>
                    <MatchStoryNotes story={s.story} order={s.order} compact />
                    <SegmentChantMeter chant={s.chant} />
                  </>
                )}
              </li>
            ))}
          </ol>
          {played && (
            <PostShowStorytelling
              quarterHours={page.quarter_hours}
              houseReport={page.house_report}
            />
          )}
          {page.moments && page.moments.length > 0 && (
            <MomentCards moments={page.moments} show={page.name} federation={page.federation_short ?? page.federation} date={page.game_date} />
          )}
          <Link to={`/show/${page.show_id}`} className="text-sm text-gray-400 hover:text-gray-200">Full show with replays</Link>
          <Link to={back.to} className="block text-sm text-gray-400 hover:text-gray-200">{back.label}</Link>
        </div>
      </div>
    </PageShell>
  );
}
