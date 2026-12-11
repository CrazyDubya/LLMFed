# Day advances run in the background

- `POST /game/worlds/{id}/advance` starts an advance and returns at once (202). Send `{"days": N}` (1-30) or `{"until": "next_ppv"}`.
- "Advance to the next PPV" stops the day before your next PPV, so its card is still open to book. It goes up to 60 days ahead.
- The job advances one day at a time, each day in its own transaction under the world lock. Each day goes out over the world's WebSocket as the usual `tick` message, followed by an `advance` message with the job's progress.
- `GET /game/worlds/{id}/advance` shows the running advance, or the last one. `POST /game/worlds/{id}/advance/stop` stops it after the day it's on. Whoever started it, or the host, may stop it.
- If a day fails, the job stops there and keeps the days before it.
- While a world advances, a direct tick, a ready vote, a rewind and the auto-scheduler all leave it alone (409 for the calls).
- Only the host advances a shared world, as with `/tick`. The ready check still advances inline.
- `/tick` stays as it was, so nothing that uses it changes.
