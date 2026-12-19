# Follow wrestlers

Every wrestler page has a Follow button. Anyone who plays in or watches the world can follow up
to 25 of its wrestlers. The War Room's Following panel lists them with their promotion (or free
agent, or retired), titles held, injury, last match (won, lost or drew, the show, the date and the
rating) and, only for whoever can read that promotion's books, the contract end date.

Once a day the world compares each followed wrestler with the last check and sends one bell
alert per wrestler that changed: signed with a promotion, became a free agent, won or lost a
title, got hurt, was cleared, came back, or retired. The new alert kind "News about wrestlers
you follow" can be switched off in the bell's settings; the list keeps updating either way.

The list is a person's own, like the bell inbox, so checkpoints, rewinds and branches don't
copy it (`wrestler_follows` joins the snapshot exclusions).

Routes: `GET /game/worlds/{id}/follows`, and `GET`, `PUT`, `DELETE`
`/game/wrestlers/{id}/follow`. Outsiders get 404; a 26th follow gets 409.
Migration `d3f5a7c9e1b4` adds `wrestler_follows`.
