// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import type { LLMUsageReport } from '../api/client';
import { llmStatusLine } from '../utils/llm';
import LLMPanel from './LLMPanel';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function report(overrides: Partial<LLMUsageReport> = {}, today: Partial<LLMUsageReport['today']> = {}): LLMUsageReport {
  return {
    world_id: 'world-1',
    settings: { mode: 'off', daily_budget_usd: null, overrides: {} },
    server_enabled: true,
    provider: { available: true, provider: 'OpenAIProvider' },
    using_templates: true,
    history: [],
    ...overrides,
    today: {
      date: '2026-12-05',
      calls: 0,
      cost_usd: 0,
      by_feature: {},
      budget_usd: null,
      remaining_usd: null,
      budget_reached: false,
      ...today,
    },
  };
}

function stubApi(reports: LLMUsageReport[]) {
  const puts: unknown[] = [];
  let index = 0;
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/worlds/world-1/llm-usage') {
      const next = reports[Math.min(index, reports.length - 1)];
      index += 1;
      return Response.json(next);
    }
    if (path === '/game/worlds/world-1/llm-settings' && options?.method === 'PUT') {
      puts.push(JSON.parse(String(options.body)));
      return Response.json({ world_id: 'world-1', settings: {}, server_enabled: true });
    }
    return Response.json({ message: 'unexpected' }, { status: 500 });
  });
  vi.stubGlobal('fetch', fetchMock);
  localStorage.setItem('token', 'test-token');
  return { puts, fetchMock };
}

it('shows the world is off and keeps Save disabled until something changes', async () => {
  stubApi([report()]);
  render(<LLMPanel worldId="world-1" />);
  expect(await screen.findByText('Off: this world uses templates.')).toBeDefined();
  expect(screen.getByTestId('llm-spend-today').textContent).toBe('$0.00 today');
  expect((screen.getByRole('radio', { name: /^Off/ }) as HTMLInputElement).checked).toBe(true);
  expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
});

