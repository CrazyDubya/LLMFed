import { useEffect, useState } from 'react';
import { api, type EraHandover, type EraPage, type EraRunView } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { showYear } from '../utils/years';
import { optionLine } from './FranchiseRecord';

const button = 'rounded border border-gray-700 px-3 py-1 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';
const chosen = 'rounded border border-amber-500 bg-amber-900 px-3 py-1 text-xs font-semibold text-amber-100';
const n = (value: number) => value.toLocaleString('en-US');
const VIEWS = [['now', 'The houses'], ['season', 'Seasons'], ['generation', 'Generations'], ['era', 'Eras'], ['laws', 'Laws and records'], ['legends', 'Legends'],
  ['wishes', 'Wishes'], ['trouble', 'Trouble']] as const;
type View = (typeof VIEWS)[number][0];

function Handover({ h }: { h: EraHandover }) {
  return (
    <details>
      <summary className="cursor-pointer text-gray-100">{showYear(h.year)}: {h.house_name} passes from {h.from} to {h.to}</summary>
      <div className="mt-1 space-y-1 pl-4 text-xs text-gray-300">
        {h.will?.words && <p>"{h.will.words}"</p>}
        {!!h.will?.terms.length && <p>The will asks: {h.will.terms.map(t => t.say).join(' ')}</p>}
        {!!h.will?.cut.length && <p>Left out: {h.will.cut.join(', ')}.</p>}
        {h.steps.map(s => <p key={s}>{s}</p>)}
      </div>
    </details>
  );
}

function Page({ page }: { page: EraPage }) {
  if (page.kind === 'undo') return <li className="py-2">{showYear(page.year)}: {page.law} was struck from history. {page.why} The world went back and tried again without it.</li>;
  if (page.kind === 'mended') return <li className="py-2">{showYear(page.year)}: {page.what}</li>;
  if (page.kind === 'era') {
    return (
      <li className="py-2">
        <p className="text-gray-100">{page.name}, {showYear(page.from ?? page.year)} to {showYear(page.to ?? page.year)}</p>
        {page.ended_by && (
          <p className="text-xs text-gray-400">
            Ended when the houses {page.ended_by.act === 'refound' ? 'tore up' : page.ended_by.act === 'strike' ? 'struck down' : page.ended_by.act === 'extend' ? 'went further with' : 'made'} {page.ended_by.name}.
            {' '}{page.ended_by.why} {page.ended_by.by} led it, with {Math.round(page.ended_by.share * 100)}% behind it.
          </p>
        )}
      </li>
    );
  }
  return (
    <li className="py-2">
      <details>
        <summary className="cursor-pointer text-gray-100">
          {showYear(page.year)}{page.to ? ` to ${showYear(page.to)}` : ''}: {page.news?.[0]?.text ?? (page.on_top ? `${page.on_top} on top.` : 'A quiet year.')}
        </summary>
        <div className="mt-2 grid gap-4 text-xs text-gray-300 md:grid-cols-2">
          <div className="space-y-2">
            <ul className="list-disc pl-4">{page.news?.map((x, i) => <li key={`${i}-${x.text}`}>{x.year ? `${showYear(x.year)}: ` : ''}{x.text}</li>)}</ul>
            {page.handovers?.map(h => <Handover key={`${h.house}-${h.year}-${h.to}`} h={h} />)}
          </div>
          <div className="space-y-2">
            <ol className="list-decimal pl-4" aria-label="How the houses stood">
              {page.standings?.map(h => <li key={h.id}>{h.name}, {h.owner}: prestige {h.prestige}, {h.rating.toFixed(1)} stars{h.cash == null ? '' : `, $${n(h.cash)} thousand`}</li>)}
            </ol>
            {!!page.decisions?.length && (
              <div>
                <p className="text-gray-400">Your house's calls</p>
                <ul className="space-y-1">
                  {page.decisions.map((d, i) => (
                    <li key={`${i}-${d.pick}`}>
                      <span className="text-gray-100">{d.year ? `${showYear(d.year)}: ` : ''}{d.pick}.</span> {d.why}
                      {d.options.length > 1 && <details><summary className="cursor-pointer text-gray-500">What it weighed</summary><ul className="list-disc pl-4">{d.options.map(o => <li key={o.key}>{optionLine(o)}</li>)}</ul></details>}
                    </li>
                  ))}
                </ul>
              </div>
            )}
          </div>
        </div>
      </details>
    </li>
  );
}

