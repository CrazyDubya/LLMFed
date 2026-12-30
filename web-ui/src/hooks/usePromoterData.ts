import { useState, useEffect, useCallback, useMemo, useRef } from 'react';
import { api, type Championship, type FederationAudience, type PlayerAction, type Portrait, type ScoutingProspect, type TalentMarket, type TalentOfferTerms, type World, type WorldNewsArticle } from '../api/client';
import type { TabKey } from '../pages/promoterScreens';
import { getErrorMessage } from '../utils/errors';
import { useDayActionReceipt } from './useDayActionReceipt';
import type { WorldEvent } from './useWorldSocket';

interface Wrestler {
  id: string; name: string; popularity: number; alignment: string;
  condition: number; is_injured: boolean; is_npc: boolean;
  gender?: string; portrait?: Portrait; asking_price?: number;
}

export type PromoterChampionship = Championship & {
  holderName: string | null;
  holder2Name: string | null;
  holderTeamName: string | null;
};

type DataSlice =
  | 'storylines'
  | 'managerBonds'
  | 'managers'
  | 'audience'
  | 'scoutingBoard'
  | 'talentMarket'
  | 'shows'
  | 'championships'
  | 'news';

const TAB_SLICES: Partial<Record<TabKey, readonly DataSlice[]>> = {
  warroom: ['storylines', 'managerBonds', 'audience'],
  roster: ['managerBonds'],
  freeagents: ['scoutingBoard'],
  talent: ['talentMarket'],
  shows: ['shows'],
  titles: ['championships'],
  storylines: ['storylines'],
  relationships: ['managerBonds', 'managers'],
  news: ['news'],
};

const unknownTick = -Infinity;

function tickNumber(tick: unknown) {
  return typeof tick === 'number' && Number.isFinite(tick) ? tick : unknownTick;
}

type Scope = { worldId: string | null; federationId: string | null };

type AudienceState = {
  scope: Scope;
  timeline: number;
  data: FederationAudience | null;
  pending?: 'recent' | 'older';
  error?: 'recent' | 'older';
};

function refreshAudiencePage(data: FederationAudience, previous: FederationAudience | null): FederationAudience {
  if (!previous || !data.next_cursor) return data;
  const boundary = previous.shows.findIndex(show => show.id === data.next_cursor);
  if (boundary < 0) return data;
  return {
    ...data,
    shows: [...data.shows, ...previous.shows.slice(boundary + 1)],
    next_cursor: previous.next_cursor,
  };
}

type ScoutingBoard = {
  scope: Scope;
  entries: ScoutingProspect[] | null;
  loadError: boolean;
};

function createRefreshState(scope: Scope, initialTab: TabKey) {
  return {
    scope,
    active: true,
    running: null as Promise<void> | null,
    queuedTick: null as number | null,
    inFlightTick: unknownTick,
    coveredTick: unknownTick,
    lastSocketTick: unknownTick,
    timeline: 0,
    advancing: 0,
    backgroundAdvancing: false,
    dayActionPending: false,
    scoutingPending: false,
    scoutingRequest: 0,
    deferredTick: null as number | null,
    audienceRequest: 0,
    audiencePending: false,
    lastTab: initialTab,
    sliceCoveredTick: {} as Partial<Record<DataSlice, number>>,
    sliceTimeline: {} as Partial<Record<DataSlice, number>>,
    sliceInFlight: {} as Partial<Record<DataSlice, number>>,
  };
}

type RefreshState = ReturnType<typeof createRefreshState>;

function needsRefresh(refresh: RefreshState, tick: number) {
  return tick === unknownTick || tick > Math.max(refresh.coveredTick, refresh.inFlightTick);
}

