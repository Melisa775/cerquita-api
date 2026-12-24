import random

import pytest

import math

from app.games.lovi import LEVELS, TILES, LoviGame
from app.games.lovi_data import GROUPS, PICTURES


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def make_game(kind=None, level="normal", rounds=3, seed=1, players=("Ana", "Leo")):
    clock = Clock()
    g = LoviGame(list(players), rounds=rounds, level=level, rng=random.Random(seed), clock=clock)
    if kind:
        g.config = {**g.config, "group_share": 1.0 if kind == "group" else 0.0}
    g.start()
    g.clock_obj = clock
    return g


def wrong_id(g):
    return next(it["id"] for it in g.items if it["id"] not in g.answer)


def test_catalog_is_consistent():
    emojis = [p[0] for p in PICTURES]
    assert len(emojis) == len(set(emojis)), "duplicate pictures"
    for group in GROUPS:
        members = [p for p in PICTURES if group in p[2]]
        assert len(members) >= 6, group
    for p in PICTURES:
        assert p[2] <= set(GROUPS), p


def test_options_are_validated():
    with pytest.raises(ValueError):
        LoviGame.from_options(["Ana"], {"level": "imposible"}, random.Random())
    with pytest.raises(ValueError):
        LoviGame.from_options(["Ana"], {"rounds": 0}, random.Random())
    g = LoviGame.from_options(["Ana"], {"level": "hard", "rounds": 5}, random.Random())
    assert g.total_rounds == 5 and g.level == "hard"


@pytest.mark.parametrize("seed", range(30))
@pytest.mark.parametrize("level", ["normal", "hard"])
def test_boards_are_fair(seed, level):
    g = make_game(level=level, seed=seed)
    per_tile = LEVELS[level]["per_tile"]
    BASE_R = LEVELS[level]["r"]
    assert len(g.items) == TILES * per_tile
    for t in range(TILES):
        here = [it for it in g.items if it["tile"] == t]
        assert len(here) == per_tile
        for i, a in enumerate(here):
            r = BASE_R * a["size"]
            assert r * 0.9 - 1e-3 <= a["x"] <= 1 - r * 0.9 + 1e-3 and r * 0.9 - 1e-3 <= a["y"] <= 1 - r * 0.9 + 1e-3, "cut by the edge"
            for b in here[i + 1:]:
                gap = math.dist((a["x"], a["y"]), (b["x"], b["y"]))
                assert gap >= BASE_R * (a["size"] + b["size"]) * 0.6 - 2e-3, "two pictures on top of each other"
    m = g.mission
    if m["kind"] == "find":
        assert [it["e"] for it in g.items].count(m["e"]) == 1
        assert len(g.answer) == 1
    else:
        assert 2 <= m["need"] <= len(g.answer)
        assert g.answer == {it["id"] for it in g.items if m["group"] in it["groups"]}
        members = [it["e"] for it in g.items if it["id"] in g.answer]
        assert len(members) == len(set(members)), "a group member appears twice"
    assert {it["ink"] for it in g.items} <= {"dark", "red"}


def test_find_first_right_tap_wins_the_card():
    g = make_game("find")
    target = next(iter(g.answer))
    g.tap("Leo", target)
    assert g.phase == "reveal" and g.winner == "Leo"
    assert g.scores == {"Ana": 0, "Leo": 1}
    assert g.snapshot()["answer"] == [target]
    with pytest.raises(ValueError):
        g.tap("Ana", target)  # too late


def test_wrong_tap_freezes_only_that_player():
    g = make_game("find")
    target = next(iter(g.answer))
    g.tap("Ana", wrong_id(g))
    assert g.misses["Ana"] == 1 and g.phase == "playing"
    assert g.snapshot()["frozenMs"]["Ana"] == int(LEVELS["normal"]["freeze"] * 1000)
    with pytest.raises(ValueError):
        g.tap("Ana", target)
    g.clock_obj.t += LEVELS["normal"]["freeze"] + 0.01
    assert "Ana" not in g.snapshot()["frozenMs"]
    g.tap("Ana", target)
    assert g.winner == "Ana"


def test_group_mission_counts_each_players_own_finds():
    g = make_game("group")
    need = g.mission["need"]
    ids = sorted(g.answer)
    for i in ids[: need - 1]:
        g.tap("Ana", i)
        g.tap("Ana", i)  # tapping the same one again does nothing
    g.tap("Leo", ids[0])
    assert g.phase == "playing"
    assert len(g.found["Ana"]) == need - 1 and g.found["Leo"] == [ids[0]]
    g.tap("Ana", ids[need - 1])
    assert g.winner == "Ana" and g.phase == "reveal"


def test_answer_is_hidden_while_playing():
    g = make_game("group")
    snap = g.snapshot("Ana")
    assert snap["answer"] == []
    assert all(set(it) == {"id", "tile", "x", "y", "rot", "size", "ink", "e"} for it in snap["items"])


def test_timeout_reveals_without_winner_and_game_finishes():
    g = make_game(rounds=2)
    assert g.timer_key == ("playing", 1)
    g.on_timeout()
    assert g.phase == "reveal" and g.winner is None and g.scores == {"Ana": 0, "Leo": 0}
    g.on_timeout()
    assert g.phase == "playing" and g.round == 2
    g.tap("Ana", next(iter(g.answer))) if g.mission["kind"] == "find" else [g.tap("Ana", i) for i in sorted(g.answer)[: g.mission["need"]]]
    assert g.winner == "Ana"
    g.on_timeout()
    assert g.phase == "finished" and not g.in_progress
    snap = g.snapshot()
    assert [h["winner"] for h in snap["history"]] == [None, "Ana"]
    assert snap["options"] == {"rounds": 2, "level": "normal"}


def test_bad_taps_are_rejected():
    g = make_game()
    with pytest.raises(ValueError):
        g.tap("Ana", 999)
    with pytest.raises(ValueError):
        g.tap("Ana", "3")
    with pytest.raises(ValueError):
        g.tap("Eva", 0)
