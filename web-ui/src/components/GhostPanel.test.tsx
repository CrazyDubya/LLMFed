// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type GhostRace } from '../api/client';
import GhostPanel from './GhostPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

const race: GhostRace = {
  federation_id: 'f', raced: 1,
  ghost: { started_on: '2026-03-01', ended_on: '2026-05-01', world_name: null, weeks: 8, finished: false },
  weeks: [{ week: '2026-03-09', you: { week: '2026-03-09', crowd: 5200, rating: 3.1, money: -2000 },
    them: { week: '2026-03-09', crowd: 4100, rating: 3.4, money: 90000 } }],
  you: { crowd: 5200, rating: 3.1, money: -2000 }, them: { crowd: 4100, rating: 3.4, money: 90000 },
};

it('says where you are ahead of your last run and where behind', async () => {
  vi.spyOn(api, 'getGhost').mockResolvedValue(race);
  render(<GhostPanel federationId="f" />);
  expect((await screen.findByTestId('ghost-crowd')).textContent).toBe('Fans through the door ahead5,200 then 4,100');
  expect(screen.getByTestId('ghost-rating').textContent).toBe('Average show behind3.10★ then 3.40★');
  expect(screen.getByTestId('ghost-money').textContent).toBe('Money behind-$2,000 then $90,000');
  expect(screen.getByTestId('ghost-week').textContent).toBe('2026-03-095,2004,1003.10★3.40★-$2,000$90,000');
  expect(screen.getByText(/Against the days you rewound/)).toBeDefined();
});

it('waits for the first week, and stays hidden with no earlier run', async () => {
  const get = vi.spyOn(api, 'getGhost').mockResolvedValue({ ...race, weeks: [], you: null, them: null });
  const { container, unmount } = render(<GhostPanel federationId="f" />);
  expect(await screen.findByText(/once your first week is settled/)).toBeDefined();
  unmount();
  get.mockResolvedValue({ federation_id: 'f', ghost: null, weeks: [], you: null, them: null });
  render(<GhostPanel federationId="f" />);
  await vi.waitFor(() => expect(get).toHaveBeenCalledTimes(2));
  expect(container.textContent).toBe('');
});
