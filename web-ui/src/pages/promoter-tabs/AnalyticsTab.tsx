import { useEffect, useMemo, useRef, useState } from 'react';
import { useQuery, useQueryClient } from '@tanstack/react-query';
import {
  ApiError,
  api,
  type LeaderboardMetric,
  type MatchQualityDistribution,
  type ServerLLMUsageSummary,
} from '../../api/client';
import { getErrorMessage } from '../../utils/errors';
import { formatUsd } from '../../utils/llm';
import WrestlerLink from '../../components/WrestlerLink';

interface RosterOption {
  id: string;
  name: string;
}

export interface AnalyticsTabProps {
  worldId: string;
  federationId: string;
  federationName?: string;
  dayKey?: string;
  roster: RosterOption[];
}

const QUERY_OPTIONS = {
  retry: false,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
} as const;

const SORT_OPTIONS: { key: LeaderboardMetric; label: string }[] = [
  { key: 'win_rate', label: 'Win Rate' },
  { key: 'avg_match_rating', label: 'Avg Rating' },
  { key: 'total_matches', label: 'Matches' },
  { key: 'wins', label: 'Wins' },
];

const LIMIT_OPTIONS = [10, 25, 50] as const;

const DEFAULT_STAR_BUCKETS = ['5.0', '4.5', '4.0', '3.5', '3.0', '2.5', '2.0'];

function formatCurrency(value: number): string {
  const rounded = Math.round(Math.abs(value));
  const negative = value < 0 && rounded > 0;
  return `${negative ? '-' : ''}$${rounded.toLocaleString()}`;
}

function formatPercent(rate: number): string {
  return `${(rate * 100).toFixed(1)}%`;
}

function formatMatchType(matchType: string): string {
  return matchType.replace(/_/g, ' ').toUpperCase();
}

function orderedBuckets(distribution: Record<string, number>): { bucket: string; count: number }[] {
  const keys = new Set<string>([...DEFAULT_STAR_BUCKETS, ...Object.keys(distribution)]);
  return Array.from(keys)
    .sort((a, b) => Number(b) - Number(a))
    .map(bucket => ({ bucket, count: distribution[bucket] ?? 0 }));
}

function PanelError({
  message,
  onRetry,
  notice = false,
}: {
  message: string;
  onRetry?: () => void;
  notice?: boolean;
}) {
  return (
    <div
      role="alert"
      className={
        notice
          ? 'border border-amber-800/70 bg-amber-950/40 px-4 py-3 text-sm text-amber-200'
          : 'border border-red-900/70 bg-red-950/30 px-4 py-3 text-sm text-red-300'
      }
    >
      <span>{message}</span>
      {onRetry && (
        <button
          type="button"
          onClick={onRetry}
          className="ml-2 underline hover:text-white"
        >
          Retry
        </button>
      )}
    </div>
  );
}

