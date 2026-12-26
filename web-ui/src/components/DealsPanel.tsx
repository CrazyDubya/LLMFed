import { useEffect, useId, useState } from 'react';
import { Link } from 'react-router-dom';
import { api, type DealProposal, type DealStatus, type FederationDeals, type PromoterDeal } from '../api/client';
import { getErrorMessage } from '../utils/errors';
import { Skeleton } from './ui';

export const DEAL_STATUS_LABELS: Record<DealStatus, string> = {
  proposed: 'Waiting for an answer',
  awaiting_host: 'Waiting on the host',
  active: 'Under way',
  completed: 'Done',
  declined: 'Declined',
  withdrawn: 'Withdrawn',
  expired: 'No answer in time',
  void: 'Called off',
  vetoed: 'Vetoed by the host',
};

function dollars(amount: number | null | undefined): string {
  return `$${Math.round(amount ?? 0).toLocaleString('en-US')}`;
}

/** One line that says what a deal does, from the viewer's side. */
export function describeDeal(deal: PromoterDeal, viewerId: string): string {
  const fedName = (id: string) => (id === deal.proposer.federation_id ? deal.proposer.name : deal.partner.name);
  if (deal.kind === 'loan' && deal.loan) {
    const { wrestler, weeks, fee, salary_weekly: salary, borrower_federation_id: borrower } = deal.loan;
    const who = borrower === viewerId ? 'you' : fedName(borrower);
    const pays = borrower === viewerId ? 'You pay' : `${fedName(borrower)} pays`;
    const feeText = fee > 0 ? ` plus a ${dollars(fee)} fee` : '';
    return `${wrestler.name} on loan to ${who} for ${weeks} week${weeks === 1 ? '' : 's'}. `
      + `${pays} their ${dollars(salary)}/week salary${feeText}.`;
  }
  if (deal.kind === 'trade' && deal.trade) {
    const mine = deal.proposer.federation_id === viewerId;
    const give = mine ? deal.trade.give : deal.trade.get;
    const get = mine ? deal.trade.get : deal.trade.give;
    const cash = mine ? deal.trade.cash : -deal.trade.cash;
    const pay = (list: typeof give) => list.map(w => `${w.name} (${dollars(w.salary_weekly)}/week)`).join(', ') || 'nobody';
    const cashText = cash > 0 ? ` You pay ${dollars(cash)}.` : cash < 0 ? ` You receive ${dollars(-cash)}.` : '';
    return `You give ${pay(give)}. You get ${pay(get)}.${cashText}`;
  }
  if (deal.kind === 'supershow' && deal.supershow) {
    const s = deal.supershow;
    const host = s.you_host ? 'you host' : `${fedName(s.host_federation_id)} hosts`;
    const share = s.you_host ? `${s.guest_share}% of the gate goes to ${fedName(s.guest_federation_id)}`
      : `you get ${s.guest_share}% of the gate`;
    const settled = s.gate != null ? ` The gate was ${dollars(s.gate)}, so ${dollars(s.guest_cut)} went to the guest.` : '';
    return `Joint supershow: ${s.show_name} on ${s.show_date}, ${host}. Each side books ${s.segments_each} `
      + `segments, and ${share}.${settled}`;
  }
  return 'A deal';
}

type Mode = 'lend' | 'borrow' | 'trade' | 'supershow';

export const DEAL_KIND_LABELS: Record<PromoterDeal['kind'], string> = {
  loan: 'Loan',
  trade: 'Trade',
  supershow: 'Joint supershow',
};

/**
 * Loans, trades and joint supershows with the other promotions in the world. An AI promotion answers
 * the moment you send an offer; another player answers when they get to it. Reloads when `dayKey` changes.
 */
