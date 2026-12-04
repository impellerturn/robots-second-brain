"""Legacy 50 cm sampler stays; mission zone privacy is covered under tests/ha."""

from robots_second_brain.shapes import sample_polygon_zones


def test_office_polygon_is_a_50cm_grid():
    poly = [[1800, 2100], [2100, 2100], [2100, 2400], [1800, 2400]]
    zones = sample_polygon_zones(poly)
    assert len(zones) == 36
    assert zones[0] == [1800, 2100, 1850, 2150]
    assert all(z[2] - z[0] == 50 and z[3] - z[1] == 50 for z in zones)


def test_l_shape_does_not_fill_the_missing_corner():
    ell = [[0, 0], [100, 0], [100, 50], [50, 50], [50, 100], [0, 100]]
    zones = sample_polygon_zones(ell)
    assert [50, 50, 100, 100] not in zones
    assert len(zones) == 3


def test_tiny_polygon_still_yields_one_cell():
    zones = sample_polygon_zones([[0, 0], [10, 0], [10, 10], [0, 10]])
    assert zones == [[0, 0, 50, 50]]