function WorldSummaryStrip({ worldId }: { worldId: string }) {
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ['analytics', worldId, 'summary'],
    queryFn: ({ signal }) => api.getWorldAnalyticsSummary(worldId, signal),
    ...QUERY_OPTIONS,
  });

  if (isPending) {
    return (
      <section aria-label="World summary" className="border border-line bg-panel px-4 py-3">
        <p role="status" className="text-xs uppercase tracking-wider text-gray-400">
          Loading world summary…
        </p>
      </section>
    );
  }

  if (isError || data?.error) {
    return (
      <section aria-label="World summary">
        <PanelError
          message={`Could not load world summary: ${data?.error ?? getErrorMessage(error)}`}
          onRetry={() => void refetch()}
        />
      </section>
    );
  }

  const cells = [
    { label: 'Date / Tick', value: `${data.game_date} (Tick ${data.tick})` },
    { label: 'Federations', value: `${data.federations} ${data.federations === 1 ? 'Federation' : 'Federations'}` },
    { label: 'Talent Pool', value: `${data.wrestlers} ${data.wrestlers === 1 ? 'Wrestler' : 'Wrestlers'}` },
    { label: 'Contracts', value: `${data.active_contracts} Active ${data.active_contracts === 1 ? 'Contract' : 'Contracts'}` },
    { label: 'Events', value: `${data.shows_completed} ${data.shows_completed === 1 ? 'Show' : 'Shows'} Completed` },
    { label: 'Bouts', value: `${data.total_matches} ${data.total_matches === 1 ? 'Match' : 'Matches'}` },
    { label: 'Creative', value: `${data.active_storylines} Active ${data.active_storylines === 1 ? 'Storyline' : 'Storylines'}` },
  ];

  return (
    <section
      aria-label="World summary"
      className="grid grid-cols-2 border border-line bg-panel sm:grid-cols-4 lg:grid-cols-7 lg:divide-x lg:divide-line"
    >
      {cells.map(cell => (
        <div key={cell.label} className="border-b border-line px-3 py-2.5 lg:border-b-0">
          <div className="text-[10px] font-medium uppercase tracking-wider text-gray-500">
            {cell.label}
          </div>
          <div className="mt-0.5 text-xs font-semibold tabular-nums text-gray-100">
            {cell.value}
          </div>
        </div>
      ))}
    </section>
  );
}

function FederationHealthPanel({
  worldId,
  federationId,
  federationName,
}: {
  worldId: string;
  federationId: string;
  federationName?: string;
}) {
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ['analytics', worldId, 'federation', federationId],
    queryFn: ({ signal }) => api.getFederationHealth(worldId, federationId, signal),
    ...QUERY_OPTIONS,
  });

  const isForbidden = isError && error instanceof ApiError && error.status === 403;

  return (
    <section
      aria-labelledby="federation-health-heading"
      className="flex flex-col border border-line bg-panel lg:col-span-5"
    >
      <div className="flex items-center justify-between border-b border-line bg-inset px-4 py-2.5">
        <h3
          id="federation-health-heading"
          className="font-display text-lg uppercase tracking-wide text-gray-100"
        >
          Federation Health
        </h3>
        <span className="text-[11px] font-medium uppercase tracking-wider text-gray-500">
          {data?.name ?? federationName ?? 'My Federation'}
        </span>
      </div>

      {isPending ? (
        <div className="p-4">
          <p role="status" className="text-xs uppercase tracking-wider text-gray-400">
            Loading federation health…
          </p>
        </div>
      ) : isForbidden ? (
        <div className="p-4">
          <PanelError
            notice
            message="Access restricted (403): Federation health and financial balance are only available to members of this promotion."
          />
        </div>
      ) : isError ? (
        <div className="p-4">
          <PanelError
            message={`Could not load federation health: ${getErrorMessage(error)}`}
            onRetry={() => void refetch()}
          />
        </div>
      ) : (
        <dl className="flex-1 divide-y divide-line">
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Roster Count</dt>
            <dd className="font-semibold tabular-nums text-gray-100">{data.roster_count}</dd>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Balance</dt>
            <dd className={`font-semibold tabular-nums ${data.balance < 0 ? 'text-red-400' : 'text-yellow-300'}`}>
              {formatCurrency(data.balance)}
            </dd>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Shows Completed</dt>
            <dd className="font-semibold tabular-nums text-gray-100">{data.shows_completed}</dd>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Avg Show Rating</dt>
            <dd className="font-semibold tabular-nums text-gray-100">
              {data.avg_show_rating.toFixed(2)} / 5
            </dd>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Avg TV Rating</dt>
            <dd className="font-semibold tabular-nums text-gray-100">
              {data.avg_tv_rating.toFixed(2)}
            </dd>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Avg Gate Revenue</dt>
            <dd className="font-semibold tabular-nums text-gray-100">
              {formatCurrency(data.avg_gate_revenue)}
            </dd>
          </div>
          <div className="flex items-center justify-between px-4 py-2 text-sm hover:bg-surface/60">
            <dt className="text-gray-400">Total Gate Revenue</dt>
            <dd className="font-semibold tabular-nums text-yellow-300">
              {formatCurrency(data.total_gate_revenue)}
            </dd>
          </div>
        </dl>
      )}
    </section>
  );
}

