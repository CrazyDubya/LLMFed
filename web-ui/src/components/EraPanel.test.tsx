// @vitest-environment jsdom
import type { ReactElement } from 'react';
import { MemoryRouter } from 'react-router-dom';
import { cleanup, fireEvent, render as bare, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type EraRunView, type EraRuns } from '../api/client';
import EraPanel from './EraPanel';

const setGame = vi.fn();
const navigate = vi.fn();
vi.mock('../context/GameContext', () => ({ useGame: () => ({ setGame }) }));
vi.mock('react-router-dom', async () => ({ ...await vi.importActual<typeof import('react-router-dom')>('react-router-dom'), useNavigate: () => navigate }));
const render = (ui: ReactElement) => bare(<MemoryRouter>{ui}</MemoryRouter>);

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const run = (part: Partial<EraRunView> = {}): EraRunView => ({
  id: 'r1', name: 'Ours', status: 'ready', note: null, began: 2026, year: 2026, until: 2126, stop_on: [], stopping: false,
  houses: [{ id: 1, name: 'Ann Pro', short: 'AP', style: 'sport', founded: 2026, generation: 1, owner: 'Ann Vale', since: 2026, prestige: 40, fans: 90,
    customs: ['Losers buy supper.'], event: null, fallen: null, regent: null, hall: 0, seat: 'Ann', mine: true, titles: [{ name: 'AP World', holder: 'Bo', lineage: 3 }] }],
  mine: { id: 1, name: 'Ann Pro', cash: 900, will: null, note: null, read: null, terms: [], owner: { name: 'Ann Vale', age: 36, since: 2026 },
    heirs: [{ name: 'Una Vale', born: 2015, age: 11, relation: 'child' }, { name: 'Kit Moss', born: 2004, age: 22, relation: 'protégé' }],
    titles: [{ id: 7, name: 'AP World' }], enemies: [{ id: 2, name: 'Iron Pro', feeling: -60 }] },
  era: { name: 'The Age of Vows', began: 2026, rules: [{ key: 'danger', means: 'how much the ring is allowed to hurt', value: 0.6, low: 0, high: 1, first: 0.35 }],
    laws: [{ name: 'The Clean Mat', year: 2050, by: 'Ann Pro', why: 'Too many careers were ending on stretchers.', share: 0.6, changes: { danger: -0.3 }, kind: null, times: 1 }] },
  records: { match: { rating: 4.9, what: 'Bo beat Cy', house: 'Ann Pro', year: 2040 } }, books: [], totals: {},
  wishes: [{ title: 'Something nobody has seen', why: 'It keeps coming back.', could: 'New match kinds.', year: 2090, first: 2060, times: 2, tried: [{ year: 2060, did: 'made The Honest Contest' }], request: 'Something nobody has seen\n\nFrom Ours' }],
  legends: [{ id: 3, name: 'Bo', year: 2060, tale: 'They say Bo held every belt there was.', true: { house: 'Ann Pro', reigns: 2, wins: 40, debut: 2030, retired: 2060 } }],
  moments: [{ id: 'm0', year: 2026, label: 'Where it began', now: false }, { id: 'm1', year: 2026, label: 'Now', now: true }], pages: {}, ...part,
});
const list = (part: Partial<EraRuns> = {}): EraRuns => ({
  runs: [], host: true, longest: 1_000_000, stops: { handover: 'When my franchise changes hands', fall: 'When my franchise closes' }, from_year: 2026,
  came_from: null, estate: null, worlds: [], ...part,
});

