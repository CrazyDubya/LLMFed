// @vitest-environment jsdom
import { cleanup, fireEvent, screen, waitFor } from '@testing-library/react';
import { renderWithQuery } from '../test/query';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type WorkshopView, type WorkshopWrestler } from '../api/client';
import WorkshopPanel from './WorkshopPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const STATS = ['power', 'speed', 'technical', 'aerial', 'brawling', 'submission', 'stamina', 'toughness',
  'charisma', 'mic_skill', 'psychology', 'selling'];

const ada: WorkshopWrestler = {
  id: 'w1', name: 'Ada Stone', gender: 'female', alignment: 'face', weight_class: 'middleweight', age: 27,
  hometown: null, gimmick: 'Quiet and tough.', catchphrase: null, entrance_music: null, finisher_name: 'Rockfall',
  finisher_type: 'power', is_player: false, created_here: false, stats: {},
};

const view = (over: Partial<WorkshopView> = {}): WorkshopView => ({
  rules: {
    stats: STATS, stat_min: 20, stat_max: 90, stat_budget: 600, creates_per_week: 3, creates_left: 3,
    genders: ['male', 'female', 'non_binary'], alignments: ['face', 'heel', 'tweener'],
    weight_classes: ['lightweight', 'heavyweight'], finisher_types: ['power', 'submission', 'aerial'],
    title_divisions: ['men', 'women', 'open'], title_weight_classes: ['heavyweight', 'open'], max_titles: 10,
    titles: 1, imports_allowed: true,
    text_limits: { name: 60, hometown: 80, gimmick: 400, catchphrase: 160, entrance_music: 120, finisher_name: 60 },
  },
  wrestlers: [ada],
  titles: [{ id: 't1', name: 'Grand Title', division: 'open', weight_class: null, is_tag_team: false, prestige: 70,
    holder_name: 'Ada Stone' }],
  ...over,
});

it('creates a wrestler within the stat budget', async () => {
  vi.spyOn(api, 'getWorkshop').mockResolvedValue(view());
  const made = { ...ada, id: 'w2', name: 'Nova Reign' };
  const create = vi.spyOn(api, 'createWrestler').mockResolvedValue({ ...view({ wrestlers: [ada, made] }), wrestler: made });
  renderWithQuery(<WorkshopPanel federationId="f" />);

  expect((await screen.findByTestId('budget-left')).textContent).toBe('0 of 600 points left');
  fireEvent.change(screen.getByLabelText('Power stat'), { target: { value: '90' } });
  expect(screen.getByTestId('budget-left').textContent).toBe('40 over the budget of 600');
  const submit = screen.getByRole('button', { name: 'Create wrestler' }) as HTMLButtonElement;
  fireEvent.change(screen.getByLabelText('Name'), { target: { value: 'Nova Reign' } });
  expect(submit.disabled).toBe(true);
  fireEvent.change(screen.getByLabelText('Power stat'), { target: { value: '30' } });
  expect(submit.disabled).toBe(false);
  fireEvent.click(submit);
  await waitFor(() => expect(create).toHaveBeenCalled());
  expect(create.mock.calls[0][1]).toMatchObject({ name: 'Nova Reign', stats: { power: 30, speed: 50 } });
  expect(await screen.findByText('Nova Reign joined the roster.')).toBeDefined();
});

it('edits a wrestler and asks before retiring a title', async () => {
  vi.spyOn(api, 'getWorkshop').mockResolvedValue(view());
  const edit = vi.spyOn(api, 'editWrestler').mockResolvedValue({ wrestler: { ...ada, name: 'Ada Granite' } });
  const retire = vi.spyOn(api, 'retireTitle').mockResolvedValue(view({ titles: [] }));
  renderWithQuery(<WorkshopPanel federationId="f" />);

  fireEvent.click(await screen.findByRole('button', { name: 'Edit Ada Stone' }));
  fireEvent.change(screen.getByDisplayValue('Ada Stone'), { target: { value: 'Ada Granite' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save changes' }));
  await waitFor(() => expect(edit).toHaveBeenCalledWith('f', 'w1', expect.objectContaining({ name: 'Ada Granite' })));
  expect(await screen.findByText(/Ada Granite/)).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Retire Grand Title' }));
  expect(retire).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Retire for good' }));
  await waitFor(() => expect(retire).toHaveBeenCalledWith('f', 't1'));
  await waitFor(() => expect(screen.queryByText(/Grand Title/)).toBeNull());
});

it('says imports are off in a shared world', async () => {
  vi.spyOn(api, 'getWorkshop').mockResolvedValue(view({ rules: { ...view().rules, imports_allowed: false } }));
  renderWithQuery(<WorkshopPanel federationId="f" />);
  expect(await screen.findByText('Imports are off in this shared world.')).toBeDefined();
  expect(screen.queryByLabelText('Roster file to import')).toBeNull();
});