function MatchQualityPanel({
  worldId,
  federationId,
}: {
  worldId: string;
  federationId: string;
}) {
  const [scope, setScope] = useState<'federation' | 'world'>('federation');
  const activeFederationId = scope === 'federation' ? federationId : null;

  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ['analytics', worldId, 'match-quality', activeFederationId ?? 'world'],
    queryFn: ({ signal }) => api.getMatchQuality(worldId, activeFederationId, signal),
    ...QUERY_OPTIONS,
  });

  const renderHistogram = (quality: MatchQualityDistribution) => {
    if (quality.total_matches === 0) {
      return (
        <p className="py-8 text-center text-sm text-gray-400">
          No rated matches recorded {scope === 'federation' ? 'for your federation' : 'in this world'} yet.
        </p>
      );
    }

    const rows = orderedBuckets(quality.distribution);
    const maxCount = Math.max(1, ...rows.map(r => r.count));

    return (
      <>
        <div className="border-b border-line pb-3 text-xs tabular-nums text-gray-400">
          <span>{quality.total_matches} {quality.total_matches === 1 ? 'match' : 'matches'}</span>
          {' · '}
          <span>
            Avg <strong className="text-gray-100">{(quality.avg_rating ?? 0).toFixed(2)}</strong>
          </span>
          {' · '}
          <span>
            Min <strong className="text-gray-100">{(quality.min_rating ?? 0).toFixed(2)}</strong>
          </span>
          {' · '}
          <span>
            Max <strong className="text-gray-100">{(quality.max_rating ?? 0).toFixed(2)}</strong>
          </span>
        </div>

        <ol aria-label="Match rating distribution" className="mt-3 space-y-2">
          {rows.map(({ bucket, count }) => {
            const pct = count > 0 ? Math.round((count / maxCount) * 100) : 0;
            return (
              <li key={bucket} className="flex items-center gap-3">
                <span className="w-11 shrink-0 text-xs font-semibold tabular-nums text-gray-300">
                  {bucket}★
                </span>
                <div
                  className="h-3 flex-1 border border-line bg-inset"
                  role="img"
                  aria-label={`${bucket} stars: ${count} ${count === 1 ? 'match' : 'matches'}`}
                >
                  <div
                    className="h-full bg-amber-600 transition-all duration-200"
                    style={{ width: `${pct}%` }}
                  />
                </div>
                <span className="w-8 shrink-0 text-right text-xs font-semibold tabular-nums text-gray-100">
                  {count}
                </span>
              </li>
            );
          })}
        </ol>
      </>
    );
  };

  return (
    <section
      aria-labelledby="match-quality-heading"
      className="flex flex-col border border-line bg-panel lg:col-span-7"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-inset px-4 py-2">
        <h3
          id="match-quality-heading"
          className="font-display text-lg uppercase tracking-wide text-gray-100"
        >
          Match Quality
        </h3>
        <div role="group" aria-label="Match quality scope" className="flex border border-line">
          <button
            type="button"
            aria-pressed={scope === 'federation'}
            onClick={() => setScope('federation')}
            className={`px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
              scope === 'federation'
                ? 'bg-amber-600 text-white'
                : 'bg-panel text-gray-400 hover:bg-surface hover:text-gray-200'
            }`}
          >
            My Federation
          </button>
          <button
            type="button"
            aria-pressed={scope === 'world'}
            onClick={() => setScope('world')}
            className={`px-2.5 py-1 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
              scope === 'world'
                ? 'bg-amber-600 text-white'
                : 'bg-panel text-gray-400 hover:bg-surface hover:text-gray-200'
            }`}
          >
            Full World
          </button>
        </div>
      </div>

      <div className="flex flex-1 flex-col justify-between p-4">
        {isPending ? (
          <p role="status" className="text-xs uppercase tracking-wider text-gray-400">
            Loading match quality…
          </p>
        ) : isError ? (
          <PanelError
            message={`Could not load match quality: ${getErrorMessage(error)}`}
            onRetry={() => void refetch()}
          />
        ) : (
          renderHistogram(data)
        )}
      </div>
    </section>
  );
}

