"""The site over HTTPS on the internet or a closed network: the Caddyfile for Caddy, the reverse proxy in front of the
site that gets and renews its certificate by itself (Let's Encrypt, another ACME authority, or Caddy's own local
one), for ./dmt3 expose (Caddy in a container beside the server) and the server's own command line (expose, Caddy
run beside it). Plain Python, nothing to install: the front door reads it from this clone.

The game's port is not behind it: the game speaks its own protocol on TCP 4725, opened as it is.
"""

import ipaddress
import re
import urllib.parse

# Let's Encrypt's staging authority: real ACME, certificates no browser trusts, limits high enough to try a setup.
STAGING = "https://acme-staging-v02.api.letsencrypt.org/directory"
# A host name: dot-separated labels of letters, digits and inner hyphens (no scheme, no port, no path).
NAME = re.compile(r"^(?=.{1,253}$)([A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}"
                  r"[A-Za-z0-9])?)*$")


class EdgeError(ValueError):
    """A name or a choice the proxy cannot be set up with, said in one line."""


def check_name(name, local_ca=False):
    """The site's name as given, or EdgeError: a host name, or (with Caddy's local authority only, which signs
    anything) an IP address; public authorities sign a name the internet resolves to this PC."""
    name = (name or "").strip().rstrip(".").lower()
    try:
        ipaddress.ip_address(name)
        if local_ca:
            return name
        raise EdgeError("%s is an address, not a name: a public certificate needs a name (a DDNS name works), or "
                        "use --local-ca on a closed network" % name)
    except ValueError as e:
        if isinstance(e, EdgeError):
            raise
    if not NAME.match(name) or "." not in name and not local_ca:
        raise EdgeError("%r is not a host name like dmt3.example.org" % name)
    return name


def moved_address(address, old_port, new_port):
    """The players' address after the site's port moved: an http address on the old port, on the new one; any other
    (an https address through a proxy, an address with no port of the site's) as it was given. Used by ./dmt3 ports
    and by the server's own setup --web-port, so the invite, the banner and the message to send a player follow."""
    if not address:
        return address
    parts = urllib.parse.urlsplit(address)
    if parts.scheme != "http" or parts.port != old_port:
        return address
    # An IPv6 address keeps its brackets in an address.
    host = parts.hostname if ":" not in (parts.hostname or "") else "[%s]" % parts.hostname
    return urllib.parse.urlunsplit((parts.scheme, "%s:%d" % (host, new_port), parts.path, parts.query, parts.fragment))


def is_address(name):
    """True when the site's name is an IP address (a closed network with no names), not a host name."""
    try:
        ipaddress.ip_address(name)
    except ValueError:
        return False
    return True


