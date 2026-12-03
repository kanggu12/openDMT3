"""CLUB's DJ sets: the table the game lists them from (DiscSetInfo.csv in its script files).

A row a set: its number (what the game sends a CLUB session's result with), its internal name (its pictures are named
with it), whether it is hidden, its place on the select screen, how many stages it has, its title, and whether its songs
are drawn at random. The columns are read by their place, as the game reads them; the header is in Korean (code page 949).
"""

PATH = "Resource\\Script\\ClubDiscSetInfo\\DiscSetInfo.csv"
# The archives' family the table is in, and where a set's picture is, by its internal name (16 by 9, as the select screen
# shows it) with its own family.
FAMILY = "Script"
PICTURE_FAMILY = "ClubDiscSelect"
PICTURE_PATH = "Resource\\ClubDiscSelect\\scn\\%s.png"


def parse(raw):
    """The table's rows in the select screen's order: {"number", "name", "title", "stages"} each. ValueError for bytes
    that are not the game's table."""
    rows = [line.split(",") for line in raw.decode("cp949").splitlines() if line.strip()]
    if not rows or len(rows[0]) < 6:
        raise ValueError("not the game's table of DJ sets")
    found = []
    for row in rows[1:]:
        if len(row) < 6 or not row[0].strip().isdigit():
            continue
        number, name, _hidden, order, stages, title = (cell.strip() for cell in row[:6])
        found.append((int(order), {"number": int(number), "name": name, "title": title or name, "stages": int(stages)}))
    return [entry for _order, entry in sorted(found, key=lambda item: item[0])]
