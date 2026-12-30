import type { APIRequestContext, APIResponse } from '@playwright/test'

const API_BASE = process.env.E2E_API_URL ?? 'http://127.0.0.1:8091/game'
let sequence = 0

export interface RegisteredAccount {
  token: string
  user: {
    id: string
    email: string
    username: string
  }
  username: string
  email: string
  password: string
}

export interface SeededPlayer {
  id: string
  world_id: string
  player_type: 'promoter' | 'wrestler'
  federation_id: string | null
  wrestler_id: string | null
}

export interface SeededWorld {
  id: string
  name: string
  current_game_date: string
  is_multiplayer?: boolean
}

export interface SeededWrestler {
  id: string
  name: string
  popularity?: number
  alignment?: string
  asking_price?: number
}

export interface SeededShow {
  id: string
  name: string
  game_date: string
  venue?: string
  show_type?: string
  is_completed?: boolean
}

export interface SeededChampionship {
  id: string
  name: string
}

export interface SeededStoryline {
  id: string
  name: string
  status: string
}

export interface SeededPromoterWorld {
  runId: string
  account: RegisteredAccount
  world: SeededWorld
  player: SeededPlayer
  federationId: string
  federationName: string
  roster: SeededWrestler[]
  championship?: SeededChampionship
  storyline?: SeededStoryline
  show?: SeededShow
}

export interface SeededWrestlerWorld {
  runId: string
  account: RegisteredAccount
  world: SeededWorld
  player: SeededPlayer
  wrestlerId: string
  wrestlerName: string
}

export interface SeededSpectatorWorld {
  runId: string
  host: SeededPromoterWorld
  spectator: RegisteredAccount
  inviteCode: string
  completedShow: SeededShow
  upcomingShow: SeededShow
}

export function uniqueRunId(prefix: string): string {
  sequence += 1
  const ts = Date.now().toString(36)
  const rand = Math.random().toString(36).slice(2, 6)
  return `${prefix}${ts}${sequence}${rand}`
}

export function addDays(date: string, days: number): string {
  const d = new Date(`${date}T00:00:00Z`)
  d.setUTCDate(d.getUTCDate() + days)
  return d.toISOString().slice(0, 10)
}

async function parseJson<T>(res: APIResponse, label: string): Promise<T> {
  if (!res.ok()) {
    const body = await res.text()
    throw new Error(`${label} failed (${res.status()}): ${body}`)
  }
  return (await res.json()) as T
}

function authHeaders(token: string): Record<string, string> {
  return {
    Authorization: `Bearer ${token}`,
    'Content-Type': 'application/json',
  }
}

export async function registerAccount(
  request: APIRequestContext,
  prefix = 'e2e',
): Promise<RegisteredAccount> {
  const username = uniqueRunId(prefix)
  const email = `${username}@example.test`
  const password = 'Secret-pass-123'
  const res = await request.post(`${API_BASE}/auth/register`, {
    data: { email, username, password },
  })
  const data = await parseJson<{ access_token: string; user: { id: string; email: string; username: string } }>(
    res,
    `register ${username}`,
  )
  return {
    token: data.access_token,
    user: data.user,
    username,
    email,
    password,
  }
}

export async function getWorld(
  request: APIRequestContext,
  token: string,
  worldId: string,
): Promise<SeededWorld> {
  const res = await request.get(`${API_BASE}/worlds/${encodeURIComponent(worldId)}`, {
    headers: authHeaders(token),
  })
  return parseJson<SeededWorld>(res, `getWorld(${worldId})`)
}

export async function createPromoterGame(
  request: APIRequestContext,
  token: string,
  opts: {
    worldName: string
    federationName: string
    isMultiplayer?: boolean
    intergender?: boolean
  },
): Promise<{ world: SeededWorld; player: SeededPlayer; federationId: string }> {
  const worldPayload: Record<string, unknown> = { name: opts.worldName }
  if (opts.isMultiplayer) {
    worldPayload.is_multiplayer = true
    worldPayload.max_players = 4
  }
  if (opts.intergender !== false) {
    worldPayload.world_config = { intergender: true }
  }
  const res = await request.post(`${API_BASE}/new-game`, {
    headers: authHeaders(token),
    data: {
      world: worldPayload,
      player: {
        player_type: 'promoter',
        federation_name: opts.federationName,
        federation_description: 'Seeded E2E promotion',
      },
    },
  })
  const player = await parseJson<SeededPlayer>(res, 'createPromoterGame')
  if (!player.federation_id) {
    throw new Error('createPromoterGame did not return a federation_id')
  }
  const world = await getWorld(request, token, player.world_id)
  return { world, player, federationId: player.federation_id }
}

