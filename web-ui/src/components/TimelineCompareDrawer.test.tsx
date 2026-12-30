// @vitest-environment jsdom
import { useRef, useState } from 'react';
import { cleanup, fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { TimelineComparison } from '../api/client';
import TimelineCompareDrawer from './TimelineCompareDrawer';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

const zero = { wins: 0, losses: 0, draws: 0 };

function comparison(overrides: Partial<TimelineComparison> = {}): TimelineComparison {
  return {
    world_a: { id: 'world-1', name: 'Main Timeline', game_date: '2026-01-21' },
    world_b: { id: 'world-2', name: 'New Seed', game_date: '2026-01-21' },
    origin_world_id: 'world-1',
    matched_by: 'lineage',
    split_date: '2026-01-09',
    warnings: [],
    first_divergence: {
      date: '2026-01-10', show: 'Thursday Night Clash', kind: 'winner',
      a: 'Big Dragon beat Lord Hart', b: 'Lord Hart beat Big Dragon',
    },
    champions: [
      { title: 'World Title', a: 'Big Dragon', b: 'Lord Hart', in_a: true, in_b: true, same: false },
      { title: 'Tag Titles', a: 'The Twins', b: 'The Twins', in_a: true, in_b: true, same: true },
    ],
    title_changes: { a: [], b: [{ date: '2026-01-15', title: 'World Title', champion: 'Lord Hart' }] },
    most_popular: { a: [{ name: 'Big Dragon', popularity: 80 }], b: [{ name: 'Lord Hart', popularity: 82 }] },
    feuds: { a: [{ name: 'Dragon vs Hart', heat: 70, wrestlers: ['Big Dragon', 'Lord Hart'] }], b: [] },
    federations: [{
      name: 'Grand Wrestling',
      a: { budget: 120000, momentum: 55, market_share: 31.25 },
      b: { budget: 98000, momentum: 61, market_share: 29.5 },
    }],
    records: [{ name: 'Big Dragon', a: { ...zero, wins: 3 }, b: { ...zero, wins: 1, losses: 2 } }],
    big_moments: { only_in_a: [], only_in_b: [{ date: '2026-01-15', description: 'Lord Hart won the World Title' }] },
    recap: 'How the timelines split: Main Timeline and New Seed',
    ...overrides,
  };
}

function stubApi(result: TimelineComparison, timelines?: unknown[]) {
  const calls: string[] = [];
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    calls.push(path);
    if (path === '/game/worlds/world-1/timelines') {
      return Response.json(timelines ?? [
        { world_id: 'world-2', name: 'New Seed', game_date: '2026-01-21', related: true,
          branched_at_date: '2026-01-09', split_date: '2026-01-09' },
        { world_id: 'world-9', name: 'Old Save', game_date: '2026-03-01', related: false,
          branched_at_date: null, split_date: null },
      ]);
    }
    if (path.startsWith('/game/worlds/world-1/compare/')) return Response.json(result);
    return Response.json({ detail: 'unexpected' }, { status: 404 });
  }));
  return calls;
}

it('lists related worlds first and shows how the two timelines differ', async () => {
  const calls = stubApi(comparison());
  render(<TimelineCompareDrawer worldId="world-1" onClose={() => {}} />);

  const select = await screen.findByLabelText('Compare this world with') as HTMLSelectElement;
  expect(select.value).toBe('world-2');
  expect(within(select).getByText('New Seed (split 2026-01-09)')).toBeTruthy();
  expect(within(select).getByText('Old Save')).toBeTruthy();

  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  const view = await screen.findByTestId('timeline-comparison');
  expect(calls).toContain('/game/worlds/world-1/compare/world-2');
  expect(within(view).getByText(/These timelines split on/).textContent).toContain('2026-01-09');
  expect(within(view).getByText('Big Dragon beat Lord Hart')).toBeTruthy();
  expect(within(view).getByText('Lord Hart beat Big Dragon')).toBeTruthy();
  expect(within(view).getByText('World Title')).toBeTruthy();
  expect(within(view).queryByText('Tag Titles')).toBeNull();
  expect(within(view).getByText('1 other titles have the same champion.')).toBeTruthy();
  expect(within(view).getByText('Big Dragon vs Lord Hart')).toBeTruthy();
  const recordsTable = within(view).getByRole('table', { name: 'Records that differ since the split' });
  const recordCols = within(recordsTable).getAllByRole('columnheader');
  expect(recordCols.map(h => h.textContent)).toEqual(['Wrestler', 'Main Timeline', 'New Seed']);
  expect(recordCols.every(h => h.getAttribute('scope') === 'col')).toBe(true);
  const dragonHeader = within(recordsTable).getByRole('rowheader', { name: 'Big Dragon' });
  expect(dragonHeader.getAttribute('scope')).toBe('row');
  expect(within(recordsTable).getByRole('cell', { name: '3-0' })).toBeTruthy();
  expect(within(recordsTable).getByRole('cell', { name: '1-2' })).toBeTruthy();
  expect(within(view).getByText('$120,000 · momentum 55 · 31.3% share')).toBeTruthy();
  expect(within(view).getByText('2026-01-15: Lord Hart won the World Title')).toBeTruthy();
});

