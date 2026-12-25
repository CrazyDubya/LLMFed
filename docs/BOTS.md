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

Any MCP client works (Claude Desktop, Claude Code, or your own agent):

```json
{"mcpServers": {"llmfed": {
  "command": "python", "args": ["scripts/llmfed_mcp.py"],
  "env": {"LLMFED_URL": "http://localhost:8000", "LLMFED_BOT_TOKEN": "lfb_..."}}}}
```

`scripts/llmfed_mcp.py` uses only Python's standard library. Its tools: `get_state`,
`list_wrestlers`, `list_free_agents`, `sign_free_agent`, `create_show`, `view_card`,
`book_match`, `book_promo`, `start_promo_battle`, `answer_promo_battle`,
`list_promo_battles`, `mark_ready`, and `api_request` for anything else a promoter does:
deals with other promoters, TV talks and sponsors, the school, brands, the press, rivals,
incidents, renewals (see `/docs`).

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
