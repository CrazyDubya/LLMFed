// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type RoadAgent, type RoadAgents } from '../api/client';
import RoadAgentsPanel from './RoadAgentsPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });
const old: RoadAgent = { id: 'o', name: 'Old Hand', speciality: 'teams', label: 'Tag teams', suits: 'tag matches', reads: 80, worth: 0.28, retired: true };
const empty: RoadAgents = { agents: [], candidates: [old], most: 3, wage: 600, a_night: 2, matches: [{ match_id: 'm', names: ['Ana', 'Bo'], agent_id: null, suited: [] }] };

it('hires an old hand and gives them a match', async () => {
  const hired: RoadAgents = { ...empty, agents: [old], candidates: [], matches: [{ ...empty.matches[0], suited: ['o'] }] };
  vi.spyOn(api, 'getRoadAgents').mockResolvedValue(empty);
  const hire = vi.spyOn(api, 'hireRoadAgent').mockResolvedValue(hired);
  const assign = vi.spyOn(api, 'assignRoadAgent').mockResolvedValue({ ...hired, matches: [{ ...hired.matches[0], agent_id: 'o' }] });
  render(<RoadAgentsPanel federationId="f" showId="s" cardKey="1" />);
  fireEvent.click(await screen.findByRole('button', { name: 'Who wants the job?' }));
  fireEvent.click(screen.getByRole('button', { name: 'Hire Old Hand' }));
  const pick = await screen.findByLabelText('Who lays out Ana vs Bo');
  expect(hire).toHaveBeenCalledWith('f', 's', 'o');
  expect(screen.getByText('Old Hand (their kind of match)')).toBeDefined();
  fireEvent.change(pick, { target: { value: 'o' } });
  await waitFor(() => expect(assign).toHaveBeenCalledWith('s', 'm', 'o'));
});
