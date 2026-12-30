// @vitest-environment jsdom
import { act, cleanup, renderHook } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import {
  useLatestAdvanceEvent,
  useWorldEventLog,
  useWorldSocket,
} from './useWorldSocket';

const auth = vi.hoisted(() => ({ token: 'jwt' as string | null }));
vi.mock('../context/AuthContext', () => ({ useAuth: () => auth }));

class MockWebSocket {
  static OPEN = 1;
  static instances: MockWebSocket[] = [];
  readyState = 0;
  onopen: (() => void) | null = null;
  onclose: (() => void) | null = null;
  onerror: (() => void) | null = null;
  onmessage: ((event: { data: string }) => void) | null = null;
  send = vi.fn();
  close = vi.fn(() => { this.readyState = 3; });

  url: string;
  protocols?: string[];

  constructor(url: string, protocols?: string[]) {
    this.url = url;
    this.protocols = protocols;
    MockWebSocket.instances.push(this);
  }

  open() {
    this.readyState = MockWebSocket.OPEN;
    this.onopen?.();
  }
}

beforeEach(() => {
  vi.useFakeTimers();
  MockWebSocket.instances = [];
  auth.token = 'jwt';
  vi.stubGlobal('WebSocket', MockWebSocket);
});

afterEach(() => {
  cleanup();
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('world feed auth', () => {
  it('sends the signed-in token as a subprotocol, not in the URL', () => {
    auth.token = 'header.payload.signature';
    renderHook(() => useWorldSocket('world'));
    expect(MockWebSocket.instances[0].url).toBe('ws://localhost:3000/ws/world');
    expect(MockWebSocket.instances[0].protocols).toEqual(['bearer', 'header.payload.signature']);
  });

  it('does not connect when signed out', () => {
    auth.token = null;
    renderHook(() => useWorldSocket('world'));
    act(() => vi.advanceTimersByTime(60000));
    expect(MockWebSocket.instances).toHaveLength(0);
  });
});

describe('world feed reconnect', () => {
  it('notifies only after a retry opens, not during failed retries or on a new world', () => {
    const onReconnect = vi.fn();
    const { rerender } = renderHook(({ world }) => useWorldSocket(world, { onReconnect }), {
      initialProps: { world: 'first' },
    });
    act(() => MockWebSocket.instances[0].open());
    act(() => MockWebSocket.instances[0].onclose?.());
    act(() => vi.advanceTimersByTime(1000));
    act(() => MockWebSocket.instances[1].onclose?.());
    act(() => vi.advanceTimersByTime(2000));
    expect(onReconnect).not.toHaveBeenCalled();

    act(() => MockWebSocket.instances[2].open());
    expect(onReconnect).toHaveBeenCalledTimes(1);

    rerender({ world: 'next' });
    act(() => MockWebSocket.instances[3].open());
    expect(onReconnect).toHaveBeenCalledTimes(1);
  });
});

describe('world feed heartbeat', () => {
  it('sends recurring pings before the 60-second timeout only after opening', () => {
    renderHook(() => useWorldSocket('world'));
    const ws = MockWebSocket.instances[0];
    act(() => vi.advanceTimersByTime(60000));
    expect(ws.send).not.toHaveBeenCalled();
    act(() => ws.open());
    act(() => vi.advanceTimersByTime(25000));
    expect(ws.send).toHaveBeenCalledExactlyOnceWith('{"type":"ping"}');
    act(() => vi.advanceTimersByTime(25000));
    expect(ws.send).toHaveBeenCalledTimes(2);
  });

  it('does not connect or start a timer without a world', () => {
    renderHook(() => useWorldSocket(null));
    act(() => vi.advanceTimersByTime(60000));
    expect(MockWebSocket.instances).toHaveLength(0);
    expect(vi.getTimerCount()).toBe(0);
  });

  it('keeps heartbeat replies out of the event log without evicting real events', () => {
    const onTick = vi.fn();
    const { result } = renderHook(() => useWorldSocket('world', { onTick }));
    const ws = MockWebSocket.instances[0];
    const tick = { type: 'tick', tick: 1 };
    act(() => {
      ws.open();
      ws.onmessage?.({ data: JSON.stringify(tick) });
      for (let i = 0; i < 200; i++) {
        ws.onmessage?.({ data: '{"type":"pong"}' });
      }
    });

    expect(result.current.eventLog).toHaveLength(1);
    expect(result.current.eventLog).toEqual([tick]);
    expect(result.current.lastEvent).toEqual(tick);
    expect(onTick).toHaveBeenCalledExactlyOnceWith(tick);
    expect(result.current.connected).toBe(true);
  });

  it.each(['close', 'error', 'unmount'] as const)('clears the heartbeat on %s', (event) => {
    const { unmount } = renderHook(() => useWorldSocket('world', { reconnect: false }));
    const ws = MockWebSocket.instances[0];
    act(() => ws.open());
    act(() => vi.advanceTimersByTime(25000));
    expect(ws.send).toHaveBeenCalledTimes(1);
    act(() => {
      if (event === 'unmount') unmount();
      else if (event === 'close') ws.onclose?.();
      else ws.onerror?.();
    });
    expect(vi.getTimerCount()).toBe(0);
    act(() => vi.advanceTimersByTime(60000));
    expect(ws.send).toHaveBeenCalledTimes(1);
  });

  it('does not send while the transport is closing', () => {
    renderHook(() => useWorldSocket('world'));
    const ws = MockWebSocket.instances[0];
    act(() => ws.open());
    ws.readyState = 2;
    act(() => vi.advanceTimersByTime(60000));
    expect(ws.send).not.toHaveBeenCalled();
  });

  it('restarts a single heartbeat on reconnect and clears it when the world changes', () => {
    const { rerender } = renderHook(({ world }) => useWorldSocket(world), { initialProps: { world: 'first' } });
    const first = MockWebSocket.instances[0];
    act(() => first.open());
    act(() => first.onclose?.());
    act(() => vi.advanceTimersByTime(1000));
    const second = MockWebSocket.instances[1];
    act(() => second.open());
    act(() => vi.advanceTimersByTime(25000));
    expect(first.send).not.toHaveBeenCalled();
    expect(second.send).toHaveBeenCalledTimes(1);
    rerender({ world: 'next' });
    expect(second.close).toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
    const third = MockWebSocket.instances[2];
    act(() => third.open());
    act(() => vi.advanceTimersByTime(25000));
    expect(second.send).toHaveBeenCalledTimes(1);
    expect(third.send).toHaveBeenCalledTimes(1);
  });
});

describe('world event store isolation', () => {
  it('causes 0 parent renders across 60 tick and advance frames while notifying selective subscribers', () => {
    let parentRenders = 0;
    const parent = renderHook(() => {
      parentRenders++;
      return useWorldSocket('world-1');
    });

    const ws = MockWebSocket.instances[0];
    act(() => ws.open());
    const parentRendersAfterOpen = parentRenders;

    const eventStore = parent.result.current.eventStore;
    let logRenders = 0;
    let advanceRenders = 0;

    const logSub = renderHook(() => {
      logRenders++;
      return useWorldEventLog(eventStore);
    });
    const advanceSub = renderHook(() => {
      advanceRenders++;
      return useLatestAdvanceEvent(eventStore);
    });

    const initialLogRenders = logRenders;
    const initialAdvanceRenders = advanceRenders;

    // Dispatch 30 tick frames + 30 advance frames (60 total) plus pong heartbeats
    for (let i = 1; i <= 30; i++) {
      act(() => {
        ws.onmessage?.({ data: JSON.stringify({ type: 'tick', world_id: 'world-1', tick: i }) });
      });
      act(() => {
        ws.onmessage?.({ data: JSON.stringify({ type: 'advance', world_id: 'world-1', job: { id: 'j1', days_done: i } }) });
      });
      act(() => {
        ws.onmessage?.({ data: '{"type":"pong"}' });
      });
    }

    // Parent hook consumer renders 0 times after open
    expect(parentRenders - parentRendersAfterOpen).toBe(0);
    // useLatestAdvanceEvent renders only on the 30 advance frames
    expect(advanceRenders - initialAdvanceRenders).toBe(30);
    // useWorldEventLog renders on all 60 non-pong frames (0 on pong)
    expect(logRenders - initialLogRenders).toBe(60);

    expect(logSub.result.current).toHaveLength(60);
    expect(advanceSub.result.current).toEqual({
      type: 'advance',
      world_id: 'world-1',
      job: { id: 'j1', days_done: 30 },
    });
    expect(parent.result.current.eventLog).toHaveLength(60);
    expect(parent.result.current.lastEvent).toEqual({
      type: 'advance',
      world_id: 'world-1',
      job: { id: 'j1', days_done: 30 },
    });
  });

  it('clears eventLog, lastEvent, and lastAdvanceEvent when worldId changes and notifies subscribers', () => {
    const parent = renderHook(({ world }) => useWorldSocket(world), {
      initialProps: { world: 'world-a' as string | null },
    });
    const ws = MockWebSocket.instances[0];
    const store = parent.result.current.eventStore;

    const logSub = renderHook(() => useWorldEventLog(store));
    const advanceSub = renderHook(() => useLatestAdvanceEvent(store));

    act(() => {
      ws.open();
      ws.onmessage?.({ data: JSON.stringify({ type: 'tick', world_id: 'world-a', tick: 1 }) });
      ws.onmessage?.({ data: JSON.stringify({ type: 'advance', world_id: 'world-a', job: { id: 'j1', days_done: 2 } }) });
    });

    expect(logSub.result.current).toHaveLength(2);
    expect(advanceSub.result.current).not.toBeNull();

    // Switch world
    parent.rerender({ world: 'world-b' });

    expect(logSub.result.current).toEqual([]);
    expect(advanceSub.result.current).toBeNull();
    expect(parent.result.current.eventLog).toEqual([]);
    expect(parent.result.current.lastEvent).toBeNull();
  });

  it('delivers buffered events immediately when a LiveFeed subscriber mounts late', () => {
    const parent = renderHook(() => useWorldSocket('world-late'));
    const ws = MockWebSocket.instances[0];

    act(() => {
      ws.open();
      ws.onmessage?.({ data: JSON.stringify({ type: 'tick', world_id: 'world-late', tick: 1 }) });
      ws.onmessage?.({ data: JSON.stringify({ type: 'tick', world_id: 'world-late', tick: 2 }) });
    });

    const lateSub = renderHook(() => useWorldEventLog(parent.result.current.eventStore));
    expect(lateSub.result.current).toHaveLength(2);
    expect(lateSub.result.current[0].tick).toBe(2);
    expect(lateSub.result.current[1].tick).toBe(1);
  });
});
