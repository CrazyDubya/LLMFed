// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type FranchiseDesk } from '../api/client';
import FranchisePanel from './FranchisePanel';
import { optionLine } from './FranchiseRecord';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const desk = (part: Partial<FranchiseDesk> = {}): FranchiseDesk => ({
  federation_id: 'f', mode: 'cards', people: {}, factors: ['money', 'stars'], plan: null, today: '2026-02-01',
  guidance: {
    priorities: { money: 5, stars: 5 }, boldness: 5,
    limits: { cash_floor: 10000, payroll_max: null, salary_max: null, roster_min: 10, roster_max: 20 },
    protect: [], build_around: [], avoid: [], ask_me: [], if_no_answer: 'decide', answer_days: 7, notes: '',
  },
  kinds: { signing: 'Signing wrestlers', culture: 'How the locker room is run' },
  queue: [], queue_done: [], waiting: [], decisions: [],
  moves: [
    { key: 'sign', label: 'Sign a wrestler', needs: ['wrestler_id'] },
    { key: 'set_prices', label: 'Set prices and production', needs: [] },
    { key: 'change_guidance', label: 'Change the guidance', needs: ['guidance'] },
  ],
  whens: [
    { key: 'now', label: 'As soon as possible', needs: [] },
    { key: 'cash_over', label: 'When we have at least', needs: ['amount'] },
  ],
  choices: {
    roster: [{ id: 'w1', name: 'Ace', popularity: 60 }], free_agents: [{ id: 'w2', name: 'Bo', popularity: 40 }],
    titles: [], tiers: [], regions: [], cultures: [], plans: [],
  },
  ...part,
});
const order = (id: string, what: string) => ({
  id, move: 'sign', what, when_text: 'As soon as possible', fallback: 'wait' as const, repeat: 'never' as const,
  expires_on: null, after_order_id: null, status: 'queued', tries: 0, note: null, finished_on: null,
});