export async function createWrestlerGame(
  request: APIRequestContext,
  token: string,
  opts: {
    worldName: string
    wrestlerName: string
    gimmick?: string
    alignment?: string
    style?: string
  },
): Promise<{ world: SeededWorld; player: SeededPlayer; wrestlerId: string }> {
  const res = await request.post(`${API_BASE}/new-game`, {
    headers: authHeaders(token),
    data: {
      world: { name: opts.worldName },
      player: {
        player_type: 'wrestler',
        wrestler_name: opts.wrestlerName,
        wrestler_gimmick: opts.gimmick ?? 'Relentless Technician',
        wrestler_alignment: opts.alignment ?? 'face',
        wrestler_style: opts.style ?? 'allrounder',
        wrestler_gender: 'male',
      },
    },
  })
  const player = await parseJson<SeededPlayer>(res, 'createWrestlerGame')
  if (!player.wrestler_id) {
    throw new Error('createWrestlerGame did not return a wrestler_id')
  }
  const world = await getWorld(request, token, player.world_id)
  return { world, player, wrestlerId: player.wrestler_id }
}

export async function listFreeAgents(
  request: APIRequestContext,
  token: string,
  worldId: string,
): Promise<SeededWrestler[]> {
  const res = await request.get(`${API_BASE}/worlds/${encodeURIComponent(worldId)}/free-agents`, {
    headers: authHeaders(token),
  })
  return parseJson<SeededWrestler[]>(res, 'listFreeAgents')
}

export async function getRoster(
  request: APIRequestContext,
  token: string,
  federationId: string,
): Promise<SeededWrestler[]> {
  const res = await request.get(`${API_BASE}/federations/${encodeURIComponent(federationId)}/roster`, {
    headers: authHeaders(token),
  })
  return parseJson<SeededWrestler[]>(res, 'getRoster')
}

export async function advanceWorld(
  request: APIRequestContext,
  token: string,
  worldId: string,
  days = 1,
): Promise<void> {
  const res = await request.post(`${API_BASE}/worlds/${encodeURIComponent(worldId)}/tick?days=${days}`, {
    headers: authHeaders(token),
  })
  await parseJson<unknown>(res, `advanceWorld(${days})`)
}

export async function createCustomWrestler(
  request: APIRequestContext,
  token: string,
  federationId: string,
  name: string,
): Promise<SeededWrestler> {
  const res = await request.post(`${API_BASE}/federations/${encodeURIComponent(federationId)}/wrestlers`, {
    headers: authHeaders(token),
    data: {
      name,
      gender: 'male',
      alignment: 'face',
      weight_class: 'heavyweight',
      age: 26,
      gimmick: 'Seeded roster contender',
      finisher_name: 'Apex Driver',
      finisher_type: 'power',
      stats: {
        power: 50,
        speed: 50,
        technical: 50,
        aerial: 50,
        brawling: 50,
        submission: 50,
        stamina: 50,
        toughness: 50,
        charisma: 50,
        mic_skill: 50,
        psychology: 50,
        selling: 50,
      },
    },
  })
  const body = await parseJson<{ wrestler: SeededWrestler }>(res, `createCustomWrestler(${name})`)
  return body.wrestler
}

export async function signFreeAgents(
  request: APIRequestContext,
  token: string,
  worldId: string,
  federationId: string,
  count: number,
): Promise<SeededWrestler[]> {
  const freeAgents = await listFreeAgents(request, token, worldId)
  const targets = freeAgents.slice(0, count)
  for (const wrestler of targets) {
    const res = await request.post(`${API_BASE}/worlds/${encodeURIComponent(worldId)}/actions`, {
      headers: authHeaders(token),
      data: {
        action_type: 'sign_wrestler',
        action_data: {
          wrestler_id: wrestler.id,
          federation_id: federationId,
          salary_weekly: Math.max(2000, Math.ceil(wrestler.asking_price ?? 2000)),
        },
      },
    })
    await parseJson<unknown>(res, `sign_wrestler(${wrestler.name})`)
  }
  if (targets.length > 0) {
    await advanceWorld(request, token, worldId, 1)
  }

  let roster = await getRoster(request, token, federationId)
  let createdInWindow = 0
  let fallbackIndex = 1
  while (roster.length < count) {
    if (createdInWindow >= 3) {
      await advanceWorld(request, token, worldId, 7)
      createdInWindow = 0
    }
    await createCustomWrestler(
      request,
      token,
      federationId,
      `Roster Talent ${uniqueRunId(`w${fallbackIndex}`)}`,
    )
    createdInWindow += 1
    fallbackIndex += 1
    roster = await getRoster(request, token, federationId)
  }
  return roster
}

