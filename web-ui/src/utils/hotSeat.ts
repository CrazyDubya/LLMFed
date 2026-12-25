/**
 * Hot seat: people who share one device take turns in a shared world.
 *
 * Everyone signs in once and is their own player, so the server already keeps their plans from each
 * other. This only swaps who the browser is signed in as. Passing it on puts up a cover first and
 * loads the page afresh, so nothing of the last player's is left on the screen or in memory.
 */
import type { Player } from '../api/client';

export interface Seat { userId: string; name: string; token: string; refreshToken?: string; game: Record<string, string> }
export interface HotSeat { worldId: string; seats: Seat[]; turn: number; covered: boolean }

export const HOT_SEAT_KEY = 'hotSeat';
export const MOST_SEATS = 4;
const GAME_KEYS = ['worldId', 'playerId', 'playerType', 'federationId', 'wrestlerId'];

export function readHotSeat(): HotSeat | null {
  try {
    const saved = JSON.parse(localStorage.getItem(HOT_SEAT_KEY) ?? 'null') as HotSeat | null;
    return saved && Array.isArray(saved.seats) && saved.seats.length > 1 && saved.seats[saved.turn] ? saved : null;
  } catch {
    return null;
  }
}

const save = (table: HotSeat) => localStorage.setItem(HOT_SEAT_KEY, JSON.stringify(table));

function gameOf(worldId: string, player: Player): Record<string, string> {
  const game: Record<string, string> = { worldId, playerId: player.id, playerType: player.player_type };
  if (player.federation_id) game.federationId = player.federation_id;
  if (player.wrestler_id) game.wrestlerId = player.wrestler_id;
  return game;
}

/** Seat somebody beside whoever is signed in now. */
export function takeSeat(me: { id: string; name: string }, worldId: string, them: { id: string; name: string; token: string; refreshToken?: string; player: Player }): HotSeat {
  const now = readHotSeat();
  const seats = now?.worldId === worldId ? now.seats : [{
    userId: me.id, name: me.name, token: localStorage.getItem('token') ?? '', refreshToken: localStorage.getItem('refreshToken') ?? undefined,
    game: Object.fromEntries(GAME_KEYS.flatMap(k => { const v = localStorage.getItem(k); return v ? [[k, v]] : []; })),
  }];
  if (seats.some(s => s.userId === them.id)) throw new Error('They already have a seat.');
  if (seats.length >= MOST_SEATS) throw new Error(`Up to ${MOST_SEATS} people can share a device.`);
  const table = {
    worldId, seats: [...seats, { userId: them.id, name: them.name, token: them.token, refreshToken: them.refreshToken, game: gameOf(worldId, them.player) }],
    turn: now?.worldId === worldId ? now.turn : 0, covered: false,
  };
  save(table);
  return table;
}

export const nextSeat = (table: HotSeat): Seat => table.seats[(table.turn + 1) % table.seats.length];

/** Sign the next person in behind a cover. The caller loads the page afresh. */
export function passOn(): void {
  const table = readHotSeat();
  if (!table) return;
  const turn = (table.turn + 1) % table.seats.length, seat = table.seats[turn];
  // Their sign-in may have been renewed during their turn, so keep the newest one for next time.
  const seats = table.seats.map((s, i) => i === table.turn
    ? { ...s, token: localStorage.getItem('token') ?? s.token, refreshToken: localStorage.getItem('refreshToken') ?? undefined } : s);
  localStorage.setItem('token', seat.token);
  // Left behind, the last player's would sign them back in when this token runs out.
  if (seat.refreshToken) localStorage.setItem('refreshToken', seat.refreshToken);
  else localStorage.removeItem('refreshToken');
  for (const key of GAME_KEYS) {
    if (seat.game[key]) localStorage.setItem(key, seat.game[key]);
    else localStorage.removeItem(key);
  }
  save({ ...table, seats, turn, covered: true });
}

/** The next person has the device: take the cover off. */
export function uncover(): void {
  const table = readHotSeat();
  if (table) save({ ...table, covered: false });
}

/** Stop sharing. Whoever has the device stays signed in and everyone else is forgotten here. */
export const endHotSeat = () => localStorage.removeItem(HOT_SEAT_KEY);
