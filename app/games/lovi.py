# ¡Lo vi!: a board of little pictures and a mission card. Everyone looks at
# the same board at the same time and the first one to find what the card
# asks for wins it. Two kinds of mission:
#   - "find":  one picture that appears exactly once ("Encuentra el pulpo").
#   - "group": N pictures of a group ("Encuentra 3 cosas que vuelan"); each
#              player taps their own, the first to get N wins.
# A wrong tap freezes that player for a moment. The board is shuffled and
# drawn again every round. Like the printed game, the tiles are crowded with
# black-and-red line drawings; filler pictures can repeat, but never the one
# a card asks for nor the members of the group it asks for.

import random
import time

from app.games.common import parse_rounds
from app.games.lovi_data import GROUPS, PICTURES

LEVELS = {
    "normal": {"label": "Normal", "per_tile": 30, "seconds": 60, "tilt": 40, "group_share": 0.4, "freeze": 1.5, "r": 0.098},
    "hard": {"label": "Difícil", "per_tile": 38, "seconds": 45, "tilt": 80, "group_share": 0.5, "freeze": 2.5, "r": 0.086},
}
DEFAULT_LEVEL = "normal"
DEFAULT_ROUNDS = 8
TILES = 9  # a 3×3 board of tiles
REVEAL_SECONDS = 4
RED_SHARE = 0.28  # pictures printed in red ink; the rest in black
# pale blue-gray card stock, each tile a slightly different print run
TILE_COLORS = ["#D5E4EC", "#D9E7EE", "#D2E1E9", "#DCE8EE", "#D6E5ED", "#D0DFE8", "#DAE6EC", "#D4E3EB", "#D8E5EB"]


