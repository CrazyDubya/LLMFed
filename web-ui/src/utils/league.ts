import type { LeagueHostDeal, LeagueRules } from '../api/client';

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

export function money(amount: number | null | undefined): string {
  return `$${Math.round(amount ?? 0).toLocaleString('en-US')}`;
}

/** "11-01" -> "Nov 1". */
export function deadlineWords(deadline: string | null | undefined): string | null {
  if (!deadline) return null;
  const [month, day] = deadline.split('-').map(Number);
  if (!month || !day || month < 1 || month > 12) return null;
  return `${MONTHS[month - 1]} ${day}`;
}

/** The rules in one or two plain lines. */
export function rulesLines(rules: LeagueRules): string[] {
  if (!rules.on) return ['No league rules: promotions sign and deal as they like.'];
  const lines = [
    rules.salary_cap != null ? `Salary cap ${money(rules.salary_cap)} a week.` : 'No salary cap.',
    `Rosters ${rules.roster_min} to ${rules.roster_max} wrestlers.`,
  ];
  const deadline = deadlineWords(rules.deadline);
  lines.push(deadline ? `No trades or loans from ${deadline} to the end of the year.` : 'No trade deadline.');
  if (rules.sealed_bids) lines.push('A star whose deal runs out goes to a sealed-bid night.');
  if (rules.rookie_draft) lines.push('Rookies are drafted on January 15, worst record first.');
  if (rules.host_veto) lines.push('The host can veto trades and loans between other promoters.');
  return lines;
}

/** What a deal waiting on the host does, in one line. */
export function hostDealLine(deal: LeagueHostDeal): string {
  if (deal.kind === 'loan' && deal.loan) {
    const fee = deal.loan.fee ? ` for a ${money(deal.loan.fee)} fee` : '';
    return `${deal.loan.wrestler} goes to ${deal.loan.to ?? 'the other promotion'} on loan for ${deal.loan.weeks} `
      + `week${deal.loan.weeks === 1 ? '' : 's'}${fee}.`;
  }
  if (deal.trade) {
    const sides: string[] = [];
    if (deal.trade.give.length) sides.push(`${deal.trade.give.join(' and ')} to ${deal.partner}`);
    if (deal.trade.get.length) sides.push(`${deal.trade.get.join(' and ')} to ${deal.proposer}`);
    const cash = deal.trade.cash > 0 ? `, plus ${money(deal.trade.cash)} from ${deal.proposer}`
      : deal.trade.cash < 0 ? `, plus ${money(-deal.trade.cash)} from ${deal.partner}` : '';
    return `${sides.join('; ')}${cash}.`;
  }
  return 'A deal between two promoters.';
}
