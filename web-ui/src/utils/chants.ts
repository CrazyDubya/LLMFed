/**
 * Chant meter: what the crowd was likely chanting during a match.
 *
 * Built from the match result (crowd heat, rating, finish, title, stipulation)
 * and the federation's fan mix. Template only: no network calls, no LLM.
 * The same match always gets the same chants.
 */

export type ChantLevel = 'quiet' | 'warm' | 'hot' | 'electric';

export interface ChantInput {
  matchId: string;
  crowdHeat: number;
  rating: number | null;
  finishType: string | null;
  isTitleMatch: boolean;
  stipulation: string | null;
  winnerName: string | null;
  /** Fan segment populations, e.g. { casual: 4000, hardcore: 2000, family: 1500, smark: 900, lapsed: 300 }. */
  fanMix?: Record<string, number> | null;
}

export interface ChantMeter {
  level: ChantLevel;
  /** 0 to 100, for the bar. */
  meter: number;
  chants: string[];
}

const MAX_CHANTS = 3;

/** Small stable hash so a match's chants don't change between renders. */
function hash(text: string): number {
  let h = 2166136261;
  for (let i = 0; i < text.length; i++) {
    h ^= text.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
}

function pick<T>(options: T[], key: string): T {
  return options[hash(key) % options.length];
}

function clamp(value: number, low: number, high: number): number {
  return Math.min(high, Math.max(low, value));
}

export function meterValue(crowdHeat: number, rating: number | null): number {
  const heat = clamp(Number.isFinite(crowdHeat) ? crowdHeat : 50, 0, 100);
  if (rating === null || !Number.isFinite(rating)) return Math.round(heat);
  const fromRating = clamp(rating, 0, 5) * 20;
  return Math.round(heat * 0.6 + fromRating * 0.4);
}

export function levelFor(meter: number): ChantLevel {
  if (meter >= 80) return 'electric';
  if (meter >= 60) return 'hot';
  if (meter >= 40) return 'warm';
  return 'quiet';
}

/** The fan segment with the biggest population, if any. */
export function loudestSegment(fanMix: Record<string, number> | null | undefined): string | null {
  if (!fanMix) return null;
  let best: string | null = null;
  let bestPop = 0;
  for (const [segment, population] of Object.entries(fanMix)) {
    if (population > bestPop || (population === bestPop && best !== null && segment < best)) {
      best = segment;
      bestPop = population;
    }
  }
  return bestPop > 0 ? best : null;
}

const SEGMENT_CHANTS: Record<string, string[]> = {
  hardcore: ['This is wrestling!', 'Holy ****!', 'Hardcore! Hardcore!'],
  smark: ['This is awesome!', 'Fight forever!', 'Both these guys!'],
  family: ['Let’s go {winner}!', '{winner}! {winner}!'],
  casual: ['{winner}! {winner}!', 'Let’s go {winner}!'],
  lapsed: ['Welcome back!', 'You still got it!'],
};

function fill(chant: string, winner: string | null): string | null {
  if (chant.includes('{winner}')) return winner ? chant.replaceAll('{winner}', winner) : null;
  return chant;
}

export function chantsFor(input: ChantInput): ChantMeter {
  const meter = meterValue(input.crowdHeat, input.rating);
  const level = levelFor(meter);
  const finish = (input.finishType ?? '').toLowerCase();
  const chants: string[] = [];
  const add = (chant: string | null) => {
    if (chant && !chants.includes(chant) && chants.length < MAX_CHANTS) chants.push(chant);
  };

  // Bad endings get booed whatever else happened.
  if (finish === 'dq' || finish === 'disqualification' || finish === 'count_out' || finish === 'no_contest') {
    add(pick(['Bull****! Bull****!', 'Restart the match!', 'That’s not fair!'], `${input.matchId}:finish`));
  } else if (finish.includes('draw')) {
    add(pick(['Five more minutes!', 'Let them fight!'], `${input.matchId}:finish`));
  }

  if (level === 'quiet') {
    add(pick(['Boring! Boring!', 'We want tables!', 'This is boring!'], `${input.matchId}:quiet`));
    return { level, meter, chants };
  }

  if (input.isTitleMatch && (level === 'hot' || level === 'electric') && input.winnerName && !finish.includes('draw')) {
    add(`You deserve it! (for ${input.winnerName})`);
  }

  const stip = (input.stipulation ?? '').toLowerCase();
  if (level !== 'warm' && /table|ladder|hardcore|street|no dq|extreme|cage/.test(stip)) {
    add(pick(['Holy ****!', 'We want tables!', 'Hardcore! Hardcore!'], `${input.matchId}:stip`));
  }

  const segment = loudestSegment(input.fanMix);
  if (segment && SEGMENT_CHANTS[segment]) {
    add(fill(pick(SEGMENT_CHANTS[segment], `${input.matchId}:${segment}`), input.winnerName));
  }

  if (level === 'electric') {
    add(pick(['This is awesome!', 'Fight forever!', 'This is awesome!'], `${input.matchId}:electric`));
  } else if (level === 'hot') {
    add(input.winnerName ? `${input.winnerName}! ${input.winnerName}!` : 'This is awesome!');
  } else if (input.winnerName) {
    add(`Let’s go ${input.winnerName}!`);
  }

  if (chants.length === 0) add('Let’s go wrestling!');
  return { level, meter, chants };
}
