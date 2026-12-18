import assert from 'node:assert/strict';
import { test } from 'node:test';
import { api, ApiError, subscribeAuthEvents } from './client.ts';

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

function mockStorage(t, initial = {}) {
  const store = new Map(Object.entries(initial));
  const previousStorage = Object.getOwnPropertyDescriptor(globalThis, 'localStorage');
  Object.defineProperty(globalThis, 'localStorage', {
    configurable: true,
    value: {
      getItem: key => (store.has(key) ? store.get(key) : null),
      setItem: (key, value) => { store.set(key, String(value)); },
      removeItem: key => { store.delete(key); },
    },
  });
  t.after(() => {
    if (previousStorage) Object.defineProperty(globalThis, 'localStorage', previousStorage);
    else delete globalThis.localStorage;
  });
  return store;
}

test('401 refreshes tokens once, persists rotated pair, notifies listener, and retries request', async t => {
  const store = mockStorage(t, { token: 'expired-access', refresh_token: 'old-refresh' });
  const refreshed = [];
  const unsubscribe = subscribeAuthEvents({
    onTokensRefreshed: tokens => refreshed.push(tokens),
  });
  t.after(unsubscribe);

  const calls = [];
  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const headers = new Headers(options?.headers);
    calls.push({ url, method: options?.method ?? 'GET', auth: headers.get('Authorization') });
    if (url === '/game/auth/refresh') {
      assert.deepEqual(JSON.parse(options.body), { refresh_token: 'old-refresh' });
      return Response.json({
        access_token: 'fresh-access',
        refresh_token: 'fresh-refresh',
        token_type: 'bearer',
      });
    }
    if (url === '/game/auth/me' && headers.get('Authorization') === 'Bearer expired-access') {
      return Response.json({ detail: 'Token expired' }, { status: 401 });
    }
    if (url === '/game/auth/me' && headers.get('Authorization') === 'Bearer fresh-access') {
      return Response.json({ id: 'u1', username: 'champ' });
    }
    throw new Error(`Unexpected fetch: ${url}`);
  });

  const user = await api.getMe();
  assert.deepEqual(user, { id: 'u1', username: 'champ' });
  assert.equal(store.get('token'), 'fresh-access');
  assert.equal(store.get('refresh_token'), 'fresh-refresh');
  assert.deepEqual(refreshed, [{ access_token: 'fresh-access', refresh_token: 'fresh-refresh' }]);
  assert.equal(calls.filter(c => c.url === '/game/auth/refresh').length, 1);
  assert.equal(calls.filter(c => c.url === '/game/auth/me').length, 2);
});

test('concurrent 401 responses share a single in-flight refresh call', async t => {
  const store = mockStorage(t, { token: 'expired-access', refresh_token: 'old-refresh' });
  let refreshCount = 0;
  let releaseRefresh;
  const refreshGate = new Promise(resolve => { releaseRefresh = resolve; });

  t.mock.method(globalThis, 'fetch', async (url, options) => {
    const headers = new Headers(options?.headers);
    if (url === '/game/auth/refresh') {
      refreshCount++;
      await refreshGate;
      return Response.json({
        access_token: 'shared-access',
        refresh_token: 'shared-refresh',
        token_type: 'bearer',
      });
    }
    if (headers.get('Authorization') === 'Bearer expired-access') {
      return Response.json({ detail: 'Token expired' }, { status: 401 });
    }
    if (url === '/game/auth/me') return Response.json({ id: 'u1', username: 'champ' });
    if (url === '/scheduler/status') return Response.json({ running: true });
    throw new Error(`Unexpected fetch: ${url}`);
  });

  const p1 = api.getMe();
  const p2 = api.getSchedulerStatus();
  // Let both requests receive 401 and enter refreshAccessToken before resolving refresh.
  await new Promise(resolve => setTimeout(resolve, 10));
  releaseRefresh();

  const [me, status] = await Promise.all([p1, p2]);
  assert.deepEqual(me, { id: 'u1', username: 'champ' });
  assert.deepEqual(status, { running: true });
  assert.equal(refreshCount, 1);
  assert.equal(store.get('token'), 'shared-access');
  assert.equal(store.get('refresh_token'), 'shared-refresh');
});

test('refresh failure clears both tokens, fires onAuthFailure, and rejects with 401', async t => {
  const store = mockStorage(t, { token: 'expired-access', refresh_token: 'dead-refresh' });
  let authFailures = 0;
  const unsubscribe = subscribeAuthEvents({
    onAuthFailure: () => { authFailures++; },
  });
  t.after(unsubscribe);

  t.mock.method(globalThis, 'fetch', async url => {
    if (url === '/game/auth/refresh') {
      return Response.json({ detail: 'Refresh token expired' }, { status: 401 });
    }
    return Response.json({ detail: 'Token expired' }, { status: 401 });
  });

  await assert.rejects(
    api.getMe(),
    err => err instanceof ApiError && err.status === 401 && err.message === 'Token expired',
  );
  assert.equal(store.has('token'), false);
  assert.equal(store.has('refresh_token'), false);
  assert.equal(authFailures, 1);
});

test('401 without refresh_token does not call refresh and notifies auth failure', async t => {
  const store = mockStorage(t, { token: 'legacy-access' });
  let authFailures = 0;
  const unsubscribe = subscribeAuthEvents({
    onAuthFailure: () => { authFailures++; },
  });
  t.after(unsubscribe);

  const calls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(url);
    return Response.json({ detail: 'Not authenticated' }, { status: 401 });
  });

  await assert.rejects(api.getMe(), err => err instanceof ApiError && err.status === 401);
  assert.deepEqual(calls, ['/game/auth/me']);
  assert.equal(store.has('token'), false);
  assert.equal(authFailures, 1);
});

test('401 on /game/auth/login, /game/auth/register, and /game/auth/refresh skips refresh retry', async t => {
  const store = mockStorage(t, { token: 'existing-access', refresh_token: 'existing-refresh' });
  let authFailures = 0;
  const unsubscribe = subscribeAuthEvents({
    onAuthFailure: () => { authFailures++; },
  });
  t.after(unsubscribe);

  const calls = [];
  t.mock.method(globalThis, 'fetch', async url => {
    calls.push(url);
    return Response.json({ detail: 'Invalid username or password' }, { status: 401 });
  });

  await assert.rejects(
    api.login({ username: 'bad', password: 'wrong' }),
    { message: 'Invalid username or password' },
  );
  await assert.rejects(
    api.register({ email: 'a@b.com', username: 'bad', password: 'wrong' }),
    { message: 'Invalid username or password' },
  );
  await assert.rejects(
    api.refreshToken('bad-refresh'),
    { message: 'Invalid username or password' },
  );

  assert.deepEqual(calls, ['/game/auth/login', '/game/auth/register', '/game/auth/refresh']);
  assert.equal(authFailures, 0);
  assert.equal(store.get('token'), 'existing-access');
  assert.equal(store.get('refresh_token'), 'existing-refresh');
});

test('api.generateApiKey and api.revokeApiKey call the /game/auth/api-key endpoints', async t => {
  mockStorage(t, { token: 'signed-in-token' });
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