export default function DealsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const formId = useId();
  const [data, setData] = useState<FederationDeals | null>(null);
  const [error, setError] = useState('');
  const [reply, setReply] = useState('');
  const [busy, setBusy] = useState(false);
  const [partnerId, setPartnerId] = useState('');
  const [mode, setMode] = useState<Mode>('lend');
  const [wrestlerId, setWrestlerId] = useState('');
  const [weeks, setWeeks] = useState(4);
  const [fee, setFee] = useState('0');
  const [give, setGive] = useState<string[]>([]);
  const [get, setGet] = useState<string[]>([]);
  const [cash, setCash] = useState('0');
  const [cashFrom, setCashFrom] = useState<'you' | 'them'>('you');
  const [showId, setShowId] = useState('');
  const [guestShare, setGuestShare] = useState(50);
  const [segmentsEach, setSegmentsEach] = useState(4);

  function load(signal?: AbortSignal) {
    return api.getFederationDeals(federationId, signal)
      .then(res => {
        if (signal?.aborted) return;
        res = { ...res, roster: res.roster ?? [], partners: res.partners ?? [], deals: res.deals ?? [] };
        setData(res);
        setError('');
        setPartnerId(prev => (res.partners.some(p => p.federation_id === prev) ? prev : res.partners[0]?.federation_id ?? ''));
      })
      .catch(err => {
        if (!signal?.aborted) setError(getErrorMessage(err));
      });
  }

  useEffect(() => {
    const controller = new AbortController();
    void load(controller.signal);
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [federationId, dayKey]);

  if (data && data.partners.length === 0 && data.deals.length === 0) return null;

  const partner = data?.partners.find(p => p.federation_id === partnerId);
  const pickFrom = mode === 'lend' ? data?.roster ?? [] : partner?.roster ?? [];
  const picked = pickFrom.find(w => w.wrestler_id === wrestlerId);
  const maxWeeks = Math.min(data?.limits.max_loan_weeks ?? 8, picked?.max_loan_weeks ?? 8);
  const maxEach = data?.limits.max_trade_each ?? 3;
  const shows = data?.shows ?? [];
  const minShare = data?.limits.min_guest_share ?? 10;
  const maxShare = data?.limits.max_guest_share ?? 90;
  const minSegments = data?.limits.min_segments_each ?? 2;
  const maxSegments = data?.limits.max_segments_each ?? 6;

  async function run(action: () => Promise<unknown>) {
    setBusy(true);
    try {
      await action();
      await load();
    } catch (err) {
      setError(getErrorMessage(err));
    } finally {
      setBusy(false);
    }
  }

  function propose() {
    setReply('');
    let proposal: DealProposal;
    if (mode === 'supershow') {
      proposal = {
        kind: 'supershow', partner_federation_id: partnerId,
        supershow: { show_id: showId, guest_share: guestShare, segments_each: segmentsEach },
      };
    } else if (mode === 'trade') {
      const amount = Number(cash) || 0;
      proposal = {
        kind: 'trade', partner_federation_id: partnerId,
        trade: { give_wrestler_ids: give, get_wrestler_ids: get, cash: cashFrom === 'you' ? amount : -amount },
      };
    } else {
      proposal = {
        kind: 'loan', partner_federation_id: partnerId,
        loan: { wrestler_id: wrestlerId, weeks, fee: Number(fee) || 0 },
      };
    }
    void run(async () => {
      const result = await api.proposeDeal(federationId, proposal);
      const name = partner?.name ?? 'They';
      setReply(!result.with_ai ? ''
        : result.status === 'proposed' && !result.you_proposed
          ? `${name} made you a counter-offer: "${result.said ?? ''}"`
          : result.outcome ? `${name}: ${result.outcome}` : '');
      if (result.status === 'declined') return;
      setWrestlerId('');
      setShowId('');
      setGive([]);
      setGet([]);
    });
  }

  function toggle(list: string[], set: (next: string[]) => void, id: string) {
    set(list.includes(id) ? list.filter(x => x !== id) : list.length < maxEach ? [...list, id] : list);
  }

  const isOpen = (d: PromoterDeal) => d.status === 'proposed' || d.status === 'awaiting_host' || d.status === 'active';
  const open = (data?.deals ?? []).filter(isOpen);
  const closed = (data?.deals ?? []).filter(d => !isOpen(d)).slice(0, 5);
  const shareOk = guestShare >= minShare && guestShare <= maxShare;
  const segmentsOk = segmentsEach >= minSegments && segmentsEach <= maxSegments;
  const canPropose = !!partnerId && (
    mode === 'supershow' ? !!showId && shareOk && segmentsOk
      : mode === 'trade' ? give.length + get.length > 0
        : !!wrestlerId && weeks <= maxWeeks);

  return (
    <section aria-label="Deals with other promotions" className="bg-panel rounded-lg border border-gray-800 p-4 mb-4">
      <h2 className="heading-display font-semibold text-white">Deals with other promotions</h2>
      <p className="mt-1 text-xs text-gray-500">
        Loan a wrestler for up to {data?.limits.max_loan_weeks ?? 8} weeks, trade wrestlers, or co-promote one of your shows.
        AI promotions answer at once and may bargain. Another player has {data?.limits.respond_days ?? 7} days to
        answer. Champions can&apos;t be dealt.
      </p>
      {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
      {reply && <p role="status" className="mt-3 text-sm text-amber-200">{reply}</p>}
      {!data && !error && <Skeleton lines={2} className="mt-3" label="Loading deals" />}

      {open.length > 0 && (
        <ul className="mt-3 space-y-3">
          {open.map(deal => (
            <li key={deal.id} className="rounded border border-gray-800 p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-white font-medium">
                  {DEAL_KIND_LABELS[deal.kind]} {deal.you_proposed ? `offered to ${deal.partner.name}` : `from ${deal.proposer.name}`}
                </span>
                <span className="text-xs text-gray-400">
                  {deal.status === 'active' ? `Until ${deal.ends_on}`
                    : deal.status === 'awaiting_host' ? 'Both said yes. Waiting on the host'
                      : `Answer by ${deal.respond_by}`}
                </span>
              </div>
              {deal.said && <p className="mt-1 italic text-gray-400">&ldquo;{deal.said}&rdquo;</p>}
              <p className="mt-1 text-gray-300">{describeDeal(deal, federationId)}</p>
              {deal.kind === 'supershow' && deal.status === 'active' && deal.supershow && (
                <Link
                  to={`/show/${deal.supershow.show_id}/book`}
                  className="mt-2 inline-block text-xs text-amber-300 underline hover:text-amber-200"
                >
                  Book your half of {deal.supershow.show_name}
                </Link>
              )}
              {(deal.can_answer || deal.can_withdraw) && (
                <div className="mt-2 flex flex-wrap gap-2">
                  {deal.can_answer && (
                    <>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => { void run(() => api.answerDeal(deal.id, 'accept')); }}
                        className="rounded bg-green-700 px-3 py-1.5 text-xs text-white hover:bg-green-600 disabled:opacity-50"
                      >
                        Accept
                      </button>
                      <button
                        type="button"
                        disabled={busy}
                        onClick={() => { void run(() => api.answerDeal(deal.id, 'decline')); }}
                        className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:bg-gray-900 disabled:opacity-50"
                      >
                        Decline
                      </button>
                    </>
                  )}
                  {deal.can_withdraw && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => { void run(() => api.answerDeal(deal.id, 'withdraw')); }}
                      className="rounded border border-gray-700 px-3 py-1.5 text-xs text-gray-300 hover:bg-gray-900 disabled:opacity-50"
                    >
                      Withdraw
                    </button>
                  )}
                </div>
              )}
            </li>
          ))}
        </ul>
      )}

      {data && data.partners.length > 0 && (
        <form
          className="mt-4 space-y-3 rounded border border-gray-800 p-3 text-sm"
          onSubmit={e => { e.preventDefault(); propose(); }}
        >
          <h3 className="font-medium text-white">Make an offer</h3>
          <div className="flex flex-wrap items-center gap-3">
            <label className="text-xs text-gray-400" htmlFor={`${formId}-partner`}>With</label>
            <select
              id={`${formId}-partner`}
              value={partnerId}
              onChange={e => { setPartnerId(e.target.value); setWrestlerId(''); setGet([]); }}
              className="rounded border border-gray-700 bg-black px-2 py-1 text-white"
            >
              {data.partners.map(p => (
                <option key={p.federation_id} value={p.federation_id}>{p.name}{p.is_ai ? ' (AI)' : ''}</option>
              ))}
            </select>
            <div role="radiogroup" aria-label="Kind of deal" className="flex gap-3 text-xs text-gray-300">
              {([
                ['lend', 'Lend one of yours'], ['borrow', 'Borrow one of theirs'], ['trade', 'Trade'],
                ['supershow', 'Joint supershow'],
              ] as const).map(([value, label]) => (
                <label key={value} className="flex items-center gap-1">
                  <input
                    type="radio"
                    name={`${formId}-mode`}
                    checked={mode === value}
                    onChange={() => { setMode(value); setWrestlerId(''); }}
                  />
                  {label}
                </label>
              ))}
            </div>
          </div>

          {mode === 'supershow' ? (
            <div className="flex flex-wrap items-center gap-3">
              <label className="text-xs text-gray-400" htmlFor={`${formId}-show`}>Your show</label>
              <select
                id={`${formId}-show`}
                value={showId}
                onChange={e => setShowId(e.target.value)}
                className="rounded border border-gray-700 bg-black px-2 py-1 text-white"
              >
                <option value="">Pick one</option>
                {shows.map(s => <option key={s.show_id} value={s.show_id}>{s.name} ({s.game_date})</option>)}
              </select>
              <label className="text-xs text-gray-400" htmlFor={`${formId}-segments`}>Segments each</label>
              <input
                id={`${formId}-segments`}
                type="number"
                min={minSegments}
                max={maxSegments}
                value={segmentsEach}
                onChange={e => setSegmentsEach(Number(e.target.value))}
                className="w-16 rounded border border-gray-700 bg-black px-2 py-1 text-white"
              />
              <label className="text-xs text-gray-400" htmlFor={`${formId}-share`}>Their share of the gate (%)</label>
              <input
                id={`${formId}-share`}
                type="number"
                min={minShare}
                max={maxShare}
                value={guestShare}
                onChange={e => setGuestShare(Number(e.target.value))}
                className="w-16 rounded border border-gray-700 bg-black px-2 py-1 text-white"
              />
              <p className="w-full text-xs text-gray-500">
                {shows.length === 0
                  ? 'You need an upcoming show at least a day away to host one.'
                  : 'You host and they book half the card with their own wrestlers. An AI promotion books its half three days before. The gate splits after the show runs.'}
              </p>
            </div>
          ) : mode !== 'trade' ? (
            <div className="flex flex-wrap items-center gap-3">
              <label className="text-xs text-gray-400" htmlFor={`${formId}-wrestler`}>Wrestler</label>
              <select
                id={`${formId}-wrestler`}
                value={wrestlerId}
                onChange={e => setWrestlerId(e.target.value)}
                className="rounded border border-gray-700 bg-black px-2 py-1 text-white"
              >
                <option value="">Pick one</option>
                {pickFrom.map(w => <option key={w.wrestler_id} value={w.wrestler_id}>{w.name}</option>)}
              </select>
              <label className="text-xs text-gray-400" htmlFor={`${formId}-weeks`}>Weeks</label>
              <input
                id={`${formId}-weeks`}
                type="number"
                min={1}
                max={maxWeeks}
                value={weeks}
                onChange={e => setWeeks(Number(e.target.value))}
                className="w-16 rounded border border-gray-700 bg-black px-2 py-1 text-white"
              />
              <label className="text-xs text-gray-400" htmlFor={`${formId}-fee`}>Loan fee</label>
              <input
                id={`${formId}-fee`}
                type="number"
                min={0}
                step={500}
                value={fee}
                onChange={e => setFee(e.target.value)}
                className="w-24 rounded border border-gray-700 bg-black px-2 py-1 text-white"
              />
              {picked && picked.max_loan_weeks < (data.limits.max_loan_weeks ?? 8) && (
                <span className="text-xs text-amber-300">Their contract allows {picked.max_loan_weeks} weeks at most.</span>
              )}
              <p className="w-full text-xs text-gray-500">
                {mode === 'lend' ? 'They' : 'You'} pay the wrestler&apos;s salary while they&apos;re away, plus the fee.
              </p>
            </div>
          ) : (
            <div className="grid gap-3 sm:grid-cols-2">
              {([['You give', data.roster, give, setGive], ['You get', partner?.roster ?? [], get, setGet]] as const).map(
                ([title, roster, list, set]) => (
                  <fieldset key={title} className="space-y-1">
                    <legend className="text-xs text-gray-400">{title} (up to {maxEach})</legend>
                    {roster.length === 0 && <p className="text-xs text-gray-500">Nobody can be dealt right now.</p>}
                    {roster.map(w => (
                      <label key={w.wrestler_id} className="flex items-center gap-2 text-gray-300">
                        <input
                          type="checkbox"
                          checked={list.includes(w.wrestler_id)}
                          onChange={() => toggle(list, set, w.wrestler_id)}
                        />
                        {w.name}
                        {w.contract_end_date && <span className="text-xs text-gray-500"> until {w.contract_end_date}</span>}
                      </label>
                    ))}
                  </fieldset>
                ),
              )}
              <div className="flex flex-wrap items-center gap-2 sm:col-span-2">
                <label className="text-xs text-gray-400" htmlFor={`${formId}-cash`}>Cash</label>
                <input
                  id={`${formId}-cash`}
                  type="number"
                  min={0}
                  step={1000}
                  value={cash}
                  onChange={e => setCash(e.target.value)}
                  className="w-28 rounded border border-gray-700 bg-black px-2 py-1 text-white"
                />
                <select
                  aria-label="Who pays the cash"
                  value={cashFrom}
                  onChange={e => setCashFrom(e.target.value as 'you' | 'them')}
                  className="rounded border border-gray-700 bg-black px-2 py-1 text-white"
                >
                  <option value="you">You pay</option>
                  <option value="them">They pay</option>
                </select>
                <span className="text-xs text-gray-500">Contracts move as they are.</span>
              </div>
            </div>
          )}
          <button
            type="submit"
            disabled={busy || !canPropose}
            className="rounded border border-amber-800 px-3 py-1.5 text-xs text-amber-300 hover:bg-amber-950 disabled:opacity-50"
          >
            Send offer
          </button>
        </form>
      )}

      {closed.length > 0 && (
        <ul className="mt-4 space-y-1 text-xs text-gray-400">
          {closed.map(deal => (
            <li key={deal.id}>
              {DEAL_KIND_LABELS[deal.kind]} with {deal.you_proposed ? deal.partner.name : deal.proposer.name}:{' '}
              {DEAL_STATUS_LABELS[deal.status]}{deal.decided_on && ` on ${deal.decided_on}`}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
