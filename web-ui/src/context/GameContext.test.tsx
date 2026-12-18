// @vitest-environment jsdom
import { act, cleanup, render } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { GameProvider, useGame } from './GameContext';

const auth = vi.hoisted(() => ({
  user: { id: 'user-1', username: 'booker' } as { id: string; username: string } | null,
}));
vi.mock('./AuthContext', () => ({ useAuth: () => auth }));

beforeEach(() => {
  localStorage.clear();
  auth.user = { id: 'user-1', username: 'booker' };
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  vi.restoreAllMocks();
});

describe('GameProvider storage and context stability', () => {
  it('avoids extra localStorage reads and keeps context value referentially stable on parent re-renders', () => {
    localStorage.setItem('worldId', 'world-1');
    localStorage.setItem('playerId', 'player-1');
    localStorage.setItem('playerType', 'promoter');
    localStorage.setItem('federationId', 'fed-1');
    localStorage.setItem('savedWorldId:user-1', 'world-1');
    localStorage.setItem('savedWorldIds:user-1', JSON.stringify(['world-1', 'world-2']));

    const getItemSpy = vi.spyOn(Storage.prototype, 'getItem');
    const jsonParseSpy = vi.spyOn(JSON, 'parse');

    const observedValues: Array<ReturnType<typeof useGame>> = [];
    function Consumer() {
      observedValues.push(useGame());
      return null;
    }

    const { rerender } = render(
      <GameProvider>
        <Consumer />
      </GameProvider>,
    );

    expect(observedValues).toHaveLength(1);
    expect(observedValues[0].worldId).toBe('world-1');
    expect(observedValues[0].savedWorldId).toBe('world-1');
    expect(observedValues[0].savedWorldIds).toEqual(['world-1', 'world-2']);

    getItemSpy.mockClear();
    jsonParseSpy.mockClear();

    // Parent re-renders should not trigger localStorage.getItem or JSON.parse
    rerender(
      <GameProvider>
        <Consumer />
      </GameProvider>,
    );
    rerender(
      <GameProvider>
        <Consumer />
      </GameProvider>,
    );

    expect(getItemSpy).not.toHaveBeenCalled();
    expect(jsonParseSpy).not.toHaveBeenCalled();
    expect(observedValues).toHaveLength(3);
    expect(observedValues[1]).toBe(observedValues[0]);
    expect(observedValues[2]).toBe(observedValues[0]);
  });

  it('re-reads savedWorldId and savedWorldIds when user changes or setGame/clearGame runs', () => {
    localStorage.setItem('savedWorldId:user-1', 'w-1');
    localStorage.setItem('savedWorldIds:user-1', JSON.stringify(['w-1']));
    localStorage.setItem('savedWorldId:user-2', 'w-2');
    localStorage.setItem('savedWorldIds:user-2', JSON.stringify(['w-2', 'w-3']));

    let latest!: ReturnType<typeof useGame>;
    function Consumer() {
      latest = useGame();
      return null;
    }

    const { rerender } = render(
      <GameProvider>
        <Consumer />
      </GameProvider>,
    );

    expect(latest.savedWorldId).toBe('w-1');
    expect(latest.savedWorldIds).toEqual(['w-1']);

    // setGame updates storage and refreshes savedWorldIds
    act(() => {
      latest.setGame('w-new', {
        id: 'p-1',
        player_type: 'promoter',
        federation_id: 'fed-new',
      });
    });
    expect(latest.worldId).toBe('w-new');
    expect(latest.savedWorldIds).toEqual(['w-1', 'w-new']);

    // clearGame saves the current worldId and clears active state
    act(() => {
      latest.clearGame();
    });
    expect(latest.worldId).toBeNull();
    expect(latest.savedWorldId).toBe('w-new');
    expect(latest.savedWorldIds).toContain('w-new');

    // Switching user re-reads the new user's saved worlds
    auth.user = { id: 'user-2', username: 'other' };
    rerender(
      <GameProvider>
        <Consumer />
      </GameProvider>,
    );
    expect(latest.savedWorldId).toBe('w-2');
    expect(latest.savedWorldIds).toEqual(['w-2', 'w-3']);
  });

  it('handles malformed JSON in localStorage without throwing', () => {
    localStorage.setItem('savedWorldId:user-1', 'fallback-world');
    localStorage.setItem('savedWorldIds:user-1', '{not valid json');

    let latest!: ReturnType<typeof useGame>;
    function Consumer() {
      latest = useGame();
      return null;
    }

    render(
      <GameProvider>
        <Consumer />
      </GameProvider>,
    );

    expect(latest.savedWorldId).toBe('fallback-world');
    expect(latest.savedWorldIds).toEqual(['fallback-world']);
  });
});