def caddyfile(name, upstream, email=None, ca=None, ca_root=None, local_ca=False, admin=None, cert=None, key=None):
    """The Caddyfile for the site at https://NAME/ in front of `upstream` (host:port of the site): its certificate
    from Let's Encrypt (email: the address it writes to about the certificate), from another ACME authority `ca`
    ("staging" for Let's Encrypt's staging one; ca_root: that authority's root certificate when it is a private one,
    as a test's is), from Caddy's own local authority (local_ca), for a closed network, or the owner's own (cert,
    key: the files of a certificate an internal CA signed, as Caddy reads them). admin: (Caddy's port for it, the admin
    listener's host:port) puts the admin pages behind Caddy too (expose --admin-public, ./dmt3's or the server's own
    program's), at the same name on a port of their own, with the same certificate; without it nothing of the admin
    site is here."""
    if bool(cert) != bool(key):
        raise EdgeError("--cert and --key go together: the site's certificate and its key")
    if cert and (local_ca or ca or email):
        raise EdgeError("--cert brings the site's own certificate: no ACME authority, e-mail or local authority goes "
                        "with it")
    # An address needs an authority that signs one: Caddy's local one, or the owner's own certificate for it.
    name = check_name(name, local_ca or bool(cert))
    if local_ca and (ca or email):
        raise EdgeError("--local-ca signs the certificate itself: no ACME authority or e-mail goes with it")
    lines = ["# Made by openDMT3 (./dmt3 expose, or opendmt3-server expose): the site over HTTPS at https://%s/." % name,
             "# Caddy serves the owner's own certificate as it is (expose --cert, --key: theirs to renew),\n"
             "# and sends plain HTTP visits to HTTPS." if cert else
             "# Caddy gets the certificate and renews it by itself, and sends plain HTTP visits to HTTPS."]
    own = "    tls %s %s" % (_quoted(cert), _quoted(key)) if cert else None
    options = []
    if email:
        # The address the authority writes to before a certificate runs out unrenewed.
        options.append("    email %s" % email)
    if ca:
        options.append("    acme_ca %s" % (STAGING if ca == "staging" else ca))
    if ca_root:
        # A private authority's root (a test's): Caddy trusts it to reach the authority.
        options.append("    acme_ca_root %s" % ca_root)
    if is_address(name):
        # A client names no site in its handshake when it connects to an address (no SNI), and Caddy would then pick
        # a certificate by the address the connection came in on: behind Docker's port publishing that is the
        # container's own, never the one players use, and every handshake would fail. This one is the site's.
        options.append("    default_sni %s" % name)
    if options:
        lines += ["{"] + options + ["}", ""]
    lines += ["%s {" % name]
    if local_ca:
        # Caddy's own authority signs it; players' PCs trust its root certificate once (docs/closed-network.md).
        lines.append("    tls internal")
    if own:
        # The owner's certificate and key, as given: no authority is asked for one.
        lines.append(own)
    lines += [
        # The visitor's address in X-Forwarded-For and the site's name in Host, as Caddy passes them by itself; the
        # server believes them from this proxy only (--proxy).
        "    reverse_proxy %s" % upstream,
        "}", ""]
    if admin:
        port, admin_upstream = admin
        # The admin site: the same name on its own port (HTTPS only: nothing plain is served there), its certificate
        # the site's, then the admin listener, which believes this proxy's forwarded headers as the site does.
        lines += ["%s:%d {" % (name, port)]
        if local_ca:
            lines.append("    tls internal")
        if own:
            lines.append(own)
        lines += ["    reverse_proxy %s" % admin_upstream, "}", ""]
    return "\n".join(lines)


def _quoted(path):
    """A file's path as a Caddyfile takes it: in double quotes when it holds a space or a quote."""
    if any(c in path for c in " \t\"{}#"):
        return '"%s"' % path.replace("\\", "\\\\").replace('"', '\\"')
    return path


def check_site_pair(cert_path, key_path, name, now=None):
    """The owner's certificate and key for the site, checked before Caddy is given them: both read, the key the
    certificate's, valid now, and (when the certificate's names can be read: the cryptography package) for `name`.
    EdgeError in words; the certificate's facts (subject, valid until) or {} when they cannot be read."""
    import ssl
    import time
    from opendmt3.server import trust
    from opendmt3.server.db import tls
    try:
        with open(cert_path, encoding="ascii", errors="replace") as f:
            cert = f.read()
        with open(key_path, encoding="ascii", errors="replace") as f:
            f.read(1)
    except OSError as e:
        raise EdgeError("%s cannot be read (%s)" % (e.filename, e.strerror)) from None
    try:
        tls.load_client(ssl.create_default_context(), cert_path, key_path)
    except tls.TLSError as e:
        raise EdgeError(str(e).replace("client ", "")) from None
    try:
        first = trust.blocks(cert)[0]
        facts = trust.describe(first, now)
    except trust.TrustError as e:
        if e.code == "no_library":
            return {}
        raise EdgeError(str(e)) from None
    if facts["state"] == "expired":
        raise EdgeError("the certificate expired on %s" % trust._day(facts["not_after"]))
    if facts["state"] == "not_yet":
        raise EdgeError("the certificate is not valid before %s" % trust._day(facts["not_before"]))
    names = _names(first)
    if names and not any(_covers(entry, name) for entry in names):
        raise EdgeError("the certificate is for %s, not %s" % (", ".join(names), name))
    return dict(facts, names=names, checked_at=int(time.time()))


def _names(block):
    """A certificate's DNS names and addresses (its subject alternative names), or [] when it has none."""
    from cryptography import x509
    cert = x509.load_pem_x509_certificate(block.encode("ascii"))
    try:
        found = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    except x509.ExtensionNotFound:
        return []
    return [str(v) for v in found.get_values_for_type(x509.DNSName)] + [
        str(v) for v in found.get_values_for_type(x509.IPAddress)]


def _covers(entry, name):
    """True when a certificate's name covers the site's: the same, or a wildcard of one label (*.example.org)."""
    entry, name = entry.lower().rstrip("."), name.lower().rstrip(".")
    if entry == name:
        return True
    return entry.startswith("*.") and "." in name and name.split(".", 1)[1] == entry[2:]
