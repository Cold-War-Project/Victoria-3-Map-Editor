"""Map coordinates shared by the editor.

provinces.png counts rows from the TOP of the map (y). The game's map files count height from the BOTTOM
(z, also called y in some files). Three conversions are in use, parameterized by the map's height `map_h`:

- game_z(y, map_h) = map_h - y: map pictures, locators, adjacencies.csv, spline anchors, canal models.
- picture_row(z, map_h) = clamp(floor(map_h - z), 0, map_h - 1): pixel row under a map picture/locator.
- node_row(z, map_h) = map_h - 1 - int(z): the pixel row of a node in common/travel_network/naval_network.txt
  and of a sea zone's spline hub.

Keep each place on the formula it uses: picture/spline coordinates and naval_network.txt nodes are not
interchangeable.
"""

import math


def game_z(y, map_h):
    """provinces.png row (from the top) <-> game height (from the bottom), for pictures and splines."""
    return map_h - y


def picture_row(z, map_h):
    """provinces.png pixel row (from the top) under a map picture or locator at game z."""
    if map_h <= 0:
        return 0
    return max(0, min(map_h - 1, math.floor(map_h - z)))


def node_row(z, map_h):
    """naval_network.txt node height (from the bottom) <-> provinces.png pixel row (from the top)."""
    return map_h - 1 - int(z)
