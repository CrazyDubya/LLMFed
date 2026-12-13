"""World from a prompt: turn a premise into a plan for a new world.

A player types a premise ("1987 territory days", "a dying indie in a small town",
"strong style Japan"). ``build`` returns a :class:`Blueprint`: the start date,
federations, the region and style mix, a few named wrestlers and rivalries, the
world's mood and a short backstory. ``world_service`` then builds a normal
seeded world from it.

Two ways to build one:

- ``rules_blueprint`` reads keywords and always works offline. Given the same
  premise and the same seeded RNG it gives the same world.
- With AI storytelling on for the new world, the LLM drafts the blueprint as
  JSON (feature ``world_builder``, a key moment against the world's daily
  budget). Anything it gets wrong or leaves out is filled from the rules
  blueprint, and any failure falls back to the rules entirely.
"""

from __future__ import annotations

import json
import logging
import random
import re
from dataclasses import asdict, dataclass, field
from typing import Any, Dict, List, Optional

logger = logging.getLogger(__name__)

FEATURE = "world_builder"
PREMISE_MAX = 500
MIN_FEDS, MAX_FEDS = 2, 6
MAX_NAMED_WRESTLERS = 12
MAX_RIVALRIES = 4

REGIONS = ["Northeast", "Southeast", "Midwest", "Southwest", "West Coast", "International"]
STYLES = ["Sports Entertainment", "Strong Style", "Lucha Libre", "Technical", "Hardcore", "Old School"]
ALIGNMENTS = ("face", "heel", "tweener")


@dataclass
class FedPlan:
    name: str
    short_name: str
    region: str
    style: str
    prestige: int
    description: str


@dataclass
class WrestlerPlan:
    name: str
    gimmick: str = ""
    alignment: str = ""


@dataclass
class Rivalry:
    a: str
    b: str
    reason: str = ""


@dataclass
class Blueprint:
    premise: str
    source: str  # "rules" or "llm"
    start_date: str
    backstory: str
    federations: List[FedPlan]
    regions: List[str]
    styles: List[str]
    wrestlers: List[WrestlerPlan] = field(default_factory=list)
    rivalries: List[Rivalry] = field(default_factory=list)
    roster_size: int = 40
    economy_health: int = 75
    industry_popularity: int = 60
    themes: List[str] = field(default_factory=list)

    def summary(self) -> Dict[str, Any]:
        """What the world keeps in its config: enough to show where it came from."""
        return {
            "premise": self.premise,
            "source": self.source,
            "backstory": self.backstory,
            "themes": list(self.themes),
            "rivalries": [asdict(r) for r in self.rivalries],
        }


# ---------------------------------------------------------------------------
# Themes the rules recognise
# ---------------------------------------------------------------------------

@dataclass(frozen=True)
class Theme:
    key: str
    words: tuple
    regions: tuple = ()
    styles: tuple = ()
    feds: tuple = ()  # (min, max)
    prestige: tuple = ()  # (low, high)
    economy: Optional[int] = None
    popularity: Optional[int] = None
    roster: tuple = ()  # (min, max)
    year: Optional[int] = None
    first_names: tuple = ()
    last_names: tuple = ()
    fed_names: tuple = ()  # name patterns, "{region}" filled in
    places: tuple = ()  # what "{region}" means for an International promotion
    line: str = ""


