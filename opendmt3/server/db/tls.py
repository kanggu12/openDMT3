"""The TLS of every outgoing connection the server makes (a database server's now; sign-in providers', Redis' and
webhooks' through the same calls), and why one failed, in words.

A connection's context trusts the system's authorities, the server's own trusted authorities (the Server tab's, the
deployment's: server/trust.py gives them as PEM text) and the connection's own authority file when it names one; it
presents a client certificate and its key when the server asks for one (mTLS). The mode says what is checked:

    off       no TLS
    prefer    TLS when the server offers it, its certificate taken as it comes
    on        TLS, its certificate taken as it comes
    verify    TLS, its certificate signed by a trusted authority, valid now, and for the name connected to

    context(mode, cadata=None, cafile=None, certfile=None, keyfile=None)   the ssl.SSLContext, or None for off
    explain(error, host=None)                                              (code, words) of a TLS failure, or None
"""

import datetime
import ssl

from opendmt3.server.services import files

MODES = ("off", "prefer", "on", "verify")

# OpenSSL's verification codes (X509_V_ERR_*), by what they mean to an owner.
UNKNOWN_AUTHORITY = (2, 18, 19, 20, 21, 27)
EXPIRED, NOT_YET_VALID = 10, 9
NAME_MISMATCH = (62, 64)
REVOKED = 23

# The words of each failure, in English (the API's and the log's; the pages say them in the reader's language from
# the code: strings.py's tls.<code>).
WORDS = {
    "unknown_authority": "the server's certificate is signed by an authority this server does not trust: add that "
                         "authority to the trusted authorities, or name its file for this connection",
    "expired": "the server's certificate expired%s",
    "not_yet_valid": "the server's certificate is not valid yet%s",
    "name_mismatch": "the server's certificate is for another name than %s",
    "revoked": "the server's certificate was revoked by its authority",
    "client_cert_required": "the server asks for a client certificate, and this connection has none",
    "client_cert_refused": "the server refused this connection's client certificate (its authority is not one the "
                           "server trusts)",
    "key_mismatch": "the client key does not match the client certificate",
    "unreadable": "a certificate or key file cannot be read: %s",
    "other": "TLS failed: %s",
}


class TLSError(ValueError):
    """A context that cannot be made as configured (a file that cannot be read, a key that is not its certificate's),
    in words: `code` one of WORDS."""

    def __init__(self, code, words):
        super().__init__(words)
        self.code = code


def context(mode, cadata=None, cafile=None, certfile=None, keyfile=None):
    """The context of one connection in `mode`: None for off. cadata: the trusted authorities' PEM text; cafile: the
    connection's own authority's file; certfile, keyfile: its client certificate and key (both or neither)."""
    if mode not in MODES:
        raise TLSError("other", "the TLS mode is one of %s, not %r" % (", ".join(MODES), mode))
    if mode == "off":
        return None
    made = ssl.create_default_context()
    if mode == "verify":
        # Every authority this connection trusts, beside the system's: the server's own, then its own file.
        try:
            if cadata:
                made.load_verify_locations(cadata=cadata)
            if cafile:
                made.load_verify_locations(cafile=cafile)
        except (OSError, ssl.SSLError) as e:
            raise TLSError("unreadable", WORDS["unreadable"] % _reason(e)) from None
    else:
        # prefer and on: encrypted, the certificate taken as it comes.
        made.check_hostname = False
        made.verify_mode = ssl.CERT_NONE
    if certfile or keyfile:
        load_client(made, certfile, keyfile)
    return made


def load_client(made, certfile, keyfile):
    """The client certificate and key into a context: TLSError in words for a file that cannot be read or a key that
    is not the certificate's."""
    if not (certfile and keyfile):
        raise TLSError("unreadable", WORDS["unreadable"] % "a client certificate needs its key, and a key its "
                                                            "certificate")
    try:
        # A split's service may be moving its own copy of them into place (files.py: Windows refuses for that moment).
        files.patiently(lambda: made.load_cert_chain(certfile, keyfile))
    except ssl.SSLError as e:
        if "KEY_VALUES_MISMATCH" in str(e) or "key values mismatch" in str(e).lower():
            raise TLSError("key_mismatch", WORDS["key_mismatch"]) from None
        raise TLSError("unreadable", WORDS["unreadable"] % _reason(e)) from None
    except OSError as e:
        raise TLSError("unreadable", WORDS["unreadable"] % _reason(e)) from None


def _reason(error):
    return getattr(error, "strerror", None) or getattr(error, "reason", None) or str(error)


def explain(error, host=None):
    """(code, words) for a TLS failure of a connection (an ssl error, or a driver's error that carries one), or None
    for an error that is not TLS's."""
    if isinstance(error, TLSError):
        return error.code, str(error)
    found = error
    # A driver's error may hold the ssl error it met (pg8000, PyMySQL): its cause or its context.
    for _ in range(4):
        if isinstance(found, ssl.SSLError) or found is None:
            break
        found = found.__cause__ or found.__context__
    if isinstance(found, ssl.SSLCertVerificationError):
        code = getattr(found, "verify_code", None)
        if code in UNKNOWN_AUTHORITY:
            return "unknown_authority", WORDS["unknown_authority"]
        if code == EXPIRED:
            return "expired", WORDS["expired"] % ""
        if code == NOT_YET_VALID:
            return "not_yet_valid", WORDS["not_yet_valid"] % ""
        if code in NAME_MISMATCH:
            return "name_mismatch", WORDS["name_mismatch"] % (host or "the one connected to")
        if code == REVOKED:
            return "revoked", WORDS["revoked"]
        return "other", WORDS["other"] % (getattr(found, "verify_message", None) or found)
    text = str(found if found is not None else error)
    lower = text.lower()
    if "certificate required" in lower or "requires a valid client certificate" in lower:
        return "client_cert_required", WORDS["client_cert_required"]
    if "alert unknown ca" in lower or "alert bad certificate" in lower:
        return "client_cert_refused", WORDS["client_cert_refused"]
    if isinstance(found, ssl.SSLError):
        return "other", WORDS["other"] % (getattr(found, "reason", None) or text)
    return None


def until_words(moment):
    """A certificate's end as the words say it (" on 2027-03-01")."""
    if moment is None:
        return ""
    return " on %s" % datetime.datetime.fromtimestamp(moment, datetime.timezone.utc).strftime("%Y-%m-%d")
