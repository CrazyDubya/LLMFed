// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { api, type AssistantEntry } from '../api/client';
import AssistantPanel from './AssistantPanel';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

const entry = (over: Partial<AssistantEntry> = {}): AssistantEntry => ({
  question: 'Plan my next show', answer: 'The road ahead: Next PPV in 12 days.', written_by_ai: false,
  topics: ['plan'], facts: { plan: ['Next PPV in 12 days.'] }, game_date: '2026-01-04', asked_at: '2026-12-15T05:00:00Z',
  proposal: {
    show_id: 's1', show_name: 'Monday Mayhem', game_date: '2026-01-05', builds_to: 'Summer Clash',
    segments: [{ kind: 'match', reason: '', participants: [{ id: 'a', name: 'Ada Stone' }, { id: 'b', name: 'Bo Reyes' }],
      championship_name: 'World Championship' } as AssistantEntry['proposal'] extends infer P ? P extends { segments: (infer S)[] } ? S : never : never],
  },
  ...over,
});

it('offers starter questions, then shows the answer and the proposed card', async () => {
  vi.spyOn(api, 'getAssistant').mockResolvedValue({ federation_id: 'f', entries: [] });
  const ask = vi.spyOn(api, 'askAssistant').mockResolvedValue(entry());
  render(<MemoryRouter><AssistantPanel federationId="f" /></MemoryRouter>);

  fireEvent.click(await screen.findByRole('button', { name: 'Plan the road to the next PPV' }));
  await waitFor(() => expect(ask).toHaveBeenCalledWith('f', 'Plan the road to the next PPV'));
  expect(await screen.findByText('The road ahead: Next PPV in 12 days.')).toBeDefined();
  expect(screen.getByText('Ada Stone vs Bo Reyes for the World Championship')).toBeDefined();
  const link = screen.getByRole('link', { name: 'Look it over in the card builder' }) as HTMLAnchorElement;
  expect(link.getAttribute('href')).toBe('/show/s1/book');
  expect(screen.queryByRole('button', { name: 'Why did ratings drop?' })).toBeNull();
});

it('asks a typed question and clears the history', async () => {
  vi.spyOn(api, 'getAssistant').mockResolvedValue({ federation_id: 'f', entries: [entry({ proposal: null })] });
  const ask = vi.spyOn(api, 'askAssistant').mockResolvedValue(entry({ question: 'Money?', answer: 'Money: Bank $5.', proposal: null, written_by_ai: true }));
  const clear = vi.spyOn(api, 'clearAssistant').mockResolvedValue({ federation_id: 'f', entries: [] });
  render(<MemoryRouter><AssistantPanel federationId="f" /></MemoryRouter>);

  expect(await screen.findByText('You: Plan my next show')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Question for the assistant'), { target: { value: 'Money?' } });
  fireEvent.click(screen.getByRole('button', { name: 'Ask' }));
  expect(await screen.findByText('Money: Bank $5.')).toBeDefined();
  expect(ask).toHaveBeenCalledWith('f', 'Money?');
  expect(screen.getByText('Written by AI from your records.')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: 'Clear' }));
  await waitFor(() => expect(clear).toHaveBeenCalledWith('f'));
  await waitFor(() => expect(screen.queryAllByTestId('assistant-entry')).toHaveLength(0));
});

it('lists the lookups an answer used as its sources', async () => {
  vi.spyOn(api, 'getAssistant').mockResolvedValue({ federation_id: 'f', entries: [entry({
    question: 'Should Ada face Bo?', answer: 'They have never met.', proposal: null, facts: {},
    lookups: [
      { tool: 'matchup', label: 'Ada Stone vs Bo Reyes', lines: ['Ada Stone and Bo Reyes have never met.'] },
      { tool: 'wrestler', label: 'Ada Stone', lines: ['Ada Stone: face, popularity 70.'] },
    ],
  })] });
  render(<MemoryRouter><AssistantPanel federationId="f" /></MemoryRouter>);

  const sources = await screen.findByTestId('assistant-lookups');
  expect(sources.textContent).toContain('Looked up: Ada Stone vs Bo Reyes, Ada Stone');
  expect(sources.textContent).toContain('Ada Stone: face, popularity 70.');
});

it('shows no sources line for an answer without lookups', async () => {
  vi.spyOn(api, 'getAssistant').mockResolvedValue({ federation_id: 'f', entries: [entry({ proposal: null })] });
  render(<MemoryRouter><AssistantPanel federationId="f" /></MemoryRouter>);
  await screen.findByText('You: Plan my next show');
  expect(screen.queryByTestId('assistant-lookups')).toBeNull();
});

it('confirms what the assistant set up through the usual call', async () => {
  vi.spyOn(api, 'getAssistant').mockResolvedValue({
    federation_id: 'f', entries: [entry({
      proposal: null,
      drafts: [
        { kind: 'talk', label: 'Hear Cal out', why: 'Their morale is 20.', confirm: 'Have the talk',
          body: { wrestler_id: 'cal', approach: 'listen' } },
        { kind: 'feud', label: 'Start a revenge feud', why: 'Close in standing.', confirm: 'Start the feud',
          steps: ['Bea jumps Ada'], body: { kind: 'revenge', protagonist_id: 'ada', antagonist_id: 'bea' } },
      ],
    })],
  });
  const talk = vi.spyOn(api, 'holdTalk').mockResolvedValue({ reply: 'Thanks for asking.' } as Awaited<ReturnType<typeof api.holdTalk>>);
  const feud = vi.spyOn(api, 'startFeudTemplate').mockRejectedValue(new Error('They shook hands.'));
  render(<MemoryRouter><AssistantPanel federationId="f" /></MemoryRouter>);
  fireEvent.click(await screen.findByRole('button', { name: 'Have the talk' }));
  expect(await screen.findByText('Thanks for asking.')).toBeDefined();
  expect(talk).toHaveBeenCalledWith('f', { wrestler_id: 'cal', approach: 'listen' });
  expect(screen.queryByRole('button', { name: 'Have the talk' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Start the feud' }));
  expect(await screen.findByText('They shook hands.')).toBeDefined();
  expect(feud).toHaveBeenCalledWith('f', 'revenge', 'ada', 'bea');
  expect(screen.getByRole('button', { name: 'Start the feud' })).toBeDefined();
});
