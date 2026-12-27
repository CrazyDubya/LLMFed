// Who came in when, and who went out when: War Games, the Elimination Chamber and the gauntlet.

export interface MatchEntry {
  id: string;
  name: string;
  minute: number;
  team?: number;
  pod?: number | null;
}

export interface MatchElimination {
  id: string;
  name: string;
  by_id: string;
  by_name: string;
  minute: number;
  how: string;
}

export interface MatchOrder {
  kind: 'war_games' | 'elimination_chamber' | 'gauntlet';
  advantage?: number;
  entries: MatchEntry[];
  eliminations?: MatchElimination[];
}

function teamName(order: MatchOrder, team: number): string {
  return order.entries.filter(e => e.team === team).map(e => e.name).join(' & ');
}

/** One line on who came in, in order. */
export function entryLine(order: MatchOrder | null | undefined): string | null {
  if (!order || !order.entries.length) return null;
  if (order.kind === 'war_games') {
    const names = order.entries.map(e => (e.minute === 0 ? `${e.name} (started)` : `${e.name} (${e.minute} min)`));
    const advantage = order.advantage === 0 || order.advantage === 1 ? teamName(order, order.advantage) : '';
    return (advantage ? `${advantage} won the advantage. ` : '') + `In order: ${names.join(', ')}.`;
  }
  if (order.kind === 'gauntlet') {
    const [runner, ...rest] = order.entries;
    return `${runner.name} took them on in order: ${rest.map(e => `${e.name} (${e.minute} min)`).join(', ')}.`;
  }
  const names = order.entries.map(e => (e.pod ? `${e.name} (pod ${e.pod}, ${e.minute} min)` : `${e.name} (started)`));
  return `In order: ${names.join(', ')}.`;
}

/** One line on who went out, in order, and to whom. */
export function eliminationLine(order: MatchOrder | null | undefined): string | null {
  const out = order?.eliminations ?? [];
  if (!out.length) return null;
  return out.map(e => `${e.name} by ${e.by_name} (${e.minute} min)`).join(', ') + '.';
}
