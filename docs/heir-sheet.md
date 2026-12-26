# Heir sheets

A long run (the Eras tab) can use a life you wrote somewhere else for one of your heirs. It is one JSON file:

```json
{
  "version": 1,
  "name": "Rosa Vale",
  "born": 2010,
  "gender": "female",
  "relation": "child",
  "close": 0.7,
  "traits": {"warm": 0.6, "proud": 0.4, "careful": 0.8, "curious": 0.5, "dutiful": 0.7},
  "values": {"money": 7, "quality": 5, "stars": 3, "prestige": 5, "loyalty": 8, "youth": 6, "growth": 4, "tradition": 7},
  "events": [{"year": 2020, "what": "Learned to fall."}],
  "people": [{"name": "Tom Hale", "is": "trainer", "hours": 900}],
  "memories": [{"year": 2020, "about": "Learned to fall.", "wrong": "Remembers it as a win."}]
}
```

Only `version`, `name` and `born` are needed. `relation` is child, sibling, niece or nephew, protégé, rival by marriage or outsider. Traits and `close` run from 0 to 1, values from 0 to 10. Anything else in the file is ignored.

The life is yours. Other players only ever see the name, the birth year and the relation.
