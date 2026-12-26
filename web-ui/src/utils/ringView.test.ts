import { expect, it } from 'vitest';
import { RING, ringFrames, type RingSpot } from './ringView';

const spot = (attacker: string | null, defender: string | null, over: Partial<RingSpot> = {}): RingSpot => ({
  attacker, defender, move: 'Slam', move_type: 'power', description: 'a move', reversed: false,
  is_near_fall: false, is_finisher: false, is_finish: false, damage: 3, ...over });
const people = ['a', 'b', 'c', 'd'].map(id => ({ id, name: id.toUpperCase() }));
const pose = (frame: { figures: { id: string; pose: string }[] }, id: string) => frame.figures.find(f => f.id === id)?.pose;

it('opens with a bell, shows a frame a spot and raises a hand at the end', () => {
  const frames = ringFrames([spot('a', 'b'), spot('b', 'a', { move_type: 'aerial' }), spot('b', 'a', { move_type: 'submission' }),
    spot('a', 'b', { is_near_fall: true }), spot('a', 'b', { is_finish: true })], people.slice(0, 2));
  expect(frames).toHaveLength(7);
  expect(frames.map(f => pose(f, 'a'))).toEqual(['stand', 'hit', 'down', 'hold', 'pin', 'pin', 'win']);
  expect(frames[6].caption).toBe("A's hand is raised.");
  expect(ringFrames([spot('a', 'b')], people.slice(0, 2))).toEqual(ringFrames([spot('a', 'b')], people.slice(0, 2)));
});

it('keeps everybody on the picture, with the ones not in it outside the ropes', () => {
  const frames = ringFrames(Array.from({ length: 40 }, (_, i) => spot(i % 2 ? 'a' : 'c', i % 2 ? 'c' : 'a')), people);
  for (const frame of frames) {
    expect(frame.figures.map(f => f.id).sort()).toEqual(['a', 'b', 'c', 'd']);
    expect(pose(frame, 'b')).toBe('apron');
    for (const f of frame.figures.filter(x => x.pose !== 'apron')) {
      expect(f.x).toBeGreaterThan(RING.left);
      expect(f.x).toBeLessThan(RING.right);
    }
  }
});

it('holds the picture when a line is about nobody in the match', () => {
  const frames = ringFrames([spot('a', 'b'), spot('ref', null, { description: 'The referee is down' })], people.slice(0, 2));
  expect(frames[2].figures).toEqual(frames[1].figures);
  expect(frames[2].caption).toBe('The referee is down');
});
