"""The spline network reader/writer gives back the game's file byte for byte."""

import os

import pytest

from tests import paths

pytestmark = pytest.mark.sandbox


def test_splnet_round_trip_game():
    from engine.splnet import Splnet

    path = os.path.join(paths.game(), "gfx", "map", "spline_network", "spline_network.splnet")
    if not os.path.isfile(path):
        pytest.skip("game file missing")
    data = open(path, "rb").read()
    assert Splnet(data).dump() == data


def test_splnet_round_trip_sandbox():
    from engine.splnet import Splnet

    path = os.path.join(paths.sandbox(), "gfx", "map", "spline_network", "spline_network.splnet")
    if not os.path.isfile(path):
        pytest.skip("sandbox has no own copy")
    data = open(path, "rb").read()
    assert Splnet(data).dump() == data
