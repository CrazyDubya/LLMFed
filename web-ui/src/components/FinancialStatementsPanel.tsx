import { useEffect, useState } from 'react';
import { api, type FinancialStatements, type StatementLine } from '../api/client';

interface FinancialStatementsPanelProps {
  federationId: string;
  dayKey?: string | null;
}

function money(n: number): string {
  const whole = Math.abs(Math.round(n)).toLocaleString('en-US');
  return n < 0 ? `-$${whole}` : `$${whole}`;
}

/** Profit and loss for each quarter: what came in, what went out, and the net. */
export default function FinancialStatementsPanel({ federationId, dayKey }: FinancialStatementsPanelProps) {
  const [view, setView] = useState<FinancialStatements | null>(null);
  const [picked, setPicked] = useState<string | null>(null);

  useEffect(() => {
    const controller = new AbortController();
    api.getStatements(federationId, controller.signal)
      .then(data => { if (!controller.signal.aborted && data && Array.isArray(data.quarters)) setView(data); })
      .catch(() => { /* the business tab works without this */ });
    return () => controller.abort();
  }, [federationId, dayKey]);

  if (!view || view.quarters.length === 0) return null;
  const quarter = view.quarters.find(q => q.quarter === picked) ?? view.quarters[view.quarters.length - 1];
  const row = (l: StatementLine) => (
    <tr key={l.key} className="border-t border-gray-800">
      <th scope="row" className="py-1 font-normal text-left text-gray-300">{l.label}</th>
      <td className="py-1 text-right text-gray-200">{money(l.amount)}</td>
    </tr>
  );
  return (
    <section className="bg-panel rounded-lg border border-gray-800 p-4 space-y-2" aria-labelledby="statements-heading">
      <div className="flex items-center justify-between gap-2">
        <h3 id="statements-heading" className="text-sm font-semibold text-amber-300">Financial statements</h3>
        {view.quarters.length > 1 && (
          <label className="text-xs text-gray-400">
            Quarter
            <select className="ml-1 bg-surface border border-gray-700 rounded p-1 text-sm text-white" value={quarter.quarter}
              onChange={e => setPicked(e.target.value)}>
              {view.quarters.map(q => <option key={q.quarter} value={q.quarter}>{q.quarter}</option>)}
            </select>
          </label>
        )}
      </div>
      <p className="text-xs text-gray-500">
        {quarter.quarter}, {quarter.weeks} {quarter.weeks === 1 ? 'week' : 'weeks'} ({quarter.from} to {quarter.to})
      </p>
      <table className="w-full text-sm" data-testid="statement">
        <caption className="sr-only">Profit and loss for {quarter.quarter}</caption>
        <tbody>
          <tr><th scope="rowgroup" colSpan={2} className="pt-1 text-left text-xs text-gray-500 font-normal">Income</th></tr>
          {quarter.income.map(row)}
          <tr><th scope="rowgroup" colSpan={2} className="pt-2 text-left text-xs text-gray-500 font-normal">Costs</th></tr>
          {quarter.costs.map(row)}
          {quarter.other.amount !== 0 && row(quarter.other)}
          <tr className="border-t border-gray-600">
            <th scope="row" className="py-1 text-left text-gray-100">Net</th>
            <td className={`py-1 text-right font-semibold ${quarter.net < 0 ? 'text-red-400' : 'text-green-400'}`}
              data-testid="statement-net">{money(quarter.net)}</td>
          </tr>
        </tbody>
      </table>
    </section>
  );
}
