import { useQuery } from '@tanstack/react-query';
import { api } from '../api/client';
import { DAY_QUERY_OPTIONS } from '../utils/queryOptions';

const SHOWN = 5;

/**
 * Fan mail for the player's wrestler: a few letters after each big match.
 * Reloads when `dayKey` (the world's current date) changes.
 */
export default function FanMailPanel({ worldId, wrestlerId, dayKey }: {
  worldId: string;
  wrestlerId: string;
  dayKey?: string | null;
}) {
  const { data: mail, isPending, isError } = useQuery({
    queryKey: ['fan-mail', worldId, wrestlerId, dayKey ?? null],
    queryFn: ({ signal }) => api.getNews(worldId, { category: 'fan_mail', entityId: wrestlerId, limit: SHOWN }, signal),
    ...DAY_QUERY_OPTIONS,
  });

  return (
    <section aria-labelledby="fan-mail-heading" className="rounded-lg border border-gray-800 bg-panel p-4">
      <h2 id="fan-mail-heading" className="mb-3 text-lg font-semibold text-white">Fan mail</h2>
      {isPending && <p role="status" className="text-sm text-gray-400">Checking the mailbag…</p>}
      {isError && <p role="status" className="text-sm text-gray-400">Fan mail is unavailable right now.</p>}
      {Array.isArray(mail) && mail.length === 0 && (
        <p className="text-sm text-gray-400">No letters yet. Big matches, title matches and PPVs bring them in.</p>
      )}
      {Array.isArray(mail) && mail.length > 0 && (
        <ul className="space-y-3">
          {mail.map(letter => (
            <li key={letter.id} className="border-l-2 border-amber-700/60 pl-3">
              <time dateTime={letter.game_date} className="text-xs tabular-nums text-gray-500">{letter.game_date}</time>
              {letter.body.split(/\r?\n\s*\r?\n/).filter(Boolean).map((line, index) => (
                <p key={index} className="mt-1 text-sm italic text-gray-200">{line.trim()}</p>
              ))}
            </li>
          ))}
        </ul>
      )}
    </section>
  );
}