export async function createChampionship(
  request: APIRequestContext,
  token: string,
  federationId: string,
  name: string,
): Promise<SeededChampionship> {
  const res = await request.post(`${API_BASE}/federations/${encodeURIComponent(federationId)}/championships`, {
    headers: authHeaders(token),
    data: { name, division: 'open', is_tag_team: false },
  })
  const body = await parseJson<{ title: SeededChampionship }>(res, `createChampionship(${name})`)
  return body.title
}

export async function createStoryline(
  request: APIRequestContext,
  token: string,
  worldId: string,
  data: {
    wrestler_ids: string[]
    federation_id: string
    name: string
    description?: string
    storyline_type?: string
  },
): Promise<SeededStoryline> {
  const res = await request.post(`${API_BASE}/worlds/${encodeURIComponent(worldId)}/storylines`, {
    headers: authHeaders(token),
    data: {
      storyline_type: 'feud',
      description: 'Seeded championship rivalry',
      ...data,
    },
  })
  return parseJson<SeededStoryline>(res, `createStoryline(${data.name})`)
}

export async function createShow(
  request: APIRequestContext,
  token: string,
  federationId: string,
  data: {
    name: string
    game_date: string
    show_type?: string
    venue?: string
  },
): Promise<SeededShow> {
  const res = await request.post(`${API_BASE}/federations/${encodeURIComponent(federationId)}/shows`, {
    headers: authHeaders(token),
    data: {
      show_type: 'weekly',
      venue: 'Metro Arena',
      ...data,
    },
  })
  return parseJson<SeededShow>(res, `createShow(${data.name})`)
}

export async function bookMatch(
  request: APIRequestContext,
  token: string,
  showId: string,
  data: {
    participant_ids: string[]
    match_type?: string
    is_title_match?: boolean
    championship_id?: string
    planned_winner_id?: string
    planned_finish?: string
  },
): Promise<unknown> {
  const res = await request.post(`${API_BASE}/shows/${encodeURIComponent(showId)}/matches`, {
    headers: authHeaders(token),
    data: {
      match_type: 'singles',
      planned_finish: 'pinfall',
      ...data,
    },
  })
  return parseJson<unknown>(res, `bookMatch(${showId})`)
}

export async function bookAngle(
  request: APIRequestContext,
  token: string,
  showId: string,
  data: {
    kind: 'backstage' | 'interview' | 'attack'
    wrestler_id: string
    target_wrestler_id?: string
    surprise?: boolean
  },
): Promise<unknown> {
  const res = await request.post(`${API_BASE}/shows/${encodeURIComponent(showId)}/angles`, {
    headers: authHeaders(token),
    data: {
      target_wrestler_id: null,
      surprise: false,
      ...data,
    },
  })
  return parseJson<unknown>(res, `bookAngle(${showId})`)
}

export async function createWatchInvite(
  request: APIRequestContext,
  token: string,
  worldId: string,
): Promise<string> {
  const res = await request.post(`${API_BASE}/worlds/${encodeURIComponent(worldId)}/invites`, {
    headers: authHeaders(token),
    data: { role: 'watch' },
  })
  const invite = await parseJson<{ code: string }>(res, 'createWatchInvite')
  return invite.code
}

export async function watchWorld(
  request: APIRequestContext,
  token: string,
  worldId: string,
  inviteCode: string,
): Promise<void> {
  const res = await request.post(`${API_BASE}/worlds/${encodeURIComponent(worldId)}/spectators`, {
    headers: authHeaders(token),
    data: { invite_code: inviteCode },
  })
  await parseJson<unknown>(res, 'watchWorld')
}

