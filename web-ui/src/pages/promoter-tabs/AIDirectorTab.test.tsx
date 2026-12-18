// @vitest-environment jsdom
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import AIDirectorTab from './AIDirectorTab';

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.unstubAllGlobals();
});

function stubDirectorApi() {
  const calls: Array<{ path: string; method: string; body?: unknown }> = [];
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    const method = options?.method ?? 'GET';
    const body = options?.body ? JSON.parse(String(options.body)) : undefined;
    calls.push({ path, method, body });

    if (path === '/game/worlds/w-1/llm-settings' && method === 'GET') {
      return Response.json({
        world_id: 'w-1',
        settings: { mode: 'key_moments', daily_budget_usd: 2.5, overrides: {} },
        server_enabled: true,
        modes: ['off', 'key_moments', 'all'],
        features: ['commentary', 'promo'],
        key_moment_features: ['commentary', 'promo'],
        provider_config: {
          access_mode: 'byok',
          provider: 'anthropic',
          model: 'claude-sonnet-4-20250514',
          has_api_key: true,
          key_hint: 'sk-ant-••••8f2a',
          subscription_tier: null,
          tier_label: null,
          api_base: null,
          last_test_ok: null,
          last_test_latency_ms: null,
          last_test_error: null,
          last_tested_at: null,
        },
        available_providers: [
          { id: 'anthropic', label: 'Anthropic', requires_key: true, models: ['claude-sonnet-4-20250514'] },
          { id: 'openai', label: 'OpenAI', requires_key: true, models: ['gpt-4o-mini'] },
        ],
        subscription_tiers: [
          {
            id: 'starter',
            label: 'Starter — Fast Storyteller',
            tagline: 'Fast & affordable',
            badge: 'Starter',
            description: 'Quick promos and commentary.',
            recommended_daily_budget_usd: 0.75,
            available: true,
          },
          {
            id: 'pro',
            label: 'Pro — Creative Director',
            tagline: 'Balanced storytelling',
            badge: 'Popular',
            description: 'Balanced storytelling.',
            recommended_daily_budget_usd: 2.5,
            available: true,
          },
        ],
      });
    }

    if (path.startsWith('/game/worlds/w-1/llm-usage') && method === 'GET') {
      return Response.json({
        world_id: 'w-1',
        settings: { mode: 'key_moments', daily_budget_usd: 2.5, overrides: {} },
        server_enabled: true,
        provider: { available: true, provider: 'AnthropicProvider' },
        using_templates: false,
        today: {
          date: '2026-05-14',
          calls: 4,
          cost_usd: 0.42,
          refused: 0,
          by_feature: { commentary: { calls: 2, cost_usd: 0.25 } },
          budget_usd: 2.5,
          remaining_usd: 2.08,
          budget_reached: false,
        },
        history: [{ date: '2026-05-14', calls: 4, cost_usd: 0.42, refused: 0 }],
      });
    }

    if (path === '/game/worlds/w-1/llm-test' && method === 'POST') {
      return Response.json({
        ok: true,
        access_mode: 'byok',
        provider: 'anthropic',
        model: 'claude-sonnet-4-20250514',
        latency_ms: 215,
        detail: 'Connected in 215 ms',
      });
    }

    if (path === '/game/worlds/w-1/llm-provider' && method === 'PUT') {
      return Response.json({
        access_mode: body?.access_mode ?? 'managed',
        subscription_tier: body?.subscription_tier ?? 'pro',
        tier_label: 'Pro — Creative Director',
        has_api_key: false,
        key_hint: null,
      });
    }

    if (path === '/game/worlds/w-1/llm-settings' && method === 'PUT') {
      return Response.json({
        world_id: 'w-1',
        settings: { mode: body?.mode ?? 'key_moments', daily_budget_usd: body?.daily_budget_usd ?? 2.5, overrides: {} },
      });
    }

    if (path === '/game/worlds/w-1/wrestlers/wr-1/creative-direction' && method === 'GET') {
      return Response.json({
        wrestler: { id: 'wr-1', name: 'Jackson Vane', alignment: 'heel', popularity: 88, finisher_name: 'Crown Breaker' },
        voice_style: {
          gimmick_name: 'Iron Crown',
          archetype: 'technician',
          vocabulary: 'elaborate',
          cadence: 'slow burn',
          promo_tempo: 'methodical',
          speech_patterns: ['Third person'],
          catchphrases: ['The crown never rusts'],
        },
        backstory: {
          wrestling_motivation: 'Prove dominance',
          pre_wrestling_career: 'Amateur wrestler',
          family_situation: 'Lone wolf',
          origin_story: 'Forged in the indies.',
          personal_struggles: [],
          real_personality: {},
        },
        memories: [
          {
            id: 'mem-1',
            tier: 2,
            period_start: '2026-05-01',
            period_end: '2026-05-14',
            label: 'May 2026',
            summary: 'Defended title at Bloodline PPV.',
            source: 'llm',
            created_date: '2026-05-14',
          },
        ],
        assembled_prompt: 'You are Jackson Vane. Speak with elaborate vocabulary.',
        estimated_tokens: 42,
        options: {
          vocabularies: ['elaborate', 'streetwise'],
          cadences: ['slow burn', 'rapid fire'],
          promo_tempos: ['methodical', 'explosive'],
          speech_patterns: ['Third person', 'Whispering'],
          family_situations: ['Lone wolf'],
          motivations: ['Prove dominance'],
        },
      });
    }

    if (path === '/game/worlds/w-1/wrestlers/wr-1/voice-style' && method === 'PUT') {
      return Response.json({
        wrestler: { id: 'wr-1', name: 'Jackson Vane', alignment: 'heel', popularity: 88, finisher_name: 'Crown Breaker' },
        voice_style: {
          gimmick_name: 'Iron Crown',
          archetype: 'technician',
          ...body,
        },
        backstory: {
          wrestling_motivation: 'Prove dominance',
          pre_wrestling_career: 'Amateur wrestler',
          family_situation: 'Lone wolf',
          origin_story: 'Forged in the indies.',
          personal_struggles: [],
          real_personality: {},
        },
        memories: [],
        assembled_prompt: 'You are Jackson Vane. Updated voice.',
        estimated_tokens: 45,
        options: {
          vocabularies: ['elaborate', 'streetwise'],
          cadences: ['slow burn', 'rapid fire'],
          promo_tempos: ['methodical', 'explosive'],
          speech_patterns: ['Third person', 'Whispering'],
          family_situations: ['Lone wolf'],
          motivations: ['Prove dominance'],
        },
      });
    }

    return Response.json({});
  });
  vi.stubGlobal('fetch', fetchMock);
  return { calls };
}

