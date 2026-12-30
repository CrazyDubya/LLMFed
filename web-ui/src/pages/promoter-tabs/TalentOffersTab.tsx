import { useId, useState, type FormEvent } from 'react';
import type { TalentMarket, TalentOfferKind, TalentOfferTerms } from '../../api/client';
import { formatUsdCurrency } from '../../utils/currency';

const kindLabels = { expiring: 'Expiring contract', buyout: 'Buyout' } as const;
const statusLabels = { pending: 'Pending', accepted: 'Accepted', rejected: 'Rejected', expired: 'Expired' } as const;
const fieldClass = 'w-full rounded border border-gray-700 bg-surface px-3 py-2 text-white disabled:opacity-60';
const TALENT_USD_OPTIONS = { minimumFractionDigits: 0, maximumFractionDigits: 2 } as const;

type Props = {
  market?: TalentMarket;
  error?: string;
  budget: number;
  busy: boolean;
  onSubmit: (terms: TalentOfferTerms) => Promise<void>;
  onRetry: () => void;
};

export default function TalentOffersTab({ market, error, budget, busy, onSubmit, onRetry }: Props) {
  const [wrestlerId, setWrestlerId] = useState('');
  const [preferredKind, setPreferredKind] = useState<TalentOfferKind>('expiring');
  const [salary, setSalary] = useState('');
  const termsId = useId();
  const targets = market?.targets ?? [];
  const offers = market?.offers ?? [];
  const target = targets.find(entry => entry.wrestler_id === wrestlerId);
  const canBuyOut = target != null && target.buyout_fee !== null;
  const canWait = target?.can_make_expiring_offer ?? false;
  const kind = canBuyOut && (!canWait || preferredKind === 'buyout') ? 'buyout' : 'expiring';
  const weekly = Number(salary);
  const fee = kind === 'buyout' ? target?.buyout_fee ?? 0 : 0;
  const available = canBuyOut || canWait;
  const affordable = kind !== 'buyout' || fee <= budget;

  function chooseWrestler(id: string) {
    const next = targets.find(entry => entry.wrestler_id === id);
    setWrestlerId(id);
    setSalary(next?.salary_weekly != null ? String(Math.max(0.01, next.salary_weekly)) : '');
    setPreferredKind('expiring');
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (busy || error || !target || !available || !affordable || weekly <= 0) return;
    void onSubmit({ wrestler_id: target.wrestler_id, kind, salary_offered: weekly });
  }

  return (
    <div className="space-y-4">
      {error && (
        <p role="alert" className="rounded border border-red-800 bg-red-900/30 p-3 text-sm text-red-300">
          Talent offers could not be refreshed: {error}{' '}
          <button type="button" onClick={onRetry} className="ml-2 underline">Retry</button>
        </p>
      )}
      {!market && !error && <p role="status" className="text-sm text-gray-400">Loading talent offers…</p>}
      {market && (
        <>
          <section className="rounded-lg border border-gray-800 bg-panel p-4">
            <h2 className="heading-display font-semibold text-white">Make a talent offer</h2>
            <p className="mt-1 text-sm text-gray-400">
              Recruit from rival NPC federations. Contracts ending in the next 14 days can be signed on their
              end date, or you can pay the rival federation a buyout to sign sooner.
            </p>
            {targets.length === 0 ? (
              <p className="mt-4 text-sm text-gray-400">No wrestlers are available for new offers.</p>
            ) : (
              <form className="mt-4" onSubmit={submit}>
                <div className="grid gap-3 md:grid-cols-[2fr_1fr_1fr]">
                  <label className="space-y-1 text-sm text-gray-300">
                    <span>Wrestler</span>
                    <select id="talent-target" className={fieldClass} value={target?.wrestler_id ?? ''}
                      disabled={busy || Boolean(error)} onChange={e => chooseWrestler(e.target.value)} required>
                      <option value="">Select a wrestler</option>
                      {targets.map(entry => (
                        <option key={entry.wrestler_id} value={entry.wrestler_id}>
                          {entry.wrestler_name} — {entry.federation_name}
                        </option>
                      ))}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm text-gray-300">
                    <span>Offer type</span>
                    <select id="talent-kind" className={fieldClass} value={target ? kind : ''}
                      disabled={!target || busy || Boolean(error)} onChange={e => setPreferredKind(e.target.value as TalentOfferKind)}>
                      {!target && <option value="">Select a wrestler first</option>}
                      {canWait && <option value="expiring">{kindLabels.expiring}</option>}
                      {canBuyOut && <option value="buyout">{kindLabels.buyout}</option>}
                    </select>
                  </label>
                  <label className="space-y-1 text-sm text-gray-300">
                    <span>Weekly salary</span>
                    <input className={fieldClass} type="number" min="0.01" step="0.01" value={target ? salary : ''}
                      onChange={e => setSalary(e.target.value)} disabled={!target || busy || Boolean(error)}
                      aria-describedby={termsId} required />
                  </label>
                </div>
                <div id={termsId} className="mt-3 space-y-1 text-sm text-gray-400">
                  {target && (
                    <p>
                      Current salary: {target.salary_weekly == null ? 'private' : `${formatUsdCurrency(target.salary_weekly, TALENT_USD_OPTIONS)}/week`} · Contract ends: {target.contract_end_date ?? 'No fixed date'}
                    </p>
                  )}
                  {target?.pact_price != null && (
                    <p className="text-amber-300">
                      You agreed not to sign {target.federation_name}&apos;s people. Signing them breaks that and costs {formatUsdCurrency(target.pact_price, TALENT_USD_OPTIONS)}.
                    </p>
                  )}
                  <p>On acceptance: a 52-week contract paid through regular weekly payroll.</p>
                  {available && kind === 'buyout' && (
                    <p className={affordable ? 'text-gray-300' : 'text-red-300'}>
                      Upfront buyout fee: {formatUsdCurrency(fee, TALENT_USD_OPTIONS)}{!affordable && ' — over budget'}
                    </p>
                  )}
                </div>
                <button type="submit" disabled={busy || Boolean(error) || !available || !affordable || weekly <= 0}
                  className="mt-4 rounded bg-amber-700 px-4 py-2 text-sm text-white enabled:hover:bg-amber-600 disabled:bg-gray-700">
                  Send offer
                </button>
                <span className="ml-3 text-xs text-gray-400">Sending an offer advances one day.</span>
              </form>
            )}
          </section>
          <section className="overflow-x-auto rounded-lg border border-gray-800 bg-panel">
            <h2 className="heading-display p-4 font-semibold text-white">Your offers</h2>
            {offers.length === 0 ? (
              <p className="px-4 pb-4 text-sm text-gray-400">No offers sent yet. Use the form above to make one.</p>
            ) : (
              <table className="w-full text-left text-sm">
                <thead className="bg-surface text-gray-400">
                  <tr>
                    {['Wrestler', 'Offer type', 'Weekly salary', 'Buyout fee', 'Expires', 'Status', 'Outcome'].map(label =>
                      <th key={label} scope="col" className="p-3">{label}</th>,
                    )}
                  </tr>
                </thead>
                <tbody>
                  {offers.map(offer => (
                    <tr key={offer.id} className="border-t border-gray-800 text-gray-300">
                      <th scope="row" className="p-3 font-medium text-white">{offer.wrestler_name}</th>
                      <td className="p-3">{kindLabels[offer.kind]}</td>
                      <td className="p-3">{formatUsdCurrency(offer.salary_offered, TALENT_USD_OPTIONS)}</td>
                      <td className="p-3">{offer.buyout_fee === null ? '—' : formatUsdCurrency(offer.buyout_fee, TALENT_USD_OPTIONS)}</td>
                      <td className="p-3">{offer.expires_date}</td>
                      <td className={`p-3 ${offer.status === 'accepted' ? 'text-green-400' : offer.status === 'pending' ? 'text-amber-400' : 'text-gray-300'}`}>
                        {statusLabels[offer.status]}
                      </td>
                      <td className="p-3">{offer.outcome ?? 'Awaiting a decision'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        </>
      )}
    </div>
  );
}
