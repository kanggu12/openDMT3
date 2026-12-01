"""The server's metrics, in Prometheus's text format (version 0.0.4), with the standard library alone (DESIGN 9).

One registry for the process. A family is a counter, a gauge or a histogram, named with the `opendmt3_` prefix, in
base units (seconds, bytes), a counter's name ending in `_total`, its labels few and fixed (each label's values a
short closed list: never a player, an address or a path). The game's thread, the site's threads and the event loop
all add to them: one lock guards every change and the rendering.

    REGISTRY.counter("opendmt3_card_logins_total", "Card logins by their result.", ("result",)).inc(result="ok")
    REGISTRY.render()      # the text a scrape of /metrics gets

A collector is a function the rendering calls first (what is read only when asked: the cabinets linked now, the
process's memory), which sets gauges of its own.
"""

import math
import os
import sys
import threading
import time

# The buckets of a histogram of seconds: from a millisecond to a minute (a login, a request, a query).
SECONDS = (0.001, 0.0025, 0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0, 30.0, 60.0)
# The content type of a scrape's answer.
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"


def _escape(value):
    """A label's value as the text format writes it: backslash, double quote and newline escaped."""
    return str(value).replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", "\\n")


def _number(value):
    """A sample's value as the text format writes it: a whole number without its point, infinities by name."""
    if value == math.inf:
        return "+Inf"
    if value == -math.inf:
        return "-Inf"
    if float(value).is_integer() and abs(value) < 1e15:
        return str(int(value))
    return repr(float(value))


def _labels(names, values, extra=()):
    """{a="x",b="y"} for a sample, or nothing without labels."""
    pairs = list(zip(names, values)) + list(extra)
    if not pairs:
        return ""
    return "{" + ",".join('%s="%s"' % (name, _escape(value)) for name, value in pairs) + "}"


class Family:
    """A named family of samples, one per combination of its labels' values."""

    kind = None

    def __init__(self, registry, name, words, labels=()):
        self.registry = registry
        self.name = name
        self.words = words
        self.label_names = tuple(labels)
        # {label values (a tuple): the sample's state}
        self.samples = {}

    def _key(self, given):
        """The label values of one sample, in the family's order; every label named, none more."""
        if set(given) != set(self.label_names):
            raise ValueError("%s takes the labels %s, not %s" % (self.name, ", ".join(self.label_names) or "none",
                                                                 ", ".join(sorted(given)) or "none"))
        return tuple(str(given[name]) for name in self.label_names)

    def head(self):
        return ["# HELP %s %s" % (self.name, self.words.replace("\\", "\\\\").replace("\n", "\\n")),
                "# TYPE %s %s" % (self.name, self.kind)]


class Counter(Family):
    """A count that only grows (from the process's start)."""

    kind = "counter"

    def inc(self, amount=1, **labels):
        if amount < 0:
            raise ValueError("a counter only grows")
        key = self._key(labels)
        with self.registry.lock:
            self.samples[key] = self.samples.get(key, 0) + amount

    def value(self, **labels):
        with self.registry.lock:
            return self.samples.get(self._key(labels), 0)

    def lines(self):
        return ["%s%s %s" % (self.name, _labels(self.label_names, key), _number(value))
                for key, value in sorted(self.samples.items())]


class Gauge(Family):
    """A value that goes up and down (now)."""

    kind = "gauge"

    def set(self, value, **labels):
        key = self._key(labels)
        with self.registry.lock:
            self.samples[key] = value

    def inc(self, amount=1, **labels):
        key = self._key(labels)
        with self.registry.lock:
            self.samples[key] = self.samples.get(key, 0) + amount

    def dec(self, amount=1, **labels):
        self.inc(-amount, **labels)

    def value(self, **labels):
        with self.registry.lock:
            return self.samples.get(self._key(labels), 0)

    def lines(self):
        return ["%s%s %s" % (self.name, _labels(self.label_names, key), _number(value))
                for key, value in sorted(self.samples.items())]


class Histogram(Family):
    """How long (or how big) things were: a count per bucket's upper bound, their sum and their count."""

    kind = "histogram"

    def __init__(self, registry, name, words, labels=(), buckets=SECONDS):
        super().__init__(registry, name, words, labels)
        if "le" in self.label_names:
            raise ValueError("le is the histogram's own label")
        self.buckets = tuple(sorted(buckets))

    def observe(self, value, **labels):
        key = self._key(labels)
        with self.registry.lock:
            state = self.samples.get(key)
            if state is None:
                state = self.samples[key] = [[0] * len(self.buckets), 0.0, 0]
            for i, bound in enumerate(self.buckets):
                if value <= bound:
                    state[0][i] += 1
            state[1] += value
            state[2] += 1

    def count(self, **labels):
        with self.registry.lock:
            state = self.samples.get(self._key(labels))
            return state[2] if state else 0

    def lines(self):
        out = []
        for key, (counts, total, count) in sorted(self.samples.items()):
            # Each bucket counts what is at or under its bound (cumulative, as the format has it), then +Inf: all.
            for bound, n in zip(self.buckets, counts):
                out.append("%s_bucket%s %d" % (self.name, _labels(self.label_names, key, (("le", _number(bound)),)), n))
            out.append("%s_bucket%s %d" % (self.name, _labels(self.label_names, key, (("le", "+Inf"),)), count))
            out.append("%s_sum%s %s" % (self.name, _labels(self.label_names, key), _number(total)))
            out.append("%s_count%s %d" % (self.name, _labels(self.label_names, key), count))
        return out


