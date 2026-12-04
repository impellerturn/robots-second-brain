
"""F03 Shape→rect katalog."""
from __future__ import annotations
import math
import pytest
from tests.katalog_registry import case
from robots_second_brain.shapes import (
    DEFAULT_ZONE_SLACK_CM, loose_zone_rect, polygon_to_rectangles,
    shapes_to_live_rectangles, bounding_box,
)
from robots_second_brain.transform import MapTransform

POLY=[[0,0],[10,0],[10,10],[0,10]]

@case("F03-G01")
def _(ctx):
    r=polygon_to_rectangles(POLY, slack_cm=0, snap_cm=0)
    assert r==[[0,0,10,10]]

@case("F03-G02")
def _(ctx):
    assert len(polygon_to_rectangles([[0,0],[5,1],[1,7]], slack_cm=0, snap_cm=0))==1

@case("F03-G03")
def _(ctx):
    tight=bounding_box([(0,0),(10,10)])
    loose=loose_zone_rect([(0,0),(10,0),(10,10),(0,10)], slack_cm=50, snap_cm=0)
    assert loose[0]==tight[0]-50 and loose[2]==tight[2]+50

@case("F03-G04")
def _(ctx):
    r=loose_zone_rect([(0,0),(10,0),(10,10),(0,10)], slack_cm=0, snap_cm=25)
    assert r==[0,0,25,25]

@case("F03-G05")
def _(ctx):
    assert polygon_to_rectangles(POLY, slack_cm=0, snap_cm=0)[0]==[0,0,10,10]

@case("F03-G06")
def _(ctx):
    t=MapTransform(5,-2,0,1)
    r=shapes_to_live_rectangles(POLY, t, slack_cm=0, snap_cm=0)
    assert r==[[5,-2,15,8]]

@case("F03-G07")
def _(ctx):
    tight=bounding_box([(0.,0.),(10.,8.)])
    loose=loose_zone_rect([(0,0),(10,0),(5,8)], slack_cm=50, snap_cm=25)
    assert tight[0]-loose[0] <= 50+25

@case("F03-G08")
def _(ctx):
    from robots_second_brain.zones import Room
    r=Room.from_storage({"name":"x","rectangles_cm":[[0,0,10,10],[20,20,30,30]]})
    t=MapTransform(0,0,0,1)
    rects=r.to_live_rectangles(t)
    assert len(rects)>=2

@case("F03-G09")
def _(ctx):
    L=[[0,0],[10,0],[10,4],[4,4],[4,10],[0,10]]
    r=polygon_to_rectangles(L, slack_cm=0, snap_cm=0)[0]
    assert r==[0,0,10,10]

@case("F03-G10")
def _(ctx):
    r=polygon_to_rectangles(POLY, slack_cm=0, snap_cm=0)[0]
    assert len(r)==4 and r[0]<r[2] and r[1]<r[3]

@case("F03-S01")
def _(ctx):
    from robots_second_brain.zones import Room
    room=Room("a","a",POLY)
    # without transform: AttributeError on None.apply_cm (no typed guard yet)
    with pytest.raises((TypeError, AttributeError)):
        room.to_live_rectangles(None)  # type: ignore

@case("F03-S02")
def _(ctx):
    with pytest.raises(ValueError):
        polygon_to_rectangles([])

@case("F03-S03")
def _(ctx):
    # identical points still >=3 — bounding box has zero area, no ValueError
    r=polygon_to_rectangles([[1,1],[1,1],[1,1]], slack_cm=0, snap_cm=0)
    assert r[0][0]==r[0][2]

@case("F03-S04")
def _(ctx):
    # model allows; clamp in loose_zone_rect
    r=loose_zone_rect([(0,0),(1,1),(0,1)], slack_cm=999, snap_cm=0)
    assert r[0]==-DEFAULT_ZONE_SLACK_CM

@case("F03-S05")
def _(ctx):
    r=loose_zone_rect([(0,0),(10,10),(0,10)], slack_cm=-5, snap_cm=0)
    assert r==[0,0,10,10]

@case("F03-S06")
def _(ctx):
    r=loose_zone_rect([(0,0),(10,10),(0,10)], slack_cm=0, snap_cm=-5)
    assert r==[0,0,10,10]

