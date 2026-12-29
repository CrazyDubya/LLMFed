// @vitest-environment jsdom
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import LooseEndsPanel from './LooseEndsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('lists each story with how long it has waited or the card that settles it', async () => {
  vi.spyOn(api, 'getLooseEnds').mockResolvedValue({ federation_id: 'f', more: 2, items: [
    { kind: 'unanswered', text: 'Ace attacked Bo.', since: '2026-02-01', days: 29, booked: null, people: [] },
    { kind: 'feud', text: 'Cy vs Di is still running.', since: '2026-02-01', days: 25, booked: 'Raw on 2026-03-09', people: [] },
  ] });
  render(<LooseEndsPanel federationId="f" />);
  const rows = await screen.findAllByRole('listitem');
  expect(rows.map(r => r.textContent)).toEqual([
    'No answerAce attacked Bo.Waiting 4 weeks.', 'Feud stoppedCy vs Di is still running.Settled if Raw on 2026-03-09 goes ahead.']);
  expect(screen.getByText('And 2 more.')).toBeDefined();
});

it('stays out of the way when everything is tied up', async () => {
  const get = vi.spyOn(api, 'getLooseEnds').mockResolvedValue({ federation_id: 'f', more: 0, items: [] });
  const { container } = render(<LooseEndsPanel federationId="f" />);
  await waitFor(() => expect(get).toHaveBeenCalled());
  expect(container.textContent).toBe('');
});
