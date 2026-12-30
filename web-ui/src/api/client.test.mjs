import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { test } from 'node:test';
import { api, ApiError, SESSION_EXPIRED, SESSION_REFRESHED } from './client.ts';

function mockRequest(t, { path, method = 'GET', body, response, status = 200 }) {
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: { getItem: key => key === 'token' ? 'signed-in-token' : null },
  });
  t.after(() => {
    if (previousStorage) Object.defineProperty(globalThis, 'localStorage', previousStorage);
    else delete globalThis.localStorage;
  });

  return t.mock.method(globalThis, 'fetch', async (url, options) => {
    assert.equal(url, path);
    assert.equal(options.method ?? 'GET', method);
    const headers = new Headers(options.headers);
    assert.equal(headers.get('Authorization'), 'Bearer signed-in-token');
    if (body) assert.equal(headers.get('Content-Type'), 'application/json');
    assert.deepEqual(options.body ? JSON.parse(options.body) : undefined, body);
    return Response.json(response, { status });
  });
}

const cases = [
  {
    path: '/game/worlds/world-1/manager-bonds?federation_id=home-fed',
    request: () => api.listManagerBonds('world-1', 'home-fed'),
    response: [{ id: 'home-bond' }],
  },
  {
    path: '/game/worlds/world-1/manager-bonds',
    request: () => api.listManagerBonds('world-1'),
    response: [],
  },
  {
    path: '/game/worlds/world-1/storylines?status=active&federation_id=home-fed',
    request: () => api.listStorylines('world-1', 'active', 'home-fed'),
    response: [{ id: 'story-1', federation_id: 'home-fed' }],
  },
  {
    path: '/worlds/world-1/shows?limit=100',
    request: () => api.getWorldShows('world-1', 100),
    response: [{ id: 'show-1' }],
  },
  {
    path: '/scheduler/status',
    request: () => api.getSchedulerStatus(),
    response: { running: false },
  },
  {
    path: '/scheduler/start',
    method: 'POST',
    body: { interval_seconds: 120 },
    request: () => api.startScheduler(120),
    response: { running: true },
  },
  {
    path: '/scheduler/stop',
    method: 'POST',
    request: () => api.stopScheduler(),
    response: { running: false },
  },
  {
    path: '/game/managers/mgr-1/promo?client_wrestler_id=w-1',
    method: 'POST',
    request: () => api.generateManagerPromo('mgr-1', 'w-1'),
    response: { content: 'My client dominates!', quality_rating: 4.5, heat_generated: 42 },
  },
  {
    path: '/game/managers/mgr-1/promo?client_wrestler_id=w-1&target_wrestler_id=w-2&promo_type=callout',
    method: 'POST',
    request: () => api.generateManagerPromo('mgr-1', 'w-1', 'w-2', 'callout'),
    response: { content: 'Watch your back!', quality_rating: 4.8, heat_generated: 55 },
  },
  {
    path: '/game/stables/stable-1/members/w-2/role',
    method: 'PATCH',
    body: { new_role: 'enforcer' },
    request: () => api.updateStableMemberRole('stable-1', 'w-2', 'enforcer'),
    response: { wrestler_id: 'w-2', role: 'enforcer' },
  },
  {
    path: '/game/stables/stable-1',
    method: 'PATCH',
    body: {
      name: 'The Wolfpack',
      short_name: 'WP',
      alignment: 'face',
      catchphrase: 'Howl at the moon',
      group_finisher_name: 'Pack Attack',
    },
    request: () => api.updateStable('stable-1', {
      name: 'The Wolfpack',
      short_name: 'WP',
      alignment: 'face',
      catchphrase: 'Howl at the moon',
      group_finisher_name: 'Pack Attack',
    }),
    response: { id: 'stable-1', name: 'The Wolfpack' },
  },
  {
    path: '/game/analytics/world/world-1/summary',
    request: () => api.getWorldAnalyticsSummary('world-1'),
    response: { world_id: 'world-1', tick: 12 },
  },
  {
    path: '/game/analytics/world/world-1/wrestler/w-1?limit=25',
    request: () => api.getWrestlerPerformance('world-1', 'w-1', 25),
    response: { wrestler_id: 'w-1', total_matches: 10 },
  },
  {
    path: '/game/analytics/world/world-1/federation/fed-1',
    request: () => api.getFederationHealth('world-1', 'fed-1'),
    response: { federation_id: 'fed-1', roster_count: 18 },
  },
  {
    path: '/game/analytics/world/world-1/match-quality?federation_id=fed-1',
    request: () => api.getMatchQuality('world-1', 'fed-1'),
    response: { total_matches: 4, distribution: { '4.0': 4 } },
  },
  {
    path: '/game/analytics/world/world-1/match-quality',
    request: () => api.getMatchQuality('world-1'),
    response: { total_matches: 10, distribution: { '3.5': 10 } },
  },
  {
    path: '/game/analytics/llm-usage',
    request: () => api.getServerLLMUsage(),
    response: { request_count: 5, total_cost_usd: 0.02 },
  },
  {
    path: '/game/analytics/world/world-1/leaderboard?metric=avg_match_rating&limit=25',
    request: () => api.getAnalyticsLeaderboard('world-1', 'avg_match_rating', 25),
    response: [{ wrestler_id: 'w-1', name: 'Vance Sterling' }],
  },
];

for (const scenario of cases) {
  const label = `${scenario.method ?? 'GET'} ${scenario.path}`;
  test(`${label} sends the current bearer token`, async t => {
    const fetch = mockRequest(t, scenario);
    assert.deepEqual(await scenario.request(), scenario.response);
    assert.equal(fetch.mock.callCount(), 1);
  });

  test(`${label} rejects an API error instead of returning status data`, async t => {
    const message = 'Authentication required';
    mockRequest(t, { ...scenario, status: 401, response: { message } });
    await assert.rejects(scenario.request(), { message });
  });
}

