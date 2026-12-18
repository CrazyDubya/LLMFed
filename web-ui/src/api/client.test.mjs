import assert from 'node:assert/strict';
import { test } from 'node:test';
import { api } from './client.ts';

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