it('saves a mode and budget, then shows the refreshed spend', async () => {
  const live = report(
    { settings: { mode: 'key_moments', daily_budget_usd: 2.5, overrides: {} }, using_templates: false },
    { calls: 3, cost_usd: 0.012, budget_usd: 2.5, remaining_usd: 2.488 },
  );
  const { puts } = stubApi([report(), live]);
  render(<LLMPanel worldId="world-1" />);
  await screen.findByText('Off: this world uses templates.');

  fireEvent.click(screen.getByRole('radio', { name: /^Key moments/ }));
  fireEvent.change(screen.getByLabelText('Daily budget (USD)'), { target: { value: '2.5' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));

  expect(await screen.findByText('Saved.')).toBeDefined();
  expect(puts).toEqual([{ mode: 'key_moments', daily_budget_usd: 2.5 }]);
  expect(screen.getByText('Live: key moments.')).toBeDefined();
  expect(screen.getByTestId('llm-spend-today').textContent).toBe('$0.0120 today of $2.50');
  expect(screen.getByText('3 LLM calls today')).toBeDefined();
});

it('clears the budget when the field is emptied', async () => {
  const { puts } = stubApi([
    report({ settings: { mode: 'full', daily_budget_usd: 1, overrides: {} } }),
    report({ settings: { mode: 'full', daily_budget_usd: null, overrides: {} } }),
  ]);
  render(<LLMPanel worldId="world-1" />);
  const input = await screen.findByLabelText('Daily budget (USD)') as HTMLInputElement;
  expect(input.value).toBe('1');
  fireEvent.change(input, { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await screen.findByText('Saved.');
  expect(puts).toEqual([{ mode: 'full', clear_daily_budget: true }]);
});

it('blocks a negative budget', async () => {
  stubApi([report()]);
  render(<LLMPanel worldId="world-1" />);
  const input = await screen.findByLabelText('Daily budget (USD)');
  fireEvent.change(input, { target: { value: '-1' } });
  expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
  expect(screen.getByText('Enter an amount of 0 or more, or leave it empty.')).toBeDefined();
});

it('keeps to the most a world may spend on this server', async () => {
  stubApi([report({ world_budget_max_usd: 1, settings: { mode: 'full', daily_budget_usd: 1, overrides: {} } })]);
  render(<LLMPanel worldId="world-1" />);
  const input = await screen.findByLabelText('Daily budget (USD)');
  expect(screen.getByText(/A world here can spend up to \$1\.00 a day\./)).toBeDefined();
  for (const value of ['1.5', '']) {
    fireEvent.change(input, { target: { value } });
    expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(true);
    expect(screen.getByText('Enter an amount from 0 to 1.00.')).toBeDefined();
  }
  fireEvent.change(input, { target: { value: '0.5' } });
  expect((screen.getByRole('button', { name: 'Save' }) as HTMLButtonElement).disabled).toBe(false);
});

it('shows an error when the settings cannot load', async () => {
  vi.stubGlobal('fetch', vi.fn(async () => Response.json({ message: 'World not found' }, { status: 404 })));
  render(<LLMPanel worldId="world-1" />);
  expect((await screen.findByRole('alert')).textContent).toBe('Could not load LLM settings: World not found');
});

it('says when the whole server is done for the day', () => {
  expect(llmStatusLine(report({ server_budget_reached: true, settings: { mode: 'full', daily_budget_usd: 1, overrides: {} } })))
    .toBe('The server has spent its AI budget for today, so every world uses templates until midnight UTC.');
});

it('says why a world that wants the LLM is using templates', () => {
  const on = { settings: { mode: 'full' as const, daily_budget_usd: 1, overrides: {} } };
  expect(llmStatusLine(report({ ...on, server_enabled: false })))
    .toBe('The LLM is switched off on the server, so this world uses templates.');
  expect(llmStatusLine(report({ ...on, provider: { available: false, reason: 'no_provider' } })))
    .toBe('No LLM provider is reachable right now, so this world uses templates.');
  expect(llmStatusLine(report(on, { budget_reached: true })))
    .toBe("Today's budget is spent, so this world uses templates until midnight UTC.");
  expect(llmStatusLine(report(on))).toBe('Live: full.');
});

it('warns when calls went to a model the price table does not know', async () => {
  stubApi([report(
    { settings: { mode: 'key_moments', daily_budget_usd: 1, overrides: {} }, using_templates: false },
    { calls: 2, cost_usd: 0.4, budget_usd: 1, remaining_usd: 0.6, unpriced_calls: 2, unpriced_models: ['mystery-model-9'] },
  )]);
  render(<LLMPanel worldId="world-1" />);
  const warning = await screen.findByTestId('llm-price-unknown');
  expect(warning.textContent).toContain('Price unknown for mystery-model-9');
});

it('shows no price warning when every call was priced', async () => {
  stubApi([report({}, { calls: 1, cost_usd: 0.01 })]);
  render(<LLMPanel worldId="world-1" />);
  await screen.findByText('Off: this world uses templates.');
  expect(screen.queryByTestId('llm-price-unknown')).toBeNull();
});

it('toggles per-feature overrides in the Features tab and saves them', async () => {
  const puts: unknown[] = [];
  const initial = report(
    { settings: { mode: 'key_moments', daily_budget_usd: 1.5, overrides: {} }, using_templates: false },
    { calls: 2, cost_usd: 0.14, by_feature: { commentary: { calls: 2, cost_usd: 0.14 } } },
  );
  const saved = report(
    { settings: { mode: 'key_moments', daily_budget_usd: 1.5, overrides: { commentary: false, social: true } }, using_templates: false },
    { calls: 2, cost_usd: 0.14, by_feature: { commentary: { calls: 2, cost_usd: 0.14 } } },
  );
  let usageIndex = 0;
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/worlds/world-1/llm-settings' && (!options?.method || options.method === 'GET')) {
      return Response.json({
        world_id: 'world-1',
        settings: initial.settings,
        modes: ['off', 'key_moments', 'full'],
        features: ['commentary', 'promo', 'social', 'memory', 'character_agency'],
        key_moment_features: ['commentary', 'promo'],
        server_enabled: true,
      });
    }
    if (path === '/game/worlds/world-1/llm-usage') {
      const next = usageIndex === 0 ? initial : saved;
      usageIndex += 1;
      return Response.json(next);
    }
    if (path === '/game/worlds/world-1/llm-settings' && options?.method === 'PUT') {
      puts.push(JSON.parse(String(options.body)));
      return Response.json({ world_id: 'world-1', settings: saved.settings, server_enabled: true });
    }
    return Response.json({ message: 'unexpected' }, { status: 500 });
  }));
  localStorage.setItem('token', 'test-token');

  render(<LLMPanel worldId="world-1" />);
  await screen.findByText('Live: key moments.');

  fireEvent.click(screen.getByRole('tab', { name: 'Features' }));
  expect(screen.getByText('Key Moments (2)')).toBeDefined();
  expect(screen.getByText('Full Only (3)')).toBeDefined();

  const commentaryGroup = screen.getByRole('group', { name: 'Commentary override' });
  fireEvent.click(commentaryGroup.querySelectorAll('button')[0]); // Off

  const socialGroup = screen.getByRole('group', { name: 'Social override' });
  fireEvent.click(socialGroup.querySelectorAll('button')[2]); // On

  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  expect(await screen.findByText('Saved.')).toBeDefined();
  expect(puts).toEqual([{
    mode: 'key_moments',
    daily_budget_usd: 1.5,
    overrides: { commentary: false, social: true },
  }]);
});

