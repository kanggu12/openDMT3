"""A server database's first start, case by case, on one clean server (tests/e2e/db/init.sh starts each version): the
server's own start (`python -m opendmt3.server --database URL`) on a database the case prepares, and how it ended:
running (its site answered; then what the case checks: other programs' tables kept, Korean and 4-byte characters
back as they went in, a moment back as it went in), or refused in one plain line with the next step, never a
traceback. A refusal that gives a command is followed: the command run as the server's admin, the server started
again, running.

  python tests/e2e/db/init.py KIND ADMIN_URL OUT.json [full]
      KIND postgresql, mysql or mariadb; ADMIN_URL the server's admin (a superuser), its host and port the cases';
      full: the kill sweep at every statement of a first start (else at the first 16, three between and the last 8)

Cases: empty (a database of its own, the account its owner), others (a database holding another program's tables),
missing (no such database, the account may make one), odd_name (the same, its name in capitals with a hyphen),
missing_refused (no such database, the account may not make one), no_connect (PostgreSQL: the account without the
database's CONNECT), no_create (the account may not make tables there), charset (MySQL and MariaDB: the server's and
the database's defaults latin1; PostgreSQL: a database in LATIN1), collation (MySQL and MariaDB: utf8mb4 in a
case-blind collation; PostgreSQL: UTF8 in a language's collation), timezone (the server's time zone UTC+9), killed
(the server's first start killed halfway, then started again, then a third time), sweep (a first start killed after
each statement in turn, then made again: each ends as one made in one go). A server older than the oldest taken has
one case: too_old.
"""

import json
import os
import re
import signal
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request

# The repository's tree first (the tests' container runs from it, read only).
sys.path.insert(0, os.getcwd())

from opendmt3.server.db import config as dbconfig  # noqa: E402

# A made-up password for every account a case makes (the server's live only as long as the run).
PASSWORD = "made-up-init-1"
# What must come back as it went in: Korean, and two characters outside the 16-bit plane (4 bytes each in UTF-8).
WORDS = "가나다 🎵 𝄞"
# A Korean DJ name (the accounts' own path: its folded key beside it).
KOREAN_DJ = "디제이"
# A moment kept as the program keeps them (seconds since 1970, an integer): read back the same whatever the zone.
MOMENT = 1700000000
# How long a start may take to answer (its site's /health) before it counts as hung.
START_SECONDS = 90