function WrestlerPerformancePanel({
  worldId,
  selectedWrestlerId,
  onSelectWrestler,
  roster,
}: {
  worldId: string;
  selectedWrestlerId: string | null;
  onSelectWrestler: (id: string | null) => void;
  roster: RosterOption[];
}) {
  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ['analytics', worldId, 'wrestler', selectedWrestlerId],
    queryFn: ({ signal }) => api.getWrestlerPerformance(worldId, selectedWrestlerId!, undefined, signal),
    enabled: Boolean(selectedWrestlerId),
    ...QUERY_OPTIONS,
  });

  const rosterContainsSelected = roster.some(w => w.id === selectedWrestlerId);

  return (
    <section
      aria-labelledby="wrestler-performance-heading"
      className="flex flex-col border border-line bg-panel lg:col-span-5"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-inset px-4 py-2">
        <h3
          id="wrestler-performance-heading"
          className="font-display text-lg uppercase tracking-wide text-gray-100"
        >
          Wrestler Performance{data ? ` — ${data.name}` : ''}
        </h3>
        {roster.length > 0 && (
          <label className="flex items-center gap-1.5 text-[11px] uppercase tracking-wider text-gray-400">
            <span className="sr-only">Inspect roster wrestler</span>
            <select
              aria-label="Inspect roster wrestler"
              value={rosterContainsSelected && selectedWrestlerId ? selectedWrestlerId : ''}
              onChange={e => onSelectWrestler(e.target.value || null)}
              className="border border-line bg-surface px-2 py-1 text-xs normal-case text-gray-200"
            >
              <option value="">Pick roster…</option>
              {roster.map(w => (
                <option key={w.id} value={w.id}>{w.name}</option>
              ))}
            </select>
          </label>
        )}
      </div>

      {!selectedWrestlerId ? (
        <div className="flex flex-1 items-center justify-center p-6 text-center text-sm text-gray-400">
          Select a wrestler from the Top Performers table or the roster dropdown to inspect their match history.
        </div>
      ) : isPending ? (
        <div className="p-4">
          <p role="status" className="text-xs uppercase tracking-wider text-gray-400">
            Loading wrestler performance…
          </p>
        </div>
      ) : isError ? (
        <div className="p-4">
          <PanelError
            message={`Could not load wrestler performance: ${getErrorMessage(error)}`}
            onRetry={() => void refetch()}
          />
        </div>
      ) : (
        <>
          <div className="grid grid-cols-5 divide-x divide-line border-b border-line bg-inset">
            <div className="p-2.5 text-center">
              <div className="text-[10px] font-medium uppercase tracking-wider text-gray-500">Matches</div>
              <div className="mt-0.5 font-display text-lg tabular-nums text-gray-100">{data.total_matches}</div>
            </div>
            <div className="p-2.5 text-center">
              <div className="text-[10px] font-medium uppercase tracking-wider text-gray-500">Record</div>
              <div className="mt-0.5 font-display text-lg tabular-nums text-gray-100">
                {data.wins}-{data.losses}-{data.draws}
              </div>
            </div>
            <div className="p-2.5 text-center">
              <div className="text-[10px] font-medium uppercase tracking-wider text-gray-500">Win Rate</div>
              <div className="mt-0.5 font-display text-lg tabular-nums text-amber-300">
                {formatPercent(data.win_rate)}
              </div>
            </div>
            <div className="p-2.5 text-center">
              <div className="text-[10px] font-medium uppercase tracking-wider text-gray-500">Avg</div>
              <div className="mt-0.5 font-display text-lg tabular-nums text-yellow-300">
                {data.avg_match_rating.toFixed(2)}
              </div>
            </div>
            <div className="p-2.5 text-center">
              <div className="text-[10px] font-medium uppercase tracking-wider text-gray-500">Best</div>
              <div className="mt-0.5 font-display text-lg tabular-nums text-yellow-300">
                {data.best_match_rating.toFixed(2)}
              </div>
            </div>
          </div>

          <div className="flex items-center justify-between border-b border-line px-4 py-2 text-[10px] font-semibold uppercase tracking-wider text-gray-500">
            <span>Recent Matches ({data.recent_matches.length})</span>
            <span>Rating / Crowd Heat</span>
          </div>

          {data.recent_matches.length === 0 ? (
            <p className="p-6 text-center text-sm text-gray-400">
              No completed matches recorded for {data.name} yet.
            </p>
          ) : (
            <ul className="flex-1 divide-y divide-line">
              {data.recent_matches.map(match => {
                const heat = match.crowd_heat != null ? Math.max(0, Math.min(100, Math.round(match.crowd_heat))) : null;
                const badgeClass =
                  match.result === 'win'
                    ? 'bg-amber-600 text-white'
                    : match.result === 'draw'
                      ? 'border border-line bg-surface text-yellow-300'
                      : 'border border-line bg-inset text-gray-400';

                return (
                  <li
                    key={match.match_id}
                    className="flex items-center justify-between gap-3 px-4 py-2 hover:bg-surface/60"
                  >
                    <div className="flex min-w-0 items-center gap-2.5">
                      <span className={`w-12 shrink-0 py-0.5 text-center text-[10px] font-semibold uppercase tracking-wider ${badgeClass}`}>
                        {match.result}
                      </span>
                      <span className="truncate text-xs font-medium uppercase tracking-wide text-gray-200">
                        {formatMatchType(match.match_type)}
                      </span>
                    </div>

                    <div className="flex shrink-0 items-center gap-3">
                      <span className="text-xs font-semibold tabular-nums text-yellow-300">
                        {match.rating != null ? `${match.rating.toFixed(2)}★` : '—'}
                      </span>
                      <div
                        className="h-1.5 w-16 border border-line bg-inset"
                        role="img"
                        aria-label={heat != null ? `Crowd heat ${heat}%` : 'Crowd heat not recorded'}
                        title={heat != null ? `Crowd heat: ${heat}%` : 'Crowd heat not recorded'}
                      >
                        <div
                          className="h-full bg-amber-600"
                          style={{ width: `${heat ?? 0}%` }}
                        />
                      </div>
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          <div className="border-t border-line bg-inset px-4 py-2 text-right text-xs">
            <WrestlerLink
              id={data.wrestler_id}
              name={`Open ${data.name} profile →`}
              className="text-amber-300 hover:text-amber-200 hover:underline"
            />
          </div>
        </>
      )}
    </section>
  );
}

function summarizeServerLLM(data: ServerLLMUsageSummary) {
  const calls = data.lifetime_request_count ?? data.request_count ?? data.total_calls ?? 0;
  const cost = data.lifetime_cost_usd ?? data.total_cost_usd ?? data.total_cost ?? 0;
  const hardLimit = data.hard_limit_usd ?? 0;
  const softLimit = data.soft_limit_usd ?? 0;

  let budgetLabel = 'No hard budget cap configured';
  if (hardLimit > 0) {
    const remaining = Math.max(0, hardLimit - cost);
    budgetLabel = `${formatUsd(remaining)} budget remaining of ${formatUsd(hardLimit)} cap`;
  } else if (softLimit > 0) {
    budgetLabel = data.is_over_soft_limit
      ? `Over ${formatUsd(softLimit)} soft budget target`
      : `Soft budget target: ${formatUsd(softLimit)}`;
  }

  return { calls, cost, hardLimit, softLimit, budgetLabel };
}

function ServerLLMUsageFooter() {
  const [expanded, setExpanded] = useState(false);

  const { data, isPending, isError, error, refetch } = useQuery({
    queryKey: ['analytics', 'llm-usage'],
    queryFn: ({ signal }) => api.getServerLLMUsage(signal),
    ...QUERY_OPTIONS,
  });

  const summary = useMemo(() => (data ? summarizeServerLLM(data) : null), [data]);

  return (
    <section
      aria-labelledby="server-llm-usage-heading"
      className="border border-line bg-inset"
    >
      <div className="flex flex-wrap items-center justify-between gap-2 px-4 py-2">
        <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-[11px] font-medium uppercase tracking-wider text-gray-400 tabular-nums">
          <h3 id="server-llm-usage-heading" className="font-semibold text-gray-200">
            Server LLM Usage (Global)
          </h3>
          <span aria-hidden="true">—</span>
          {isPending ? (
            <span role="status">Loading global server LLM usage…</span>
          ) : isError ? (
            <span role="alert" className="text-red-400">
              Unavailable ({getErrorMessage(error)})
            </span>
          ) : data.error ? (
            <span role="alert" className="text-amber-300">
              {data.error}
            </span>
          ) : summary ? (
            <span>
              {summary.calls.toLocaleString()} API {summary.calls === 1 ? 'call' : 'calls'}
              {' · '}
              {formatUsd(summary.cost)} spent
              {' · '}
              {summary.budgetLabel}
            </span>
          ) : null}
        </div>

        <div className="flex items-center gap-3">
          {isError && (
            <button
              type="button"
              onClick={() => void refetch()}
              className="text-[11px] font-semibold uppercase tracking-wider text-amber-300 underline hover:text-white"
            >
              Retry
            </button>
          )}
          <button
            type="button"
            aria-expanded={expanded}
            onClick={() => setExpanded(prev => !prev)}
            className="text-[11px] font-semibold uppercase tracking-wider text-amber-400 hover:text-white"
          >
            {expanded ? 'Collapse' : 'Expand'}
          </button>
        </div>
      </div>

      {expanded && (
        <div className="border-t border-line bg-panel px-4 py-3 text-xs text-gray-300">
          <p className="mb-3 text-gray-400">
            Server-wide LLM usage across all worlds on this instance. Per-world storytelling spend and daily caps are configured separately in AI Storytelling under the World tab.
          </p>
          {isError ? (
            <PanelError
              message={`Could not load server LLM usage: ${getErrorMessage(error)}`}
              onRetry={() => void refetch()}
            />
          ) : isPending ? (
            <p role="status" className="text-gray-400">Loading details…</p>
          ) : data.error ? (
            <PanelError notice message={`LLM tracker reported: ${data.error}`} />
          ) : summary ? (
            <dl className="grid grid-cols-2 gap-3 sm:grid-cols-3 lg:grid-cols-6">
              <div className="border border-line bg-inset p-2.5">
                <dt className="text-[10px] uppercase tracking-wider text-gray-500">Lifetime Calls</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums text-gray-100">
                  {summary.calls.toLocaleString()}
                </dd>
              </div>
              <div className="border border-line bg-inset p-2.5">
                <dt className="text-[10px] uppercase tracking-wider text-gray-500">Session Calls</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums text-gray-100">
                  {(data.request_count ?? 0).toLocaleString()}
                </dd>
              </div>
              <div className="border border-line bg-inset p-2.5">
                <dt className="text-[10px] uppercase tracking-wider text-gray-500">Lifetime Spend</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums text-yellow-300">
                  {formatUsd(summary.cost)}
                </dd>
              </div>
              <div className="border border-line bg-inset p-2.5">
                <dt className="text-[10px] uppercase tracking-wider text-gray-500">Total Tokens</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums text-gray-100">
                  {(data.total_tokens ?? 0).toLocaleString()}
                </dd>
              </div>
              <div className="border border-line bg-inset p-2.5">
                <dt className="text-[10px] uppercase tracking-wider text-gray-500">Soft / Hard Cap</dt>
                <dd className="mt-0.5 text-sm font-semibold tabular-nums text-gray-100">
                  {summary.softLimit > 0 ? formatUsd(summary.softLimit) : 'None'}
                  {' / '}
                  {summary.hardLimit > 0 ? formatUsd(summary.hardLimit) : 'None'}
                </dd>
              </div>
              <div className="border border-line bg-inset p-2.5">
                <dt className="text-[10px] uppercase tracking-wider text-gray-500">Budget Status</dt>
                <dd className={`mt-0.5 text-sm font-semibold ${data.is_over_soft_limit ? 'text-amber-300' : 'text-green-400'}`}>
                  {data.is_over_soft_limit ? 'Over soft limit' : 'Within budget'}
                </dd>
              </div>
            </dl>
          ) : null}
        </div>
      )}
    </section>
  );
}

export default function AnalyticsTab({
  worldId,
  federationId,
  federationName,
  dayKey,
  roster,
}: AnalyticsTabProps) {
  const queryClient = useQueryClient();
  const previousDayKey = useRef<string | undefined>(dayKey);

  const [metric, setMetric] = useState<LeaderboardMetric>('win_rate');
  const [limit, setLimit] = useState<number>(10);
  const [selectedWrestlerId, setSelectedWrestlerId] = useState<string | null>(null);

  useEffect(() => {
    if (previousDayKey.current !== undefined && previousDayKey.current !== dayKey) {
      void queryClient.invalidateQueries({ queryKey: ['analytics'] });
    }
    previousDayKey.current = dayKey;
  }, [dayKey, queryClient]);

  const leaderboardQuery = useQuery({
    queryKey: ['analytics', worldId, 'leaderboard', metric, limit],
    queryFn: ({ signal }) => api.getAnalyticsLeaderboard(worldId, metric, limit, signal),
    ...QUERY_OPTIONS,
  });

  const activeWrestlerId =
    selectedWrestlerId ?? leaderboardQuery.data?.[0]?.wrestler_id ?? null;

  return (
    <div className="space-y-4 pb-8">
      {/* Page Title Row */}
      <div className="flex flex-wrap items-baseline justify-between gap-2 border-b border-line pb-2">
        <h2 className="text-2xl text-gray-100 sm:text-3xl">Analytics</h2>
        <span className="text-[11px] font-medium uppercase tracking-wider text-gray-500">
          Promotion Telemetry &amp; Performance Ledger
        </span>
      </div>

      {/* 1. World Summary Ledger Strip */}
      <WorldSummaryStrip worldId={worldId} />

      {/* 2. Two-Column Row: Federation Health & Match Quality */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <FederationHealthPanel
          worldId={worldId}
          federationId={federationId}
          federationName={federationName}
        />
        <MatchQualityPanel worldId={worldId} federationId={federationId} />
      </div>

      {/* 3. Master-Detail Split: Top Performers & Wrestler Performance */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
        <section
          aria-labelledby="top-performers-heading"
          className="flex flex-col border border-line bg-panel lg:col-span-7"
        >
          <div className="flex flex-wrap items-center justify-between gap-2 border-b border-line bg-inset px-4 py-2">
            <h3
              id="top-performers-heading"
              className="font-display text-lg uppercase tracking-wide text-gray-100"
            >
              Top Performers
            </h3>

            <div className="flex flex-wrap items-center gap-2">
              <div role="group" aria-label="Leaderboard sort metric" className="flex flex-wrap items-center gap-1">
                {SORT_OPTIONS.map(option => (
                  <button
                    key={option.key}
                    type="button"
                    aria-pressed={metric === option.key}
                    onClick={() => setMetric(option.key)}
                    className={`border px-2 py-1 text-[11px] font-semibold uppercase tracking-wider transition-colors ${
                      metric === option.key
                        ? 'border-amber-600 bg-amber-600 text-white'
                        : 'border-line bg-panel text-gray-400 hover:bg-surface hover:text-gray-200'
                    }`}
                  >
                    {option.label}
                  </button>
                ))}
              </div>

              <label className="flex items-center gap-1 text-[11px] uppercase tracking-wider text-gray-400">
                <span className="sr-only">Leaderboard limit</span>
                <select
                  aria-label="Leaderboard limit"
                  value={limit}
                  onChange={e => setLimit(Number(e.target.value))}
                  className="border border-line bg-surface px-2 py-1 text-xs tabular-nums text-gray-200"
                >
                  {LIMIT_OPTIONS.map(n => (
                    <option key={n} value={n}>Top {n}</option>
                  ))}
                </select>
              </label>
            </div>
          </div>

          {leaderboardQuery.isPending ? (
            <div className="p-4">
              <p role="status" className="text-xs uppercase tracking-wider text-gray-400">
                Loading leaderboard…
              </p>
            </div>
          ) : leaderboardQuery.isError ? (
            <div className="p-4">
              <PanelError
                message={`Could not load leaderboard: ${getErrorMessage(leaderboardQuery.error)}`}
                onRetry={() => void leaderboardQuery.refetch()}
              />
            </div>
          ) : leaderboardQuery.data.length === 0 ? (
            <p className="p-8 text-center text-sm text-gray-400">
              No completed matches yet. Advance the schedule to populate the leaderboard.
            </p>
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-left">
                <thead>
                  <tr className="border-b border-line bg-inset text-[10px] font-semibold uppercase tracking-wider text-gray-500">
                    <th scope="col" className="w-10 px-3 py-2">#</th>
                    <th scope="col" className="px-3 py-2">Wrestler</th>
                    <th scope="col" className="px-3 py-2 text-right">Wins / Matches</th>
                    <th scope="col" className="px-3 py-2 text-right">Win Rate</th>
                    <th scope="col" className="px-3 py-2 text-right">Avg Rating</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-line text-xs">
                  {leaderboardQuery.data.map((entry, idx) => {
                    const isSelected = entry.wrestler_id === activeWrestlerId;
                    return (
                      <tr
                        key={entry.wrestler_id}
                        onClick={() => setSelectedWrestlerId(entry.wrestler_id)}
                        className={`cursor-pointer transition-colors ${
                          isSelected
                            ? 'border-l-2 border-amber-600 bg-surface'
                            : 'hover:bg-surface/60'
                        }`}
                      >
                        <td className={`px-3 py-2 tabular-nums ${isSelected ? 'font-bold text-amber-400' : 'text-gray-500'}`}>
                          {idx + 1}
                        </td>
                        <td className="px-3 py-2 font-semibold text-gray-100">
                          <button
                            type="button"
                            onClick={e => {
                              e.stopPropagation();
                              setSelectedWrestlerId(entry.wrestler_id);
                            }}
                            aria-pressed={isSelected}
                            className="text-left hover:text-amber-300"
                          >
                            {entry.name}
                          </button>
                        </td>
                        <td className="px-3 py-2 text-right tabular-nums text-gray-300">
                          {entry.wins} / {entry.total_matches}
                        </td>
                        <td className="px-3 py-2 text-right font-semibold tabular-nums text-gray-100">
                          {formatPercent(entry.win_rate)}
                        </td>
                        <td className="px-3 py-2 text-right font-semibold tabular-nums text-yellow-300">
                          {entry.avg_match_rating.toFixed(2)}★
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </section>

        <WrestlerPerformancePanel
          worldId={worldId}
          selectedWrestlerId={activeWrestlerId}
          onSelectWrestler={setSelectedWrestlerId}
          roster={roster}
        />
      </div>

      {/* 4. Collapsible Server LLM Usage Bar */}
      <ServerLLMUsageFooter />
    </div>
  );
}
