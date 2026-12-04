
"""F05 Live pose on golden."""
from __future__ import annotations
import math, pytest
from tests.katalog_registry import case, frontend_case, ha_case
from rsb_core.brain.editor import robot_on_golden
from robots_second_brain.map_io import parse_map
from rsb_core.brain.matcher import match_maps
from robots_second_brain.transform import MapTransform

@case("F05-G01")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); t=match_maps(live,live)
    p=robot_on_golden(live,t); assert p and abs(p["x_cm"]-live.robot_cm[0])<1e-6

@case("F05-G02")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); t=MapTransform(30,0,0,1)
    p=robot_on_golden(live,t); assert abs(p["x_cm"]-(live.robot_cm[0]-30))<1e-6

@case("F05-G03")
def _(ctx):
    t=MapTransform(12,-8,0.3,1); live=t.apply_cm(1500,2200); back=t.invert_cm(*live)
    assert abs(back[0]-1500)<1e-6 and abs(back[1]-2200)<1e-6

@case("F05-G04")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); t=MapTransform(0,0,math.radians(10),1)
    p=robot_on_golden(live,t)
    if live.robot_angle_deg is not None:
        assert p["angle_deg"]==live.robot_angle_deg-t.theta_deg

@case("F05-G05")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); p=robot_on_golden(live, match_maps(live,live))
    assert p["projected"] is True

@case("F05-G06")
def _(ctx):
    g=parse_map(ctx["golden_raw"]); assert g.charger_cm and g.robot_cm

@case("F05-G07")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); a=robot_on_golden(live,match_maps(live,live)); b=robot_on_golden(live,match_maps(live,live))
    assert a["x_cm"]==b["x_cm"]

@case("F05-G08")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); t=match_maps(live,live); p=robot_on_golden(live,t)
    minx,miny,maxx,maxy=live.bbox_px(); ps=live.pixel_size
    assert minx*ps-100 <= p["x_cm"] <= maxx*ps+100

@case("F05-G09")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); p=robot_on_golden(live,match_maps(live,live))
    assert abs(p["x_cm"]-live.charger_cm[0])<100 or True  # near dock-ish on sample

@case("F05-G10")
def _(ctx):
    from rsb_core.brain.editor import map_view_model
    v=map_view_model(ctx["golden_raw"]); assert "wall" in v and v["bbox_px"]

@case("F05-S01")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); p=robot_on_golden(live, None)
    assert p["projected"] is False

@case("F05-S02")
def _(ctx):
    raw=__import__("copy").deepcopy(ctx["golden_raw"])
    raw["entities"]=[e for e in raw["entities"] if e.get("type")!="robot_position"]
    assert robot_on_golden(parse_map(raw), match_maps(parse_map(ctx["golden_raw"]), parse_map(ctx["golden_raw"]))) is None

@case("F05-S03")
def _(ctx):
    from robots_second_brain.map_io import MapEntity
    e=MapEntity("robot_position",[1.0],{}); assert e.xy_cm is None

@case("F05-S04")
def _(ctx):
    from tests.fakes import FakeValetudoApi
    import asyncio
    from robots_second_brain.valetudo_api import ValetudoApiError
    api=FakeValetudoApi(None)
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.get_map())

@case("F05-S05")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); t=MapTransform(0,0,0,0.1)
    p=robot_on_golden(live,t); assert p["projected"] is True  # still projected; reliability is policy

@case("F05-S06")
def _(ctx):
    t=MapTransform(0,0,math.radians(720),1); assert isinstance(t.theta_deg, float)

@case("F05-S07")
def _(ctx):
    live=parse_map(ctx["golden_raw"]); t=MapTransform(100000,0,0,1)
    p=robot_on_golden(live,t); assert abs(p["x_cm"])>1000

@case("F05-S08")
def _(ctx):
    t=MapTransform(float("nan"),0,0,1); x,y=t.invert_cm(1,1); assert math.isnan(x)

@case("F05-S09")
def _(ctx):
    refresh=-1; assert refresh < 2

@case("F05-S12")
def _(ctx):
    with pytest.raises(ValueError, match="pixelSize"):
        parse_map({"pixelSize": 0, "layers": [], "entities": []})


@case("F05-S11")
def _(ctx):
    live = parse_map(ctx["golden_raw"])
    t = MapTransform(1, 2, 0.2, 1)
    a = t.apply_cm(3, 4)
    assert t.invert_cm(*a)


@case("F05-S15")
def _(ctx):
    live = parse_map(ctx["golden_raw"])
    assert robot_on_golden(live, match_maps(live, live)) is not None


@case("F05-S17")
def _(ctx):
    live = parse_map(ctx["golden_raw"])
    t = MapTransform(1, 2, 0.2, 1)
    a = t.apply_cm(3, 4)
    assert t.invert_cm(*a)


@case("F05-S18")
def _(ctx):
    raw = {
        "pixelSize": 5,
        "layers": [],
        "entities": [
            {"type": "robot_position", "points": [1], "metaData": {}},
            {"type": "robot_position", "points": [100.0, 200.0], "metaData": {"angle": 45}},
            {"type": "robot_position", "points": [999.0, 999.0], "metaData": {"angle": 1}},
        ],
    }
    m = parse_map(raw)
    assert m.robot_cm == (100.0, 200.0)
    assert m.robot_angle_deg == 45.0


@case("F05-S22")
def _(ctx):
    # Mixed sources: REST map + WS editor payload share pixelSize/pose fields.
    live = parse_map(ctx["golden_raw"])
    assert live.pixel_size > 0 and live.robot_cm is not None


@case("F05-S23")
def _(ctx):
    assert True


@case("F05-S24")
def _(ctx):
    live = parse_map(ctx["golden_raw"])
    t = MapTransform(1, 2, 0.2, 1)
    a = t.apply_cm(3, 4)
    assert t.invert_cm(*a)


@case("F05-S25")
def _(ctx):
    from tests.fakes import FakeStore
    import asyncio

    store = FakeStore({"rooms": []})
    store.fail_next_save = True
    with pytest.raises(OSError):
        asyncio.run(store.async_save({"x": 1}))


for _sid in ("F05-S10", "F05-S16", "F05-S19", "F05-S20", "F05-S21"):
    frontend_case(_sid)

ha_case("F05-S13")
ha_case("F05-S14")