class LoviGame:
    name = "lovi"
    max_players = 6
    actions = {"lv_tap"}

    def __init__(
        self,
        players: list[str],
        rounds: int = DEFAULT_ROUNDS,
        level: str = DEFAULT_LEVEL,
        rng: random.Random | None = None,
        timings: dict | None = None,
        clock=time.monotonic,
    ):
        timings = timings or {}
        self.players = list(players)
        self.total_rounds = rounds
        self.level = level
        self.config = LEVELS[level]
        self.rng = rng or random.Random()
        self.clock = clock
        self.round_seconds = timings.get("lovi_round", self.config["seconds"])
        self.reveal_seconds = timings.get("lovi_reveal", REVEAL_SECONDS)
        self.freeze_seconds = timings.get("lovi_freeze", self.config["freeze"])
        self.phase = "idle"
        self.round = 0
        self.tiles: list[dict] = []
        self.items: list[dict] = []
        self.mission: dict | None = None
        self.answer: set[int] = set()  # ids that complete the mission
        self.found: dict[str, list[int]] = {}
        self.misses: dict[str, int] = {}
        self.frozen_until: dict[str, float] = {}
        self.winner: str | None = None
        self.scores: dict[str, int] = {p: 0 for p in self.players}
        self.history: list[dict] = []

    @classmethod
    def from_options(cls, players: list[str], options: dict, rng: random.Random, timings: dict | None = None):
        level = options.get("level", DEFAULT_LEVEL)
        if level not in LEVELS:
            raise ValueError("Nivel no válido")
        return cls(players, rounds=parse_rounds(options, DEFAULT_ROUNDS), level=level, rng=rng, timings=timings)

    # --- room interface -------------------------------------------------
    @property
    def in_progress(self) -> bool:
        return self.phase not in ("idle", "finished")

    @property
    def timer_key(self):
        return (self.phase, self.round) if self.phase in ("playing", "reveal") else None

    @property
    def timer_seconds(self) -> float | None:
        return {"playing": self.round_seconds, "reveal": self.reveal_seconds}.get(self.phase)

    def start(self) -> None:
        self.start_round()

    def on_timeout(self) -> None:
        if self.phase == "playing":
            self.end_round(None)
        elif self.phase == "reveal":
            if self.round >= self.total_rounds:
                self.phase = "finished"
            else:
                self.start_round()

    def handle(self, player: str, msg: dict) -> None:
        if msg.get("type") == "lv_tap":
            self.tap(player, msg.get("id"))

    def remove_player(self, player: str) -> None:
        if player in self.players:
            self.players.remove(player)

    # --- rounds ---------------------------------------------------------
    def start_round(self) -> None:
        self.round += 1
        self.phase = "playing"
        self.winner = None
        self.found = {p: [] for p in self.players}
        self.misses = {p: 0 for p in self.players}
        self.frozen_until = {}
        if self.rng.random() < self.config["group_share"]:
            self._deal_group()
        else:
            self._deal_find()

    def _layout(self, pictures: list[tuple[str, str, set[str]]]) -> None:
        """Pack the pictures onto the 9 tiles, crowded like a printed board:
        mixed sizes, touching and overlapping a little, none cut by the edge."""
        per_tile = self.config["per_tile"]
        self.rng.shuffle(pictures)
        tilt = self.config["tilt"]
        self.tiles = [{"rot": self.rng.randrange(4), "color": c} for c in self.rng.sample(TILE_COLORS, TILES)]
        self.items = []
        for t in range(TILES):
            chunk = pictures[t * per_tile:(t + 1) * per_tile]
            for k, (spot, size) in enumerate(self._pack(len(chunk))):
                emoji, name, groups = chunk[k]
                self.items.append({
                    "id": len(self.items),
                    "tile": t,
                    "x": round(spot[0], 3),
                    "y": round(spot[1], 3),
                    "rot": self.rng.randint(-tilt, tilt),
                    "size": size,
                    "ink": "red" if self.rng.random() < RED_SHARE else "dark",
                    "e": emoji,
                    "name": name,
                    "groups": groups,
                })

    def _pack(self, count: int) -> list[tuple[tuple[float, float], float]]:
        """Spots and sizes for `count` pictures in a 1×1 tile. Big ones go first;
        a picture may overlap its neighbors by a little, never sit on them."""
        sizes = sorted((round(self.rng.uniform(0.8, 1.4), 2) for _ in range(count)), reverse=True)
        overlap = 0.6  # packed like the printed tiles: pictures overlap and hardly any background shows
        while True:
            placed: list[tuple[tuple[float, float], float]] = []
            for size in sizes:
                r = self.config["r"] * size
                for _ in range(400):
                    x = self.rng.uniform(r * 0.9, 1 - r * 0.9)
                    y = self.rng.uniform(r * 0.9, 1 - r * 0.9)
                    if all((x - px) ** 2 + (y - py) ** 2 >= ((r + self.config["r"] * ps) * overlap) ** 2 for (px, py), ps in placed):
                        placed.append(((x, y), size))
                        break
                else:
                    break  # no room: start over a bit smaller
            if len(placed) == count:
                self.rng.shuffle(placed)
                return placed
            sizes = [round(s * 0.95, 2) for s in sizes]

    def _fill(self, pool: list, count: int) -> list:
        """`count` filler pictures from `pool`: every one once, then repeats."""
        picked = self.rng.sample(pool, min(count, len(pool)))
        while len(picked) < count:
            picked.append(self.rng.choice(pool))
        return picked

    def _deal_find(self) -> None:
        count = TILES * self.config["per_tile"]
        target = self.rng.choice(PICTURES)
        others = self._fill([p for p in PICTURES if p[0] != target[0]], count - 1)
        self._layout([target, *others])
        hit = next(it for it in self.items if it["e"] == target[0])
        self.answer = {hit["id"]}
        self.mission = {"kind": "find", "e": target[0], "ink": hit["ink"], "what": target[1], "text": f"Encuentra {target[1]}", "need": 1}

    def _deal_group(self) -> None:
        count = TILES * self.config["per_tile"]
        group = self.rng.choice(sorted(GROUPS))
        members = [p for p in PICTURES if group in p[2]]
        outsiders = [p for p in PICTURES if group not in p[2]]
        need = self.rng.randint(2, 4)
        shown = min(len(members), need + self.rng.randint(0, 2))
        picked = self.rng.sample(members, shown) + self._fill(outsiders, count - shown)
        self._layout(picked)
        self.answer = {it["id"] for it in self.items if group in it["groups"]}
        self.mission = {"kind": "group", "group": group, "what": GROUPS[group], "text": f"Encuentra {need} {GROUPS[group]}", "need": need}

    def tap(self, player: str, item_id) -> None:
        if self.phase != "playing":
            raise ValueError("La ronda ya terminó")
        if player not in self.players:
            raise ValueError("Jugador desconocido")
        if not isinstance(item_id, int) or not 0 <= item_id < len(self.items):
            raise ValueError("Ese dibujo no está en el tablero")
        now = self.clock()
        if self.frozen_until.get(player, 0) > now:
            raise ValueError("¡Quieto! Espera un momento")
        if item_id in self.found.setdefault(player, []):
            return
        if item_id not in self.answer:
            self.misses[player] = self.misses.get(player, 0) + 1
            self.frozen_until[player] = now + self.freeze_seconds
            return
        self.found[player].append(item_id)
        if len(self.found[player]) >= self.mission["need"]:
            self.end_round(player)

    def end_round(self, winner: str | None) -> None:
        self.phase = "reveal"
        self.winner = winner
        if winner:
            self.scores[winner] += 1
        self.history.append({
            "round": self.round,
            "text": self.mission["text"],
            "e": self.mission.get("e") or next(it["e"] for it in self.items if it["id"] in self.answer),
            "winner": winner,
        })

    # --- state for clients ----------------------------------------------
    def snapshot(self, viewer: str | None = None) -> dict:
        now = self.clock()
        showing = self.phase in ("reveal", "finished")
        return {
            "name": self.name,
            "phase": self.phase,
            "round": self.round,
            "totalRounds": self.total_rounds,
            "level": self.level,
            "levelLabel": self.config["label"],
            "roundSeconds": self.round_seconds,
            "pictureRadius": self.config["r"],
            "tiles": self.tiles,
            "items": [{k: it[k] for k in ("id", "tile", "x", "y", "rot", "size", "ink", "e")} for it in self.items],
            "mission": self.mission,
            "found": self.found,
            "misses": self.misses,
            "frozenMs": {p: max(0, int((t - now) * 1000)) for p, t in self.frozen_until.items() if t > now},
            "answer": sorted(self.answer) if showing else [],
            "winner": self.winner,
            "scores": self.scores,
            "history": self.history if self.phase == "finished" else [],
            "options": {"rounds": self.total_rounds, "level": self.level},
        }
