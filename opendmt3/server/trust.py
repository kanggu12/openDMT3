"""The server's trusted authorities: certificate authorities (an internal CA's, say) every outgoing TLS connection
trusts beside the system's: the database server's now, sign-in providers', Redis' and webhooks' through the same
calls (db/tls.py makes each connection's context with them).

Two sources, shown together on the Server tab, in the API and on the command line:

- the data folder's `certs/` (its own folder, its owner's alone), one PEM file an authority, named by its SHA-256
  fingerprint: what the Server tab, `POST /api/v1/server/trust` and `--trust-add` add, each checked first (a
  certificate authority, not a server's own certificate, valid now) and each removed in its row;
- the deployment's: OPENDMT3_TRUST_CA (PEM text, one or several) or OPENDMT3_TRUST_CA_FILE (a file of them: a
  Kubernetes Secret or a compose secret mounted), fixed there, never removed from the page.

A connection's own authority file (the database's `database.tls_ca`, a sign-in provider's) still works and is shown
beside them (own_authorities: each part that has one registers it).

Reading a certificate's facts needs the `cryptography` package (the server's packages and image carry it); without it
the store still hands its PEM to the connections, and says that it cannot read one.

    authorities(data, settings)      every trusted authority with its facts and where it comes from
    add(data, pem)                   check, then keep; the facts of what was added
    remove(data, fingerprint)        take one of the page's away
    bundle(data, settings)           the PEM text of every trusted authority, for db/tls.py's context()
    client_files(data, name, cert, key)   a connection's client certificate and key as files (the key its owner's)
"""

import hashlib
import os
import re
import ssl
import time
import warnings

# The folder in the data folder, and its client certificates' own.
FOLDER = "certs"
CLIENT = "client"
# An authority's last days in which its lamp turns amber.
SOON_DAYS = 30
# What one PEM text may hold at most (an authority is a few kilobytes; a bundle of a few).
MOST_BYTES = 262144
# The deployment's setting (settings.py registers it): the PEM text, or its _FILE.
SETTING = "trust.ca"
PEM_BLOCK = re.compile(r"-----BEGIN CERTIFICATE-----\s+[A-Za-z0-9+/=\s]+?-----END CERTIFICATE-----")


class TrustError(ValueError):
    """An authority not kept, in words: `code` not_pem, not_ca, expired, not_yet_valid, known, unknown, fixed,
    no_library, too_large, bad_serial (a serial number the cryptography package no longer reads); `subject` the
    certificate's when one was read."""

    def __init__(self, code, words, subject=None):
        super().__init__(words)
        self.code = code
        self.subject = subject


def _x509():
    try:
        from cryptography import x509
        return x509
    except ImportError:
        raise TrustError("no_library", "reading certificates needs the cryptography package, which this "
                                       "installation lacks") from None