class Registry:
    """The families of one process, by name, and the collectors that fill some of them when a scrape asks."""

    def __init__(self):
        self.lock = threading.RLock()
        self.families = {}
        self.collectors = []

    def _family(self, cls, name, words, labels, **kw):
        with self.lock:
            found = self.families.get(name)
            if found is not None:
                # The same family asked for twice (two modules, a test's second Site): the one there, if it matches.
                if type(found) is not cls or found.label_names != tuple(labels):
                    raise ValueError("%s is already a %s with the labels %s" % (name, found.kind,
                                                                                 ", ".join(found.label_names)))
                return found
            family = self.families[name] = cls(self, name, words, labels, **kw)
            return family

    def counter(self, name, words, labels=()):
        if not name.endswith("_total"):
            raise ValueError("a counter's name ends in _total: %s" % name)
        return self._family(Counter, name, words, labels)

    def gauge(self, name, words, labels=()):
        return self._family(Gauge, name, words, labels)

    def histogram(self, name, words, labels=(), buckets=SECONDS):
        return self._family(Histogram, name, words, labels, buckets=buckets)

    def collect(self, collector):
        """Call collector() before each rendering (once added, kept); returns it."""
        with self.lock:
            if collector not in self.collectors:
                self.collectors.append(collector)
        return collector

    def forget(self, collector):
        """A collector no longer called (its server closed)."""
        with self.lock:
            if collector in self.collectors:
                self.collectors.remove(collector)

    def render(self):
        """Every family as the text format writes it (families by name; a family with no sample yet says its HELP
        and TYPE alone). A collector that fails leaves its gauges as they were: a scrape always gets an answer."""
        for collector in list(self.collectors):
            try:
                collector()
            except Exception:  # noqa: BLE001 - a broken reading never breaks the scrape
                pass
        lines = []
        with self.lock:
            for name in sorted(self.families):
                family = self.families[name]
                lines += family.head()
                lines += family.lines()
        return "\n".join(lines) + "\n"


# The process's registry: every part of the server adds its families to it.
REGISTRY = Registry()


# The process's start, as process_start_time_seconds says it (this module is imported at the server's start).
STARTED = time.time()
START = REGISTRY.gauge("process_start_time_seconds", "When the process started, in seconds since the epoch.")
CPU = REGISTRY.counter("process_cpu_seconds_total", "The process's CPU time, user and system, in seconds.")
MEMORY = REGISTRY.gauge("process_resident_memory_bytes",
                        "The process's resident memory, in bytes (Linux's resident set, Windows' working set).")


def _windows_working_set():
    """The process's working set in bytes (Windows' GetProcessMemoryInfo, its WorkingSetSize: what Prometheus's own
    Windows collector gives as the resident memory), or None when Windows does not answer."""
    import ctypes
    from ctypes import wintypes

    class Counters(ctypes.Structure):
        # PROCESS_MEMORY_COUNTERS, field for field: the call fills it and checks its size (cb).
        _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in (
                "PeakWorkingSetSize", "WorkingSetSize", "QuotaPeakPagedPoolUsage", "QuotaPagedPoolUsage",
                "QuotaPeakNonPagedPoolUsage", "QuotaNonPagedPoolUsage", "PagefileUsage", "PeakPagefileUsage")]
    # A library object of its own: the argument types set below never change the shared ctypes.windll's.
    kernel = ctypes.WinDLL("kernel32")
    # The process's own pseudo handle (never closed), passed as the handle it is, not as a 32-bit int.
    kernel.GetCurrentProcess.restype = wintypes.HANDLE
    # kernel32's own name of the call (psapi's GetProcessMemoryInfo forwards to it on every supported Windows).
    kernel.K32GetProcessMemoryInfo.argtypes = [wintypes.HANDLE, ctypes.POINTER(Counters), wintypes.DWORD]
    kernel.K32GetProcessMemoryInfo.restype = wintypes.BOOL
    counters = Counters()
    counters.cb = ctypes.sizeof(Counters)
    if not kernel.K32GetProcessMemoryInfo(kernel.GetCurrentProcess(), ctypes.byref(counters), counters.cb):
        return None
    return counters.WorkingSetSize


def _resident():
    """The process's resident memory in bytes, or None where the system does not tell it: Linux's resident set (the
    pages /proc's statm counts), Windows' working set. Asked by the system's name: under Wine, a Windows program sees
    the Linux /proc it runs on, whose numbers a Windows program cannot read (no sysconf)."""
    if sys.platform.startswith("linux"):
        with open("/proc/self/statm") as f:
            # statm's second number: the resident pages.
            pages = int(f.read().split()[1])
        return pages * os.sysconf("SC_PAGE_SIZE")
    if sys.platform == "win32":
        return _windows_working_set()
    # macOS and the rest: nothing read without a library of their own.
    return None


def _process():
    """process_*: the start time, the CPU time and the resident memory (Linux's and Windows'; elsewhere no sample)."""
    START.set(STARTED)
    # The CPU's seconds as a counter: set from the process's own clock (it only grows).
    with REGISTRY.lock:
        CPU.samples[()] = time.process_time()
    try:
        resident = _resident()
    except (OSError, ValueError, IndexError, AttributeError):
        # A reading that fails (a /proc without statm, a Windows without the call): no sample this time.
        resident = None
    if resident is not None:
        # Only a number the system gave: no sample rather than a made-up one.
        MEMORY.set(resident)


REGISTRY.collect(_process)


def build_info(version, service, database):
    """opendmt3_build_info 1, labelled with the version, the service (all: one process) and the database's kind."""
    family = REGISTRY.gauge("opendmt3_build_info", "The server's version, its service and its database's kind.",
                            ("version", "service", "database"))
    with REGISTRY.lock:
        family.samples.clear()
    family.set(1, version=version, service=service, database=database)
