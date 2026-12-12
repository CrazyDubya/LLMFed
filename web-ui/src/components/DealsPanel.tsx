import { useEffect, useId, useState } from 'react';
import { api, type DealProposal, type DealStatus, type FederationDeals, type PromoterDeal } from '../api/client';
import { getErrorMessage } from '../utils/errors';

export const DEAL_STATUS_LABELS: Record<DealStatus, string> = {
  proposed: 'Waiting for an answer',
  active: 'On loan',
  completed: 'Done',
  declined: 'Declined',
  withdrawn: 'Withdrawn',
  expired: 'No answer in time',
  void: 'Called off',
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
  return 'A deal';
}

type Mode = 'lend' | 'borrow' | 'trade';

/**
 * Loans and trades with other human promoters in the world. Shows nothing in a
 * world with no other player promotion. Reloads when `dayKey` changes.
 */
export default function DealsPanel({ federationId, dayKey }: { federationId: string; dayKey?: string | null }) {
  const formId = useId();
  const [data, setData] = useState<FederationDeals | null>(null);
  const [error, setError] = useState('');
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
    let proposal: DealProposal;
    if (mode === 'trade') {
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
      await api.proposeDeal(federationId, proposal);
      setWrestlerId('');
      setGive([]);
      setGet([]);
    });
  }

  function toggle(list: string[], set: (next: string[]) => void, id: string) {
    set(list.includes(id) ? list.filter(x => x !== id) : list.length < maxEach ? [...list, id] : list);
  }

  const open = (data?.deals ?? []).filter(d => d.status === 'proposed' || d.status === 'active');
  const closed = (data?.deals ?? []).filter(d => d.status !== 'proposed' && d.status !== 'active').slice(0, 5);
  const canPropose = !!partnerId && (mode === 'trade' ? give.length + get.length > 0 : !!wrestlerId && weeks <= maxWeeks);

  return (
    <section aria-label="Deals with other promoters" className="bg-panel rounded-lg border border-gray-800 p-4 mb-4">
      <h2 className="font-semibold text-white">Deals with other promoters</h2>
      <p className="mt-1 text-xs text-gray-500">
        Loan a wrestler for up to {data?.limits.max_loan_weeks ?? 8} weeks or trade wrestlers. Nothing happens until the
        other promoter accepts, and offers lapse after {data?.limits.respond_days ?? 7} days. Champions can&apos;t be dealt.
      </p>
      {error && <p role="alert" className="mt-3 text-sm text-red-400">{error}</p>}
      {!data && !error && <p className="mt-3 text-sm text-gray-500">Loading…</p>}

      {open.length > 0 && (
        <ul className="mt-3 space-y-3">
          {open.map(deal => (
            <li key={deal.id} className="rounded border border-gray-800 p-3 text-sm">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-white font-medium">
                  {deal.kind === 'loan' ? 'Loan' : 'Trade'} {deal.you_proposed ? `offered to ${deal.partner.name}` : `from ${deal.proposer.name}`}
                </span>
                <span className="text-xs text-gray-400">
                  {deal.status === 'active' ? `Until ${deal.ends_on}` : `Answer by ${deal.respond_by}`}
                </span>
              </div>
              <p className="mt-1 text-gray-300">{describeDeal(deal, federationId)}</p>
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
              {data.partners.map(p => <option key={p.federation_id} value={p.federation_id}>{p.name}</option>)}
            </select>
            <div role="radiogroup" aria-label="Kind of deal" className="flex gap-3 text-xs text-gray-300">
              {([['lend', 'Lend one of yours'], ['borrow', 'Borrow one of theirs'], ['trade', 'Trade']] as const).map(([value, label]) => (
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

          {mode !== 'trade' ? (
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
              {deal.kind === 'loan' ? 'Loan' : 'Trade'} with {deal.you_proposed ? deal.partner.name : deal.proposer.name}:{' '}
              {DEAL_STATUS_LABELS[deal.status]}{deal.decided_on && ` on ${deal.decided_on}`}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