THEMES: List[Theme] = [
    Theme("territory", ("territory", "territories", "regional", "nwa", "kayfabe era", "southern rassling"),
          regions=("Southeast", "Midwest", "Southwest", "Northeast"), styles=("Old School",),
          feds=(4, 6), prestige=(30, 60), economy=65, popularity=55, year=1985,
          first_names=("Dusty", "Ricky", "Jimmy", "Bobby", "Clay", "Jerry", "Buddy", "Wade"),
          last_names=("Hollis", "Boone", "Carver", "Doyle", "Mercer", "Tate", "Whitlock", "Crenshaw"),
          fed_names=("{region} Championship Wrestling", "{region} Wrestling Alliance", "Mid-{region} Wrestling"),
          line="Every region has its own promotion, its own champion and its own rules, and nobody crosses the line."),
    Theme("japan", ("japan", "japanese", "puroresu", "strong style", "tokyo", "osaka", "king's road"),
          regions=("International",), styles=("Strong Style", "Technical"), feds=(3, 4), prestige=(45, 85),
          first_names=("Ren", "Daichi", "Sho", "Kaito", "Ryo", "Taiga", "Haruki", "Itsuki"),
          last_names=("Mori", "Fujita", "Kuroda", "Hayashi", "Ogawa", "Matsuda", "Endo", "Kimura"),
          fed_names=("Shin {region} Pro", "{region} Puroresu", "All {region} Wrestling"),
          places=("Tokyo", "Osaka", "Nagoya", "Sapporo", "Fukuoka", "Sendai"),
          line="Fighting spirit decides everything here: hard strikes, long matches and respect earned in the ring."),
    Theme("lucha", ("lucha", "luchador", "mexico", "mask", "masked", "arena mexico", "aaa"),
          regions=("International", "Southwest"), styles=("Lucha Libre",), feds=(3, 4), prestige=(40, 80),
          first_names=("El", "Rey", "Gran", "Hijo del", "Super", "Furia", "Trueno", "Relampago"),
          last_names=("Cometa", "Jaguar", "Tormenta", "Espectro", "Halcon", "Rayo", "Sombra", "Bestia"),
          fed_names=("Lucha {region}", "Consejo {region} de Lucha", "Lucha Libre {region}"),
          places=("Mexico City", "Guadalajara", "Monterrey", "Tijuana", "Puebla"),
          line="Masks are sacred, the high flyers rule the air, and losing your mask is losing everything."),
    Theme("indie", ("indie", "independent", "small town", "dying", "struggling", "bingo hall", "backyard", "shoestring"),
          styles=("Technical", "Hardcore", "Old School"), feds=(2, 3), prestige=(15, 40), economy=45,
          popularity=40, roster=(24, 32),
          line="Crowds are thin, money is thinner, and every show could be the last one."),
    Theme("boom", ("boom", "monday night", "ratings war", "attitude", "golden age", "war", "national tv", "cable"),
          styles=("Sports Entertainment",), feds=(2, 3), prestige=(65, 90), economy=90, popularity=85,
          roster=(44, 50),
          line="Wrestling is the hottest thing on television and two giants are spending anything to win the night."),
    Theme("hardcore", ("hardcore", "extreme", "deathmatch", "barbed wire", "garbage", "ultraviolent"),
          styles=("Hardcore",), prestige=(25, 55),
          line="Tables, ladders and barbed wire: the fans want blood and the promoters give it to them."),
    Theme("technical", ("technical", "catch", "mat wrestling", "submission", "british", "world of sport", "amateur"),
          styles=("Technical",),
          line="Holds, counters and pure wrestling; flash doesn't get you over, skill does."),
    Theme("future", ("future", "sci-fi", "cyber", "robot", "space", "2077", "neon", "dystopia"),
          styles=("Sports Entertainment", "Hardcore"), year=2077,
          first_names=("Neon", "Cyber", "Nova", "Vector", "Chrome", "Pulse", "Omega", "Glitch"),
          last_names=("Prime", "Zero", "Static", "Drift", "Hex", "Volt", "Byte", "Flux"),
          fed_names=("{region} Neo Wrestling", "Orbital {region} Federation", "{region} Grid Wrestling"),
          places=("Neo Harbor", "Sector Nine", "Lunar", "Arcology", "Skyline"),
          line="The cameras are everywhere and the corporations own the belts."),
]

_YEAR = re.compile(r"\b(19[3-9]\d|20\d\d|21\d\d)s?\b")
_DECADE = re.compile(r"\b'?([3-9]0)s\b")


def _clean(premise: Optional[str]) -> str:
    text = " ".join((premise or "").split())
    return text[:PREMISE_MAX]


def themes_for(premise: str) -> List[Theme]:
    text = premise.lower()
    return [t for t in THEMES if any(re.search(rf"\b{re.escape(w)}\b", text) for w in t.words)]


def start_year(premise: str, themes: List[Theme]) -> Optional[int]:
    match = _YEAR.search(premise)
    if match:
        return int(match.group(1))
    decade = _DECADE.search(premise.lower())
    if decade:
        return 1900 + int(decade.group(1)) + 5
    for theme in themes:
        if theme.year:
            return theme.year
    return None


