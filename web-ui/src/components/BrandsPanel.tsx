import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import { api, type BrandPlan, type BrandsView, type BrandWrestler } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { DAY_NAMES, isBrandsView } from '../utils/brands';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

interface BrandsPanelProps {
  worldId: string;
  /** Changes when the day moves on, so the brands are read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-0.5 rounded border border-gray-700 text-[11px] text-gray-200 hover:border-amber-500 disabled:opacity-40';
const field = 'bg-surface border border-gray-700 rounded px-1 py-0.5 text-[11px] text-gray-200';

const STARTER: BrandPlan[] = [
  { name: 'Red', show_name: 'Monday Night', show_day: 0 },
  { name: 'Blue', show_name: 'Friday Night', show_day: 4 },
];

/** Split your roster into brands with their own weekly shows, and run the yearly draft. */
export default function BrandsPanel({ worldId, dayKey }: BrandsPanelProps) {
  const queryClient = useQueryClient();
  const [plan, setPlan] = useState<BrandPlan[]>(STARTER);
  const [tradeFrom, setTradeFrom] = useState('');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const queryKey = ['brands', worldId, dayKey ?? null] as const;
  const { data: view = null } = useQuery({
    queryKey,
    queryFn: async ({ signal }) => {
      const data = await api.getBrands(worldId, signal);
      return isBrandsView(data) ? data : null;
    },
    ...DAY_QUERY_OPTIONS,
  });

  if (!view) return null;

  const act = async (fn: () => Promise<BrandsView>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      const data = await fn();
      if (isBrandsView(data)) queryClient.setQueryData<BrandsView | null>(queryKey, data);
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const week = view.draft_week;
  const setRow = (i: number, change: Partial<BrandPlan>) =>
    setPlan(rows => rows.map((row, j) => (j === i ? { ...row, ...change } : row)));

  const wrestlerRow = (w: BrandWrestler, brandId: string | null) => (
    <li key={w.id} className="flex items-center justify-between gap-2 text-xs">
      <span className="text-gray-200">
        {w.name}
        {w.is_champion && <span className="text-amber-300"> · champion</span>}
        {w.protected && <span className="text-green-400"> · protected</span>}
      </span>
      <span className="flex gap-1 items-center">
        {(week || !brandId) && (
          <select aria-label={`Brand for ${w.name}`} className={field} disabled={busy} value={brandId ?? ''}
            onChange={e => e.target.value && act(() => api.assignBrand(worldId, w.id, e.target.value))}>
            {!brandId && <option value="">Pick a brand</option>}
            {view.brands.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
          </select>
        )}
        {week && brandId && (
          <>
            <button type="button" className={button} disabled={busy}
              onClick={() => act(() => api.protectBrandWrestler(worldId, w.id, !w.protected))}>
              {w.protected ? 'Unprotect' : 'Protect'}
            </button>
            {tradeFrom === '' && (
              <button type="button" className={button} disabled={busy} onClick={() => setTradeFrom(w.id)}>Trade</button>
            )}
            {tradeFrom === w.id && (
              <button type="button" className={button} onClick={() => setTradeFrom('')}>Cancel trade</button>
            )}
            {tradeFrom !== '' && tradeFrom !== w.id && (
              <button type="button" className={button} disabled={busy}
                onClick={() => act(async () => {
                  const data = await api.tradeBrandWrestlers(worldId, tradeFrom, w.id);
                  setTradeFrom('');
                  return data;
                })}>Swap</button>
            )}
          </>
        )}
      </span>
    </li>
  );

  return (
    <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="brands-heading">
      <div>
        <SectionHeading as="h2" variant="panel" id="brands-heading" className="text-sm font-semibold text-amber-300">Brands</SectionHeading>
        <p className="text-xs text-gray-500">
          {view.split
            ? `Draft week opens ${view.next_draft_week}; the draft is ${view.draft_day}.`
            : 'Run two or three weekly shows, each with its own roster, and reshuffle them in a yearly draft.'}
        </p>
      </div>
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      {!view.split && (
        <div className="space-y-2">
          {!view.can_split && (
            <p className="text-xs text-gray-400">
              A split needs at least {view.min_per_brand * 2} signed wrestlers. You have {view.roster_size}.
            </p>
          )}
          {view.can_split && (
            <>
              {plan.map((row, i) => (
                <div key={i} className="flex flex-wrap gap-2 items-center">
                  <input aria-label={`Brand ${i + 1} name`} className={field} value={row.name} maxLength={40}
                    onChange={e => setRow(i, { name: e.target.value })} />
                  <input aria-label={`Brand ${i + 1} show`} className={field} value={row.show_name} maxLength={60}
                    onChange={e => setRow(i, { show_name: e.target.value })} />
                  <select aria-label={`Brand ${i + 1} day`} className={field} value={row.show_day}
                    onChange={e => setRow(i, { show_day: Number(e.target.value) })}>
                    {DAY_NAMES.map((d, n) => <option key={d} value={n}>{d}</option>)}
                  </select>
                </div>
              ))}
              <div className="flex gap-2">
                {plan.length < view.max_brands && view.roster_size >= view.min_per_brand * (plan.length + 1) && (
                  <button type="button" className={button}
                    onClick={() => setPlan(rows => [...rows, { name: 'Gold', show_name: 'Saturday Night', show_day: 5 }])}>
                    Add a third brand
                  </button>
                )}
                {plan.length > 2 && (
                  <button type="button" className={button} onClick={() => setPlan(rows => rows.slice(0, 2))}>
                    Back to two
                  </button>
                )}
                <button type="button" className={button} disabled={busy}
                  onClick={() => act(() => api.splitBrands(worldId, plan))}>
                  Split the roster
                </button>
              </div>
            </>
          )}
        </div>
      )}

      {view.split && (
        <>
          {week && (
            <p role="status" className="text-xs text-green-300">
              Draft week is open until {week.draft_day}. Protect up to {view.protect_per_brand} per brand,
              move wrestlers or swap two. Everyone else goes back into the pool.
            </p>
          )}
          {week?.preview && week.preview.length > 0 && (
            <details className="text-xs text-gray-300" data-testid="draft-preview">
              <summary className="cursor-pointer text-gray-400">If the draft ran today (each brand picks what it needs most)</summary>
              <ol className="mt-1 space-y-0.5">
                {week.preview.slice(0, 12).map(p => (
                  <li key={`${p.pick}-${p.wrestler}`}>Round {p.round}, pick {p.pick}: {p.brand} takes {p.wrestler}</li>
                ))}
              </ol>
            </details>
          )}
          <div className="grid gap-3 sm:grid-cols-2">
            {view.brands.map(b => (
              <div key={b.id} className="border border-gray-800 rounded p-2 space-y-1">
                <SectionHeading as="h3" variant="panel" className="text-xs font-semibold text-gray-100">
                  {b.name} <span className="text-gray-500 font-normal">· {b.show_name}, {b.day_name}s · {b.wrestlers.length}</span>
                </SectionHeading>
                <ul className="space-y-1">{b.wrestlers.map(w => wrestlerRow(w, b.id))}</ul>
              </div>
            ))}
          </div>
          {view.unassigned.length > 0 && (
            <div>
              <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold mb-1">New signings with no brand yet</SectionHeading>
              <ul className="space-y-1">{view.unassigned.map(w => wrestlerRow(w, null))}</ul>
            </div>
          )}
          {(view.titles?.length ?? 0) > 0 && (
            <div className="space-y-1">
              <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold">Titles</SectionHeading>
              <p className="text-[11px] text-gray-500">
                A brand title is defended on that brand's show or on shows with no brand, and follows its champion between brands.
              </p>
              <ul className="space-y-1">
                {view.titles!.map(t => (
                  <li key={t.id} className="flex items-center justify-between gap-2 text-xs">
                    <span className="text-gray-200">{t.name}{t.holder && <span className="text-gray-500"> · {t.holder}</span>}</span>
                    <select aria-label={`Brand for ${t.name}`} className={field} disabled={busy} value={t.brand_id ?? ''}
                      onChange={e => act(() => api.setTitleBrand(worldId, t.id, e.target.value || null))}>
                      <option value="">Every brand</option>
                      {view.brands.map(b => (
                        <option key={b.id} value={b.id} disabled={Boolean(t.holder_brand_id && t.holder_brand_id !== b.id)}>
                          {b.name}
                        </option>
                      ))}
                    </select>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {(view.ppvs?.length ?? 0) > 0 && (
            <div className="space-y-1">
              <SectionHeading as="h3" variant="panel" className="text-xs text-gray-400 font-semibold">Upcoming PPVs</SectionHeading>
              <p className="text-[11px] text-gray-500">A brand-only PPV books just that brand's wrestlers and titles.</p>
              <ul className="space-y-1">
                {view.ppvs!.map(p => (
                  <li key={p.id} className="flex items-center justify-between gap-2 text-xs">
                    <span className="text-gray-200">{p.name} <span className="text-gray-500">· {p.date}</span></span>
                    <select aria-label={`Brand for ${p.name}`} className={field} disabled={busy} value={p.brand_id ?? ''}
                      onChange={e => act(() => api.setPpvBrand(worldId, p.id, e.target.value || null))}>
                      <option value="">Whole roster</option>
                      {view.brands.map(b => <option key={b.id} value={b.id}>{b.name}</option>)}
                    </select>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {view.last_draft && (
            <details className="text-xs text-gray-300">
              <summary className="cursor-pointer text-gray-400">{view.last_draft.year} draft: {view.last_draft.total} picks</summary>
              <ol className="mt-1 space-y-0.5">
                {view.last_draft.picks.map(p => (
                  <li key={p.pick + p.wrestler}>Round {p.round}, pick {p.pick}: {p.wrestler} to {p.brand}</li>
                ))}
              </ol>
            </details>
          )}
          <button type="button" className={button} disabled={busy}
            onClick={() => act(() => api.unifyBrands(worldId))}>
            End the split
          </button>
        </>
      )}
    </section>
  );
}
