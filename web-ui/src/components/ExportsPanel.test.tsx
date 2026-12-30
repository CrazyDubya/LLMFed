// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import ExportsPanel from './ExportsPanel';

const created: string[] = [];

beforeEach(() => {
  created.length = 0;
  vi.stubGlobal('URL', { ...URL, createObjectURL: () => 'blob:x', revokeObjectURL: () => undefined });
  vi.spyOn(HTMLAnchorElement.prototype, 'click').mockImplementation(function (this: HTMLAnchorElement) {
    created.push(this.download);
  });
});

afterEach(() => {
  cleanup();
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

it('downloads the roster as a CSV named for the promotion', async () => {
  const get = vi.spyOn(api, 'exportCsv').mockResolvedValue('name,popularity\nAce,80\nBea,60\n');
  render(<ExportsPanel federationId="f" federationName="Night Fight!" />);
  fireEvent.click(screen.getByRole('button', { name: 'Download roster' }));
  expect(await screen.findByText('Saved 2 rows.')).toBeDefined();
  expect(get).toHaveBeenCalledWith('f', 'roster', {});
  expect(created).toEqual(['night-fight-roster.csv']);
});

it('sends the dates with results and says when there is nothing yet', async () => {
  const get = vi.spyOn(api, 'exportCsv').mockResolvedValue('date,show\n');
  render(<ExportsPanel federationId="f" />);
  fireEvent.change(screen.getByLabelText('From'), { target: { value: '2026-02-01' } });
  fireEvent.click(screen.getByRole('button', { name: 'Download results' }));
  expect(await screen.findByText('Saved, but there was nothing to list yet.')).toBeDefined();
  expect(get).toHaveBeenCalledWith('f', 'results', { since: '2026-02-01', until: undefined });
});

it('shows the reason when a download fails', async () => {
  vi.spyOn(api, 'exportCsv').mockRejectedValue(new Error('Dates look like 2026-06-01.'));
  render(<ExportsPanel federationId="f" />);
  fireEvent.click(screen.getByRole('button', { name: 'Download shows' }));
  expect(await screen.findByText('Dates look like 2026-06-01.')).toBeDefined();
});
