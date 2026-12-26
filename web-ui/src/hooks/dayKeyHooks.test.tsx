// @vitest-environment jsdom
import { act, cleanup, renderHook, waitFor } from '@testing-library/react';
import { QueryClientProvider } from '@tanstack/react-query';
import type { ReactNode } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api, type FederationIntents, type FederationVision, type TurnStatus } from '../api/client';
import { createTestQueryClient } from '../test/query';
import { useCreativePlan } from './useCreativePlan';
import { useLockerRoom } from './useLockerRoom';
import { useTurnStatus } from './useTurnStatus';

afterEach(() => {
  cleanup();
  vi.restoreAllMocks();
});

function createWrapper() {
  const queryClient = createTestQueryClient();
  function Wrapper({ children }: { children: ReactNode }) {
    return <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>;
  }
  return { queryClient, Wrapper };
}

describe('useTurnStatus', () => {
  const baseTurn: TurnStatus = {
    world_id: 'w1',
    shared: true,
    tick_mode: 'ready',
    current_tick: 1,
    current_game_date: '2026-01-01',
    is_host: true,
    can_advance: true,
    you_are_ready: false,
    players: [],
  };

  it('fetches with signal, reloads on dayKey change, and updates cache via setTurn', async () => {
    const spy = vi.spyOn(api, 'getTurn')
      .mockResolvedValueOnce(baseTurn)
      .mockResolvedValueOnce({ ...baseTurn, current_game_date: '2026-01-02', you_are_ready: true });
    const { Wrapper } = createWrapper();

    const { result, rerender } = renderHook(
      ({ dayKey }) => useTurnStatus('w1', dayKey),
      { wrapper: Wrapper, initialProps: { dayKey: '2026-01-01' } },
    );

    await waitFor(() => expect(result.current.turn?.current_game_date).toBe('2026-01-01'));
    expect(spy.mock.calls[0]?.[1]).toBeInstanceOf(AbortSignal);

    act(() => {
      result.current.setTurn(prev => (prev ? { ...prev, can_advance: false } : null));
    });
    await waitFor(() => expect(result.current.turn?.can_advance).toBe(false));

    rerender({ dayKey: '2026-01-02' });
    await waitFor(() => expect(result.current.turn?.current_game_date).toBe('2026-01-02'));
    expect(spy).toHaveBeenCalledTimes(2);
  });

  it('silently leaves turn null on failure without retrying or refetching on focus', async () => {
    const spy = vi.spyOn(api, 'getTurn').mockRejectedValue(new Error('network down'));
    const { Wrapper } = createWrapper();

    const { result } = renderHook(() => useTurnStatus('w1', '2026-01-01'), { wrapper: Wrapper });
    await waitFor(() => expect(spy).toHaveBeenCalledTimes(1));

    window.dispatchEvent(new Event('focus'));
    await new Promise(resolve => setTimeout(resolve, 20));
    expect(spy).toHaveBeenCalledTimes(1);
    expect(result.current.turn).toBeNull();
  });
});

describe('useCreativePlan', () => {
  const vision: FederationVision = {
    federation_id: 'f1',
    identity: 'Hard-hitting territory',
    long_term_goal: 'Build around the champ',
    roster_size: 12,
    min_roster: 8,
    unplaced: [],
    tiers: [],
    drift_warnings: [],
    trajectories: [],
    title_pipelines: [],
    planned_storylines: [],
    upcoming_ppvs: [],
    adaptation_log: [],
  };

  it('uses the federation-vision query key, respects enabled, and caches save results', async () => {
    const getSpy = vi.spyOn(api, 'getFederationVision').mockResolvedValue(vision);
    const saveSpy = vi.spyOn(api, 'updateFederationVision').mockResolvedValue({ ...vision, long_term_goal: 'Updated plan' });
    const { queryClient, Wrapper } = createWrapper();

    const { result, rerender } = renderHook(
      ({ enabled }) => useCreativePlan('f1', '2026-01-01', enabled),
      { wrapper: Wrapper, initialProps: { enabled: false } },
    );
    expect(getSpy).not.toHaveBeenCalled();

    rerender({ enabled: true });
    await waitFor(() => expect(result.current.data?.long_term_goal).toBe('Build around the champ'));
    expect(queryClient.getQueryData(['federation-vision', 'f1', '2026-01-01'])).toEqual(vision);

    let saved = false;
    await act(async () => {
      saved = await result.current.save({ long_term_goal: 'Updated plan' });
    });
    expect(saved).toBe(true);
    expect(saveSpy).toHaveBeenCalledTimes(1);
    expect(result.current.data?.long_term_goal).toBe('Updated plan');
  });
});

describe('useLockerRoom', () => {
  const intents: FederationIntents = {
    federation_id: 'f1',
    pending_count: 1,
    intents: [],
  };

  it('loads with signal and refetches after resolve', async () => {
    const getSpy = vi.spyOn(api, 'getFederationIntents')
      .mockResolvedValueOnce(intents)
      .mockResolvedValueOnce({ ...intents, pending_count: 0 });
    const resolveSpy = vi.spyOn(api, 'resolveIntent').mockResolvedValue({} as never);
    const { Wrapper } = createWrapper();

    const { result } = renderHook(() => useLockerRoom('f1', '2026-01-01'), { wrapper: Wrapper });
    await waitFor(() => expect(result.current.data?.pending_count).toBe(1));
    expect(getSpy.mock.calls[0]?.[2]).toBeInstanceOf(AbortSignal);

    await act(async () => {
      await result.current.resolve('intent-1', 'grant');
    });
    expect(resolveSpy).toHaveBeenCalledWith('intent-1', 'grant', undefined);
    await waitFor(() => expect(result.current.data?.pending_count).toBe(0));
  });
});
