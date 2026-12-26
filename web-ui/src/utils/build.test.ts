import { expect, it } from 'vitest';
import { build } from './build';

it('reads like a ring introduction', () => {
  expect(build(188, 104)).toBe('6\'2", 229 lbs');
  expect(build(182.6, null)).toBe('6\'0"');
  expect(build(null, undefined)).toBeNull();
});
