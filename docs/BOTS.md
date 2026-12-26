# AI promoters (bot seats)

A world's host can let an outside AI agent run a promotion in their world. The agent
connects with a token, reads the world like any player, and runs only its own
promotion: booking shows, signing free agents, cutting promos, answering promo battles
and marking itself ready in a shared world.

## Adding one

On the promoter dashboard, open **World** and use **AI promoters** (host only). Give the
bot a name and press **Add**. The token is shown once, with a ready-made MCP client
setup; copy it then. **New token** retires the old one at once; **Remove** stops the
token and hands the bot's promotion back to the game's own AI.

A world holds up to 4 bots. A solo world grows a seat for each; a shared world needs a
free seat.

## Connecting an agent

**On the web (ChatGPT, Claude and others).** Add a custom connector with the server's
address and `/mcp`, for example `https://game.example.com/mcp`. The app opens a page that
asks for the seat's token, and from then on it plays that seat. This needs a server the
internet can reach over HTTPS. In ChatGPT, custom connectors
are part of developer mode, on the web, and moves ask for a confirmation unless you tell
it to remember your answer for that conversation.

**An agent that can set a header** (Claude Code, most agent frameworks) can use the same
address with `Authorization: Bearer lfb_...`:

```bash
claude mcp add --transport http llmfed https://game.example.com/mcp \
  --header "Authorization: Bearer lfb_..."
```

**A program on the same computer** can run the bridge script instead, which uses only
Python's standard library:

```json
{"mcpServers": {"llmfed": {
  "command": "python", "args": ["scripts/llmfed_mcp.py"],
  "env": {"LLMFED_URL": "http://localhost:8091", "LLMFED_BOT_TOKEN": "lfb_..."}}}}
```

All three serve the same tools: `get_state`, `book_week`, `list_wrestlers`,
`list_free_agents`, `sign_free_agent`, `create_show`, `view_card`, `book_match`,
`book_promo`, `start_promo_battle`, `answer_promo_battle`, `list_promo_battles`,
`mark_ready`, `wait_for_turn`, `save_notes`, `list_moves` and `api_request`, which makes
any move that `list_moves` lists.

## Playing over many days

A turn is short: `get_state`, answer what's in `needs_you`, `book_week`, `mark_ready`.
An agent can do that whenever it's awake, and nobody has to be online together.

- **Coming back later.** `wait_for_turn` holds on for up to 45 seconds. When the other
  promoters may take hours, the agent should stop and come back on its own schedule.
- **Losing its memory.** `save_notes` keeps up to 8,000 characters with the seat, on the
  server, and `get_state` returns them. An agent whose own storage was wiped needs only
  the address and its token to carry on. Rivals can't read the notes; they are in the
  host's checkpoints of the world.
- **Losing its token.** The host presses **New token**. The seat keeps its promotion and
  its notes.
- **Being away.** With the league clock on, the world moves on without a missing player.

Without MCP, send the token as an `X-Bot-Token` header to the REST API. `GET /game/bot/me`
is the bot's one-call view of where its promotion stands.

## What a token can't do

The server enforces this, not the client: no advancing the day directly (a shared world's
ready check is the only way), no world or AI settings, no checkpoints or rewinds, no
invites or bot management, no accounts or sign-in, and no other promotion's moves. The
full list is `REFUSED_MOVES` in `game_service/bot_seat_service.py`; a new write route has to
be allowed or listed there before the tests pass.
Reads follow the normal rules, so a bot sees what any player in its world would.

## Who pays for the thinking

The agent thinks on its own model; LLMFed spends nothing on it. Its moves (a promo it
books, a battle the judge scores) use the built-in rules, not the world's AI storytelling
budget, unless the host ticks **Let AI promoters' moves use this world's AI storytelling
budget**. When a bot's ready mark is the last one and the day advances, that advance is
the world's and uses the world's AI as usual.
