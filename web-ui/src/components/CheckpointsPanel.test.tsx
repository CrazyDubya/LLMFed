// @vitest-environment jsdom
import { act, cleanup, fireEvent, render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import { afterEach, expect, it, vi } from 'vitest';
import { AuthProvider } from '../context/AuthContext';
import { GameProvider } from '../context/GameContext';
import CheckpointsPanel from './CheckpointsPanel';

const mockNavigate = vi.fn();
vi.mock('react-router-dom', async () => {
  const actual = await vi.importActual<typeof import('react-router-dom')>('react-router-dom');
  return { ...actual, useNavigate: () => mockNavigate };
});

afterEach(() => {
  cleanup();
  localStorage.clear();
  mockNavigate.mockReset();
  vi.unstubAllGlobals();
});

function deferred<T>() {
  let resolve!: (value: T) => void;
  const promise = new Promise<T>(r => { resolve = r; });
  return { promise, resolve };
}

function renderPanel(worldId = 'world-1') {
  localStorage.setItem('token', 'test-token');
  localStorage.setItem('worldId', worldId);
  localStorage.setItem('playerId', 'player-1');
  localStorage.setItem('playerType', 'promoter');
  localStorage.setItem('federationId', 'fed-1');
  return render(
    <MemoryRouter>
      <AuthProvider>
        <GameProvider>
          <CheckpointsPanel worldId={worldId} />
        </GameProvider>
      </AuthProvider>
    </MemoryRouter>
  );
}

it('saves a named checkpoint once when clicked twice and opens a what-if branch', async () => {
  const saveDeferred = deferred<Response>();
  const savedCheckpoint = {
    snapshot_id: 'snap-2',
    world_id: 'world-1',
    world_name: 'Main Timeline',
    name: 'Before SummerSlam',
    game_date: '2026-01-05',
    tick: 4,
    description: '',
    snapshot_type: 'manual',
    created_at: '2026-01-05T12:00:00Z',
    size_bytes: 2048,
    table_counts: {},
  };
  let checkpoints = [
    {
      snapshot_id: 'snap-1',
      world_id: 'world-1',
      world_name: 'Main Timeline',
      name: 'Week 1 Start',
      game_date: '2026-01-01',
      tick: 0,
      description: '',
      snapshot_type: 'manual',
      created_at: '2026-01-01T12:00:00Z',
      size_bytes: 1024,
      table_counts: {},
    },
  ];
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/auth/me') {
      return Response.json({ id: 'u1', username: 'owner', email: 'o@test', role: 'player' });
    }
    if (path === '/game/snapshots?world_id=world-1' && (!options?.method || options.method === 'GET')) {
      return Response.json(checkpoints);
    }
    if (path === '/game/snapshots' && options?.method === 'POST') {
      checkpoints = [savedCheckpoint, ...checkpoints];
      return saveDeferred.promise;
    }
    if (path === '/game/snapshots/restore' && options?.method === 'POST') {
      return Response.json({
        world_id: 'branch-world-2',
        world_name: 'Main Timeline - Before SummerSlam',
        original_world_id: 'world-1',
        game_date: '2026-01-05',
        tables_restored: ['game_federations'],
        is_branch: true,
        player: {
          id: 'branch-player-2',
          user_id: 'u1',
          world_id: 'branch-world-2',
          player_type: 'promoter',
          federation_id: 'branch-fed-2',
          wrestler_id: null,
        },
      });
    }
    return Response.json([]);
  });
  vi.stubGlobal('fetch', fetchMock);

  renderPanel();
  expect(await screen.findByText('Week 1 Start')).toBeTruthy();

  const saveButton = screen.getByRole<HTMLButtonElement>('button', { name: 'Save Checkpoint' });
  expect(saveButton.disabled).toBe(true);

  const input = screen.getByLabelText('Checkpoint name');
  fireEvent.change(input, { target: { value: 'Before SummerSlam' } });
  expect(saveButton.disabled).toBe(false);

  act(() => {
    fireEvent.click(saveButton);
    fireEvent.click(saveButton);
  });
  const postCalls = fetchMock.mock.calls.filter(([p, o]) => p === '/game/snapshots' && o?.method === 'POST');
  expect(postCalls).toHaveLength(1);
  expect(saveButton.disabled).toBe(true);

  await act(async () => saveDeferred.resolve(Response.json(savedCheckpoint, { status: 201 })));
  expect(await screen.findByText('Before SummerSlam')).toBeTruthy();

  const openButtons = screen.getAllByRole('button', { name: 'Open Branch' });
  await act(async () => {
    fireEvent.click(openButtons[0]);
  });

  const restoreCall = fetchMock.mock.calls.find(([p, o]) => p === '/game/snapshots/restore' && o?.method === 'POST');
  expect(restoreCall).toBeTruthy();
  expect(JSON.parse(restoreCall![1]!.body as string)).toEqual({
    snapshot_id: 'snap-2',
    create_new_world: true,
  });
  expect(localStorage.getItem('worldId')).toBe('branch-world-2');
  expect(localStorage.getItem('federationId')).toBe('branch-fed-2');
  expect(mockNavigate).toHaveBeenCalledWith('/promoter');
});

