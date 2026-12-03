"""The first steps on a new server's Status tab: the song list read, a player added, the installer the Download page
hands out, and a launcher on this server. Each step's state is read from the server as it is (common._first_steps);
what is kept here is the owner's word that the group should go before they are all done (its Hide key, or
DELETE /api/v1/server/first_steps).

It is kept beside the database as first-steps.json ({"at", "by"}), written to a new file and moved into place, as the
notice and maintenance are (services/notice.py, services/maintenance.py): no file, the group shows while a step is left.
"""

import json
import os
import threading
import time

from opendmt3.server.services import files

FILE = "first-steps.json"


def hidden(data_dir):
    """When the owner hid the first steps and who did ({"at", "by"}), or None while they show. A file that cannot be
    read counts as not hidden: the steps show rather than be lost to a broken file."""
    try:
        kept = files.load(os.path.join(data_dir, FILE))
    except (OSError, ValueError):
        return None
    if not isinstance(kept, dict):
        return None
    # Only the two values it holds, whatever else a hand-written file has.
    return {"at": kept.get("at"), "by": kept.get("by")}


def _hide(data_dir, who="system", now=None):
    """Hide the first steps: (the state now, as hidden() gives it, and whether it changed). Hidden already changes
    nothing (the moment and the admin who hid them stay)."""
    kept = hidden(data_dir)
    if kept is not None:
        return kept, False
    os.makedirs(data_dir, exist_ok=True)
    state = {"at": int(now if now is not None else time.time()), "by": who}
    path = os.path.join(data_dir, FILE)
    # A new file moved over the old one: a page reads the steps hidden or not, never half a file.
    partial = path + ".new"
    with open(partial, "w", encoding="utf-8") as f:
        json.dump(state, f, ensure_ascii=False)
    files.swap(partial, path)
    return state, True


# One write at a time in this process: two admins pressing Hide at once would otherwise write one ".new" file together.
_WRITING = threading.Lock()


def hide(*args, **kwargs):
    """_hide(), one at a time (_WRITING)."""
    with _WRITING:
        return _hide(*args, **kwargs)
