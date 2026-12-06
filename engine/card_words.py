"""Words the in-game test cards share (test_card.py and each feature's card steps)."""

KIND_WORD = {"city": "town", "port": "port", "farm": "farm", "mine": "mine", "wood": "logging camp"}


def building_name(key):
    """building_wheat_farm -> Wheat Farm (close enough to the game's own name to find it)."""
    k = str(key)
    return (k[9:] if k.startswith("building_") else k).replace("_", " ").title()