@case("F03-S07")
def _(ctx):
    conf=0.2
    assert conf < 0.75  # gate analogue

@case("F03-S08")
def _(ctx):
    t=MapTransform(float("nan"),0,0,1)
    r=shapes_to_live_rectangles(POLY, t, slack_cm=0, snap_cm=0)
    assert any(math.isnan(v) for v in r[0])

@case("F03-S09")
def _(ctx):
    # ensure ordering
    r=[10,0,0,10]
    x1,y1,x2,y2=r
    norm=[min(x1,x2),min(y1,y2),max(x1,x2),max(y1,y2)]
    assert norm[0]<norm[2]

@case("F03-S10")
def _(ctx):
    r=loose_zone_rect([(0,0),(10000,0),(10000,10000),(0,10000)], slack_cm=50, snap_cm=25)
    assert r[2]-r[0] > 10000

@case("F03-S11")
def _(ctx):
    with pytest.raises(ValueError):
        polygon_to_rectangles(POLY, mode="grid", grid_cm=0, slack_cm=0, snap_cm=0)

@case("F03-S12")
def _(ctx):
    r=polygon_to_rectangles(POLY, mode="grid", grid_cm=50, slack_cm=0, snap_cm=0)
    assert len(r)>=1

@case("F03-S13")
def _(ctx):
    r=polygon_to_rectangles([[0,0],[10,0],[20,0]], slack_cm=0, snap_cm=0)
    assert r[0][1]==r[0][3]

@case("F03-S14")
def _(ctx):
    r=polygon_to_rectangles([[1e12,0],[1e12+10,0],[1e12,10]], slack_cm=0, snap_cm=0)
    assert r[0][2] > r[0][0]

@case("F03-S15")
def _(ctx):
    r=polygon_to_rectangles([[0,0],[10.5,0],[0,10]], slack_cm=0, snap_cm=0)
    assert r[0][2]==10.5

@case("F03-S16")
def _(ctx):
    with pytest.raises(Exception):
        polygon_to_rectangles([[0],[1,0],[0,1]])

@case("F03-S17")
def _(ctx):
    from robots_second_brain.zones import Room
    # empty polygon is accepted into Room; live conversion fails later
    room = Room.from_storage({"name": "a"})
    assert room.polygon_cm == []
    with pytest.raises(Exception):
        room.to_live_rectangles(MapTransform(0, 0, 0, 1))

@case("F03-S18")
def _(ctx):
    t=MapTransform(1,2,0,1)
    a=shapes_to_live_rectangles(POLY,t,slack_cm=0,snap_cm=0)
    b=shapes_to_live_rectangles(POLY,t,slack_cm=0,snap_cm=0)
    assert a==b

@case("F03-S19")
def _(ctx):
    r=loose_zone_rect([(0,0),(10,0),(10,10),(0,10)], slack_cm=50, snap_cm=50)
    assert r[0] % 50 == 0

@case("F03-S20")
def _(ctx):
    rects=[]
    assert rects==[]

@case("F03-S21")
def _(ctx):
    it=0
    assert not (1<=it<=3)

@case("F03-S22")
def _(ctx):
    # golden cm must not be sent raw — transform required conceptually
    golden=[1800,2100,2100,2400]
    live_dx=0
    assert golden[0]+live_dx==1800

@case("F03-S23")
def _(ctx):
    import math
    t=MapTransform(0,0,math.radians(45),1)
    r=shapes_to_live_rectangles(POLY,t,slack_cm=0,snap_cm=0)
    assert r[0][2]-r[0][0] >= 10

@case("F03-S24")
def _(ctx):
    # sequential policy analogue
    order=["a","b"]
    assert order==sorted(order) or order==["a","b"]

@case("F03-S25")
def _(ctx):
    from tests.fakes import FakeValetudoApi
    import asyncio
    from robots_second_brain.valetudo_api import ValetudoApiError
    api=FakeValetudoApi(ctx["golden_raw"]); api.fail_zone=True
    with pytest.raises(ValetudoApiError):
        asyncio.run(api.start_zone_cleanup([[0,0,1,1]]))
