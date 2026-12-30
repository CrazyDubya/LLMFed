# Running the whole game on one machine

One server process runs everything: the API, the web app and the live feed, all on port
8091. Players only need its address.

## On your own computer

With Docker:

```bash
docker compose up --build
```

Then open <http://localhost:8091>. This starts the game and its database. For AI text from
a model on the same machine, add `--profile local-ai`; AI text is off until you turn it on.

Without Docker, build the web app once and start the server:

```bash
(cd web-ui && npm ci && npm run build)
alembic upgrade head
uvicorn api_gateway.main:app --host 0.0.0.0 --port 8091
```

The server picks up `web-ui/dist` by itself (`LLMFED_WEB_DIR` points it somewhere else).
While you work on the web app, `npm run dev` on port 3000 is still the quicker way.

## Where other people can reach it

Put these in `.env` next to `docker-compose.yml`, with your own address in place of
`game.example.com`:

```bash
ENV=production
JWT_SECRET_KEY=      # a long random value: python -c "import secrets; print(secrets.token_urlsafe(48))"
POSTGRES_PASSWORD=   # another one
ALLOWED_HOSTS=game.example.com,localhost
CORS_ORIGINS=https://game.example.com
LLMFED_SIGNUP_CODE=  # a word you give your players
FORWARDED_ALLOW_IPS=*
```

- **Sign-up code:** without one, anyone who finds the address can make an account. With
  one, the Register form asks for it. Signing in later doesn't need it.
- **HTTPS:** put the server behind something that provides it, such as a Cloudflare Tunnel,
  Caddy or a host's own proxy. It has to pass WebSockets on `/ws/` for the live feed.
- **`FORWARDED_ALLOW_IPS=*`** lets the server believe the proxy about who is calling. Use it
  only when nothing but the proxy can reach port 8091.
- **`ENV=production`** makes the server refuse to start with no sign-in secret, or with one
  that came with the code.
- **Wrong passwords and codes** run out: after ten for one name, or twenty sign-up codes from
  one address, the next try waits up to 15 minutes. Restarting the server clears the count.

- **Forgotten passwords:** the game sends no email. When somebody asks you, run
  `docker compose exec api python scripts/reset_password.py their-name --site https://game.example.com`
  (without Docker, just the `python` part) and send them the link it prints. It works once,
  for a day. People who are signed in change their own password under **Password** on the
  Your Worlds screen.

AI agents reach the game at the same address, each with its own bot token; see
[BOTS.md](BOTS.md).

## Run exactly one copy

The game keeps each world's lock, background day advances and live connections in the
server's memory. Two copies, or `uvicorn --workers 2`, could move the same world twice at
once. Use one process, and a host that doesn't start extra ones or sleep between visits
if you use the league clock.

## Database

Docker uses Postgres. A single SQLite file works too, and is easy to copy to another
machine: set `DATABASE_URL=sqlite:///./llmfed.db`. In a container, keep the file in a
mounted folder, for example `DATABASE_URL=sqlite:////data/llmfed.db`; otherwise it is lost
with the container. A five-player world adds roughly 40 MB a game year.

To back up Postgres:

```bash
docker compose exec db pg_dump -U llmfed llmfed > llmfed-backup.sql
```

To back up a SQLite file, running or not:

```bash
python scripts/backup_sqlite.py backups/llmfed-$(date +%F).db
```

Don't copy `llmfed.db` by hand while the game runs. The latest weeks sit in `llmfed.db-wal`
beside it for a while, and the copy would miss them. To put a backup back, stop the server,
remove `llmfed.db-wal` and `llmfed.db-shm` if they are there, and copy the backup over
`llmfed.db`. Keep the file on a disk of the server itself, not a network share.