it('says when worlds are matched by name and when nothing has changed', async () => {
  stubApi(comparison({
    matched_by: 'name',
    origin_world_id: null,
    split_date: null,
    warnings: ['These worlds have no recorded link, so wrestlers, federations and titles are matched by name.'],
    first_divergence: null,
    champions: [{ title: 'World Title', a: 'Big Dragon', b: 'Big Dragon', in_a: true, in_b: true, same: true }],
    records: [],
  }));
  render(<TimelineCompareDrawer worldId="world-1" onClose={() => {}} />);
  fireEvent.change(await screen.findByLabelText('Compare this world with'), { target: { value: 'world-9' } });
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));

  await screen.findByTestId('timeline-comparison');
  expect(screen.getByRole('note').textContent).toContain('matched by name');
  expect(screen.getByText('No split date is recorded, so this covers their whole history.')).toBeTruthy();
  expect(screen.getByText('Every match since the split has gone the same way.')).toBeTruthy();
  expect(screen.getByText('Every champion is the same in both.')).toBeTruthy();
});

it('copies the recap, and shows it to select when copying fails', async () => {
  stubApi(comparison());
  const writeText = vi.fn().mockResolvedValueOnce(undefined).mockRejectedValueOnce(new Error('denied'));
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText } });
  render(<TimelineCompareDrawer worldId="world-1" onClose={() => {}} />);
  await screen.findByLabelText('Compare this world with');
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));
  await screen.findByTestId('timeline-comparison');

  const copy = screen.getByRole('button', { name: 'Copy how the timelines split' });
  fireEvent.click(copy);
  expect(await screen.findByText('Copied.')).toBeTruthy();
  expect(writeText).toHaveBeenCalledWith('How the timelines split: Main Timeline and New Seed');
  fireEvent.click(copy);
  expect(await screen.findByText(/Copying didn't work here/)).toBeTruthy();
  expect(screen.getByText('How the timelines split: Main Timeline and New Seed', { selector: 'pre' })).toBeTruthy();
});

it('explains when there is nothing to compare with, and closes on Escape', async () => {
  stubApi(comparison(), []);
  const onClose = vi.fn();
  render(<TimelineCompareDrawer worldId="world-1" onClose={onClose} />);

  expect(await screen.findByText(/You have no other worlds to compare with yet/)).toBeTruthy();
  expect(screen.queryByRole('button', { name: 'Compare' })).toBeNull();
  expect(screen.getByRole('dialog', { name: 'Compare timelines' })).toBeTruthy();
  fireEvent.keyDown(window, { key: 'Escape' });
  expect(onClose).toHaveBeenCalled();
});

it('shows a plain error when the comparison fails', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/worlds/world-1/timelines') {
      return Response.json([{ world_id: 'world-2', name: 'New Seed', game_date: '2026-01-21',
        related: true, branched_at_date: '2026-01-09', split_date: '2026-01-09' }]);
    }
    return Response.json({ detail: 'No player in this world' }, { status: 404 });
  }));
  render(<TimelineCompareDrawer worldId="world-1" onClose={() => {}} />);
  await screen.findByLabelText('Compare this world with');
  fireEvent.click(screen.getByRole('button', { name: 'Compare' }));

  expect((await screen.findByRole('alert')).textContent).toContain('Could not compare: No player in this world');
});

it('focuses the heading on open, traps Tab/Shift+Tab across loaded controls, and returns focus to opener on close', async () => {
  stubApi(comparison());

  function Harness() {
    const [open, setOpen] = useState(false);
    const openerRef = useRef<HTMLButtonElement>(null);
    return (
      <div>
        <button ref={openerRef} type="button" onClick={() => setOpen(true)}>Compare timelines</button>
        {open && (
          <TimelineCompareDrawer
            worldId="world-1"
            onClose={() => setOpen(false)}
            returnFocusRef={openerRef}
          />
        )}
      </div>
    );
  }

  render(<Harness />);
  const opener = screen.getByRole('button', { name: 'Compare timelines' });
  opener.focus();
  fireEvent.click(opener);

  const heading = screen.getByRole('heading', { name: 'Compare timelines' });
  expect(document.activeElement).toBe(heading);

  // Wait for dynamically loaded select and Compare button
  await screen.findByLabelText('Compare this world with');
  const closeBtn = screen.getByRole('button', { name: 'Close' });
  const compareBtn = screen.getByRole('button', { name: 'Compare' });

  // Shift+Tab from heading wraps to last interactive element (Compare)
  fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(compareBtn);

  // Tab from last interactive element wraps to first (Close)
  fireEvent.keyDown(window, { key: 'Tab' });
  expect(document.activeElement).toBe(closeBtn);

  // Shift+Tab from first interactive element wraps to last (Compare)
  fireEvent.keyDown(window, { key: 'Tab', shiftKey: true });
  expect(document.activeElement).toBe(compareBtn);

  // Escape closes and returns focus to opener
  fireEvent.keyDown(window, { key: 'Escape' });
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(opener);

  // Reopen and close via Close button -> returns focus to opener
  fireEvent.click(opener);
  fireEvent.click(screen.getByRole('button', { name: 'Close' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(opener);

  // Reopen and close via backdrop -> returns focus to opener
  fireEvent.click(opener);
  fireEvent.click(screen.getByRole('button', { name: 'Close compare' }));
  expect(screen.queryByRole('dialog')).toBeNull();
  expect(document.activeElement).toBe(opener);
});
