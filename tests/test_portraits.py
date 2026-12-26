"""Everyone has a drawn portrait: the page is told who to draw, and it is the same person everywhere."""


def test_a_portrait_says_who_they_are(small):
    w = small.wrestler("vic", height_cm=190, weight_kg=120, gender="male", age=31)
    p = w.portrait
    assert p == {"name": "Vic", "seed": p["seed"], "gender": "male", "height_cm": 190, "weight_kg": 120,
                 "alignment": "face", "age": 31}


def test_a_new_ring_name_keeps_the_face(small):
    w, other = small.wrestler("vic"), small.wrestler("danny")
    before = w.portrait["seed"]
    w.name = "The Storm"
    assert w.portrait["seed"] == before
    assert other.portrait["seed"] != before


def test_faces_are_on_the_roster_the_page_and_the_show(small_api):
    small = small_api.small
    small.fed("war", is_npc=False)
    small.wrestler("vic", fed="war")
    small.wrestler("danny", fed="war")
    small.show("night", "war")
    small.match("m1", [], ["vic", "danny"], show="night", is_completed=False)
    small_api.player("ana", fed="war")
    small_api.as_user("ana")
    small.db.commit()
    roster = small_api.get("/federations/war/roster")
    assert {r["portrait"]["name"] for r in roster} == {"Vic", "Danny"}
    assert small_api.get("/wrestlers/vic/page")["portrait"] == next(r["portrait"] for r in roster if r["id"] == "vic")
    shown = small_api.get("/shows/night/page")
    assert [f["name"] for f in shown["poster"]["main_event_faces"]] == shown["poster"]["main_event"]
    assert [f["name"] for f in shown["segments"][0]["faces"]] == shown["segments"][0]["names"]