def _short(name: str) -> str:
    words = [w for w in re.split(r"[^A-Za-z]+", name) if w and w.lower() not in ("of", "the", "de", "del", "la")]
    letters = "".join(w[0] for w in words).upper()
    return (letters or name[:3].upper())[:5]


def _merged(themes: List[Theme], attr: str, default):
    for theme in themes:
        value = getattr(theme, attr)
        if value:
            return value
    return default


def rules_blueprint(premise: str, default_date: str = "2026-01-01") -> Blueprint:
    """A blueprint from keywords alone. Uses the caller's (seeded) ``random``."""
    premise = _clean(premise)
    themes = themes_for(premise)
    regions = list(_merged(themes, "regions", REGIONS))
    styles: List[str] = []
    for theme in themes:
        styles.extend(s for s in theme.styles if s not in styles)
    styles = styles or list(STYLES)
    low, high = _merged(themes, "prestige", (30, 80))
    fed_min, fed_max = _merged(themes, "feds", (3, 5))
    roster_min, roster_max = _merged(themes, "roster", (30, 50))
    patterns = _merged(themes, "fed_names", ())

    year = start_year(premise, themes)
    start_date = f"{year:04d}-01-01" if year else default_date

    places = list(_merged(themes, "places", ("Pacific", "Continental", "Royal", "Metro", "Atlantic", "Summit")))
    random.shuffle(places)
    federations: List[FedPlan] = []
    used = set()
    for i in range(random.randint(fed_min, fed_max)):
        region = regions[i % len(regions)] if len(regions) > 1 else regions[0]
        style = random.choice(styles)
        if patterns:
            place = region if region != "International" else places[i % len(places)]
            name = random.choice(patterns).format(region=place)
        else:
            from game_service.world_service import FEDERATION_NAMES
            name = random.choice([n for n, _ in FEDERATION_NAMES if n not in used] or ["Wrestling Federation"])
        if name in used:
            name = f"{name} {i + 1}"
        used.add(name)
        federations.append(FedPlan(
            name=name, short_name=_short(name), region=region, style=style,
            prestige=random.randint(low, high),
            description=f"A {style.lower()} promotion based in the {region}.",
        ))

    first = _merged(themes, "first_names", ())
    last = _merged(themes, "last_names", ())
    wrestlers: List[WrestlerPlan] = []
    if first and last:
        names = set()
        while len(wrestlers) < min(MAX_NAMED_WRESTLERS, 8):
            name = f"{random.choice(first)} {random.choice(last)}"
            if name not in names:
                names.add(name)
                wrestlers.append(WrestlerPlan(name=name))

    rivalries: List[Rivalry] = []
    if len(wrestlers) >= 4:
        rivalries = [Rivalry(wrestlers[0].name, wrestlers[1].name, "a grudge older than either title"),
                     Rivalry(wrestlers[2].name, wrestlers[3].name, "one of them took the other's spot")]

    lines = [t.line for t in themes if t.line]
    when = f"It's {year}. " if year else ""
    backstory = (when + " ".join(lines[:2])) if lines else (
        when + "A wrestling world of rival promotions, each chasing the same fans.")

    return Blueprint(
        premise=premise, source="rules", start_date=start_date, backstory=backstory.strip(),
        federations=federations, regions=regions, styles=styles, wrestlers=wrestlers, rivalries=rivalries,
        roster_size=random.randint(roster_min, roster_max),
        economy_health=_merged(themes, "economy", 75), industry_popularity=_merged(themes, "popularity", 60),
        themes=[t.key for t in themes],
    )


# ---------------------------------------------------------------------------
# The LLM draft
# ---------------------------------------------------------------------------

SYSTEM_PROMPT = """You design worlds for a pro wrestling management game.
Given a premise, reply with ONLY a JSON object, no prose, with these keys:
"year": a four-digit start year that fits the premise,
"backstory": 2 to 4 sentences setting the scene in the present tense,
"federations": 2 to 6 objects with "name", "short_name" (2-5 capital letters),
  "region" (one of Northeast, Southeast, Midwest, Southwest, West Coast, International),
  "style" (one of Sports Entertainment, Strong Style, Lucha Libre, Technical, Hardcore, Old School),
  "prestige" (10-95) and "description" (one sentence),
"wrestlers": up to 12 objects with "name", "gimmick" (one sentence) and "alignment" (face, heel or tweener),
"rivalries": up to 4 objects with "a" and "b" (names from wrestlers) and "reason" (one short line),
"mood": one of booming, steady, struggling.
Invent original names; do not use real wrestlers or real companies."""

