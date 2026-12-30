import { SectionHeading } from './ui';
import { useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  api, type BusinessOffice, type BusinessSponsor, type MedicalLevel, type ProductionLevel, type TicketLevel,
} from '../api/client';
import { formatDollars } from '../utils/currency';
import { getErrorMessage } from '../utils/errors';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';
import { ColHeader, DataTable, RowHeader, TableBody, TableCell, TableHead } from './ui';

interface BusinessOfficePanelProps {
  federationId: string;
  /** Changes when the day moves on, so the office is read again. */
  dayKey?: string | null;
}

const button = 'px-2 py-1 rounded border border-gray-700 text-xs text-gray-200 hover:border-amber-500 disabled:opacity-40';

const TICKET_NOTE: Record<TicketLevel, string> = {
  cheap: 'Fills more seats, less per head',
  standard: 'The usual prices',
  premium: 'Fewer seats filled, more per head',
};
const PRODUCTION_NOTE: Record<ProductionLevel, string> = {
  lean: 'Saves money, shows rate a little lower',
  standard: 'The usual production',
  lavish: 'Costs more, shows rate a little higher',
};
const LINE_LABELS: Record<string, string> = {
  tv: 'TV deal', shows: 'Shows (gate, PPV, merch)', sponsors: 'Sponsors',
  salaries: 'Salaries', operations: 'Running costs', production: 'Production',
};

