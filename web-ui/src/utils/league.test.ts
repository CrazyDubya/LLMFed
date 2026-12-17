import { describe, expect, it } from 'vitest';
import type { LeagueRules } from '../api/client';
import { deadlineWords, hostDealLine, rulesLines } from './league';

const rules: LeagueRules = {
  on: true, salary_cap: 60000, roster_min: 4, roster_max: 20, deadline: '11-01', host_veto: false,
};

describe('league helpers', () => {
  it('reads the deadline as a date', () => {
    expect(deadlineWords('11-01')).toBe('Nov 1');
    expect(deadlineWords(null)).toBeNull();
    expect(deadlineWords('13-01')).toBeNull();
  });

  it('puts the rules in plain lines', () => {
    expect(rulesLines(rules)).toEqual([
      'Salary cap $60,000 a week.',
      'Rosters 4 to 20 wrestlers.',
      'No trades or loans from Nov 1 to the end of the year.',
    ]);
    expect(rulesLines({ ...rules, salary_cap: null, deadline: null, host_veto: true })).toEqual([
      'No salary cap.', 'Rosters 4 to 20 wrestlers.', 'No trade deadline.',
      'The host can veto trades and loans between other promoters.',
    ]);
    expect(rulesLines({ ...rules, on: false })).toEqual(['No league rules: promotions sign and deal as they like.']);
  });

  it('says what a deal waiting on the host does', () => {
    expect(hostDealLine({
      id: 'd', kind: 'trade', agreed_on: '2026-02-01', proposer: 'Summit', partner: 'Harbor',
      trade: { give: ['Ace'], get: ['Brute', 'Nova'], cash: 5000 },
    })).toBe('Ace to Harbor; Brute and Nova to Summit, plus $5,000 from Summit.');
    expect(hostDealLine({
      id: 'd', kind: 'loan', agreed_on: null, proposer: 'Summit', partner: 'Harbor',
      loan: { wrestler: 'Ace', weeks: 1, fee: 0, to: 'Harbor' },
    })).toBe('Ace goes to Harbor on loan for 1 week.');
  });
});