export function usePromoterData(worldId: string | null, federationId: string | null, tab: TabKey = 'warroom') {
  const [federation, setFederation] = useState<any>(null);
  const [roster, setRoster] = useState<Wrestler[]>([]);
  const [freeAgents, setFreeAgents] = useState<Wrestler[]>([]);
  const [scoutingBoard, setScoutingBoard] = useState<ScoutingBoard | null>(null);
  const [scoutingPendingScope, setScoutingPendingScope] = useState<Scope | null>(null);
  const [shows, setShows] = useState<Awaited<ReturnType<typeof api.getShows>>>([]);
  const [championships, setChampionships] = useState<Championship[]>([]);
  const [news, setNews] = useState<WorldNewsArticle[] | 'error' | null>(null);
  const [worldData, setWorldData] = useState<World | null>(null);
  // The date is known before the rest has loaded, so panels that follow it can load once instead of twice.
  const [openedOn, setOpenedOn] = useState<{ scope: Scope; date?: string } | null>(null);
  const [storylines, setStorylines] = useState<any[]>([]);
  const [stables, setStables] = useState<any[]>([]);
  const [managerBonds, setManagerBonds] = useState<any[]>([]);
  const [managers, setManagers] = useState<any[]>([]);
  const [audience, setAudience] = useState<AudienceState | null>(null);
  const [talentMarket, setTalentMarket] = useState<{ scope: Scope; data?: TalentMarket; error?: string }>();
  const [advancingScope, setAdvancingScope] = useState<Scope | null>(null);
  const [dayActionScope, setDayActionScope] = useState<Scope | null>(null);
  const [error, setError] = useState('');
  const { receipt, dismissReceipt, trackAction, refreshReceipt } = useDayActionReceipt(worldId, federationId);

  const scope = useMemo(() => ({ worldId, federationId }), [worldId, federationId]);
  const tabRef = useRef<TabKey>(tab);
  tabRef.current = tab;
  const refreshRef = useRef<RefreshState | null>(null);
  const getRefresh = useCallback(() => {
    const refresh = refreshRef.current;
    return refresh?.scope === scope ? refresh : null;
  }, [scope]);

  const enrichedChampionships = useMemo<PromoterChampionship[]>(() => {
    const wrestlerNames = new Map<string, string>(
      [...freeAgents, ...roster].map(w => [w.id, w.name]),
    );
    return championships.map(champ => ({
      ...champ,
      holder2Name: champ.current_holder2_id ? champ.holder2_name ?? wrestlerNames.get(champ.current_holder2_id) ?? null : null,
      holderTeamName: champ.current_holder_team_name ?? null,
      holderName: champ.current_holder_id
        ? (champ.holder_name ?? wrestlerNames.get(champ.current_holder_id) ?? null)
        : null,
    }));
  }, [championships, roster, freeAgents]);

  const fetchAudience = useCallback(async (refresh: RefreshState, timeline: number, cursor?: string) => {
    const { worldId, federationId } = refresh.scope;
    if (!worldId || !federationId) return;
    const page = cursor ? 'older' : 'recent';
    const request = ++refresh.audienceRequest;
    refresh.audiencePending = true;
    const isCurrent = () => refresh.active && refresh.timeline === timeline && refresh.audienceRequest === request;
    const previousData = (previous: AudienceState | null) =>
      previous?.scope === refresh.scope && previous.timeline === timeline ? previous.data : null;
    setAudience(previous => ({
      scope: refresh.scope,
      timeline,
      data: previousData(previous),
      pending: page,
    }));
    try {
      const data = await api.getFederationAudience(worldId, federationId, cursor);
      if (isCurrent()) setAudience(previous => {
        const prior = previousData(previous);
        return {
          scope: refresh.scope,
          timeline,
          data: cursor && prior
            ? { ...prior, shows: [...prior.shows, ...data.shows], next_cursor: data.next_cursor }
            : refreshAudiencePage(data, prior),
        };
      });
    } catch {
      if (isCurrent()) setAudience(previous => ({
        scope: refresh.scope,
        timeline,
        data: previousData(previous),
        error: page,
      }));
    } finally {
      if (refresh.audienceRequest === request) refresh.audiencePending = false;
    }
  }, []);

  const fetchScoutingBoard = useCallback(async (refresh: RefreshState) => {
    const { federationId } = refresh.scope;
    if (!federationId || !refresh.active) return;
    const request = ++refresh.scoutingRequest;
    const timeline = refresh.timeline;
    const entries = await api.getScoutingShortlist(federationId).catch(() => null);
    if (!refresh.active || refresh.timeline !== timeline || refresh.scoutingRequest !== request) return;
    setScoutingBoard(previous => ({
      scope: refresh.scope,
      entries: entries ?? (previous?.scope === refresh.scope ? previous.entries : null),
      loadError: entries === null,
    }));
  }, []);

  const retryScoutingBoard = useCallback(() => {
    const refresh = getRefresh();
    if (refresh) return fetchScoutingBoard(refresh);
  }, [getRefresh, fetchScoutingBoard]);

  const loadSlice = useCallback(async (
    refresh: RefreshState,
    timeline: number,
    slice: DataSlice,
  ): Promise<() => void> => {
    const { worldId, federationId } = refresh.scope;
    if (!worldId || !federationId) return () => {};
    switch (slice) {
      case 'storylines': {
        const sls = await api.listStorylines(worldId, undefined, federationId);
        return () => setStorylines(sls);
      }
      case 'managerBonds': {
        const bonds = await api.listManagerBonds(worldId, federationId).catch(() => []);
        return () => setManagerBonds(bonds);
      }
      case 'managers': {
        const mgrs = await api.listManagers(worldId, federationId).catch(() => []);
        return () => setManagers(mgrs);
      }
      case 'audience':
        await fetchAudience(refresh, timeline);
        return () => {};
      case 'scoutingBoard':
        await fetchScoutingBoard(refresh);
        return () => {};
      case 'talentMarket': {
        const market = await api.getTalentMarket(worldId, federationId)
          .then(data => ({ data }), err => ({ error: getErrorMessage(err) }));
        return () => setTalentMarket(previous => ({
          ...(previous?.scope === refresh.scope ? previous : { scope: refresh.scope }),
          error: undefined,
          ...market,
        }));
      }
      case 'shows': {
        const sh = await api.getShows(federationId, 20, 'booking');
        return () => setShows(sh);
      }
      case 'championships': {
        const champs = await api.getChampionships(federationId);
        return () => setChampionships(champs);
      }
      case 'news': {
        const articles = await api.getNews(worldId).catch(() => 'error' as const);
        return () => setNews(articles);
      }
    }
  }, [fetchAudience, fetchScoutingBoard]);

  const fetchSlices = useCallback(async (
    refresh: RefreshState,
    timeline: number,
    slices: readonly DataSlice[],
    targetTick: number,
  ) => {
    if (!slices.length || !refresh.active || !refresh.scope.worldId || !refresh.scope.federationId) return;
    for (const slice of slices) {
      refresh.sliceInFlight[slice] = targetTick;
    }
    try {
      const requests = slices.map(slice => loadSlice(refresh, timeline, slice));
      const commits = await Promise.all(requests).catch(async err => {
        await Promise.allSettled(requests);
        throw err;
      });
      if (!refresh.active || refresh.timeline !== timeline) return;
      for (const commit of commits) commit();
      for (const slice of slices) {
        refresh.sliceTimeline[slice] = timeline;
        refresh.sliceCoveredTick[slice] = Math.max(refresh.sliceCoveredTick[slice] ?? unknownTick, targetTick);
      }
    } catch (err) {
      if (refresh.active && refresh.timeline === timeline) setError(getErrorMessage(err));
    } finally {
      for (const slice of slices) {
        if (refresh.sliceInFlight[slice] === targetTick) {
          delete refresh.sliceInFlight[slice];
        }
      }
    }
  }, [loadSlice]);

  const fetchData = useCallback(async (refresh: RefreshState, timeline: number, tick: number) => {
    const { worldId, federationId } = refresh.scope;
    if (!worldId || !federationId) return false;
    const slices = TAB_SLICES[tabRef.current] ?? [];
    for (const slice of slices) {
      refresh.sliceInFlight[slice] = tick;
    }
    try {
      const opened = (date?: string) => {
        if (refresh.active) setOpenedOn(previous => previous?.scope === refresh.scope ? previous : { scope: refresh.scope, date });
      };
      const worldRequest = api.getWorld(worldId).then(
        world => { opened(world.current_game_date); return world; },
        err => { opened(); throw err; },
      );
      const coreRequests = [
        api.getFederation(federationId),
        worldRequest,
        api.getRoster(federationId),
        api.listFreeAgents(worldId),
        api.listStables(worldId, federationId).catch(() => []),
      ] as const;
      const sliceRequests = slices.map(slice => loadSlice(refresh, timeline, slice));
      const allRequests = [...coreRequests, ...sliceRequests] as const;
      const results = await Promise.all(allRequests).catch(async err => {
        await Promise.allSettled(allRequests);
        throw err;
      });
      const [fed, world, rost, agents, stbs] = results.slice(0, 5) as [
        Awaited<typeof coreRequests[0]>,
        Awaited<typeof coreRequests[1]>,
        Awaited<typeof coreRequests[2]>,
        Awaited<typeof coreRequests[3]>,
        Awaited<typeof coreRequests[4]>,
      ];
      const sliceCommits = results.slice(5) as (() => void)[];
      if (!refresh.active || refresh.timeline !== timeline) return false;
      setFederation(fed);
      setWorldData(world);
      setRoster(rost);
      setFreeAgents(agents);
      setStables(stbs);
      for (const commit of sliceCommits) commit();
      if (tick === unknownTick) {
        refresh.sliceTimeline = {};
        refresh.sliceCoveredTick = {};
      }
      const coveredTick = Math.max(refresh.coveredTick, tick);
      for (const slice of slices) {
        refresh.sliceTimeline[slice] = timeline;
        refresh.sliceCoveredTick[slice] = Math.max(refresh.sliceCoveredTick[slice] ?? unknownTick, coveredTick);
      }
      return true;
    } catch (err) {
      if (refresh.active && refresh.timeline === timeline) setError(getErrorMessage(err));
      return false;
    } finally {
      for (const slice of slices) {
        if (refresh.sliceInFlight[slice] === tick) {
          delete refresh.sliceInFlight[slice];
        }
      }
    }
  }, [loadSlice]);

  const requestRefresh = useCallback(async (refresh: RefreshState | null, tick: number) => {
    if (!refresh?.active || !refresh.scope.worldId || !refresh.scope.federationId) return;
    refresh.queuedTick = Math.max(refresh.queuedTick ?? unknownTick, tick);
    return refresh.running ??= Promise.resolve().then(async () => {
      try {
        while (refresh.active && refresh.queuedTick !== null) {
          const { timeline } = refresh;
          const tick = refresh.inFlightTick = refresh.queuedTick;
          refresh.queuedTick = null;
          if (await fetchData(refresh, timeline, tick) && refresh.timeline === timeline) {
            refresh.coveredTick = Math.max(refresh.coveredTick, tick);
          }
          refresh.inFlightTick = unknownTick;
        }
      } finally {
        refresh.running = null;
      }
    });
  }, [fetchData]);

  const loadData = useCallback(() => requestRefresh(getRefresh(), unknownTick), [getRefresh, requestRefresh]);

  const refreshSliceGroup = useCallback(async (slices: readonly DataSlice[]) => {
    const refresh = getRefresh();
    if (!refresh?.active) return;
    const targetTick = Math.max(refresh.coveredTick, refresh.lastSocketTick);
    await fetchSlices(refresh, refresh.timeline, slices, targetTick);
  }, [getRefresh, fetchSlices]);

  const refreshStorylines = useCallback(() => refreshSliceGroup(['storylines']), [refreshSliceGroup]);
  const refreshRelationships = useCallback(() => refreshSliceGroup(['managers', 'managerBonds']), [refreshSliceGroup]);
  const refreshShows = useCallback(() => refreshSliceGroup(['shows']), [refreshSliceGroup]);
  const refreshTalentMarket = useCallback(() => refreshSliceGroup(['talentMarket']), [refreshSliceGroup]);

  const refreshStables = useCallback(async () => {
    const refresh = getRefresh();
    if (!refresh?.active || !refresh.scope.worldId || !refresh.scope.federationId) return;
    const { timeline } = refresh;
    try {
      const stbs = await api.listStables(refresh.scope.worldId, refresh.scope.federationId);
      if (refresh.active && refresh.timeline === timeline) setStables(stbs);
    } catch (err) {
      if (refresh.active && refresh.timeline === timeline) setError(getErrorMessage(err));
    }
  }, [getRefresh]);

  const retryAudience = useCallback(() => {
    const refresh = getRefresh();
    if (refresh?.active) void fetchAudience(refresh, refresh.timeline);
  }, [getRefresh, fetchAudience]);

  const loadOlderAudience = useCallback(() => {
    const refresh = getRefresh();
    const cursor = audience?.scope === scope && audience.timeline === refresh?.timeline && audience.data?.next_cursor;
    if (cursor && refresh?.active && !refresh.audiencePending) {
      void fetchAudience(refresh, refresh.timeline, cursor);
    }
  }, [audience, scope, getRefresh, fetchAudience]);

  useEffect(() => {
    const refresh = createRefreshState(scope, tabRef.current);
    refreshRef.current = refresh;
    requestRefresh(refresh, unknownTick);
    return () => {
      refresh.active = false;
      refreshRef.current = null;
    };
  }, [requestRefresh, scope]);

  useEffect(() => {
    const refresh = getRefresh();
    if (!refresh?.active || !refresh.scope.worldId || !refresh.scope.federationId) return;
    if (refresh.lastTab === tab) return;
    refresh.lastTab = tab;
    const slices = TAB_SLICES[tab];
    if (!slices?.length) return;
    const targetTick = Math.max(refresh.coveredTick, refresh.lastSocketTick);
    const stale = slices.filter(slice => {
      const inFlight = refresh.sliceInFlight[slice];
      if (inFlight !== undefined && (targetTick === unknownTick || inFlight >= targetTick)) {
        return false;
      }
      return (
        refresh.sliceTimeline[slice] !== refresh.timeline
        || (refresh.sliceCoveredTick[slice] ?? unknownTick) < targetTick
      );
    });
    if (stale.length > 0) {
      void fetchSlices(refresh, refresh.timeline, stale, targetTick);
    }
  }, [tab, scope, getRefresh, fetchSlices]);

  const refreshFromSocket = useCallback((refresh: RefreshState, tick: number) => {
    if (refresh.advancing > 0 || refresh.backgroundAdvancing) {
      refresh.deferredTick = Math.max(refresh.deferredTick ?? unknownTick, tick);
    } else {
      requestRefresh(refresh, tick);
    }
  }, [requestRefresh]);

  const setBackgroundAdvancing = useCallback((running: boolean) => {
    const refresh = getRefresh();
    if (!refresh?.active || refresh.backgroundAdvancing === running) return;
    refresh.backgroundAdvancing = running;
    if (!running && refresh.advancing === 0 && refresh.deferredTick !== null) {
      const tick = refresh.deferredTick;
      refresh.deferredTick = null;
      void requestRefresh(refresh, tick);
    }
  }, [getRefresh, requestRefresh]);

  const onAdvance = useCallback((event: WorldEvent) => {
    if (event.type !== 'advance') return;
    const job = event.job as { world_id?: string; status?: string } | undefined;
    if (!job || (job.world_id && job.world_id !== worldId)) return;
    if (job.status === 'running') setBackgroundAdvancing(true);
    else if (job.status === 'done' || job.status === 'stopped' || job.status === 'failed') {
      setBackgroundAdvancing(false);
    }
  }, [worldId, setBackgroundAdvancing]);

  const onTick = useCallback((event: WorldEvent) => {
    const refresh = getRefresh();
    if (!refresh || (event.world_id && event.world_id !== worldId)) return;
    void refreshReceipt();
    const tick = tickNumber(event.tick);
    if (tick !== unknownTick && tick <= refresh.lastSocketTick) {
      refresh.timeline++;
      refresh.coveredTick = refresh.inFlightTick = unknownTick;
      refresh.sliceCoveredTick = {};
      refresh.sliceTimeline = {};
      refresh.sliceInFlight = {};
      if (refresh.queuedTick !== null) refresh.queuedTick = unknownTick;
      if (refresh.deferredTick !== null) refresh.deferredTick = unknownTick;
    }
    refresh.lastSocketTick = tick;
    if (needsRefresh(refresh, tick)) refreshFromSocket(refresh, tick);
  }, [getRefresh, refreshFromSocket, refreshReceipt, worldId]);

  const onShowCompleted = useCallback((event: WorldEvent) => {
    const refresh = getRefresh();
    if (!refresh || (event.world_id && event.world_id !== worldId)) return;
    const tick = refresh.lastSocketTick;
    // The server commits the show's data before broadcasting its tick.
    if (needsRefresh(refresh, tick)) refreshFromSocket(refresh, tick);
  }, [getRefresh, refreshFromSocket, worldId]);

  const onReconnect = useCallback(() => {
    const refresh = getRefresh();
    if (refresh) refresh.lastSocketTick = unknownTick;
    return requestRefresh(refresh, unknownTick);
  }, [getRefresh, requestRefresh]);

  const runDayAction = useCallback(async (days: number, action?: {
    label: string;
    submit: () => Promise<PlayerAction>;
  } | {
    submit: () => Promise<unknown>;
  }) => {
    const refresh = getRefresh();
    if (!worldId || !refresh?.active || refresh.dayActionPending) return;
    refresh.dayActionPending = true;
    setDayActionScope(scope);
    let shouldCheckReceipt = false;
    try {
      if (action) {
        const submitted = await action.submit();
        if (refresh.active && 'label' in action) {
          trackAction(submitted as PlayerAction, action.label);
          shouldCheckReceipt = true;
        }
      }
      if (!refresh.active) return;
      const { timeline } = refresh;
      setAdvancingScope(scope);
      refresh.advancing++;
      let tick: number;
      try {
        const result = await api.advanceWorld(worldId, days);
        shouldCheckReceipt = true;
        tick = timeline === refresh.timeline ? tickNumber(result.current_tick) : unknownTick;
      } finally {
        refresh.advancing--;
      }
      if (!refresh.backgroundAdvancing) {
        const deferredTick = refresh.deferredTick;
        refresh.deferredTick = null;
        await requestRefresh(refresh, Math.max(tick, deferredTick ?? unknownTick));
      } else {
        refresh.deferredTick = Math.max(refresh.deferredTick ?? unknownTick, tick);
      }
    } catch (err) {
      if (!refresh.active) return;
      setError(getErrorMessage(err));
      if (!refresh.advancing && !refresh.backgroundAdvancing && refresh.deferredTick !== null) {
        const tick = refresh.deferredTick;
        refresh.deferredTick = null;
        await requestRefresh(refresh, tick);
      }
    } finally {
      refresh.dayActionPending = false;
      if (refresh.active) {
        setAdvancingScope(null);
        setDayActionScope(null);
        if (shouldCheckReceipt) void refreshReceipt();
      }
    }
  }, [worldId, scope, getRefresh, requestRefresh, trackAction, refreshReceipt]);

  const advanceDay = useCallback((days = 1) => runDayAction(days), [runDayAction]);

  const signWrestler = useCallback(async (wrestlerId: string, name: string) => {
    if (!worldId || !federationId) return;
    await runDayAction(1, {
      label: name ? `Signing ${name}` : 'Signing wrestler',
      submit: () => api.submitAction(worldId, 'sign_wrestler', {
        wrestler_id: wrestlerId,
        federation_id: federationId,
      }),
    });
  }, [worldId, federationId, runDayAction]);

  const setProspectStar = useCallback(async (wrestlerId: string, starred: boolean) => {
    const refresh = getRefresh();
    if (!federationId || !refresh?.active || refresh.scoutingPending) return;
    refresh.scoutingPending = true;
    setScoutingPendingScope(scope);
    try {
      if (starred) await api.starProspect(federationId, wrestlerId);
      else await api.unstarProspect(federationId, wrestlerId);
      await fetchScoutingBoard(refresh);
    } catch (err) {
      if (refresh.active) setError(getErrorMessage(err));
    } finally {
      refresh.scoutingPending = false;
      if (refresh.active) setScoutingPendingScope(null);
    }
  }, [federationId, getRefresh, scope, fetchScoutingBoard]);

  const scoutProspect = useCallback(async (wrestlerId: string) => {
    const refresh = getRefresh();
    if (!federationId || !refresh?.active || refresh.scoutingPending) return;
    refresh.scoutingPending = true;
    setScoutingPendingScope(scope);
    try {
      await api.scoutProspect(federationId, wrestlerId);
      await fetchScoutingBoard(refresh);
    } catch (err) {
      if (refresh.active) setError(getErrorMessage(err));
    } finally {
      refresh.scoutingPending = false;
      if (refresh.active) setScoutingPendingScope(null);
    }
  }, [federationId, getRefresh, scope, fetchScoutingBoard]);

  const dissolveStable = useCallback(async (stableId: string, name: string) => {
    if (!worldId) return;
    await runDayAction(1, {
      label: name ? `Dissolving ${name}` : 'Dissolving stable',
      submit: () => api.submitAction(worldId, 'dissolve_stable', { stable_id: stableId }),
    });
  }, [worldId, runDayAction]);

  const makeTalentOffer = useCallback(async (terms: TalentOfferTerms) => {
    if (!worldId || !federationId) return;
    await runDayAction(1, { submit: () => api.makeTalentOffer(worldId, federationId, terms) });
  }, [worldId, federationId, runDayAction]);

  return {
    // Data state
    federation,
    roster,
    freeAgents,
    scoutingBoard: scoutingBoard?.scope === scope ? scoutingBoard : null,
    shows,
    championships: enrichedChampionships,
    news,
    worldData,
    // False until the first read of the world is back, whatever it said.
    dayRead: worldData !== null || openedOn?.scope === scope,
    today: worldData?.current_game_date ?? (openedOn?.scope === scope ? openedOn.date : undefined),
    storylines,
    stables,
    managerBonds,
    managers,
    audience: audience?.scope === scope ? audience : null,
    talentMarket: talentMarket?.scope === scope ? talentMarket : undefined,
    // UI state
    advancing: advancingScope === scope,
    dayActionPending: dayActionScope === scope,
    scoutingPending: scoutingPendingScope === scope,
    error,
    setError,
    receipt,
    dismissReceipt,
    onTick,
    onShowCompleted,
    onReconnect,
    onAdvance,
    setBackgroundAdvancing,
    // Actions
    loadData,
    refreshStorylines,
    refreshStables,
    refreshRelationships,
    refreshShows,
    refreshTalentMarket,
    retryAudience,
    loadOlderAudience,
    advanceDay,
    signWrestler,
    setProspectStar,
    scoutProspect,
    retryScoutingBoard,
    dissolveStable,
    makeTalentOffer,
  };
}