it('keeps loaded checkpoints visible when deleting fails', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string, options?: RequestInit) => {
    if (path === '/game/auth/me') {
      return Response.json({ id: 'u1', username: 'owner', email: 'o@test', role: 'player' });
    }
    if (path === '/game/snapshots?world_id=world-1') {
      return Response.json([
        {
          snapshot_id: 'snap-1',
          world_id: 'world-1',
          world_name: 'Main Timeline',
          name: 'Keep Me',
          game_date: '2026-01-01',
          tick: 0,
          description: '',
          snapshot_type: 'manual',
          created_at: '2026-01-01T12:00:00Z',
          size_bytes: 512,
          table_counts: {},
        },
      ]);
    }
    if (path === '/game/snapshots/snap-1' && options?.method === 'DELETE') {
      return Response.json({ message: 'Delete failed' }, { status: 500 });
    }
    return Response.json([]);
  }));

  renderPanel();
  expect(await screen.findByText('Keep Me')).toBeTruthy();
  await act(async () => {
    fireEvent.click(screen.getByRole('button', { name: 'Delete' }));
  });
  expect(await screen.findByRole('alert')).toBeTruthy();
  expect(screen.getByText('Keep Me')).toBeTruthy();
});

it('hides previous world checkpoints immediately when switching to a branch world', async () => {
  const branchLoad = deferred<Response>();
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path === '/game/auth/me') {
      return Response.json({ id: 'u1', username: 'owner', email: 'o@test', role: 'player' });
    }
    if (path === '/game/snapshots?world_id=world-1') {
      return Response.json([
        {
          snapshot_id: 'snap-orig',
          world_id: 'world-1',
          world_name: 'Original World',
          name: 'Original Save',
          game_date: '2026-01-01',
          tick: 0,
          description: '',
          snapshot_type: 'manual',
          created_at: '2026-01-01T12:00:00Z',
          size_bytes: 512,
          table_counts: {},
        },
      ]);
    }
    if (path === '/game/snapshots?world_id=branch-world-2') {
      return branchLoad.promise;
    }
    return Response.json([]);
  }));

  const { rerender } = render(
    <AuthProvider>
      <GameProvider>
        <CheckpointsPanel worldId="world-1" />
      </GameProvider>
    </AuthProvider>
  );

  expect(await screen.findByText('Original Save')).toBeTruthy();
  expect(screen.getByRole('button', { name: 'Delete' })).toBeTruthy();

  rerender(
    <AuthProvider>
      <GameProvider>
        <CheckpointsPanel worldId="branch-world-2" />
      </GameProvider>
    </AuthProvider>
  );

  // Stale original checkpoint and its Delete button must not remain clickable while branch loads
  expect(screen.queryByText('Original Save')).toBeNull();
  expect(screen.queryByRole('button', { name: 'Delete' })).toBeNull();

  await act(async () => branchLoad.resolve(Response.json([])));
  expect(await screen.findByText(/No checkpoints yet/i)).toBeTruthy();
});