const EMPTY: Record<string, string> = {
  trouble: 'Nothing has broken.',
  generation: 'The last 1,000 seasons are kept year by year, under Seasons. Older ones are kept here, a generation to a page.',
  era: 'Still in its first era. A new one begins when the houses change the rules.',
};

function Pages({ worldId, run, kind }: { worldId: string; run: EraRunView; kind: string }) {
  const [pages, setPages] = useState<EraPage[] | null>(null);
  const [before, setBefore] = useState<number | null>(null);
  const [error, setError] = useState('');

  useEffect(() => {
    const controller = new AbortController();
    api.getEraPages(worldId, run.id, kind, undefined, controller.signal)
      .then(res => { if (!controller.signal.aborted) { setPages(res.pages); setBefore(res.before); } })
      .catch(e => { if (!controller.signal.aborted) setError(getErrorMessage(e)); });
    return () => controller.abort();
  }, [worldId, run.id, run.year, kind]);

  if (error) return <p role="alert" className="text-red-400">{error}</p>;
  if (!pages) return <p className="text-gray-500">Turning the pages…</p>;
  if (!pages.length) return <p className="text-gray-500">{EMPTY[kind] ?? 'Nothing written here yet.'}</p>;
  return (
    <>
      <ul className="divide-y divide-gray-800">{pages.map((p, i) => <Page key={`${p.kind}-${p.year}-${i}`} page={p} />)}</ul>
      {before != null && (
        <button type="button" className={button} onClick={async () => {
          try {
            const more = await api.getEraPages(worldId, run.id, kind, before);
            setPages([...pages, ...more.pages]);
            setBefore(more.before);
          } catch (e) {
            setError(getErrorMessage(e));
          }
        }}>Further back</button>
      )}
    </>
  );
}

function Wishes({ wishes }: { wishes: EraRunView['wishes'] }) {
  const [copied, setCopied] = useState('');
  const [byHand, setByHand] = useState('');
  const copy = async (w: EraRunView['wishes'][number]) => {
    try {
      await navigator.clipboard.writeText(w.request);
      setCopied(w.title);
    } catch {
      setByHand(w.title); // No clipboard (an old browser, or not allowed): show the words to copy by hand.
    }
  };
  if (!wishes.length) return <p className="text-gray-500">This world hasn't asked for anything its own rules can't give it.</p>;
  return (
    <>
      <p className="text-xs text-gray-400">Things this world keeps needing that the game doesn't have. A world can't change the game itself. Copy one out to have it built as a draft.</p>
      <ul className="divide-y divide-gray-800">
        {wishes.map(w => (
          <li key={w.title} className="space-y-1 py-2">
            <p className="text-gray-100">{w.title}{w.times > 1 ? `, asked ${n(w.times)} times` : ''}</p>
            <p className="text-xs text-gray-300">{w.why} {w.could}</p>
            <ul className="list-disc pl-4 text-xs text-gray-400" aria-label={`What they tried for ${w.title}`}>
              {w.tried.map(t => <li key={`${t.year}-${t.did}`}>{showYear(t.year)}: {t.did}</li>)}
            </ul>
            <button type="button" className={button} onClick={() => copy(w)}>{copied === w.title ? 'Copied' : 'Copy as a request'}</button>
            {byHand === w.title && <pre className="whitespace-pre-wrap break-words text-xs text-gray-300">{w.request}</pre>}
          </li>
        ))}
      </ul>
    </>
  );
}