def free_port():
    """A port free on this container for one start's listener."""
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Admin:
    """The server's admin connection (autocommit), for each case's preparing, its commands and its checks."""

    def __init__(self, url):
        self.config = dbconfig.parse(url)
        self.kind = self.config.kind

    def run(self, *statements, database=None):
        """Each statement in turn as the admin, in `database` (PostgreSQL's: else the admin's own); the last one's
        rows."""
        c = self.config
        if self.kind == "postgresql":
            import pg8000.dbapi
            raw = pg8000.dbapi.connect(user=c.user, password=c.password, host=c.host, port=c.port,
                                       database=database or c.name or "postgres")
            # Autocommit: CREATE DATABASE runs outside a transaction.
            raw.autocommit = True
        else:
            import pymysql
            raw = pymysql.connect(host=c.host, port=c.port, user=c.user, password=c.password or "", database=database,
                                  autocommit=True, charset="utf8mb4")
        out = None
        try:
            cursor = raw.cursor()
            for statement in statements:
                cursor.execute(statement)
                # Only a statement with rows answers them.
                out = cursor.fetchall() if cursor.description else None
        finally:
            raw.close()
        return out

    def quoted(self, name):
        """A database's name as an identifier in the server's own words."""
        if self.kind == "postgresql":
            return '"%s"' % name.replace('"', '""')
        return "`%s`" % name.replace("`", "``")

    def url(self, user, name):
        """The address the server's start is given: the account and the database, no password (the environment's)."""
        return "%s://%s@%s:%d/%s" % (self.kind, user, self.config.host, self.config.port, name)

    def user(self, name, createdb=False):
        """An account of the case's own (each case's name its own on a server made for the run; PostgreSQL's
        CREATEDB when the case says)."""
        if self.kind == "postgresql":
            self.run("CREATE ROLE %s LOGIN PASSWORD '%s'%s" % (name, PASSWORD, " CREATEDB" if createdb else ""))
        else:
            self.run("CREATE USER '%s'@'%%' IDENTIFIED BY '%s'" % (name, PASSWORD))

    def drop(self, name):
        """The database gone (any session on it ended first, on PostgreSQL)."""
        if self.kind == "postgresql":
            self.run("SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = '%s'"
                     " AND pid <> pg_backend_pid()" % name, "DROP DATABASE IF EXISTS %s" % self.quoted(name))
        else:
            self.run("DROP DATABASE IF EXISTS %s" % self.quoted(name))

    def database(self, name, owner=None, extra=""):
        """The database made anew (its owner on PostgreSQL; extra: its encoding, its collation)."""
        self.drop(name)
        self.run("CREATE DATABASE %s%s%s" % (self.quoted(name), " OWNER %s" % owner if owner else "", extra))

    def grant_all(self, user, name):
        """MySQL's and MariaDB's every right on the database (PostgreSQL's owner has them)."""
        if self.kind != "postgresql":
            self.run("GRANT ALL PRIVILEGES ON %s.* TO '%s'@'%%'" % (self.quoted(name), user))

    def follow(self, said):
        """The command a refusal gave (its line's words after "as the server's admin...: "), run as the admin: in the
        database the words name ("in the database X"), else the admin's own. The database's name it makes, if any."""
        found = re.search(r"as the server's admin(?:, in the database ([^:\s]+))?(?:, [^:]*)?: (.+)$", said)
        if not found:
            raise AssertionError("no command in: %s" % said)
        where, command = found.group(1), found.group(2)
        # The command's statements, each its own (none of ours holds a ; inside quotes).
        statements = [s.strip() for s in command.split(";") if s.strip()]
        self.run(*statements, database=where if self.kind == "postgresql" else None)
        made = re.match(r"CREATE DATABASE (?:IF NOT EXISTS )?[`\"]?([^`\"\s]+)", statements[0])
        return made.group(1) if made else None


def start(url, data, kill_at=None):
    """The server's own start on `url` (its password in the environment, as a deployment gives it): ("running",
    output) once its site answers (then stopped as Ctrl+C stops it), ("ended", output) when it ends first, ("hung",
    output) past START_SECONDS. kill_at: the start killed (SIGKILL, as a crash or a pulled plug) after that many of
    its statements on the database."""
    port, web, admin, ops = free_port(), free_port(), free_port(), free_port()
    env = dict(os.environ, OPENDMT3_DB_PASSWORD=PASSWORD)
    server = ["--data", data, "--host", "127.0.0.1", "--port", str(port), "--web-port", str(web), "--admin-port",
              str(admin), "--ops-port", str(ops), "--database", url]
    if kill_at is None:
        command = [sys.executable, "-m", "opendmt3.server"] + server
    else:
        # The same start through this file, which counts its statements and kills it at the count.
        command = [sys.executable, "tests/e2e/db/init.py", "--serve-killed", str(kill_at)] + server
    log_path = os.path.join(data, "start.log")
    with open(log_path, "w") as log:
        process = subprocess.Popen(command, stdout=log, stderr=subprocess.STDOUT, env=env, cwd=os.getcwd())
        started = time.monotonic()
        state = "hung"
        try:
            while time.monotonic() - started < START_SECONDS:
                if process.poll() is not None:
                    state = "ended"
                    break
                try:
                    # Its site answers: it is running.
                    urllib.request.urlopen("http://127.0.0.1:%d/health" % web, timeout=1).read()
                    state = "running"
                    break
                except OSError:
                    pass
                time.sleep(0.25)
        finally:
            if process.poll() is None:
                # Stopped by its own number as Ctrl+C stops it, killed if it does not end in 20 s.
                process.send_signal(signal.SIGINT)
                try:
                    process.wait(20)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
    with open(log_path, errors="replace") as f:
        return state, f.read()


