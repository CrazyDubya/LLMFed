"""A wrestler player's agent speaks for them when they counter a contract offer.

The words never change the deal: the counter's numbers and the agent's terms
(``career_service.counter_terms``) decide it. With AI on for the world the
agent's line is written in character; otherwise it is a template for their
style.
"""

from __future__ import annotations

import random
from typing import Optional, Tuple

from sqlalchemy.orm import Session

from game_service import llm_policy, rng
from models import ids
from models.game_models import GameFederationDB, GameWrestlerDB, WorldDB

FEATURE = "agent_voice"

STYLES = {
    "steady": "a calm, experienced agent who keeps things friendly and talks about value and loyalty",
    "shark": "a hard-nosed agent who pushes hard, mentions other offers and never sounds grateful",
}

TEMPLATES = {
    "steady": [
        "My client has been good for business, and {amount} a week reflects that. Let's get this done.",
        "We'd like to stay. {amount} a week is fair for what {name} brings, and I think you know it.",
    ],
    "shark": [
        "{amount} a week, or we start taking calls. Other promotions know what {name} draws.",
        "Let's not waste each other's time. {name} is worth {amount} a week and you know it.",
    ],
}


def _money(amount: float) -> str:
    return f"${amount:,.0f}"


def line(db: Session, world: WorldDB, renewal, wrestler: GameWrestlerDB, style: str, salary: float,
         fed: Optional[GameFederationDB]) -> Tuple[Optional[str], bool]:
    """The agent's words for this counter, and whether the AI wrote them. None without an agent."""
    if style not in STYLES:
        return None, False
    from game_service.character_agent import _llm_call

    key = f"agent:{ids.stable_key(renewal.id)}:{renewal.offers_made}:{int(salary)}"
    seed = rng.world_seed(world)
    stream = random.Random(rng.derive(seed, key)) if seed is not None else random.Random()
    pick = stream.choice(TEMPLATES[style])
    fallback = pick.format(amount=_money(salary), name=wrestler.name)
    if not llm_policy.allowed(FEATURE):
        return fallback, False
    who = fed.name if fed else "the promotion"
    system = (f"You are {STYLES[style]}. You represent the pro wrestler {wrestler.name} in contract talks. "
              "You stay in the world of wrestling and never mention being an AI.")
    user = (f"{who} offered {_money(renewal.offer_salary or 0)} a week. Your client is countering at "
            f"{_money(salary)} a week. Say your piece to {who} in one or two sentences, naming that figure. "
            "No stage directions, no quotation marks.")
    reply = _llm_call(system, user, fallback, temperature=0.8, max_tokens=120, feature=FEATURE)
    return reply, reply != fallback
