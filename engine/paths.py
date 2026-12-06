"""Small helpers for file paths."""

import os


def norm(path):
    """A path in one spelling (absolute, case folded on Windows), for comparing and as a dict key."""
    return os.path.normcase(os.path.abspath(path))