def opened(url, kill_at=0):
    """A first start's database work alone (db.open_database, the server's own call) in a process of its own: its
    exit code and output. kill_at: killed (SIGKILL) after that many statements; 0 runs it whole and prints the count."""
    env = dict(os.environ, OPENDMT3_DB_PASSWORD=PASSWORD)
    done = subprocess.run([sys.executable, "tests/e2e/db/init.py", "--open", str(kill_at), url], env=env,
                          cwd=os.getcwd(), capture_output=True, text=True, timeout=300)
    return done.returncode, done.stdout + done.stderr


def first_line(said, state="ended"):
    """The line a refusal gives (refused: ...), else the output's last line; none for a start that runs (its log's
    last line says nothing of the case)."""
    if state == "running":
        return ""
    lines = [line for line in said.splitlines() if line.strip()]
    for line in lines:
        if line.startswith("refused:"):
            return line
    return lines[-1] if lines else ""


def round_trip(url):
    """A Korean DJ name made through the accounts' own path, text with 4-byte characters and a moment kept and read
    back, on the database the start made ready: whether each came back as it went in."""
    from opendmt3.server import db
    from opendmt3.server.services import accounts
    database = db.open_database(dbconfig.parse(url, password=PASSWORD), made_by="init")
    connection = database.connect("site")
    try:
        store = accounts.Accounts(connection)
        if store.by_login("KOREA") is None:
            store.create("KOREA", "pass1234", KOREAN_DJ)
        dj = store.by_login("KOREA")["dj_name"]
        connection.execute("DELETE FROM server_state WHERE name = 'init-probe'")
        connection.execute("INSERT INTO server_state (name, value, note, at, who) VALUES (?, ?, ?, ?, ?)",
                           ("init-probe", 7, WORDS, MOMENT, "init"))
        note, at = connection.execute("SELECT note, at FROM server_state WHERE name = 'init-probe'").fetchone()
    finally:
        connection.close()
        database.close()
    return {"dj": dj == KOREAN_DJ, "words": note == WORDS, "moment": at == MOMENT}


def inspect(url):
    """What a database holds of openDMT3's, read without starting anything: its tables as the layer reads them back
    (columns, keys, indexes by name, foreign keys), what differs from SQLite's tables of this version (none when they
    are the same), the layer's record (opendmt3_meta: name and value; its times and texts left out) and whether the
    layer's other table is there."""
    from opendmt3.server import db
    from opendmt3.server.db import baseline, servers
    config = dbconfig.parse(url, password=PASSWORD)
    database = servers.Database(config, db.dialect_for(config.kind))
    try:
        with database.connect("game") as connection:
            shape = baseline.read_server(connection, "postgresql" if config.kind == "postgresql" else "mysql")
            for entry in shape.values():
                # By name: the catalog lists a table's indexes in the order it keeps them, which a first start made
                # again after a cut (its rows rolled back) changes; the same indexes all the same.
                entry["indexes"] = sorted(entry["indexes"], key=lambda index: index[0])
            # MariaDB before 10.8 keeps an index column's DESC ascending: the same index, read backwards.
            keeps = True
            if config.kind != "postgresql":
                from opendmt3.server.db import mysql
                flavor, number, _, _ = connection.dialect.server(connection)
                keeps = mysql.keeps_descending(flavor, number)
            differences = baseline.compare([db.statements(step) for step in db.STEPS], db.VERSION,
                                           config.kind, shape, descending=keeps)
            meta = dict(connection.execute("SELECT name, value FROM %s" % baseline.META).fetchall())
            if config.kind == "postgresql":
                marks = connection.execute("SELECT to_regclass(?)", (baseline.MARKS,)).fetchone()[0] is not None
            else:
                marks = connection.execute("SELECT COUNT(*) FROM information_schema.tables WHERE table_schema ="
                                           " DATABASE() AND table_name = ?", (baseline.MARKS,)).fetchone()[0] == 1
    finally:
        database.close()
    return {"shape": shape, "differences": differences, "meta": meta, "marks": marks}


def tables(admin, name):
    """The tables a database holds (every program's), as the admin sees them."""
    if admin.kind == "postgresql":
        rows = admin.run("SELECT tablename FROM pg_tables WHERE schemaname = 'public'", database=name)
    else:
        rows = admin.run("SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = '%s'" % name)
    return sorted(r[0] for r in rows)