/** A sign-in kept in memory, and a server whose access token `expired` is no longer good. */
function expiredSession(t, { refreshWorks = true } = {}) {
  const store = new Map([['token', 'expired'], ['refreshToken', 'refresh-1']]);
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: key => store.get(key) ?? null,
      setItem: (key, value) => store.set(key, value),
      removeItem: key => store.delete(key),
    },
  });
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, 'localStorage', previous);
    else delete globalThis.localStorage;
  });
  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    calls.push(url);
    if (url === '/game/auth/refresh') {
      assert.deepEqual(JSON.parse(options.body), { refresh_token: 'refresh-1' });
      return refreshWorks
        ? Response.json({ access_token: 'fresh', refresh_token: 'refresh-2' })
        : Response.json({ message: 'Token expired' }, { status: 401 });
    }
    return new Headers(options.headers).get('Authorization') === 'Bearer fresh'
      ? Response.json({ id: 'user-1' })
      : Response.json({ message: 'Token expired' }, { status: 401 });
  });
  return { store, calls };
}

function captureDispatchedEvents(t) {
  const events = [];
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'dispatchEvent');
  Object.defineProperty(globalThis, 'dispatchEvent', {
    configurable: true,
    value: event => {
      events.push(event.type);
      return true;
    },
  });
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, 'dispatchEvent', previous);
    else delete globalThis.dispatchEvent;
  });
  return events;
}

test('an expired sign-in is renewed once and the calls go through', async t => {
  const { store, calls } = expiredSession(t);
  const events = captureDispatchedEvents(t);

  assert.deepEqual(await Promise.all([api.getMe(), api.getMe(), api.getMe()]), Array(3).fill({ id: 'user-1' }));
  assert.equal(calls.filter(url => url === '/game/auth/refresh').length, 1);
  assert.equal(store.get('token'), 'fresh');
  assert.equal(store.get('refreshToken'), 'refresh-2');
  assert.deepEqual(events, [SESSION_REFRESHED]);
});

test('a sign-in that cannot be renewed is reported as signed out', async t => {
  const { store, calls } = expiredSession(t, { refreshWorks: false });
  const events = captureDispatchedEvents(t);

  await assert.rejects(api.getMe(), err => err instanceof ApiError && err.status === 401);
  assert.deepEqual(calls, ['/game/auth/me', '/game/auth/refresh']);
  assert.equal(store.has('token'), false);
  assert.equal(store.has('refreshToken'), false);
  assert.deepEqual(events, [SESSION_EXPIRED]);
});

test('401 without refreshToken skips refresh and dispatches SESSION_EXPIRED', async t => {
  const store = new Map([['token', 'legacy-access']]);
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: key => store.get(key) ?? null,
      setItem: (key, value) => store.set(key, value),
      removeItem: key => store.delete(key),
    },
  });
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, 'localStorage', previous);
    else delete globalThis.localStorage;
  });

  const events = captureDispatchedEvents(t);
  const calls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(url);
    return Response.json({ detail: 'Not authenticated' }, { status: 401 });
  });

  await assert.rejects(api.getMe(), err => err instanceof ApiError && err.status === 401);
  assert.deepEqual(calls, ['/game/auth/me']);
  assert.equal(store.has('token'), false);
  assert.deepEqual(events, [SESSION_EXPIRED]);
});

test('a wrong password or auth endpoint 401 does not try to renew the old sign-in', async t => {
  const { store, calls } = expiredSession(t, { refreshWorks: false });
  await assert.rejects(api.login({ username: 'a', password: 'b' }), { status: 401 });
  await assert.rejects(api.register({ email: 'a@b.com', username: 'a', password: 'b' }), { status: 401 });
  await assert.rejects(api.refreshToken('refresh-1'), { status: 401 });
  assert.deepEqual(calls, ['/game/auth/login', '/game/auth/register', '/game/auth/refresh']);
  assert.equal(store.get('token'), 'expired');
  assert.equal(store.get('refreshToken'), 'refresh-1');
});

test('api.generateApiKey and api.revokeApiKey call the /game/auth/api-key endpoints', async t => {
  const store = new Map([['token', 'signed-in-token']]);
  const previous = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: key => store.get(key) ?? null,
      setItem: (key, value) => store.set(key, value),
      removeItem: key => store.delete(key),
    },
  });
  t.after(() => {
    if (previous) Object.defineProperty(globalThis, 'localStorage', previous);
    else delete globalThis.localStorage;
  });

  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const headers = new Headers(options?.headers);
    calls.push({ url, method: options?.method ?? 'GET', auth: headers.get('Authorization') });
    if (options?.method === 'POST') {
      return Response.json({ api_key: 'llmfed_live_123', message: 'Save this key' });
    }
    return Response.json({ message: 'API key revoked' });
  });

  const generated = await api.generateApiKey();
  assert.deepEqual(generated, { api_key: 'llmfed_live_123', message: 'Save this key' });

  const revoked = await api.revokeApiKey();
  assert.deepEqual(revoked, { message: 'API key revoked' });

  assert.deepEqual(calls, [
    { url: '/game/auth/api-key', method: 'POST', auth: 'Bearer signed-in-token' },
    { url: '/game/auth/api-key', method: 'DELETE', auth: 'Bearer signed-in-token' },
  ]);
});

test('no call repeats the /game prefix that request() already adds', async () => {
  const source = await readFile(new URL('./client.ts', import.meta.url), 'utf8');
  assert.deepEqual(source.match(/request(?:Text)?(?:<.*>)?\(\s*[`']\/game\/.*/g) ?? [], []);
});