it('renders the 3-column AI Director Studio, tests connection, and switches to managed tiers', async () => {
  const { calls } = stubDirectorApi();
  render(
    <AIDirectorTab
      worldId="w-1"
      federationId="fed-1"
      roster={[{ id: 'wr-1', name: 'Jackson Vane', popularity: 88, alignment: 'heel' }]}
    />,
  );

  // Wait for prompt preview and masked key to load
  await waitFor(() => {
    expect(screen.getByTestId('assembled-prompt-preview').textContent).toContain('Jackson Vane');
  });
  expect(screen.getByDisplayValue('sk-ant-••••8f2a')).toBeTruthy();
  expect(screen.getByText('Written by AI')).toBeTruthy();

  // Test connection shows latency
  fireEvent.click(screen.getByRole('button', { name: /Test connection/i }));
  await waitFor(() => {
    expect(screen.getByTestId('conn-status').textContent).toContain('Connected in 215 ms');
  });

  // Switch to Managed subscription tiers and verify prescriptive labels
  fireEvent.click(screen.getByRole('button', { name: 'Managed' }));
  expect(screen.getByText('Starter — Fast Storyteller')).toBeTruthy();
  expect(screen.getByText('Pro — Creative Director')).toBeTruthy();

  // Save provider
  fireEvent.click(screen.getByRole('button', { name: /Save provider/i }));
  await waitFor(() => {
    expect(calls.some(c => c.path === '/game/worlds/w-1/llm-provider' && c.method === 'PUT')).toBe(true);
  });

  // Save character direction
  fireEvent.click(screen.getByRole('button', { name: /Save character direction/i }));
  await waitFor(() => {
    expect(calls.some(c => c.path === '/game/worlds/w-1/wrestlers/wr-1/voice-style' && c.method === 'PUT')).toBe(true);
  });
});
