import { useState, type ReactNode } from 'react';
import { endHotSeat, nextSeat, passOn, readHotSeat, uncover } from '../utils/hotSeat';

/** Load the page afresh, so nothing of the last player's is left behind. */
const reload = () => window.location.assign('/play');

/** While people share the device: whose turn it is, and a cover between turns that hides everything. */
export default function HotSeatGate({ children, onReload = reload }: { children: ReactNode; onReload?: () => void }) {
  const [table, setTable] = useState(readHotSeat);
  if (!table) return <>{children}</>;
  const seat = table.seats[table.turn];

  if (table.covered) {
    return (
      <main className="flex min-h-screen flex-col items-center justify-center gap-6 bg-surface p-6 text-center">
        <h1 className="text-3xl font-bold text-amber-400">Pass it to {seat.name}</h1>
        <p className="text-gray-400">Everyone else, look away.</p>
        <button type="button" className="rounded bg-amber-600 px-6 py-3 font-semibold text-black hover:bg-amber-500"
          onClick={() => { uncover(); setTable(readHotSeat()); }}>I'm {seat.name}</button>
      </main>
    );
  }
  return (
    <>
      <div role="region" aria-label="Hot seat" className="flex flex-wrap items-center justify-center gap-3 border-b border-gray-800 bg-panel px-4 py-1.5 text-sm text-gray-300">
        <span>{seat.name}'s turn</span>
        <button type="button" className="rounded border border-amber-700 px-2 py-0.5 text-amber-300 hover:border-amber-500"
          onClick={() => { passOn(); onReload(); }}>Pass to {nextSeat(table).name}</button>
        <button type="button" className="text-xs text-gray-500 hover:text-gray-300"
          onClick={() => { endHotSeat(); setTable(null); }}>Stop sharing</button>
      </div>
      {children}
    </>
  );
}
