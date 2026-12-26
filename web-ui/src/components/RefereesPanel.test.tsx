// @vitest-environment jsdom
import { cleanup, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import RefereesPanel from './RefereesPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('lists active referees with their kind and matches worked', async () => {
  vi.spyOn(api, 'getReferees').mockResolvedValue({
    federation_id: 'f',
    referees: [
      { id: 'r1', name: 'Earl Hebner', trait: 'strict', label: 'Strict: catches cheating and disqualifies for it', active: true, matches: 12 },
      { id: 'r2', name: 'Gone Ref', trait: 'lenient', label: 'Lenient: lets a lot go', active: false, matches: 3 },
      { id: 'r3', name: 'Dana Rios', trait: 'slow_count', label: 'Slow count: more near-falls', active: true, matches: 1 },
    ],
  });
  render(<RefereesPanel federationId="f" />);
  const rows = await screen.findAllByTestId('referee-row');
  expect(rows.map(r => r.textContent)).toEqual([
    'Earl HebnerStrict: catches cheating and disqualifies for it · 12 matches',
    'Dana RiosSlow count: more near-falls · 1 match',
  ]);
});
