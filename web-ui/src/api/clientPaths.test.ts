import { readFileSync } from 'node:fs';
import { expect, it } from 'vitest';

it('never writes the /game prefix that every call already gets', () => {
  const source = readFileSync(new URL('./client.ts', import.meta.url), 'utf8');
  const doubled = source.split('\n').filter(line => /[`'"]\/game\//.test(line));
  expect(doubled).toEqual([]);
});
