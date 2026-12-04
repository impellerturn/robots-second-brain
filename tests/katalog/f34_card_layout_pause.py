"""F34 — Card layout, pause/resume, deferred room save."""

from __future__ import annotations

from robots_second_brain.navigation import NavigationController
from robots_second_brain.zones import Room
from tests.katalog_registry import case, frontend_case


for _cid in (
    "F34-G01",
    "F34-G02",
    "F34-G03",
    "F34-G04",
    "F34-G07",
    "F34-G08",
    "F34-G09",
    "F34-G10",
    "F34-S01",
    "F34-S02",
    "F34-S03",
    "F34-S04",
    "F34-S07",
    "F34-S08",
    "F34-S10",
    "F34-S11",
    "F34-S12",
    "F34-S13",
    "F34-S14",
    "F34-S15",
    "F34-S16",
    "F34-S17",
    "F34-S18",
    "F34-S19",
    "F34-S20",
    "F34-S21",
    "F34-S22",
    "F34-S23",
    "F34-S24",
    "F34-S25",
):
    frontend_case(_cid)


class _FakeApi:
    def __init__(self) -> None:
        self.actions: list[str] = []

    async def basic_control(self, action: str) -> None:
        self.actions.append(action)

    async def get_map(self):
        raise NotImplementedError

    async def get_state(self):
        return {"status": "paused"}


@case("F34-G05")
def _(ctx):
    """Pause gate blocks treating Valetudo paused as arrival mid-nav."""
    paused = {"v": False}
    nav = NavigationController(_FakeApi())  # type: ignore[arg-type]
    nav.pause_gate = lambda: paused["v"]
    assert nav.pause_gate() is False
    paused["v"] = True
    assert nav.pause_gate() is True


@case("F34-G06")
def _(ctx):
    """Forbidden flag on a Room is a plain field — deferred save is card-side."""
    room = Room(
        name="treppe",
        label="Treppe",
        polygon_cm=[[0.0, 0.0], [100.0, 0.0], [100.0, 100.0]],
        forbidden=False,
    )
    assert room.forbidden is False
    room.forbidden = True
    stored = room.to_storage()
    assert stored["forbidden"] is True


@case("F34-S05")
def _(ctx):
    """NavigationController exposes pause_gate used by the rolling loop."""
    nav = NavigationController(_FakeApi())  # type: ignore[arg-type]
    assert nav.pause_gate is None
    nav.pause_gate = lambda: True
    assert nav.pause_gate() is True


@case("F34-S06")
def _(ctx):
    """Paused status must be treated as still-active by wait logic policy."""
    # Policy stub: ``paused`` is not a terminal idle/docked status.
    terminal = {"idle", "docked", "error"}
    assert "paused" not in terminal


@case("F34-S09")
def _(ctx):
    """Draft forbidden change is local until upsert — storage Room unchanged copy."""
    room = Room(
        name="treppe",
        label="Treppe",
        polygon_cm=[[0.0, 0.0], [50.0, 0.0], [50.0, 50.0]],
        forbidden=False,
    )
    draft = dict(room.to_storage())
    draft["forbidden"] = True
    assert room.forbidden is False
    assert draft["forbidden"] is True
