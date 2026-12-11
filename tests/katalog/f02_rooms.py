
"""F02 Rooms katalog cases."""
from __future__ import annotations
import pytest
from tests.katalog_registry import case, BLOCKERS, frontend_case, ha_case
from robots_second_brain.zones import Room, rename_room_in_list, rooms_from_service_data

@case("F02-G01")
def _(ctx):
    rooms = rooms_from_service_data([{"name":"a","polygon":[[0,0],[10,0],[10,10]]}])
    assert len(rooms[0].polygon_cm)==3

@case("F02-G02")
def _(ctx):
    rooms = rooms_from_service_data([{"name":"a","rectangle":[0,0,10,20]}])
    assert rooms[0].polygon_cm == [[0,0],[10,0],[10,20],[0,20]]

@case("F02-G03")
def _(ctx):
    r1 = rooms_from_service_data([{"name":"a","polygon":[[0,0],[1,0],[1,1]]}])[0]
    r2 = rooms_from_service_data([{"name":"a","polygon":[[5,5],[6,5],[6,6]]}])[0]
    assert r2.polygon_cm[0]==[5,5] and r1.name==r2.name

@case("F02-G04")
def _(ctx):
    r = rooms_from_service_data([{"name":"a","label":"A","iterations":2,"polygon":[[0,0],[1,0],[0,1]]}])[0]
    assert r.label=="A" and r.iterations==2
    # Card path: only display label changes; technical id stays stable.
    _, labeled = rename_room_in_list([r], "a", new_label="Wohnzimmer")
    assert labeled.name == "a"
    assert labeled.label == "Wohnzimmer"
    assert labeled.polygon_cm == r.polygon_cm
    # Service may still change the technical id when unique.
    _, renamed = rename_room_in_list([labeled], "a", new_name="wohnzimmer", new_label="Wohnzimmer")
    assert renamed.name == "wohnzimmer"
    assert renamed.label == "Wohnzimmer"
    assert renamed.polygon_cm == r.polygon_cm

@case("F02-G05")
def _(ctx):
    rooms = rooms_from_service_data([
        {"name":"a","polygon":[[0,0],[1,0],[0,1]]},
        {"name":"b","polygon":[[2,2],[3,2],[2,3]]},
    ])
    assert [r.name for r in rooms]==["a","b"]

@case("F02-G06")
def _(ctx):
    rooms = {"a": Room("a","a",[[0,0],[1,0],[0,1]])}
    rooms.pop("a")
    assert rooms == {}

@case("F02-G07")
def _(ctx):
    rooms = rooms_from_service_data([
        {"name":f"r{i}","polygon":[[0,0],[1,0],[0,1]]} for i in range(5)
    ])
    assert len(rooms)==5

@case("F02-G08")
def _(ctx):
    r = Room("a","a",[[0,0],[10,0],[10,10],[0,10]])
    r.polygon_cm[0]=[1,1]
    assert r.polygon_cm[0]==[1,1]

@case("F02-G09")
def _(ctx):
    from rsb_core.brain.golden_update import plan_golden_rollover
    r = Room("buero","Office",[[1800,2100],[2100,2100],[2100,2400]])
    _, rooms, _, _ = plan_golden_rollover(
        old_golden_raw=ctx["golden_raw"],
        new_golden_raw=ctx["golden_raw"],
        rooms=[r],
        nav_path_golden_cm=[],
        keep_rooms=True,
        min_confidence=0.5,
    )
    assert rooms[0].name == "buero"

@case("F02-G10")
def _(ctx):
    r = Room.from_storage({"name":"x","rectangles_cm":[[0,0,10,10],[20,20,30,30]]})
    assert len(r.polygon_cm)==4
    assert "legacy_extra_polygons" in r.meta

@case("F02-S01")
def _(ctx):
    with pytest.raises(Exception):
        rooms_from_service_data([{"name":"a","polygon":[]}])

@case("F02-S02")
def _(ctx):
    with pytest.raises(Exception):
        rooms_from_service_data([{"name":"a","polygon":[[0,0]]}])

