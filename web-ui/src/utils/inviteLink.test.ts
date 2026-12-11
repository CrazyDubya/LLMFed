import { expect, it } from 'vitest';
import { inviteCodeFrom, inviteLink } from './inviteLink';

it('builds a join link from a code', () => {
  expect(inviteLink('Ab-c_9', 'https://fed.example')).toBe('https://fed.example/join/Ab-c_9');
});

it('reads the code from a link, a path or a bare code', () => {
  expect(inviteCodeFrom('https://fed.example/join/Ab-c_9')).toBe('Ab-c_9');
  expect(inviteCodeFrom('  /join/Ab-c_9?x=1 ')).toBe('Ab-c_9');
  expect(inviteCodeFrom('Ab-c_9')).toBe('Ab-c_9');
  expect(inviteCodeFrom('')).toBe('');
  expect(inviteCodeFrom('two words')).toBe('');
});
