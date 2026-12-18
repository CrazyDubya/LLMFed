import { createContext, useCallback, useContext, useMemo, useState, type ReactNode } from 'react';
import type { Player } from '../api/client';
import { useAuth } from './AuthContext';

interface GameState {
  worldId: string | null;
  playerId: string | null;
  playerType: 'promoter' | 'wrestler' | null;
  federationId: string | null;
  wrestlerId: string | null;
}

interface GameContextType extends GameState {
  savedWorldId: string | null;
  savedWorldIds: string[];
  setGame: (worldId: string, player: Player, extraWorldIds?: string[]) => void;
  clearGame: () => void;
}

const GameContext = createContext<GameContextType | null>(null);

function readSavedWorldIds(listKey: string | null, singleKey: string | null): string[] {
  const ids: string[] = [];
  if (listKey) {
    try {
      const parsed = JSON.parse(localStorage.getItem(listKey) ?? '[]');
      if (Array.isArray(parsed)) {
        for (const item of parsed) {
          if (typeof item === 'string' && item && !ids.includes(item)) ids.push(item);
        }
      }
    } catch {
      // ignore malformed storage
    }
  }
  const single = singleKey ? localStorage.getItem(singleKey) : null;
  if (single && !ids.includes(single)) ids.unshift(single);
  return ids;
}

export function GameProvider({ children }: { children: ReactNode }) {
  const { user } = useAuth();
  const savedWorldKey = user ? `savedWorldId:${user.id}` : null;
  const savedWorldsKey = user ? `savedWorldIds:${user.id}` : null;
  const [state, setState] = useState<GameState>(() => ({
    worldId: localStorage.getItem('worldId'),
    playerId: localStorage.getItem('playerId'),
    playerType: localStorage.getItem('playerType') as 'promoter' | 'wrestler' | null,
    federationId: localStorage.getItem('federationId'),
    wrestlerId: localStorage.getItem('wrestlerId'),
  }));
  const [storageRevision, setStorageRevision] = useState(0);

  const rememberWorldIds = useCallback((idsToAdd: Array<string | null | undefined>) => {
    if (!savedWorldsKey) return;
    const existing = readSavedWorldIds(savedWorldsKey, savedWorldKey);
    const next = [...existing];
    for (const id of idsToAdd) {
      if (id && !next.includes(id)) next.push(id);
    }
    localStorage.setItem(savedWorldsKey, JSON.stringify(next));
  }, [savedWorldsKey, savedWorldKey]);

  const setGame = useCallback((worldId: string, player: Player, extraWorldIds?: string[]) => {
    rememberWorldIds([state.worldId, worldId, ...(extraWorldIds ?? [])]);
    const game: GameState = {
      worldId,
      playerId: player.id,
      playerType: player.player_type,
      federationId: player.federation_id ?? null,
      wrestlerId: player.wrestler_id ?? null,
    };
    for (const [key, value] of Object.entries(game)) {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    }
    setState(game);
    setStorageRevision(revision => revision + 1);
  }, [rememberWorldIds, state.worldId]);

  const clearGame = useCallback(() => {
    if (savedWorldKey && state.worldId && state.playerId) {
      localStorage.setItem(savedWorldKey, state.worldId);
      rememberWorldIds([state.worldId]);
    }
    ['worldId', 'playerId', 'playerType', 'federationId', 'wrestlerId'].forEach(k =>
      localStorage.removeItem(k)
    );
    setState({ worldId: null, playerId: null, playerType: null, federationId: null, wrestlerId: null });
    setStorageRevision(revision => revision + 1);
  }, [rememberWorldIds, savedWorldKey, state.worldId, state.playerId]);

  const { savedWorldId, savedWorldIds } = useMemo(() => {
    void storageRevision;
    return {
      savedWorldId: savedWorldKey ? localStorage.getItem(savedWorldKey) : null,
      savedWorldIds: readSavedWorldIds(savedWorldsKey, savedWorldKey),
    };
  }, [savedWorldKey, savedWorldsKey, storageRevision]);

  const value = useMemo<GameContextType>(
    () => ({ ...state, savedWorldId, savedWorldIds, setGame, clearGame }),
    [state, savedWorldId, savedWorldIds, setGame, clearGame],
  );

  return (
    <GameContext.Provider value={value}>
      {children}
    </GameContext.Provider>
  );
}

export function useGame() {
  const ctx = useContext(GameContext);
  if (!ctx) throw new Error('useGame must be used within GameProvider');
  return ctx;
}
