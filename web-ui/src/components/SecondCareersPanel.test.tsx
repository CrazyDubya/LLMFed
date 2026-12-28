// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type SecondCareers } from '../api/client';
import SecondCareersPanel from './SecondCareersPanel';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('brings somebody back in the job you pick', async () => {
  const asking: SecondCareers = { working: [], asking: [{ id: 'l', name: 'Legend', answer_by: '2026-04-27',
    jobs: [{ id: 'commentator', label: 'commentator' }, { id: 'referee', label: 'referee' }] }] };
  vi.spyOn(api, 'getSecondCareers').mockResolvedValue(asking);
  const answer = vi.spyOn(api, 'answerSecondCareer').mockResolvedValue({ asking: [], working: [{ id: 'l', name: 'Legend', job: 'commentator', since: '2026-04-01' }] });
  render(<MemoryRouter><SecondCareersPanel federationId="f" /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Bring Legend back as commentator' }));
  expect(await screen.findByText(/commentator since 2026-04-01/)).toBeDefined();
  expect(answer).toHaveBeenCalledWith('f', 'l', 'commentator');
});
