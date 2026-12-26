/**
 * Shared React Query defaults for `dayKey`-driven panels and hooks:
 * single-attempt fetch with no background window-focus or reconnect refetches.
 */
export const DAY_QUERY_OPTIONS = {
  retry: false,
  refetchOnWindowFocus: false,
  refetchOnReconnect: false,
} as const;