def case(name, work):
    """One case's row: what work() found, its name, and whether any start's output held a traceback."""
    data = tempfile.mkdtemp(prefix="opendmt3-init-")
    try:
        found = work(data)
    except Exception as e:  # noqa: BLE001 - the case's own failure, said in its row
        found = {"state": "error", "said": "%s: %s" % (type(e).__name__, e)}
    found["case"] = name
    found.setdefault("traceback", "Traceback (most recent call last)" in found.get("output", ""))
    found.pop("output", None)
    print(json.dumps(found, ensure_ascii=False), flush=True)
    return found


def run(kind, admin_url, full=False):
    admin = Admin(admin_url)
    results = []

    def simple(name, user, dbname, prepare=None, check=None, createdb=False, make=True, extra="", owner=True,
               follow=False):
        """A case on one database: the account made, the database made (or gone), prepare(user, dbname), the start;
        check(url, dbname) when it runs. follow: a refusal's command run as the admin, then the start again (on the
        database the command made, if it made one), which must run."""
        def work(data):
            admin.user(user, createdb=createdb)
            if make:
                admin.database(dbname, owner=user if owner and kind == "postgresql" else None, extra=extra)
                if owner:
                    admin.grant_all(user, dbname)
            else:
                admin.drop(dbname)
            if prepare:
                prepare(user, dbname)
            url = admin.url(user, dbname)
            state, said = start(url, data)
            out = {"state": state, "said": first_line(said, state), "output": said}
            if state == "running" and check:
                out.update(check(url, dbname))
            # As a person would: the command the line gave run as the admin, then the start again (on the database the
            # command made, if it made one), until it runs; a refusal at a time, three at most.
            commands, now, line = [], url, out["said"]
            while follow and state == "ended" and len(commands) < 3 and "as the server's admin" in line:
                made = admin.follow(line)
                commands.append(line.rsplit(": ", 1)[-1])
                now = admin.url(user, made) if made and made != dbname else now
                state, said_again = start(now, tempfile.mkdtemp(prefix="opendmt3-init-"))
                line = first_line(said_again)
                out["output"] += said_again
            if commands:
                out["commands"] = commands
                out["after_commands"] = state if state != "ended" else "ended: " + line
                if state == "running":
                    out.update(round_trip(now))
            return out
        results.append(case(name, work))

    def holds_others(user, dbname):
        # Another program's two tables and a row, the case's account their owner (it may change them, as its own).
        if kind == "postgresql":
            admin.run("CREATE TABLE wp_posts (id INTEGER PRIMARY KEY, title TEXT)",
                      "CREATE TABLE users (id INTEGER PRIMARY KEY, name TEXT)",
                      "INSERT INTO wp_posts VALUES (1, 'kept')", "ALTER TABLE wp_posts OWNER TO %s" % user,
                      "ALTER TABLE users OWNER TO %s" % user, database=dbname)
        else:
            admin.run("CREATE TABLE %s.wp_posts (id INT PRIMARY KEY, title TEXT)" % dbname,
                      "CREATE TABLE %s.users (id INT PRIMARY KEY, name TEXT)" % dbname,
                      "INSERT INTO %s.wp_posts VALUES (1, 'kept')" % dbname)

    def others_kept(url, dbname):
        # The other program's tables and row as they were, openDMT3's beside them, then the round trip.
        there = tables(admin, dbname)
        kept = admin.run("SELECT title FROM %swp_posts" % ("" if kind == "postgresql" else dbname + "."),
                         database=dbname if kind == "postgresql" else None)
        found = {"others_kept": "wp_posts" in there and "users" in there and kept[0][0] == "kept",
                 "ours": "accounts" in there}
        found.update(round_trip(url))
        return found

    def trip(url, dbname):
        return round_trip(url)

    def made_utf8(url, dbname):
        # A database the start made: in UTF-8 (PostgreSQL's encoding; MySQL's and MariaDB's utf8mb4), then the trip.
        if kind == "postgresql":
            encoding = admin.run("SELECT pg_encoding_to_char(encoding) FROM pg_database WHERE datname = '%s'"
                                 % dbname)[0][0]
        else:
            encoding = admin.run("SELECT DEFAULT_CHARACTER_SET_NAME FROM information_schema.SCHEMATA WHERE"
                                 " SCHEMA_NAME = '%s'" % dbname)[0][0]
        found = {"encoding": encoding}
        found.update(round_trip(url))
        return found

    # The first case tells a server too old for the rest: its one row.
    simple("empty", "u_empty", "odt3_empty", check=trip)
    if results[-1]["state"] == "ended" and "older than" in results[-1]["said"]:
        results[-1]["case"] = "too_old"
        return results
    simple("others", "u_others", "odt3_others", prepare=holds_others, check=others_kept)

    def may_make(user, dbname):
        # MySQL's and MariaDB's right to make that database: every right on its name, before it is there.
        admin.run("GRANT ALL PRIVILEGES ON %s.* TO '%s'@'%%'" % (admin.quoted(dbname), user))
    if kind == "postgresql":
        simple("missing", "u_mk", "odt3_missing", createdb=True, make=False, check=made_utf8)
        simple("odd_name", "u_odd", "DMT3-Test", createdb=True, make=False, check=made_utf8)
    else:
        simple("missing", "u_mk", "odt3_missing", make=False, prepare=may_make, check=made_utf8)
        simple("odd_name", "u_odd", "DMT3-Test", make=False, prepare=may_make, check=made_utf8)
    simple("missing_refused", "u_nomk", "odt3_missing_no", make=False, follow=True)
    if kind == "postgresql":
        def no_connect(user, dbname):
            # The database's CONNECT taken from every account (an admin's hardening).
            admin.run("REVOKE CONNECT ON DATABASE %s FROM PUBLIC" % dbname)
        simple("no_connect", "u_noc", "odt3_noc", prepare=no_connect, owner=False, follow=True)

    def no_rights(user, dbname):
        if kind == "postgresql":
            # The admin's database; the account may connect, not make tables (PostgreSQL 15's own way; an older one's
            # admin takes the schema's CREATE back from every account).
            admin.run("REVOKE CREATE ON SCHEMA public FROM PUBLIC", database=dbname)
        else:
            admin.run("GRANT SELECT, INSERT, UPDATE, DELETE ON %s.* TO '%s'@'%%'" % (dbname, user))
    simple("no_create", "u_ro", "odt3_ro", prepare=no_rights, owner=False, follow=True)
    if kind == "postgresql":
        simple("charset", "u_latin", "odt3_latin", follow=True,
               extra=" ENCODING 'LATIN1' LC_COLLATE 'C' LC_CTYPE 'C' TEMPLATE template0")
        simple("collation", "u_coll", "odt3_coll", check=trip,
               extra=" ENCODING 'UTF8' LC_COLLATE 'en_US.utf8' LC_CTYPE 'en_US.utf8' TEMPLATE template0")
    else:
        # The server's defaults for new databases latin1 (as on an old install), then back as they were.
        before = admin.run("SELECT @@GLOBAL.character_set_server, @@GLOBAL.collation_server")[0]
        admin.run("SET GLOBAL character_set_server = 'latin1'", "SET GLOBAL collation_server = 'latin1_swedish_ci'")
        try:
            simple("charset", "u_latin", "odt3_latin", check=trip,
                   extra=" CHARACTER SET latin1 COLLATE latin1_swedish_ci")
        finally:
            admin.run("SET GLOBAL character_set_server = '%s'" % before[0],
                      "SET GLOBAL collation_server = '%s'" % before[1])
        simple("collation", "u_coll", "odt3_coll", check=trip,
               extra=" CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci")

    def zone(user, dbname):
        # UTC+9 for the database's sessions (PostgreSQL's setting of the database; MySQL's and MariaDB's server-wide).
        if kind == "postgresql":
            admin.run("ALTER DATABASE %s SET timezone TO 'Asia/Seoul'" % dbname)
        else:
            admin.run("SET GLOBAL time_zone = '+09:00'")
    try:
        simple("timezone", "u_tz", "odt3_tz", prepare=zone, check=trip)
    finally:
        if kind != "postgresql":
            admin.run("SET GLOBAL time_zone = 'SYSTEM'")

    def fresh(name, user="u_kill"):
        # A database of the account's own, made anew.
        admin.database(name, owner=user if kind == "postgresql" else None)
        admin.grant_all(user, name)
        return admin.url(user, name)

    def same(found, reference):
        # The tables as one made in one go and as SQLite's of this version, the layer's record finished (its version,
        # no making left, its count at 0, the rows the layer reads), and the layer's other table there.
        meta, ref = found["meta"], reference["meta"]
        return (found["shape"] == reference["shape"] and not found["differences"] and found["marks"]
                and "making" not in meta and meta.get("version") == ref.get("version") and meta.get("statement") == 0
                and "writer" in meta and "made_by" in meta)

    admin.user("u_kill")
    reference_url = fresh("odt3_ref")
    code, said = opened(reference_url)
    reference = inspect(reference_url)
    # The statements a first start runs on this server (the reference's own count).
    total = int(re.search(r"statements (\d+)", said).group(1)) if code == 0 else 0

    def killed(data):
        # The server's own start killed after half its statements, started again, then a third time.
        url = fresh("odt3_kill")
        _, said_killed = start(url, data, kill_at=max(1, total // 2))
        half = len(tables(admin, "odt3_kill"))
        state, said = start(url, data)
        out = {"state": state, "said": first_line(said, state), "output": said_killed + said, "killed_at": total // 2,
               "of": total, "tables_when_killed": half}
        if state == "running":
            out["same_as_made_at_once"] = same(inspect(url), reference)
            out.update(round_trip(url))
            third, said3 = start(url, tempfile.mkdtemp(prefix="opendmt3-init-"))
            out["third_start"] = third
            out["output"] += said3
        return out
    results.append(case("killed", killed))

    def sweep(data):
        # A first start killed after each statement in turn (or a short list of them), then made again: each must
        # end as the one made in one go.
        if full or kind != "postgresql":
            points = range(1, total + 1) if full else sorted(set(list(range(1, 17)) + [total // 4, total // 2,
                                                                 3 * total // 4] + list(range(total - 7, total + 1))))
        else:
            # PostgreSQL's first start is one transaction: a kill anywhere leaves nothing, a few points show it.
            points = sorted({1, 3, 6, total // 2, total - 2, total})
        wrong = []
        for point in points:
            if point < 1 or point > total:
                continue
            url = fresh("odt3_sweep")
            opened(url, kill_at=point)
            code, said = opened(url)
            if code != 0:
                wrong.append({"killed_at": point, "said": first_line(said)})
            elif not same(inspect(url), reference):
                wrong.append({"killed_at": point, "said": "not as one made in one go"})
        return {"state": "running" if not wrong else "wrong", "said": "%d kills of %d statements" % (
            len([p for p in points if 1 <= p <= total]), total), "wrong": wrong[:5]}
    results.append(case("sweep", sweep))
    return results


def _counting(kill_at):
    """The connection's statements counted; the process killed (SIGKILL) after the kill_at-th, when one is given."""
    from opendmt3.server.db import servers
    real = servers.Connection.execute
    count = [0]

    def counted(self, sql, parameters=()):
        out = real(self, sql, parameters)
        count[0] += 1
        if kill_at and count[0] >= kill_at:
            os.kill(os.getpid(), signal.SIGKILL)
        return out
    servers.Connection.execute = counted
    return count


if __name__ == "__main__":
    if sys.argv[1] == "--open":
        # A first start's database work alone, counted, killed after the count given (0: run whole).
        count = _counting(int(sys.argv[2]))
        from opendmt3.server import db
        db.open_database(dbconfig.parse(sys.argv[3], password=os.environ["OPENDMT3_DB_PASSWORD"]),
                         made_by="init").close()
        print("statements %d" % count[0])
        sys.exit(0)
    if sys.argv[1] == "--serve-killed":
        # The server's own start, killed after the count given.
        _counting(int(sys.argv[2]))
        from opendmt3.server import __main__ as server
        sys.exit(server.main(sys.argv[3:]))
    kind, admin_url, out = sys.argv[1], sys.argv[2], sys.argv[3]
    found = run(kind, admin_url, full=len(sys.argv) > 4 and sys.argv[4] == "full")
    with open(out, "w") as f:
        json.dump(found, f, indent=1, ensure_ascii=False)
