"""A row of a server backend's answer as sqlite3.Row gives SQLite's: read by position and by column name.

The server's code reads rows every way sqlite3.Row allows: `row["dj_name"]`, `row[0]`, `row.keys()`, `dict(row)`,
`tuple(row)`, unpacking, `len(row)`. `Row` is a tuple (so the position, the unpacking and the slices are a tuple's own)
whose class knows its columns' names: one small class for each set of names (a statement's answer has the same names
every time it runs), kept, so a row costs what a tuple costs.

The values come as SQLite's would: the drivers' own types for what SQLite never gives are turned into SQLite's at the
driver (postgresql.py, mysql.py: a whole-number decimal, which MySQL's SUM and PostgreSQL's SUM of a bigint give, as an
int; PostgreSQL's true and false as 1 and 0), so nothing here looks at a value.
"""

import threading

# The classes made so far, by their columns' names; at most MOST of them (a server's statements have a few hundred
# answers' shapes), forgotten all at once past it (one is made again at its next answer).
MOST = 2048
_classes = {}
_lock = threading.Lock()


class Names:
    """The column names of one answer's shape, each with its position: sqlite3.Row matches a name in any letter case,
    and so does this (the exact name first)."""

    __slots__ = ("names", "index", "folded")

    def __init__(self, names):
        # In the answer's order, as the cursor's description gives them.
        self.names = tuple(names)
        # The first column of each name wins, as sqlite3.Row's look-up does (a join's second "id" is read by position).
        self.index = {}
        self.folded = {}
        for position, name in enumerate(self.names):
            self.index.setdefault(name, position)
            self.folded.setdefault(name.lower(), position)

    def position(self, key):
        """The position of column `key` (its exact name, else in another letter case); IndexError as sqlite3.Row's."""
        found = self.index.get(key)
        if found is None:
            found = self.folded.get(key.lower())
        if found is None:
            raise IndexError("No item with that key")
        return found


class Row(tuple):
    """One row: a tuple of its values; its class's `_names` (a Names) knows the columns, `_index` their exact names'
    positions."""

    __slots__ = ()
    _names = Names(())
    _index = {}

    def __getitem__(self, key, _item=tuple.__getitem__):
        # Read for every value a page or a file shows (8 % of the interpreter's time under the crowd on PostgreSQL,
        # measured): the exact name's position looked up at once, the method call of Names.position only for a name
        # in another letter case.
        kind = key.__class__
        if kind is str:
            found = self._index.get(key)
            return _item(self, found if found is not None else self._names.position(key))
        if kind is int or not isinstance(key, str):
            # By position or slice, as a tuple.
            return _item(self, key)
        # A name of a str's subclass.
        return _item(self, self._names.position(key))

    def keys(self):
        """The columns' names in order, as sqlite3.Row.keys() gives them (dict(row) reads them)."""
        return list(self._names.names)


def kind(names):
    """The Row class of answers whose columns are `names` (a tuple): made once, then the same one."""
    cls = _classes.get(names)
    if cls is None:
        with _lock:
            cls = _classes.get(names)
            if cls is None:
                if len(_classes) >= MOST:
                    # Past the bound (a program making statements of ever new names): start the table again.
                    _classes.clear()
                shape = Names(names)
                cls = _classes[names] = type("Row", (Row,), {"__slots__": (), "_names": shape, "_index": shape.index})
    return cls