/** Everything a long run left behind, from last season to its first era. */
export default function EraHistory({ worldId, run }: { worldId: string; run: EraRunView }) {
  const [view, setView] = useState<View>('now');
  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3 text-sm text-gray-200" aria-labelledby="history-heading">
      <h3 id="history-heading" className="font-semibold text-amber-300">Its history</h3>
      <div className="flex flex-wrap gap-2" role="group" aria-label="What to read">
        {VIEWS.map(([key, label]) => (
          <button key={key} type="button" aria-pressed={view === key} className={view === key ? chosen : button} onClick={() => setView(key)}>{label}</button>
        ))}
      </div>
      {view === 'now' && (
        <ul className="divide-y divide-gray-800">
          {run.houses.map(h => (
            <li key={h.id} className="py-2">
              <p className="text-gray-100">{h.name}{h.mine ? ' (yours)' : h.seat ? ` (${h.seat})` : ''}{h.fallen ? `, closed since ${showYear(h.fallen)}` : ''}</p>
              <p className="text-xs text-gray-400">
                {h.owner} runs it{h.regent ? `, with ${h.regent} in charge for now` : ''}, generation {h.generation}. A house of {h.style} since {showYear(h.founded)}. Prestige {h.prestige}.
                {h.titles.map(t => ` ${t.name}: ${t.holder ?? 'vacant'}, champion number ${t.lineage}.`).join('')}
                {h.customs.length ? ` "${h.customs[0]}"` : ''}
              </p>
            </li>
          ))}
        </ul>
      )}
      {view === 'laws' && (
        <div className="grid gap-4 text-xs text-gray-300 md:grid-cols-2">
          <div className="space-y-2">
            <p className="text-gray-100">{run.era.name}, since {showYear(run.era.began)}</p>
            <ul className="space-y-1">
              {run.era.rules.map(r => (
                <li key={r.key}>
                  <label className="flex items-center gap-2">
                    <meter className="w-24 shrink-0" min={r.low} max={r.high} value={r.value} aria-label={r.means} /> {r.means}{r.value === r.first ? '' : r.value > r.first ? ', more than at the start' : ', less than at the start'}
                  </label>
                </li>
              ))}
            </ul>
            <ul className="list-disc pl-4">{run.era.laws.map(l => <li key={`${l.name}-${l.year}`}>{l.name}, {showYear(l.year)}. {l.why} {l.by} led it.</li>)}</ul>
          </div>
          <div className="space-y-2">
            <ul className="list-disc pl-4">
              {Object.entries(run.records).map(([key, r]) => <li key={key}>{r.rating ? `Best match, ${r.rating} stars: ${r.what} for ${r.house}` : `${r.who}: ${n(r.value ?? 0)} ${r.what}`}, {showYear(r.year)}</li>)}
            </ul>
            {run.books.filter(b => b.count > 0).slice(0, 12).map(b => (
              <p key={b.name}>{b.name}, kept since {showYear(b.began)}: {n(b.count)} entries. Last: {b.last.at(-1)?.who ?? b.last.at(-1)?.house}, {showYear(b.last.at(-1)?.year ?? b.began)}.</p>
            ))}
          </div>
        </div>
      )}
      {view === 'legends' && (run.legends.length === 0 ? <p className="text-gray-500">Nobody yet.</p> : (
        <ul className="divide-y divide-gray-800">
          {run.legends.map(l => (
            <li key={l.id} className="py-2">
              <p className="text-gray-100">{l.tale}</p>
              <p className="text-xs text-gray-400">What happened: {l.name} wrestled from {showYear(l.true.debut)} to {showYear(l.true.retired)}, last for {l.true.house}, and won {l.true.reigns} titles.</p>
            </li>
          ))}
        </ul>
      ))}
      {view === 'wishes' && <Wishes wishes={run.wishes} />}
      {(view === 'season' || view === 'generation' || view === 'era' || view === 'trouble') && <Pages key={view} worldId={worldId} run={run} kind={view} />}
    </section>
  );
}
