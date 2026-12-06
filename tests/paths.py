"""Where the tests find the game and the sandbox, and which module settings they redirect.

Kept in one file so a code move only needs changing here.
"""

import hashlib
import os

SANDBOX_NAME = "CWP Map Sandbox"


def game():
    from engine.project import DEFAULT_GAME

    return os.environ.get("VIC3MAP_GAME") or DEFAULT_GAME


def sandbox():
    from engine.project import DEFAULT_MOD_FOLDER

    return os.environ.get("VIC3MAP_SANDBOX") or os.path.join(DEFAULT_MOD_FOLDER, SANDBOX_NAME)


def write_targets(tmp_root, naming_file):
    """(module attribute, temporary value) for every place the editor writes files to."""

    def d(name):
        p = os.path.join(str(tmp_root), name)
        os.makedirs(p, exist_ok=True)
        return p

    return [
        ("engine.settings.BACKUPS", d("backups")),
        ("engine.settings.CARDS", d("Test cards")),
        ("engine.settings.RENDERS", d("Renders")),
        ("engine.settings.UNSAVED", d("Unsaved edits")),
        ("engine.settings.FILE", naming_file),
    ]


def tree_stamp(folder):
    """{relative path: (size, mtime)} of every file under folder."""
    out = {}
    for root, _dirs, files in os.walk(folder):
        for f in files:
            p = os.path.join(root, f)
            st = os.stat(p)
            out[os.path.relpath(p, folder)] = (st.st_size, st.st_mtime_ns)
    return out


def fingerprint(folders):
    """One hash for the names, sizes and times of all files in these folders."""
    h = hashlib.sha1()
    for folder in folders:
        if not os.path.isdir(folder):
            h.update(f"missing:{os.path.basename(folder)}".encode())
            continue
        for rel, (size, mt) in sorted(tree_stamp(folder).items()):
            h.update(f"{rel}|{size}|{mt}\n".encode("utf-8"))
    return h.hexdigest()


def generated_folder():
    """The game's own generated map-object positions (read by the 'pictures' edit)."""
    return os.path.join(os.path.dirname(sandbox().rstrip(r"\/")), "..", "generated")
