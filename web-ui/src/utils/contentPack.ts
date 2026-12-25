/** Content packs: a file with your own names, towns, buildings, networks, sponsors and celebrities. The server checks it (models.content_pack_schemas). */
export interface ContentPack { title: string; [part: string]: unknown }

const FORMAT = 'llmfed-pack';
const PARTS = ['names', 'towns', 'buildings', 'networks', 'sponsors', 'celebrities'] as const;

/** A small pack to start from. Every part is optional except the title. */
export const STARTER = `{
  "format": "llmfed-pack",
  "version": 1,
  "pack": {
    "title": "Fog Coast",
    "names": {
      "male": ["Abel", "Bram", "Colm", "Dov", "Elias", "Finn", "Gus", "Hale", "Ira", "Jory"],
      "female": ["Ada", "Bryn", "Cora", "Dell", "Edie", "Fern", "Greer", "Hester", "Isla", "Junia"],
      "surnames": ["Ballast", "Cove", "Dory", "Eddy", "Fathom", "Gale", "Harrow", "Inlet", "Jetty", "Keel"]
    },
    "towns": ["Fogmouth, CA", "Gravel Point, OH", "Tin Creek, TX", "Low Ferry, GA", "Salt Harbor, ME", "Marsh Cay, Bahamas"],
    "buildings": [
      { "name": "Fogmouth Cannery", "town": "Fogmouth, CA", "size": "club" },
      { "name": "Gravel Point Ice House", "town": "Gravel Point, OH", "size": "arena" },
      { "name": "Tin Creek Bowl", "town": "Tin Creek, TX", "size": "stadium" }
    ],
    "networks": ["Foghorn TV", "Pier Nine", "Low Tide Sports"],
    "sponsors": [
      { "name": "Kelp Flakes", "kind": "family" },
      { "name": "Riptide Cola", "kind": "ratings" },
      { "name": "Dockside Tools", "kind": "local" }
    ],
    "celebrities": [
      { "name": "Mo Lantern", "known_for": "lighthouse singer", "fame": 5 },
      { "name": "Ada Buoy", "known_for": "open-water swimmer", "fame": 3, "athlete": true },
      { "name": "Gil Netting", "known_for": "fishing show host", "fame": 1 }
    ]
  }
}`;

/** Reads a pack file. Only the parts the game knows are taken; the server says if one of them is wrong. */
export function packFromFile(text: string): ContentPack {
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    throw new Error("That file isn't a content pack.");
  }
  const file = data as { format?: unknown; pack?: Record<string, unknown> } | null;
  const raw = file && typeof file === 'object' && file.format === FORMAT ? file.pack : null;
  if (!raw || typeof raw !== 'object' || typeof raw.title !== 'string' || !raw.title.trim()) throw new Error("That file isn't a content pack.");
  const pack: ContentPack = { title: raw.title.trim() };
  for (const part of PARTS) if (raw[part] !== undefined) pack[part] = raw[part];
  if (Object.keys(pack).length === 1) throw new Error("There's nothing in that content pack.");
  return pack;
}

/** "10 surnames, 6 towns and 3 networks": what a pack brings. */
export function packSummary(pack: ContentPack): string {
  const count = (part: string) => (Array.isArray(pack[part]) ? (pack[part] as unknown[]).length : 0);
  const names = pack.names && typeof pack.names === 'object' ? Object.values(pack.names).reduce((n: number, l) => n + (Array.isArray(l) ? l.length : 0), 0) : 0;
  const bits = [[names, 'names'], ...PARTS.slice(1).map(p => [count(p), p])].filter(([n]) => Number(n) > 0).map(([n, what]) => `${n} ${what}`);
  return bits.length > 1 ? `${bits.slice(0, -1).join(', ')} and ${bits[bits.length - 1]}` : bits.join('');
}