it('displays per-feature spend, refused calls, and switches between 7d and 30d history', async () => {
  const requestedPaths: string[] = [];
  const report7 = report(
    {
      settings: { mode: 'key_moments', daily_budget_usd: 1, overrides: {} },
      history: [{ date: '2026-12-05', calls: 4, refused_calls: 2, cost_usd: 0.25, by_feature: {} }],
    },
    {
      calls: 4,
      refused_calls: 2,
      cost_usd: 0.25,
      budget_usd: 1,
      remaining_usd: 0.75,
      by_feature: {
        commentary: { calls: 3, cost_usd: 0.2 },
        promo: { calls: 1, cost_usd: 0.05 },
      },
    },
  );
  const report30 = report(
    {
      settings: { mode: 'key_moments', daily_budget_usd: 1, overrides: {} },
      history: [
        { date: '2026-12-05', calls: 4, refused_calls: 2, cost_usd: 0.25, by_feature: {} },
        { date: '2026-11-12', calls: 1, refused_calls: 0, cost_usd: 0.03, by_feature: {} },
      ],
    },
    report7.today,
  );

  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    requestedPaths.push(path);
    if (path === '/game/worlds/world-1/llm-usage') return Response.json(report7);
    if (path === '/game/worlds/world-1/llm-usage?days=30') return Response.json(report30);
    return Response.json({ message: 'not mocked' }, { status: 404 });
  }));
  localStorage.setItem('token', 'test-token');

  render(<LLMPanel worldId="world-1" />);
  await screen.findByText('Live: key moments.');

  fireEvent.click(screen.getByRole('tab', { name: 'Spend' }));
  expect(screen.getByTestId('llm-refused-calls').textContent).toBe('2');
  expect(screen.getByText('Commentary')).toBeDefined();
  expect(screen.getByText('Promos')).toBeDefined();
  expect(screen.getByText('2026-12-05')).toBeDefined();

  fireEvent.click(screen.getByRole('button', { name: '30d' }));
  expect(await screen.findByText('2026-11-12')).toBeDefined();
  expect(requestedPaths).toContain('/game/worlds/world-1/llm-usage?days=30');
});

it('runs live provider diagnostics from the Provider tab', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/worlds/world-1/llm-usage') return Response.json(report());
    if (path === '/game/worlds/world-1/llm-test' && options?.method === 'POST') {
      return Response.json({
        world_id: 'world-1',
        server_enabled: true,
        configured_provider: 'auto',
        active_provider: 'anthropic',
        ok: true,
        providers: [
          { provider: 'ollama', model: 'long-gemma', configured: true, reachable: false, latency_ms: 4.2, detail: 'Connection refused' },
          { provider: 'anthropic', model: 'claude-sonnet-4-20250514', configured: true, reachable: true, latency_ms: 88.5, detail: null },
        ],
      });
    }
    return Response.json({ message: 'not mocked' }, { status: 404 });
  }));
  localStorage.setItem('token', 'test-token');

  render(<LLMPanel worldId="world-1" />);
  await screen.findByText('Off: this world uses templates.');

  fireEvent.click(screen.getByRole('tab', { name: 'Provider' }));
  fireEvent.click(screen.getByRole('button', { name: 'Test connection' }));

  const results = await screen.findByTestId('llm-test-results');
  expect(results.textContent).toContain('Connected via Anthropic.');
  expect(results.textContent).toContain('88.5 ms');
  expect(results.textContent).toContain('Reachable');
  expect(results.textContent).toContain('Unreachable');
});

it('says what is held for the big night, and saves a change to it', async () => {
  const { puts } = stubApi([report(
    { settings: { mode: 'key_moments', daily_budget_usd: 1, overrides: {}, big_nights: 'yours', big_night_share: 0.3 } },
    { budget_usd: 1, held_usd: 0.3, big_night: { name: 'Clash', date: '2026-03-08' } },
  )]);
  render(<LLMPanel worldId="world-1" />);
  expect(await screen.findByText('Holding $0.30 for Clash on 2026-03-08.')).toBeDefined();
  fireEvent.change(screen.getByLabelText('Save 30% of the budget for'), { target: { value: 'all' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save' }));
  await screen.findByText(/today of/);
  expect(puts).toEqual([{ mode: 'key_moments', daily_budget_usd: 1, big_nights: 'all' }]);
});