it('copies the world, takes a will and a note, then starts', async () => {
  vi.spyOn(api, 'getEraRuns').mockResolvedValue(list());
  const get = vi.spyOn(api, 'getEraRun').mockResolvedValue(run());
  const create = vi.spyOn(api, 'createEraRun').mockResolvedValue(run());
  const save = vi.spyOn(api, 'saveEraEstate').mockResolvedValue(run());
  const go = vi.spyOn(api, 'goEraRun').mockResolvedValue(run({ status: 'running' }));
  render(<EraPanel worldId="w" />);
  fireEvent.change(await screen.findByLabelText('Seasons to play'), { target: { value: '1000000' } });
  fireEvent.click(screen.getByRole('button', { name: 'Copy this world' }));
  await waitFor(() => expect(create).toHaveBeenCalledWith('w', { years: 1_000_000, stop_on: ['handover'] }));

  fireEvent.click(await screen.findByRole('radio', { name: /Kit Moss/ }));
  fireEvent.change(screen.getByLabelText('Share for Una Vale in percent'), { target: { value: '20' } });
  fireEvent.click(screen.getByRole('checkbox', { name: 'The AP World is never retired.' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'No deals with Iron Pro, ever.' }));
  fireEvent.change(screen.getByLabelText(/A private note to Kit Moss/), { target: { value: 'Check the piano.' } });
  fireEvent.change(screen.getByLabelText('What the note is about'), { target: { value: 'money' } });
  fireEvent.click(screen.getByRole('button', { name: 'Seal it' }));
  await waitFor(() => expect(save).toHaveBeenCalled());
  expect(save.mock.calls[0][2]).toEqual({
    will: { heir: 'Kit Moss', shares: { 'Una Vale': 0.2 }, cut: [], words: '',
      terms: [{ kind: 'title', what: 7, say: 'The AP World is never retired.' }, { kind: 'enemy', what: 2, say: 'No deals with Iron Pro, ever.' }] },
    note: { text: 'Check the piano.', about: ['money'] },
  });

  get.mockResolvedValue(run({ status: 'running', year: 2060 }));
  await waitFor(() => expect((screen.getByRole('button', { name: 'Start' }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole('button', { name: 'Start' }));
  expect(await screen.findByText(/Playing. It's 2060, on the way to 2126/)).toBeDefined();
  expect(go).toHaveBeenCalledWith('w', 'r1', { stop_on: ['handover'] });
  expect(screen.queryByText(/Who follows you/)).toBeNull(); // no changing a will while it plays
});

it('reads the history and comes back with new keys for the agents', async () => {
  vi.spyOn(api, 'getEraRuns').mockResolvedValue(list({ runs: [run()] }));
  vi.spyOn(api, 'getEraRun').mockResolvedValue(run({ year: 2126, moments: [{ id: 'm0', year: 2026, label: 'Where it began', now: false }, { id: 'm1', year: 2126, label: 'Now', now: true }] }));
  const pages = vi.spyOn(api, 'getEraPages').mockImplementation(async (_w, _r, kind, before) => (kind === 'era'
    ? { before: null, pages: [{ kind: 'era', year: 2050, name: 'The First Age', from: 2026, to: 2050, ended_by: { act: 'add', name: 'The Clean Mat', why: 'Too many careers were ending on stretchers.', by: 'Ann Pro', share: 0.61 } }] }
    : { before: before ? null : 2125, pages: [{ kind: 'season', year: before ? 2124 : 2125, news: [{ text: before ? 'An older story.' : 'A quiet revolution.', weight: 3 }],
      standings: [{ id: 1, name: 'Ann Pro', owner: 'Una Vale', prestige: 60, fans: 100, rating: 3.4, cash: 1200 }],
      handovers: [{ year: 2125, house: 1, house_name: 'Ann Pro', from: 'Ann Vale', to: 'Una Vale', why: 'died', steps: ['Kit Moss fights the will and settles for money.'] }],
      decisions: [{ kind: 'style', pick: 'Stay a house of sport', why: 'Best for tradition.', options: [{ key: 'a', label: 'Stay' }, { key: 'b', label: 'Change' }] as never }] }] }));
  const back = vi.spyOn(api, 'returnFromEra').mockResolvedValue({ world_id: 'w2', name: 'Ours, 2126', agents: [{ name: 'Robo', federation: 'Robo Pro', token: 'key-1' }] });
  render(<EraPanel worldId="w" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Seasons' }));
  expect((await screen.findAllByText(/A quiet revolution/)).length).toBe(2);
  expect(screen.getByText(/Kit Moss fights the will/)).toBeDefined();
  expect(screen.getByText(/\$1,200 thousand/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Further back' }));
  expect((await screen.findAllByText(/An older story/)).length).toBe(2);
  expect(pages).toHaveBeenLastCalledWith('w', 'r1', 'season', 2125);
  fireEvent.click(screen.getByRole('button', { name: 'Eras' }));
  expect(await screen.findByText(/Ann Pro led it, with 61% behind it/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Legends' }));
  expect(screen.getByText('They say Bo held every belt there was.')).toBeDefined();
  expect(screen.getByText(/won 2 titles/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Laws and records' }));
  expect(screen.getByText(/more than at the start/)).toBeDefined();
  const write = vi.fn().mockResolvedValue(undefined);
  Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: write } });
  fireEvent.click(screen.getByRole('button', { name: 'Wishes' }));
  expect(screen.getByText(/asked 2 times/)).toBeDefined();
  fireEvent.click(screen.getByRole('button', { name: 'Copy as a request' }));
  expect(await screen.findByRole('button', { name: 'Copied' })).toBeDefined();
  expect(write).toHaveBeenCalledWith(expect.stringContaining('From Ours'));
  fireEvent.click(screen.getByRole('button', { name: 'Make that world' }));
  const status = await screen.findByRole('status');
  expect(within(status).getByText(/Robo needs this new key/).textContent).toContain('key-1');
  expect(back).toHaveBeenCalledWith('w', 'r1', 'm1', 'Ours, 2126');
  const me = { id: 'p2', player_type: 'promoter' } as Awaited<ReturnType<typeof api.getMyPlayer>>;
  vi.spyOn(api, 'getMyPlayer').mockResolvedValue(me);
  fireEvent.click(screen.getByRole('button', { name: 'Open Ours, 2126' }));
  await waitFor(() => expect(navigate).toHaveBeenCalledWith('/promoter'));
  expect(setGame).toHaveBeenCalledWith('w2', me, ['w']);
});

it('shows the heir their life and the note only they can read, and leaves starting to the host', async () => {
  vi.spyOn(api, 'getEraRuns').mockResolvedValue(list({
    host: false, from_year: 2126, came_from: { year: 2126, era: 'The Age of Vows', year_offset: 0 },
    estate: { generation: 3, since: 2110, terms: [{ say: 'The school stays open.' }], regent: null,
      life: { name: 'Una Vale', born: 2090, events: [{ year: 2100, age: 10, what: 'Learned to fall.' }], memories: [{ year: 2100, about: 'Learned to fall.', wrong: 'They remember it as worse than it was.' }] },
      note: { by: 'Ann Vale', to: 'Una Vale', year: 2110, text: 'The deed is behind the clock.', treated: 'misread', why: 'Una Vale thought it was about money.' } },
  }));
  render(<EraPanel worldId="w" />);
  expect((await screen.findByRole('heading', { name: 'You are Una Vale' }))).toBeDefined();
  expect(screen.getByText('The deed is behind the clock.')).toBeDefined();
  expect(screen.getByText(/Una Vale thought it was about money/)).toBeDefined();
  expect(screen.getByLabelText('What you remember wrongly').textContent).toContain('worse than it was');
  expect(screen.queryByRole('button', { name: 'Copy this world' })).toBeNull();
});

it('says so when a file is not an heir sheet, and asks twice before removing a run', async () => {
  vi.spyOn(api, 'getEraRuns').mockResolvedValue(list({ runs: [run()] }));
  vi.spyOn(api, 'getEraRun').mockResolvedValue(run());
  const heir = vi.spyOn(api, 'saveEraHeir').mockResolvedValue(run());
  const remove = vi.spyOn(api, 'removeEraRun').mockResolvedValue(undefined);
  render(<EraPanel worldId="w" />);
  const input = await screen.findByLabelText('Bring a life for Una');
  fireEvent.change(input, { target: { files: [new File(['nope'], 'x.json')] } });
  expect((await screen.findByText("That file isn't an heir sheet.")).getAttribute('role')).toBe('alert');
  fireEvent.change(input, { target: { files: [new File(['{"version":1}'], 'x.json')] } });
  await waitFor(() => expect(heir).toHaveBeenCalledWith('w', 'r1', 'Una Vale', { version: 1 }));
  await waitFor(() => expect((screen.getByRole('button', { name: 'Remove this run' }) as HTMLButtonElement).disabled).toBe(false));
  fireEvent.click(screen.getByRole('button', { name: 'Remove this run' }));
  expect(remove).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Remove it and its history for good' }));
  await waitFor(() => expect(remove).toHaveBeenCalledWith('w', 'r1'));
});
