# World search

A search box sits in the promoter header. Press `/` anywhere outside a text
field to jump to it, type two or more letters, and it lists wrestlers,
promotions, titles, shows, feuds and stables whose names match, up to eight of
each kind. Names that start with what you typed come first. Wrestlers, titles,
shows and feuds open their own pages; promotions and stables are listed with
their promotion but have no page yet. Escape clears the box.

`GET /game/worlds/{world_id}/search?q=` is open to players and watchers of the
world, like Records; anyone else gets 404. Only public names are searched
(ring names, promotion and stable short names), never real names, contracts or
money. A query under two letters returns no results with a hint; over 60 is
refused with 422. `%` and `_` are matched literally.