def blocks(pem):
    """Each certificate's PEM block in a text (an authority, or a bundle of several), in order."""
    if len(pem.encode("utf-8", "replace")) > MOST_BYTES:
        raise TrustError("too_large", "a PEM text of trusted authorities is %d KB at most" % (MOST_BYTES // 1024))
    found = PEM_BLOCK.findall(pem or "")
    if not found:
        raise TrustError("not_pem", "no certificate in it: a PEM certificate starts with -----BEGIN CERTIFICATE-----")
    return [re.sub(r"[ \t]+\n", "\n", block.strip()) + "\n" for block in found]


def fingerprint(block):
    """The SHA-256 fingerprint of a certificate's PEM block: 64 hex digits, lower case (shown in pairs)."""
    return hashlib.sha256(ssl.PEM_cert_to_DER_cert(block)).hexdigest()


def shown_fingerprint(digest):
    """A fingerprint as the pages write it: its first 16 pairs in capitals, colons between, the rest elided."""
    pairs = [digest[i:i + 2].upper() for i in range(0, len(digest), 2)]
    return ":".join(pairs[:16]) + "…"


def _name(name):
    """A certificate's name as the facts say it: its common name, else its organisation, else the whole name."""
    from cryptography.x509.oid import NameOID
    for oid in (NameOID.COMMON_NAME, NameOID.ORGANIZATION_NAME):
        found = name.get_attributes_for_oid(oid)
        if found:
            return found[0].value
    return name.rfc4514_string() or "-"


# A serial number outside RFC 5280 (0 or below: a Samba domain controller's own authority has one), in the log's
# English with the next step; the pages say it in the reader's words (strings: trust.serial, trust.bad_serial).
SERIAL_WORDS = ("its serial number (%s) is outside the standard (RFC 5280), and later versions of the library that "
                "reads certificates will not read it: replace it with your organisation's authority (for a Samba "
                "domain, make a new self-issued one) and add that certificate")


def describe(block, now=None):
    """The facts of one certificate: {"subject", "issuer", "not_before", "not_after" (seconds), "days_left",
    "state" (ok, soon: in its last SOON_DAYS days, expired, not_yet), "ca" (a certificate authority's), "self_signed",
    "serial_ok" (its serial number within RFC 5280: above 0), "fingerprint", "shown_fingerprint"}."""
    x509 = _x509()
    now = time.time() if now is None else now
    with warnings.catch_warnings():
        # cryptography warns each time it reads a serial number of 0 or below (it will refuse it in a later version):
        # serial_ok says it here, and the page with the next step, never a line of the log at each read.
        warnings.simplefilter("ignore", _deprecation())
        try:
            cert = x509.load_pem_x509_certificate(block.encode("ascii"))
            number = cert.serial_number
        except ValueError as e:
            if "serial" in str(e).lower():
                # A later cryptography that no longer reads such a serial number: the same words, and the next step.
                words = SERIAL_WORDS % "0 or below"
                raise TrustError("bad_serial", words[0].upper() + words[1:]) from None
            raise TrustError("not_pem", "the certificate cannot be read: %s" % e) from None
    try:
        constraints = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
        ca = bool(constraints.ca)
    except x509.ExtensionNotFound:
        ca = False
    start = cert.not_valid_before_utc.timestamp()
    end = cert.not_valid_after_utc.timestamp()
    days = int((end - now) // 86400)
    state = "expired" if end <= now else ("not_yet" if start > now else ("soon" if days < SOON_DAYS else "ok"))
    digest = fingerprint(block)
    return {"subject": _name(cert.subject), "issuer": _name(cert.issuer), "subject_full": cert.subject.rfc4514_string(),
            "not_before": int(start), "not_after": int(end), "days_left": days, "state": state, "ca": ca,
            # The serial number as text (a positive one is up to 159 bits: no JSON reader's number holds it).
            "self_signed": cert.subject == cert.issuer, "serial": str(number), "serial_ok": number > 0,
            "fingerprint": digest, "shown_fingerprint": shown_fingerprint(digest)}


def _deprecation():
    """cryptography's warning of what a later version refuses (Warning when this cryptography has none)."""
    try:
        from cryptography.utils import CryptographyDeprecationWarning
        return CryptographyDeprecationWarning
    except ImportError:
        return Warning


def check(block, now=None):
    """The facts of an authority fit to keep, or TrustError in words: a certificate authority's (not a server's own),
    valid now."""
    facts = describe(block, now)
    if not facts["ca"]:
        raise TrustError("not_ca", "%s is a server's own certificate, not a certificate authority: add the authority "
                                   "that signed it" % facts["subject"], facts["subject"])
    if facts["state"] == "expired":
        raise TrustError("expired", "%s expired on %s" % (facts["subject"], _day(facts["not_after"])), facts["subject"])
    if facts["state"] == "not_yet":
        raise TrustError("not_yet_valid", "%s is not valid before %s" % (facts["subject"], _day(facts["not_before"])),
                         facts["subject"])
    return facts


def _day(moment):
    return time.strftime("%Y-%m-%d", time.gmtime(moment))


def folder(data):
    return os.path.join(data, FOLDER)


def _kept(data):
    """The page's authorities: [(fingerprint, PEM block)], by their file's name."""
    where = folder(data)
    out = []
    if not os.path.isdir(where):
        return out
    for name in sorted(os.listdir(where)):
        if name.endswith(".pem") and re.fullmatch(r"[0-9a-f]{64}\.pem", name):
            try:
                with open(os.path.join(where, name), encoding="ascii") as f:
                    out.append((name[:-4], f.read()))
            except (OSError, UnicodeDecodeError):
                continue
    return out


def _deployed(settings):
    """The deployment's authorities: ([PEM block], the variable that gives them) or ([], None)."""
    if settings is None:
        return [], None
    value = settings.value(SETTING)
    text = value.value
    if not text:
        return [], None
    try:
        return blocks(text), value.fixed_by
    except TrustError:
        return [], value.fixed_by


def add(data, pem, now=None):
    """Keep each authority in `pem` (one, or a bundle): every one checked first, none kept when one is refused
    (TrustError in words); one already kept is said so. The facts of each added."""
    found = blocks(pem)
    facts = [check(block, now) for block in found]
    known = {digest for digest, _ in _kept(data)}
    for each in facts:
        if each["fingerprint"] in known:
            raise TrustError("known", "%s is trusted already" % each["subject"], each["subject"])
    where = folder(data)
    os.makedirs(where, mode=0o700, exist_ok=True)
    for block, each in zip(found, facts):
        path = os.path.join(where, each["fingerprint"] + ".pem")
        part = path + ".part"
        with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="ascii") as f:
            f.write(block)
        os.replace(part, path)
    return facts


def remove(data, digest, settings=None):
    """Take the page's authority of this fingerprint (its 64 hex digits, or its shown start of 16 pairs or more)
    away: its facts. TrustError: none such, or one the deployment gives (fixed)."""
    wanted = digest.replace(":", "").replace("…", "").lower()
    if len(wanted) < 16 or not re.fullmatch(r"[0-9a-f]+", wanted):
        raise TrustError("unknown", "a fingerprint is its hex digits: 16 at least")
    for kept, block in _kept(data):
        if kept.startswith(wanted):
            os.remove(os.path.join(folder(data), kept + ".pem"))
            try:
                return describe(block)
            except TrustError:
                return {"fingerprint": kept}
    for block in _deployed(settings)[0]:
        if fingerprint(block).startswith(wanted):
            raise TrustError("fixed", "this authority is the deployment's (%s): take it away there"
                             % _deployed(settings)[1], None)
    raise TrustError("unknown", "no trusted authority has that fingerprint")


def authorities(data, settings=None, now=None):
    """Every trusted authority: the page's, then the deployment's, each its facts with "source" (page, deployment)
    and "by" (the deployment's variable); one that cannot be read says why in "error"."""
    out = []
    for digest, block in _kept(data):
        out.append(_facts(block, now, source="page", by=None))
    blocks_given, by = _deployed(settings)
    for block in blocks_given:
        out.append(_facts(block, now, source="deployment", by=by))
    return out


def _facts(block, now, source, by):
    try:
        facts = describe(block, now)
    except TrustError as e:
        try:
            digest = fingerprint(block)
        except ValueError:
            digest = ""
        facts = {"fingerprint": digest, "shown_fingerprint": shown_fingerprint(digest) if digest else "",
                 "error": str(e)}
    return dict(facts, source=source, by=by)


def bundle(data, settings=None):
    """The PEM text of every trusted authority (the page's and the deployment's), or None when there is none."""
    found = [block for _, block in _kept(data)] + _deployed(settings)[0]
    return "".join(found) or None


# The connections that name an authority file of their own (the database's, a sign-in provider's): each part adds a
# function giving [(what, label, path)] (own_authority below), the Server tab shows them beside the trusted ones.
OWN = []


def own_authority(reader):
    """Add a reader of a part's own authority files: reader(settings) -> [(what, label, path)], what the part ("database",
    "provider"), label the connection's name in that part (the database's kind, the provider's name); a reader with no
    label gives [(what, path)]. Returns it."""
    if reader not in OWN:
        OWN.append(reader)
    return reader


def own_authorities(settings, now=None):
    """The connections' own authority files, each with its facts (or why it cannot be read): [{"what", "label", "path",
    facts...}], label None when its reader gives none."""
    out = []
    for reader in OWN:
        for found in reader(settings):
            # (what, path) from a reader that names no connection, (what, label, path) from one that does.
            what, label, path = (found[0], None, found[1]) if len(found) == 2 else found
            entry = {"what": what, "label": label or None, "path": path}
            try:
                with open(path, encoding="ascii") as f:
                    first = blocks(f.read())[0]
                entry.update(describe(first, now))
            except (OSError, UnicodeDecodeError) as e:
                entry["error"] = getattr(e, "strerror", None) or str(e)
            except TrustError as e:
                entry["error"] = str(e)
            out.append(entry)
    return out


def client_files(data, name, cert, key):
    """A connection's client certificate and key (PEM texts, from the settings) as files of the data folder's, the key
    its owner's alone: (certificate's path, key's path), or (None, None) without both. Written only when they
    change."""
    if not (cert and key):
        return None, None
    where = os.path.join(folder(data), CLIENT)
    os.makedirs(where, mode=0o700, exist_ok=True)
    paths = []
    for suffix, text in (("crt", cert), ("key", key)):
        path = os.path.join(where, "%s.%s" % (name, suffix))
        text = text if text.endswith("\n") else text + "\n"
        try:
            with open(path, encoding="utf-8") as f:
                same = f.read() == text
        except OSError:
            same = False
        if not same:
            part = path + ".part"
            with open(os.open(part, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w", encoding="utf-8") as f:
                f.write(text)
            os.replace(part, path)
        paths.append(path)
    return tuple(paths)


def check_pair(cert, key):
    """A client certificate and its key checked together before they are kept: TrustError in words for a
    certificate that cannot be read or a key that is not its."""
    import tempfile
    from opendmt3.server.db import tls
    with tempfile.TemporaryDirectory() as where:
        paths = []
        for name, text in (("c.pem", cert), ("k.pem", key)):
            path = os.path.join(where, name)
            with open(os.open(path, os.O_WRONLY | os.O_CREAT, 0o600), "w", encoding="utf-8") as f:
                f.write(text)
            paths.append(path)
        try:
            tls.load_client(ssl.create_default_context(), *paths)
        except tls.TLSError as e:
            raise TrustError(e.code, str(e)) from None
    blocks(cert)