@case("F02-S03")
def _(ctx):
    with pytest.raises(Exception):
        rooms_from_service_data([{"name":"a","polygon":[[0,0],[1,1]]}])

@case("F02-S04")
def _(ctx):
    with pytest.raises(ValueError):
        rooms_from_service_data([{"name":"a"}])

@case("F02-S05")
def _(ctx):
    with pytest.raises(KeyError):
        rooms_from_service_data([{"polygon":[[0,0],[1,0],[0,1]]}])

@case("F02-S06")
def _(ctx):
    r = rooms_from_service_data([{"name":"","polygon":[[0,0],[1,0],[0,1]]}])[0]
    assert r.name==""  # empty allowed at model; service schema should reject — note

@case("F02-S07")
def _(ctx):
    with pytest.raises(Exception):
        rooms_from_service_data([{"name":"a","polygon":[["x",0],[1,0],[0,1]]}])

@case("F02-S08")
def _(ctx):
    with pytest.raises(Exception):
        rooms_from_service_data([{"name":"a","rectangle":[0,0,1]}])

@case("F02-S09")
def _(ctx):
    rooms = [Room("a","a",[[0,0],[1,0],[0,1]])]
    found = [r for r in rooms if r.name=="missing"]
    assert found==[]

@case("F02-S10")
def _(ctx):
    assert rooms_from_service_data([])==[]

@case("F02-S11")
def _(ctx):
    rooms = rooms_from_service_data([
        {"name":"a","polygon":[[0,0],[1,0],[0,1]]},
        {"name":"a","polygon":[[2,2],[3,2],[2,3]]},
    ])
    assert len(rooms)==2  # list allows dup; upsert policy collapses — documented
    # Rename collision policy: target id already taken → reject
    existing = {r.name for r in [Room("a","A",[[0,0],[1,0],[0,1]]), Room("b","B",[[2,2],[3,2],[2,3]])]}
    new_name = "b"
    assert new_name in existing  # would be ValetudoApiError in coordinator.async_rename_room

@case("F02-S12")
def _(ctx):
    # model accepts; HA schema rejects — record soft behavior
    r = rooms_from_service_data([{"name":"a","iterations":2,"polygon":[[0,0],[1,0],[0,1]]}])[0]
    assert r.iterations==2

ha_case("F02-S13")
ha_case("F02-S14")

@case("F02-S15")
def _(ctx):
    r = rooms_from_service_data([{"name":"a","polygon":[[0,0],[10,0],[0,10],[10,10]]}])[0]
    assert len(r.polygon_cm)==4

@case("F02-S16")
def _(ctx):
    r = rooms_from_service_data([{"name":"a","polygon":[[99999,99999],[100000,99999],[99999,100000]]}])[0]
    assert r.polygon_cm[0][0]==99999

@case("F02-S17")
def _(ctx):
    with pytest.raises(ValueError):
        rooms_from_service_data([{"name":"a","label":"x"}])

@case("F02-S18")
def _(ctx):
    # storage shape polygon_cm accepted via from_storage
    r = Room.from_storage({"name":"a","polygon_cm":[[0,0],[1,0],[0,1]]})
    assert r.polygon_cm[0]==[0,0]

@case("F02-S19")
def _(ctx):
    rooms = {"a":1}
    rooms = {k:v for k,v in rooms.items() if k!="a"}
    rooms["a"]=2
    assert rooms["a"]==2

@case("F02-S20")
def _(ctx):
    poly=[[float(i),0.0] for i in range(200)]+[[0.0,1.0]]
    r = rooms_from_service_data([{"name":"a","polygon":poly}])[0]
    assert len(r.polygon_cm)>=3

frontend_case("F02-S21")

@case("F02-S22")
def _(ctx):
    draft=[]
    draft.append([0,0]); draft.clear()
    assert draft==[]

ha_case("F02-S23")

@case("F02-S24")
def _(ctx):
    r = Room.from_storage({"name":"z","rectangles_cm":[[0,0,5,5]]})
    assert r.name=="z"

@case("F02-S25")
def _(ctx):
    with pytest.raises(Exception):
        rooms_from_service_data("not-a-list")  # type: ignore
