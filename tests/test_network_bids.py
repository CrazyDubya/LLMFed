"""Networks bidding against each other for a promotion's TV slot."""

import pytest

from game_service import business_office as office


@pytest.fixture
def talks(small):
    """Open talks at the prestige asked for."""
    def start(prestige):
        fed = small.fed("mine", is_npc=False, prestige=prestige)
        office.open_talks(small.db, small.world, fed)
        return fed, office.row(small.db, "mine")
    return start


@pytest.mark.parametrize("prestige,count", [(20, 1), (45, 2), (80, 3)])
def test_better_known_promotions_get_more_networks(talks, small, prestige, count):
    fed, row = talks(prestige)
    bidders = row.tv_talks["bidders"]
    assert len({b["network"] for b in bidders}) == count
    assert row.tv_talks["offer"] == max(b["offer"] for b in bidders)
    view = office.serialize(small.db, small.world, fed)["tv_talks"]
    assert len(view["bidders"]) == count and view["can_play_off"] is (count > 1)
    assert "ceiling" not in view["bidders"][0]


def test_played_off_each_beats_the_best_or_leaves(talks, small):
    fed, row = talks(80)
    before = row.tv_talks["offer"]
    ceilings = {b["network"]: b["ceiling"] for b in row.tv_talks["bidders"]}
    for _ in range(12):
        if sum(not b["out"] for b in row.tv_talks["bidders"]) < 2:
            break
        last = row.tv_talks["offer"]
        office.play_off(small.db, small.world, fed)
        assert row.tv_talks["offer"] >= last or row.tv_talks["plays"] > office.PATIENCE
    assert row.tv_talks["offer"] > before and row.tv_talks["status"] == "open"
    assert all(b["offer"] <= ceilings[b["network"]] for b in row.tv_talks["bidders"])
    with pytest.raises(ValueError, match="two networks"):
        office.play_off(small.db, small.world, fed)


def test_one_bidder_walking_leaves_the_rest(talks, small):
    fed, row = talks(45)
    first, second = (b["network"] for b in row.tv_talks["bidders"])
    office.counter(small.db, small.world, fed, 900_000, first)
    assert row.tv_talks["status"] == "open" and row.tv_talks["network"] == second
    with pytest.raises(ValueError, match="isn't at the table"):
        office.accept(small.db, small.world, fed, first)
    office.counter(small.db, small.world, fed, 900_000, second)
    assert row.tv_talks["status"] == "walked"


def test_you_can_take_a_smaller_offer_with_an_easier_floor(talks, small):
    fed, row = talks(80)
    low = min(row.tv_talks["bidders"], key=lambda b: b["offer"])
    office.accept(small.db, small.world, fed, low["network"])
    assert row.tv_contract["network"] == low["network"] and fed.tv_deal_value == low["offer"]
    assert row.tv_contract["min_rating"] == round(max(0.5, 80 / 35 * low["floor"]), 1)


def test_talks_opened_before_this_still_close(small):
    fed = small.fed("mine", is_npc=False)
    row = office.get_or_create(small.db, fed)
    row.tv_talks = {"status": "open", "network": "WaveSport", "offer": 20000, "ceiling": 26000, "value": 23000,
                    "round": 1, "history": []}
    office.counter(small.db, small.world, fed, 25_000)
    assert row.tv_talks["offer"] == 22_500 and row.tv_talks["round"] == 2
    office.accept(small.db, small.world, fed)
    assert row.tv_contract["weekly_fee"] == 22_500


def test_over_http(small_api):
    small_api.small.fed("mine", is_npc=False, prestige=80)
    small_api.player("me", fed="mine")
    small_api.small.db.commit()
    me, path = small_api.as_user("me"), "/federations/mine/business/tv"
    me.post(path, {"move": "open"})
    after = me.post(path, {"move": "play"})["tv_talks"]
    pick = [b for b in after["bidders"] if not b["out"]][-1]
    signed = me.post(path, {"move": "accept", "network": pick["network"]})["tv_contract"]
    assert (signed["network"], signed["weekly_fee"], signed["min_rating"]) == (
        pick["network"], pick["offer"], pick["min_rating"])
