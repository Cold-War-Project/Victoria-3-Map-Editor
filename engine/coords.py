"""Map coordinates shared by the editor.

provinces.png counts rows from the TOP of the map (y). The game's map files count height from the BOTTOM
(z, also called y in some files). Two conversions are in use, on purpose:

- game_z(y) = MAP_H - y: map pictures, locators, adjacencies.csv, spline anchors, canal models.
- node_row(z) = MAP_H - 1 - z: the pixel row of a node in common/travel_network/naval_network.txt and of
  a sea zone's spline hub. Checked on the game's file: 10,781 of 11,010 naval nodes land on sea this way,
  9,897 with MAP_H - z; the points on the water's edge fell on land with the other formula and the game
  threw them out (see lane_ops.py).

Both are their own inverse (y = MAP_H - z, z = MAP_H - 1 - row), so the same helper converts both ways.
Keep each place on the formula it uses now: they are not interchangeable.
"""

MAP_H = 3616  # height of provinces.png in pixels (1.15.3)


def game_z(y):
    """provinces.png row (from the top) <-> game height (from the bottom), for pictures and splines."""
    return MAP_H - y


def node_row(z):
    """naval_network.txt node height (from the bottom) <-> provinces.png pixel row (from the top)."""
    return MAP_H - 1 - z
