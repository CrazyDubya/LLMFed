"""The promoter sets how strictly the promotion's people stay in character."""

import random
from collections import Counter

import pytest

from game_service import kayfabe_service as kayfabe, social_media_service as social
from models.game_models import GameWrestlerDB
from tests.small_world import TODAY


def test_the_named_levels_fall_on_the_right_side_of_the_games_own_limits(small):
    fed = small.fed("mine")
    assert kayfabe.describe(fed)["strictness"] == "middle" and kayfabe.describe(fed)["worked_shoots"] is True
    # Real life becomes a feud at 60 or under; a suspension comes over the engine's own threshold
    from core_engine.match_aftermath import KAYFABE_STRICTNESS_THRESHOLD
    strict = {k: v["strictness"] for k, v in kayfabe.LEVELS.items()}
    assert max(strict["loose"], strict["middle"]) <= min(60, KAYFABE_STRICTNESS_THRESHOLD) < strict["strict"]
    kayfabe.set_policy(fed, strictness="strict", worked_shoots=False, social="free")
    assert (fed.kayfabe_strictness, fed.allows_worked_shoots, fed.social_media_policy) == (85, False, "free")
    with pytest.raises(kayfabe.KayfabeError):
        kayfabe.set_policy(fed, social="silence")


def test_a_free_hand_with_posts_means_fewer_in_character(small):
    fed = small.fed("mine")
    small.wrestler("ace", "mine", kayfabe_commitment=80)
    ace = small.db.get(GameWrestlerDB, "ace")
    share = {}
    for policy in kayfabe.SOCIAL:
        fed.social_media_policy = policy
        random.seed(5)
        kinds = Counter(social._create_social_post(small.db, ace, None, None, fed, "w", TODAY).post_type
                        for _ in range(300))
        share[policy] = kinds["kayfabe"] / 300
    assert share["strict_kayfabe"] == 1 and share["guided"] > share["free"] + 0.15


def test_only_the_promoter_sets_it(small_api):
    small = small_api.small
    small.fed("mine", is_npc=False)
    small.fed("other", is_npc=False)
    small_api.player("owner", fed="mine")
    small_api.player("rival", fed="other")
    small.db.commit()
    url = "/federations/mine/kayfabe"
    small_api.as_user("rival").put(url, {"strictness": "loose"}, 403)
    view = small_api.as_user("owner").put(url, {"social": "free"})
    assert (view["strictness"], view["social"], view["worked_shoots"]) == ("middle", "free", True)
    assert small_api.get(url)["social"] == "free"
    small_api.put(url, {"social": "silence"}, 422)
