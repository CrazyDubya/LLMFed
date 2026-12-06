import type { CommentaryLine, MatchCommentary } from '../api/client';

/** The booth's lines grouped by the spot they call (its index in the full log). */
export function linesBySpot(commentary: MatchCommentary | null | undefined): Map<number, CommentaryLine[]> {
  const grouped = new Map<number, CommentaryLine[]>();
  for (const line of commentary?.lines ?? []) {
    const lines = grouped.get(line.spot_index);
    if (lines) lines.push(line);
    else grouped.set(line.spot_index, [line]);
  }
  return grouped;
}