it('turns autopilot on and saves guidance', async () => {
  vi.spyOn(api, 'getFranchise').mockResolvedValue(desk());
  const save = vi.spyOn(api, 'setFranchiseGuidance').mockResolvedValue(desk({ mode: 'on' }));
  render(<FranchisePanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Always' }));
  await waitFor(() => expect(screen.getByRole('button', { name: 'Always' }).getAttribute('aria-pressed')).toBe('true'));
  expect(save).toHaveBeenCalledWith('f', { mode: 'on' });

  fireEvent.change(screen.getByRole('slider', { name: /^Star power/ }), { target: { value: '9' } });
  fireEvent.click(screen.getByRole('checkbox', { name: 'Signing wrestlers' }));
  fireEvent.change(screen.getByRole('combobox', { name: 'Protect' }), { target: { value: 'w1' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save guidance' }));
  await screen.findByText('Saved.');
  const sent = save.mock.calls[1][1].guidance!;
  expect(sent).toMatchObject({ priorities: { money: 5, stars: 9 }, ask_me: ['signing'], protect: ['w1'] });
  expect(screen.getByRole('button', { name: 'Remove Ace from Protect' })).toBeDefined();
});

it('plans a move with its moment and what to do if it fails', async () => {
  vi.spyOn(api, 'getFranchise').mockResolvedValue(desk());
  const add = vi.spyOn(api, 'addFranchiseOrder').mockResolvedValue(desk({ queue: [order('o1', 'Sign a wrestler: Bo')] }));
  render(<FranchisePanel federationId="f" />);
  const move = await screen.findByLabelText('Plan a move');
  expect(within(move).queryByText('Change the guidance')).toBeNull();
  fireEvent.change(move, { target: { value: 'sign' } });
  const button = screen.getByRole('button', { name: 'Add to the queue' }) as HTMLButtonElement;
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Who'), { target: { value: 'w2' } });
  fireEvent.change(screen.getByLabelText('When'), { target: { value: 'cash_over' } });
  expect(button.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Amount ($)'), { target: { value: '50000' } });
  fireEvent.change(screen.getByLabelText("If it can't be done"), { target: { value: 'ask' } });
  fireEvent.click(button);
  expect(await screen.findByText('1. Sign a wrestler: Bo')).toBeDefined();
  expect(add).toHaveBeenCalledWith('f', {
    move: 'sign', params: { wrestler_id: 'w2' }, when: { type: 'cash_over', amount: 50000 }, fallback: 'ask', repeat: 'never',
  });
});

it('reorders the queue and takes a move out', async () => {
  vi.spyOn(api, 'getFranchise').mockResolvedValue(desk({ queue: [order('o1', 'First'), order('o2', 'Second')] }));
  const reorder = vi.spyOn(api, 'reorderFranchise').mockResolvedValue(desk({ queue: [order('o2', 'Second'), order('o1', 'First')] }));
  const cancel = vi.spyOn(api, 'cancelFranchiseOrder').mockResolvedValue(desk());
  render(<FranchisePanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Move "Second" up' }));
  expect(await screen.findByText('1. Second')).toBeDefined();
  expect(reorder).toHaveBeenCalledWith('f', ['o2', 'o1']);
  fireEvent.click(screen.getByRole('button', { name: 'Take "First" out' }));
  await screen.findByText('Nothing planned yet.');
  expect(cancel).toHaveBeenCalledWith('f', 'o1');
});

it('puts a kept decision to the owner and shows why others were made', async () => {
  const base = { game_date: '2026-02-01', kind: 'signing', source: 'guidance', answer_by: null, outcome: null };
  vi.spyOn(api, 'getFranchise').mockResolvedValue(desk({
    waiting: [{ ...base, id: 'd1', status: 'waiting', headline: 'Who should we sign?', reason: 'It would pick: Bo.', weight: 2,
      answer_by: '2026-02-08', options: [{ key: 'w2', label: 'Bo at $900 a week' }, { key: 'x', label: 'Cy', blocked: 'too dear' }, { key: 'nothing', label: 'Nobody' }] }],
    decisions: [
      { ...base, id: 'd2', status: 'done', headline: 'Signed Di.', reason: 'Best for star power.', weight: 2, options: [], outcome: 'Di went 4-1.' },
      { ...base, id: 'd3', status: 'done', headline: 'Booked Tuesday.', reason: null, weight: 1, options: [] },
    ],
  }));
  const answer = vi.spyOn(api, 'answerFranchise').mockResolvedValue(desk());
  render(<FranchisePanel federationId="f" />);
  expect(await screen.findByText('It decides for you on 2026-02-08.')).toBeDefined();
  expect(screen.queryByRole('button', { name: 'Cy' })).toBeNull();
  expect(screen.getByText('What came of it: Di went 4-1.')).toBeDefined();
  expect(screen.queryByText(/Booked Tuesday/)).toBeNull();
  fireEvent.click(screen.getByRole('checkbox', { name: 'Show the routine ones' }));
  expect(screen.getByText(/Booked Tuesday/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Bo at $900 a week' }));
  await waitFor(() => expect(screen.queryByText('Who should we sign?')).toBeNull());
  expect(answer).toHaveBeenCalledWith('f', 'd1', 'w2');
});

it('shows a refusal without losing the screen', async () => {
  vi.spyOn(api, 'getFranchise').mockResolvedValue(desk());
  vi.spyOn(api, 'setFranchiseGuidance').mockRejectedValue(new Error('Boldness is a number from 0 to 10.'));
  render(<FranchisePanel federationId="f" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Save guidance' }));
  expect((await screen.findByRole('alert')).textContent).toContain('Boldness is a number');
  expect(screen.getByRole('heading', { name: 'The queue' })).toBeDefined();
});

it('words what an option had going for it', () => {
  expect(optionLine({ key: 'a', label: 'Bo', for: ['stars'], against: ['money'] })).toBe('Bo (for: stars; against: money)');
  expect(optionLine({ key: 'a', label: 'Cy', blocked: 'too dear' })).toBe('Cy: ruled out, too dear');
});
