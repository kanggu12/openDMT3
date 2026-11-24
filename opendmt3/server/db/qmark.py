"""The statements' `?` placeholders as each server backend's driver takes them, without touching a literal.

Every statement of the server is written once, for SQLite, with `?` for each value (sqlite3's own form). PostgreSQL's
driver (pg8000) is given `$1, $2, ...`, PostgreSQL's own numbered form; MySQL's and MariaDB's (PyMySQL) `%s`, and since
PyMySQL puts the values in with Python's `%` over the whole text, every `%` already in it doubled (`%%`), inside quotes
too. A `?` or a `%` inside a string, a quoted name or a comment is text, never a value: the text is read piece by piece
(`pieces`), and only what is outside them changes.

SQLite's index hints (`INDEXED BY name`, `NOT INDEXED`), which tell SQLite which index to walk and which the servers
have no form of, are taken out of the text for the servers, outside quotes alone too.

Each text is converted once and kept (`convert`): a server's statements are a few hundred texts, run again and again.
"""

import functools
import re

# The dialects whose drivers take another form: PostgreSQL's numbered placeholders, MySQL's and MariaDB's `%s`.
NUMBERED = "postgresql"
FORMAT = ("mysql", "mariadb")
# The hints SQLite alone reads: `INDEXED BY plays_by_chart` (walk that index) and `NOT INDEXED` (walk none), each with
# the space before it, so the text around them stays as it was ("FROM plays AS q INDEXED BY x WHERE" becomes
# "FROM plays AS q WHERE").
HINT = re.compile(r"\s+(?:INDEXED\s+BY\s+[A-Za-z_][A-Za-z0-9_]*|NOT\s+INDEXED)\b", re.IGNORECASE)


class Unreadable(ValueError):
    """A statement whose text this reader cannot be sure of (a quote left open, a form of literal it does not read):
    refused, never converted by a guess."""


def pieces(sql, dialect):
    """The statement as (kind, text) pieces in order: "code" (where placeholders and hints are), "string" ('...'),
    "name" ("..." on PostgreSQL, `...` on MySQL/MariaDB), "comment" (-- to the line's end, /* ... */, and MySQL's #).

    On MySQL and MariaDB a backslash inside quotes takes the next character as it is (their default escapes), and
    "..." is a string there, not a name; on PostgreSQL a backslash is text (standard strings, its default). Forms the
    server's statements never use and a guess could misread are refused: PostgreSQL's E'...' and $tag$...$tag$
    strings."""
    mysqlish = dialect in FORMAT
    out = []
    code = []
    i, n = 0, len(sql)
    while i < n:
        c = sql[i]
        if c in "'\"`":
            if c == "`" and not mysqlish:
                # PostgreSQL has no backticks: as code (its parser would refuse them anyway).
                code.append(c)
                i += 1
                continue
            if c == "'" and not mysqlish and code and code[-1] in "Ee" and (len(code) < 2 or not
                                                                            (code[-2].isalnum() or code[-2] == "_")):
                # E'...' (PostgreSQL's escape string): a backslash escapes there; not a form these statements use.
                raise Unreadable("an E'...' string: write the text another way")
            if code:
                out.append(("code", "".join(code)))
                code = []
            j = i + 1
            while True:
                if j >= n:
                    raise Unreadable("a quote left open: %r" % sql[i:i + 40])
                if mysqlish and sql[j] == "\\" and c != "`":
                    # MySQL's backslash escape: the next character is part of the string, a quote too.
                    j += 2
                    continue
                if sql[j] == c:
                    if j + 1 < n and sql[j + 1] == c:
                        # A doubled quote is one quote inside (SQL's own escape).
                        j += 2
                        continue
                    break
                j += 1
            kind = "string" if c == "'" or (c == '"' and mysqlish) else "name"
            out.append((kind, sql[i:j + 1]))
            i = j + 1
            continue
        if c == "-" and sql.startswith("--", i):
            if code:
                out.append(("code", "".join(code)))
                code = []
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(("comment", sql[i:j]))
            i = j
            continue
        if c == "#" and mysqlish:
            if code:
                out.append(("code", "".join(code)))
                code = []
            j = sql.find("\n", i)
            j = n if j < 0 else j
            out.append(("comment", sql[i:j]))
            i = j
            continue
        if c == "/" and sql.startswith("/*", i):
            if code:
                out.append(("code", "".join(code)))
                code = []
            j = sql.find("*/", i + 2)
            if j < 0:
                raise Unreadable("a comment left open")
            out.append(("comment", sql[i:j + 2]))
            i = j + 2
            continue
        if c == "$" and not mysqlish and re.match(r"\$[A-Za-z_]*\$", sql[i:]) and not (code and (
                code[-1].isalnum() or code[-1] == "_")):
            # $$...$$ or $tag$...$tag$ (PostgreSQL's dollar quotes): not a form these statements use.
            raise Unreadable("a dollar-quoted string: write the text another way")
        code.append(c)
        i += 1
    if code:
        out.append(("code", "".join(code)))
    return out


@functools.lru_cache(maxsize=4096)
def convert(sql, dialect, with_values=True):
    """The statement `sql` (written for SQLite, `?` placeholders) as `dialect`'s driver takes it: (text, how many
    placeholders). SQLite's own is the text as it is. with_values: whether values go with it (PyMySQL leaves a text
    alone when none do, so its `%`s are doubled only when they will be read as Python's)."""
    if dialect == "sqlite":
        return sql, sql.count("?")
    out = []
    count = 0
    for kind, text in pieces(sql, dialect):
        if kind == "code":
            # The hints first (they hold no placeholder), then each `?` and, for PyMySQL, each `%`.
            text = HINT.sub("", text)
            if dialect == NUMBERED:
                parts = text.split("?")
                rebuilt = [parts[0]]
                for part in parts[1:]:
                    count += 1
                    rebuilt.append("$%d" % count)
                    rebuilt.append(part)
                text = "".join(rebuilt)
            else:
                if with_values:
                    text = text.replace("%", "%%")
                parts = text.split("?")
                count += len(parts) - 1
                text = "%s".join(parts)
        elif dialect in FORMAT and with_values:
            # Inside quotes and comments the text stays, but PyMySQL's `%` reads all of it: a `%` there is doubled.
            text = text.replace("%", "%%")
        out.append(text)
    return "".join(out), count
