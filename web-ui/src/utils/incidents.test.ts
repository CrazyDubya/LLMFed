import { describe, expect, it } from 'vitest';
import type { BackstageIncident } from '../api/client';
import { closedLine, responseLabel, whoLine } from './incidents';

const base: BackstageIncident = {
  id: 'i1', kind: 'fight', label: 'Fight', wrestler: { id: 'a', name: 'Ace' }, other: { id: 'b', name: 'Brick' },
  occurred_on: '2026-04-01', summary: 'They fought.', status: 'open', response: null, handled_on: null,
  outcome: null, fine_amount: null, suspended_until: null, storyline_id: null,
  responses: ['fine', 'suspend', 'talk', 'storyline'], fine_preview: 3200, ignored_on: '2026-04-08',
};

describe('incident lines', () => {
  it('shows the fine on its button', () => {
    expect(responseLabel(base, 'fine')).toBe('Fine $3,200');
    expect(responseLabel(base, 'storyline')).toBe('Make it a storyline');
  });

  it('names who was involved', () => {
    expect(whoLine(base)).toBe('Ace and Brick');
    expect(whoLine({ ...base, other: null })).toBe('Ace');
  });

  it('says how it ended', () => {
    expect(closedLine({ ...base, status: 'ignored' })).toMatch(/noticed/);
    expect(closedLine({ ...base, status: 'handled', outcome: 'Ace was fined $3,200.' })).toBe('Ace was fined $3,200.');
  });
});