_MOOD = {"booming": (90, 85), "steady": (75, 60), "struggling": (45, 40)}


def _json_object(text: str) -> Optional[dict]:
    if not text:
        return None
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        return None
    try:
        value = json.loads(text[start:end + 1])
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _text(value: Any, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) else ""


def merge_llm(raw: Optional[dict], base: Blueprint) -> Optional[Blueprint]:
    """The LLM's draft checked field by field; anything unusable comes from ``base``.

    Returns None when the draft has no usable federations (then the rules win).
    """
    if not raw:
        return None
    feds: List[FedPlan] = []
    names = set()
    for item in raw.get("federations") or []:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"), 60)
        if not name or name.lower() in names:
            continue
        names.add(name.lower())
        short = re.sub(r"[^A-Z0-9]", "", _text(item.get("short_name"), 8).upper())[:5] or _short(name)
        region = item.get("region") if item.get("region") in REGIONS else random.choice(base.regions)
        style = item.get("style") if item.get("style") in STYLES else random.choice(base.styles)
        try:
            prestige = max(10, min(95, int(item.get("prestige"))))
        except (TypeError, ValueError):
            prestige = random.randint(30, 80)
        feds.append(FedPlan(name=name, short_name=short, region=region, style=style, prestige=prestige,
                            description=_text(item.get("description"), 200)
                            or f"A {style.lower()} promotion based in the {region}."))
        if len(feds) >= MAX_FEDS:
            break
    if len(feds) < MIN_FEDS:
        return None

    wrestlers: List[WrestlerPlan] = []
    seen = set()
    for item in raw.get("wrestlers") or []:
        if not isinstance(item, dict):
            continue
        name = _text(item.get("name"), 60)
        if not name or name.lower() in seen:
            continue
        seen.add(name.lower())
        alignment = item.get("alignment") if item.get("alignment") in ALIGNMENTS else ""
        wrestlers.append(WrestlerPlan(name=name, gimmick=_text(item.get("gimmick"), 200), alignment=alignment))
        if len(wrestlers) >= MAX_NAMED_WRESTLERS:
            break

    rivalries: List[Rivalry] = []
    for item in raw.get("rivalries") or []:
        if not isinstance(item, dict):
            continue
        a, b = _text(item.get("a"), 60), _text(item.get("b"), 60)
        if a.lower() in seen and b.lower() in seen and a.lower() != b.lower():
            rivalries.append(Rivalry(a, b, _text(item.get("reason"), 160)))
        if len(rivalries) >= MAX_RIVALRIES:
            break

    try:
        year = int(raw.get("year"))
        start_date = f"{year:04d}-01-01" if 1900 <= year <= 2199 else base.start_date
    except (TypeError, ValueError):
        start_date = base.start_date
    economy, popularity = _MOOD.get(raw.get("mood"), (base.economy_health, base.industry_popularity))
    backstory = _text(raw.get("backstory"), 800) or base.backstory

    return Blueprint(
        premise=base.premise, source="llm", start_date=start_date, backstory=backstory,
        federations=feds, regions=sorted({f.region for f in feds}) or base.regions,
        styles=sorted({f.style for f in feds}) or base.styles, wrestlers=wrestlers, rivalries=rivalries,
        roster_size=base.roster_size, economy_health=economy, industry_popularity=popularity,
        themes=base.themes,
    )


def build(premise: str, default_date: str = "2026-01-01") -> Blueprint:
    """A blueprint for this premise: the LLM's when allowed and usable, else the rules'.

    Call inside the new world's ``llm_policy.world_scope`` and seeded RNG.
    """
    from game_service import character_agent, llm_policy

    base = rules_blueprint(premise, default_date)
    if not base.premise or not llm_policy.allowed(FEATURE):
        return base
    reply = character_agent._llm_call(
        SYSTEM_PROMPT, f"Premise: {base.premise}", fallback="",
        temperature=0.9, max_tokens=1500, feature=FEATURE,
    )
    try:
        drafted = merge_llm(_json_object(reply), base)
    except Exception:  # noqa: BLE001 - a bad draft must never stop a world being made
        logger.warning("World builder draft unusable; using the rules", exc_info=True)
        drafted = None
    return drafted or base
