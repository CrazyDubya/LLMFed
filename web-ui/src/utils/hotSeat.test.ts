// @vitest-environment jsdom
import { beforeEach, expect, it } from 'vitest';
import type { Player } from '../api/client';
import { endHotSeat, HOT_SEAT_KEY, nextSeat, passOn, readHotSeat, takeSeat, uncover } from './hotSeat';

const bea = { id: 'u2', name: 'Bea', token: 't2', player: { id: 'p2', player_type: 'promoter', federation_id: 'f2' } as Player };

beforeEach(() => {
  localStorage.clear();
  for (const [k, v] of Object.entries({ token: 't1', worldId: 'w', playerId: 'p1', playerType: 'promoter', federationId: 'f1', wrestlerId: 'x1' })) localStorage.setItem(k, v);
});

it('swaps who is signed in, behind a cover, and back again', () => {
  const table = takeSeat({ id: 'u1', name: 'Ana' }, 'w', bea);
  expect(nextSeat(table).name).toBe('Bea');
  passOn();
  expect(localStorage.getItem('token')).toBe('t2');
  expect(localStorage.getItem('federationId')).toBe('f2');
  expect(localStorage.getItem('wrestlerId')).toBeNull();
  expect(readHotSeat()).toMatchObject({ turn: 1, covered: true });
  uncover();
  expect(readHotSeat()?.covered).toBe(false);
  passOn();
  expect(localStorage.getItem('token')).toBe('t1');
  expect(localStorage.getItem('wrestlerId')).toBe('x1');
});

it('never leaves one player able to renew the sign-in of another', () => {
  localStorage.setItem('refreshToken', 'r1');
  takeSeat({ id: 'u1', name: 'Ana' }, 'w', { ...bea, refreshToken: 'r2' });
  localStorage.setItem('token', 't1-renewed');
  localStorage.setItem('refreshToken', 'r1-renewed');
  passOn();
  expect([localStorage.getItem('token'), localStorage.getItem('refreshToken')]).toEqual(['t2', 'r2']);
  passOn();
  expect([localStorage.getItem('token'), localStorage.getItem('refreshToken')]).toEqual(['t1-renewed', 'r1-renewed']);
});

it('leaves nothing to renew when the next player has no renewal', () => {
  localStorage.setItem('refreshToken', 'r1');
  takeSeat({ id: 'u1', name: 'Ana' }, 'w', bea);
  passOn();
  expect(localStorage.getItem('refreshToken')).toBeNull();
});

it('seats each person once and four at most', () => {
  takeSeat({ id: 'u1', name: 'Ana' }, 'w', bea);
  expect(() => takeSeat({ id: 'u1', name: 'Ana' }, 'w', bea)).toThrow('already have a seat');
  takeSeat({ id: 'u1', name: 'Ana' }, 'w', { ...bea, id: 'u3' });
  takeSeat({ id: 'u1', name: 'Ana' }, 'w', { ...bea, id: 'u4' });
  expect(() => takeSeat({ id: 'u1', name: 'Ana' }, 'w', { ...bea, id: 'u5' })).toThrow('Up to 4');
});

it('forgets everyone else when it ends, and shrugs off nonsense', () => {
  takeSeat({ id: 'u1', name: 'Ana' }, 'w', bea);
  endHotSeat();
  expect(readHotSeat()).toBeNull();
  expect(localStorage.getItem('token')).toBe('t1');
  localStorage.setItem(HOT_SEAT_KEY, '{"seats":[1]}');
  expect(readHotSeat()).toBeNull();
  localStorage.setItem(HOT_SEAT_KEY, 'not json');
  expect(readHotSeat()).toBeNull();
});