/** Ticket prices, production, the TV deal and sponsors: the money levers a promoter can pull. */
export default function BusinessOfficePanel({ federationId, dayKey }: BusinessOfficePanelProps) {
  const queryClient = useQueryClient();
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [ask, setAsk] = useState('');
  const [network, setNetwork] = useState('');

  const queryKey = ['business-office', federationId, dayKey ?? null] as const;
  const query = useQuery({
    queryKey,
    queryFn: ({ signal }) => api.getBusinessOffice(federationId, signal),
    ...DAY_QUERY_OPTIONS,
  });

  const office = query.data ?? null;
  const loadError = query.isError ? getErrorMessage(query.error) : '';

  if (loadError) return <p role="alert" className="text-sm text-red-400">{loadError}</p>;
  if (!office) return <p className="text-sm text-gray-500">Opening the books…</p>;

  const act = async (fn: () => Promise<BusinessOffice>) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      queryClient.setQueryData(queryKey, await fn());
      setAsk('');
    } catch (e) {
      setError(getErrorMessage(e));
    } finally {
      setBusy(false);
    }
  };

  const talks = office.tv_talks?.status === 'open' ? office.tv_talks : null;
  const walked = office.tv_talks?.status === 'walked' ? office.tv_talks : null;
  const deal = office.tv_contract;
  const atTable = (talks?.bidders ?? []).filter(b => !b.out);
  const rivalBids = (talks?.bidders?.length ?? 0) > 1;
  const chosen = atTable.find(b => b.network === network) ?? atTable[0];
  const best = rivalBids && chosen ? chosen.offer : talks?.offer ?? 0;
  const canOpenTalks = !talks && (!deal || deal.days_left <= 28) && !(walked && (walked.days_until_new_talks ?? 0) > 0);
  const offers = office.sponsors.filter(s => s.status === 'offered');
  const signedSponsors = office.sponsors.filter(s => s.status === 'signed');
  const gone = office.sponsors.filter(s => s.status === 'left');

  const sponsorLine = (s: BusinessSponsor) => (
    <span><span className="text-gray-100">{s.name}</span>: {formatDollars(s.weekly)} a week. {s.condition}</span>
  );

  return (
    <div className="space-y-4" data-testid="business-office">
      {error && <p role="alert" className="text-xs text-red-400">{error}</p>}

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-3" aria-labelledby="levers-heading">
        <div className="flex items-baseline justify-between gap-2">
          <h3 id="levers-heading" className="text-sm font-semibold text-amber-300">Tickets and production</h3>
          <span className="text-xs text-gray-400">Bank: {formatDollars(office.budget)}</span>
        </div>
        <fieldset className="space-y-1">
          <legend className="text-xs text-gray-400">Ticket prices</legend>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(office.ticket_levels) as TicketLevel[]).map(level => (
              <button key={level} type="button" className={`${button} ${office.ticket_level === level ? 'border-amber-500 text-amber-200' : ''}`}
                aria-pressed={office.ticket_level === level} disabled={busy}
                onClick={() => act(() => api.setBusinessLevers(federationId, { ticket_level: level }))}>
                {level[0].toUpperCase() + level.slice(1)}
              </button>
            ))}
          </div>
          <p className="text-xs text-gray-500">{TICKET_NOTE[office.ticket_level]}.</p>
        </fieldset>
        <fieldset className="space-y-1">
          <legend className="text-xs text-gray-400">Production</legend>
          <div className="flex flex-wrap gap-2">
            {(Object.keys(office.production_levels) as ProductionLevel[]).map(level => {
              const cost = office.production_levels[level].weekly;
              return (
                <button key={level} type="button" className={`${button} ${office.production_level === level ? 'border-amber-500 text-amber-200' : ''}`}
                  aria-pressed={office.production_level === level} disabled={busy}
                  onClick={() => act(() => api.setBusinessLevers(federationId, { production_level: level }))}>
                  {level[0].toUpperCase() + level.slice(1)}{cost ? ` (${cost > 0 ? '+' : '-'}${formatDollars(Math.abs(cost))}/wk)` : ''}
                </button>
              );
            })}
          </div>
          <p className="text-xs text-gray-500">{PRODUCTION_NOTE[office.production_level]}.</p>
        </fieldset>
        {office.business_cycle?.enabled && (
          <p className="text-xs text-gray-400" data-testid="business-cycle">
            {office.business_cycle.phase === 'boom' ? 'The business is booming'
              : office.business_cycle.phase === 'slump' ? 'The business is in a slump' : 'The business is steady'}
            {' '}({(office.business_cycle.percent ?? 0) > 0 ? '+' : ''}{office.business_cycle.percent ?? 0}% on crowds and TV money,
            {' '}{office.business_cycle.trend}).
          </p>
        )}
        {office.medical_levels && office.medical_level && (
          <fieldset className="space-y-1">
            <legend className="text-xs text-gray-400">Medical staff</legend>
            <div className="flex flex-wrap gap-2">
              {(Object.keys(office.medical_levels) as MedicalLevel[]).map(level => {
                const cost = office.medical_levels![level].weekly;
                return (
                  <button key={level} type="button" className={`${button} ${office.medical_level === level ? 'border-amber-500 text-amber-200' : ''}`}
                    aria-pressed={office.medical_level === level} disabled={busy}
                    onClick={() => act(() => api.setBusinessLevers(federationId, { medical_level: level }))}>
                    {level[0].toUpperCase() + level.slice(1)}{cost ? ` (+${formatDollars(cost)}/wk)` : ''}
                  </button>
                );
              })}
            </div>
            <p className="text-xs text-gray-500" data-testid="medical-note">
              {office.medical_levels[office.medical_level].days
                ? `Injured wrestlers come back ${office.medical_levels[office.medical_level].days} day(s) sooner for every week out.`
                : 'No medical staff: injuries heal at their own pace.'}
            </p>
          </fieldset>
        )}
      </section>

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="tv-heading">
        <SectionHeading as="h2" variant="panel" id="tv-heading" className="text-sm font-semibold text-amber-300">TV deal</SectionHeading>
        {deal ? (
          <p className="text-xs text-gray-300" data-testid="tv-contract">
            {deal.network} pays {formatDollars(deal.weekly_fee)} a week for {deal.days_left} more days. Weekly shows need a
            {' '}{deal.min_rating} rating or better: {deal.strikes} of {deal.strikes_to_cut} misses so far before
            the fee is cut.
          </p>
        ) : (
          <p className="text-xs text-gray-400">
            You aren't on TV. Networks think your slot is worth about {formatDollars(office.market_value)} a week
            {office.recent_tv_rating != null ? `, going by your recent ${office.recent_tv_rating} ratings` : ''}.
          </p>
        )}
        {talks && (
          <div className="space-y-2 border border-amber-700/50 rounded p-2" data-testid="tv-talks">
            {talks.exec_line && <p className="text-xs italic text-amber-100">{talks.exec_network ?? talks.network}: {talks.exec_line}</p>}
            {rivalBids ? (
              <ul className="space-y-1" aria-label="Offers on the table">
                {talks.bidders?.map(b => (
                  <li key={b.network} className={`flex flex-wrap items-center gap-2 text-xs ${b.out ? 'text-gray-500 line-through' : 'text-gray-300'}`}>
                    <label className="flex items-center gap-1">
                      <input type="radio" name="tv-network" disabled={b.out} checked={b.network === chosen?.network}
                        onChange={() => setNetwork(b.network)} />
                      <span>{b.network}: {formatDollars(b.offer)} a week. {b.wants}: a {b.min_rating} rating or better.</span>
                    </label>
                  </li>
                ))}
              </ul>
            ) : (
              <p className="text-xs text-gray-300">
                On the table: {formatDollars(talks.offer)} a week for a year. You can counter {talks.counters_left} more
                {talks.counters_left === 1 ? ' time' : ' times'}; push too far and they walk.
              </p>
            )}
            {rivalBids && talks.can_play_off && (
              <p className="text-xs text-gray-400">
                Play them off and each has to beat the best offer or leave.
                {talks.patience ? ` The one in front puts up with it ${talks.patience === 1 ? 'once more' : 'twice'}.`
                  : ' The one in front has had enough and may leave next time.'}
              </p>
            )}
            <div className="flex flex-wrap items-center gap-2">
              <button type="button" className={button} disabled={busy}
                onClick={() => act(() => (rivalBids ? api.tvMove(federationId, 'accept', undefined, chosen?.network) : api.tvMove(federationId, 'accept')))}>
                Accept {formatDollars(best)}</button>
              {talks.can_play_off && (
                <button type="button" className={button} disabled={busy}
                  onClick={() => act(() => api.tvMove(federationId, 'play'))}>Play them off</button>
              )}
              <label className="text-xs text-gray-400 flex items-center gap-1">
                Ask $
                <input type="number" min={best + 100} step={100} value={ask} aria-label="Weekly fee to ask for"
                  onChange={e => setAsk(e.target.value)}
                  className="w-24 bg-gray-900 border border-gray-700 rounded px-1 py-0.5 text-gray-100" />
              </label>
              <button type="button" className={button} disabled={busy || !ask || Number(ask) <= best}
                onClick={() => act(() => (rivalBids ? api.tvMove(federationId, 'counter', Number(ask), chosen?.network)
                  : api.tvMove(federationId, 'counter', Number(ask))))}>Counter</button>
              <button type="button" className={button} disabled={busy}
                onClick={() => act(() => api.tvMove(federationId, 'walk'))}>Walk away</button>
            </div>
          </div>
        )}
        {walked && (walked.days_until_new_talks ?? 0) > 0 && (
          <p className="text-xs text-gray-500">
            Talks with {walked.network} ended. The networks will talk again in {walked.days_until_new_talks} days.
          </p>
        )}
        {canOpenTalks && (
          <button type="button" className={button} disabled={busy}
            onClick={() => act(() => api.tvMove(federationId, 'open'))}>
            {deal ? 'Talk about a new deal' : 'Open talks with a network'}
          </button>
        )}
      </section>

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="sponsors-heading">
        <SectionHeading as="h2" variant="panel" id="sponsors-heading" className="text-sm font-semibold text-amber-300">
          Sponsors ({signedSponsors.length} of {office.max_sponsors})
        </SectionHeading>
        {offers.length === 0 && signedSponsors.length === 0 && gone.length === 0 && (
          <p className="text-xs text-gray-500">No offers yet. Sponsors come calling on Sundays.</p>
        )}
        <ul className="space-y-2">
          {offers.map(s => (
            <li key={s.id} className="text-xs text-gray-300 space-y-1">
              <p>Offer from {sponsorLine(s)}</p>
              <div className="flex gap-2">
                <button type="button" className={button} disabled={busy || signedSponsors.length >= office.max_sponsors}
                  onClick={() => act(() => api.sponsorMove(federationId, s.id, 'accept'))}>Sign</button>
                <button type="button" className={button} disabled={busy}
                  onClick={() => act(() => api.sponsorMove(federationId, s.id, 'decline'))}>Turn down</button>
              </div>
            </li>
          ))}
          {signedSponsors.map(s => (
            <li key={s.id} className="text-xs text-gray-300 flex flex-wrap items-center gap-2">
              <span>Signed: {sponsorLine(s)}</span>
              <button type="button" className={button} disabled={busy}
                onClick={() => act(() => api.sponsorMove(federationId, s.id, 'end'))}>End deal</button>
            </li>
          ))}
          {gone.map(s => (
            <li key={s.id} className="text-xs text-gray-500">{s.name}: {s.note}</li>
          ))}
        </ul>
      </section>

      <section className="bg-panel rounded-lg p-4 border border-gray-800 space-y-2" aria-labelledby="books-heading">
        <SectionHeading as="h2" variant="panel" id="books-heading" className="text-sm font-semibold text-amber-300">Last week's books</SectionHeading>
        {office.last_week ? (
          <>
            <DataTable aria-labelledby="books-heading" className="text-xs text-gray-300">
              <TableHead className="sr-only">
                <tr>
                  <ColHeader>Line item</ColHeader>
                  <ColHeader align="right">Amount</ColHeader>
                </tr>
              </TableHead>
              <TableBody>
                {Object.entries(office.last_week.income).map(([k, v]) => (
                  <tr key={`in-${k}`}>
                    <RowHeader>{LINE_LABELS[k] ?? k}</RowHeader>
                    <TableCell align="right" className="text-green-400">{formatDollars(v)}</TableCell>
                  </tr>
                ))}
                {Object.entries(office.last_week.costs).filter(([, v]) => v !== 0).map(([k, v]) => (
                  <tr key={`out-${k}`}>
                    <RowHeader>{LINE_LABELS[k] ?? k}</RowHeader>
                    <TableCell align="right" className="text-red-400">{formatDollars(-v)}</TableCell>
                  </tr>
                ))}
                <tr className="border-t border-gray-700 font-semibold">
                  <RowHeader className="font-semibold">Net for the week to {office.last_week.date}</RowHeader>
                  <TableCell align="right" className={office.last_week.net < 0 ? 'text-red-400' : 'text-green-400'}>{formatDollars(office.last_week.net)}</TableCell>
                </tr>
              </TableBody>
            </DataTable>
            {office.last_week.notes.length > 0 && (
              <ul className="text-xs text-gray-400 list-disc pl-4">
                {office.last_week.notes.map((n, i) => <li key={i}>{n}</li>)}
              </ul>
            )}
          </>
        ) : (
          <p className="text-xs text-gray-500">The first sheet comes after Sunday's books close.</p>
        )}
      </section>
    </div>
  );
}