export async function seedPromoterWorld(
  request: APIRequestContext,
  opts: {
    prefix?: string
    rosterSize?: number
    isMultiplayer?: boolean
    withChampionship?: boolean
    withStoryline?: boolean
    withShow?: 'none' | 'upcoming' | 'completed'
  } = {},
): Promise<SeededPromoterWorld> {
  const runId = uniqueRunId(opts.prefix ?? 'promo')
  const account = await registerAccount(request, opts.prefix ?? 'promo')
  const federationName = `Apex ${runId}`
  const { world: initialWorld, player, federationId } = await createPromoterGame(request, account.token, {
    worldName: `World ${runId}`,
    federationName,
    isMultiplayer: opts.isMultiplayer,
  })

  const rosterSize = opts.rosterSize ?? 4
  const roster = rosterSize > 0
    ? await signFreeAgents(request, account.token, initialWorld.id, federationId, rosterSize)
    : []

  let world = await getWorld(request, account.token, initialWorld.id)

  let championship: SeededChampionship | undefined
  if (opts.withChampionship) {
    championship = await createChampionship(request, account.token, federationId, `World Title ${runId}`)
  }

  let storyline: SeededStoryline | undefined
  if (opts.withStoryline && roster.length >= 2) {
    storyline = await createStoryline(request, account.token, world.id, {
      wrestler_ids: [roster[0].id, roster[1].id],
      federation_id: federationId,
      name: `Clash of ${runId}`,
    })
  }

  let show: SeededShow | undefined
  const showMode = opts.withShow ?? 'none'
  if (showMode !== 'none') {
    const showDate = addDays(world.current_game_date, 2)
    show = await createShow(request, account.token, federationId, {
      name: `Showdown ${runId}`,
      game_date: showDate,
    })

    if (showMode === 'completed' && roster.length >= 2) {
      await bookMatch(request, account.token, show.id, {
        participant_ids: [roster[0].id, roster[1].id],
        is_title_match: Boolean(championship),
        championship_id: championship?.id,
        planned_winner_id: roster[0].id,
      })
      if (roster.length >= 4) {
        await bookAngle(request, account.token, show.id, {
          kind: 'backstage',
          wrestler_id: roster[2].id,
          target_wrestler_id: roster[3].id,
        })
      }
      await advanceWorld(request, account.token, world.id, 3)
      world = await getWorld(request, account.token, world.id)
    }
  }

  return {
    runId,
    account,
    world,
    player,
    federationId,
    federationName,
    roster,
    championship,
    storyline,
    show,
  }
}

export async function seedWrestlerWorld(
  request: APIRequestContext,
  opts: { prefix?: string } = {},
): Promise<SeededWrestlerWorld> {
  const runId = uniqueRunId(opts.prefix ?? 'wrestler')
  const account = await registerAccount(request, opts.prefix ?? 'wrestler')
  const wrestlerName = `Ace ${runId}`
  const { world, player, wrestlerId } = await createWrestlerGame(request, account.token, {
    worldName: `Career ${runId}`,
    wrestlerName,
  })
  return {
    runId,
    account,
    world,
    player,
    wrestlerId,
    wrestlerName,
  }
}

async function bookAnySinglesMatch(
  request: APIRequestContext,
  token: string,
  showId: string,
  federationId: string,
  roster: SeededWrestler[],
): Promise<unknown> {
  const pairs: Array<[SeededWrestler, SeededWrestler]> = []
  if (roster.length >= 4) {
    pairs.push([roster[2], roster[3]])
  }
  for (let i = 0; i < roster.length; i += 1) {
    for (let j = i + 1; j < roster.length; j += 1) {
      if (i === 2 && j === 3) continue
      pairs.push([roster[i], roster[j]])
    }
  }

  let lastError: unknown
  for (const [a, b] of pairs) {
    try {
      return await bookMatch(request, token, showId, {
        participant_ids: [a.id, b.id],
      })
    } catch (err) {
      lastError = err
      const msg = err instanceof Error ? err.message : String(err)
      if (!msg.includes('failed (400)')) {
        throw err
      }
    }
  }

  // Fallback if every existing pair is blocked by injury or backstage heat.
  const first = await createCustomWrestler(request, token, federationId, `Backup A ${uniqueRunId('bk')}`)
  const second = await createCustomWrestler(request, token, federationId, `Backup B ${uniqueRunId('bk')}`)
  try {
    return await bookMatch(request, token, showId, {
      participant_ids: [first.id, second.id],
    })
  } catch (err) {
    throw lastError ?? err
  }
}

export async function seedSpectatorWorld(
  request: APIRequestContext,
  opts: { prefix?: string } = {},
): Promise<SeededSpectatorWorld> {
  const [host, spectator] = await Promise.all([
    seedPromoterWorld(request, {
      prefix: opts.prefix ?? 'watch',
      isMultiplayer: true,
      rosterSize: 4,
      withChampionship: true,
      withStoryline: true,
      withShow: 'completed',
    }),
    registerAccount(request, 'spec'),
  ])
  if (!host.show) {
    throw new Error('seedSpectatorWorld expected a completed show')
  }

  const upcomingDate = addDays(host.world.current_game_date, 4)
  const upcomingShow = await createShow(request, host.account.token, host.federationId, {
    name: `Upcoming ${host.runId}`,
    game_date: upcomingDate,
  })
  await bookAnySinglesMatch(request, host.account.token, upcomingShow.id, host.federationId, host.roster)

  const inviteCode = await createWatchInvite(request, host.account.token, host.world.id)
  await watchWorld(request, spectator.token, host.world.id, inviteCode)

  return {
    runId: host.runId,
    host,
    spectator,
    inviteCode,
    completedShow: host.show,
    upcomingShow,
  }
}
