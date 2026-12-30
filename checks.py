"""Small, safe checks without AI: whether a web site answers or a local file was updated recently. Stdlib only. No AI."""
import http.client
import ipaddress
import os
import re
import socket
import ssl
import time
from urllib.parse import urljoin, urlsplit

TIMEOUT = 15  # seconds per HTTP attempt
RETRY_WAIT = 5  # seconds before trying a second time
MAX_REDIRECTS = 5
MAX_READ = 64  # read only a few bytes so we never download big files
USER_AGENT = "Mozilla/5.0 (compatible; AgentSwitchboard/1.0)"
PROBE_URL = "https://www.google.com/generate_204"
LOCAL_SUFFIXES = (".local", ".localhost", ".lan", ".home", ".internal", ".home.arpa", ".localdomain")
LOCAL_NAMES = frozenset({"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback", "broadcasthost"})


class _Blocked(Exception):
    """Raised when an address or redirect points to this PC or the home network."""


def _is_local_name(host):
    h = host.strip(".").lower()
    if not h or h in LOCAL_NAMES or any(h.endswith(s) for s in LOCAL_SUFFIXES):
        return True
    # Refuse obfuscated integer/hex IPv4 forms like 2130706433 or 0x7f000001
    if h.isdigit() or h.startswith("0x") or any(part.startswith("0x") for part in h.split(".")):
        return True
    return False


def _is_public_ip(addr):
    try:
        ip = ipaddress.ip_address(addr.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped:
        ip = ip.ipv4_mapped
    return ip.is_global and not (
        ip.is_private or ip.is_loopback or ip.is_link_local or ip.is_multicast or ip.is_reserved or ip.is_unspecified
    )


def resolve_ips(host, port):
    """Resolve host to a deduplicated list of IP address strings."""
    infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    return list(dict.fromkeys(info[4][0] for info in infos))


def allow_host(host, ips):
    """Refuse this PC and the home network (also when a DNS name resolves there). Replaceable in tests."""
    if _is_local_name(host):
        return False
    return bool(ips) and all(_is_public_ip(ip) for ip in ips)


def probe_internet():
    """Test one well-known public address to tell whether this PC has internet at all. Replaceable in tests."""
    try:
        parts = urlsplit(PROBE_URL)
        ips = RESOLVE(parts.hostname, 443)
        if not ips:
            return False
        status, _ = _one_get(parts, ips[0], timeout=min(TIMEOUT, 5))
        return 100 <= status < 600
    except (OSError, http.client.HTTPException):
        return False


# Replaceable hooks for offline unit testing
ALLOW = allow_host
RESOLVE = resolve_ips
PROBE = probe_internet
SLEEP = time.sleep
NOW = time.time


def _parse_site_url(url):
    if not isinstance(url, str) or not url.strip():
        raise ValueError("Give a web address starting with http:// or https://.")
    u = url.strip()
    if any(c in u for c in ("\r", "\n", "\x00", " ")):
        raise ValueError("That web address is not valid.")
    parts = urlsplit(u)
    if parts.scheme.lower() not in ("http", "https"):
        raise ValueError("Only http and https web addresses are allowed.")
    if parts.username or parts.password:
        raise ValueError("Do not put a username or password inside the web address.")
    if not parts.hostname:
        raise ValueError("Give a full web address like https://example.com.")
    try:
        port = parts.port
    except ValueError:
        raise ValueError("The port in that web address is not valid.") from None
    if port is not None and not 1 <= port <= 65535:
        raise ValueError("The port in that web address is not valid.")
    return u, parts, port or (443 if parts.scheme.lower() == "https" else 80)


def _check_target(host, port, strict_dns=False):
    """Validate host and resolved IPs against ALLOW; return resolved IPs or raise _Blocked."""
    # Check literal IPs right away without touching DNS
    try:
        ipaddress.ip_address(host.split("%", 1)[0])
        is_literal = True
    except ValueError:
        is_literal = False

    if is_literal:
        ips = [host]
        if not ALLOW(host, ips):
            raise _Blocked
        return ips

    try:
        ips = RESOLVE(host, port)
    except OSError:
        if strict_dns:
            raise
        if not ALLOW(host, ["1.1.1.1"]):  # still refuse localhost / .local names even when offline
            raise _Blocked
        return []

    if not ALLOW(host, ips):
        raise _Blocked
    return ips


def valid(check):
    """Validate and clean a site or file check dict, or raise ValueError."""
    if not isinstance(check, dict):
        raise ValueError("Give a site check or a file check.")
    kind = check.get("kind")
    if kind == "site":
        u, parts, port = _parse_site_url(check.get("url"))
        try:
            _check_target(parts.hostname, port, strict_dns=False)
        except _Blocked:
            raise ValueError("Only public web addresses can be checked, not this PC or the home network.") from None
        return {"kind": "site", "url": u}
    if kind == "file":
        path = check.get("path")
        if not isinstance(path, str) or not path.strip() or "\x00" in path:
            raise ValueError("Give the path of the file to check.")
        if not re.match(r"[A-Za-z]:[\\/]", path.strip()):  # a file on another computer would make this PC sign in to another computer
            raise ValueError("Give the full path of a file on this PC, like C:/backup.zip.")
        hours = check.get("hours")
        if hours is not None:
            if isinstance(hours, bool) or not isinstance(hours, (int, float)) or hours <= 0 or hours > 8760:
                raise ValueError("Hours must be greater than 0 and at most 8760.")
            hours = int(hours) if float(hours).is_integer() else float(hours)
        out = {"kind": "file", "path": path.strip()}
        if hours is not None:
            out["hours"] = hours
        return out
    raise ValueError("Check kind must be site or file.")


class _PinnedHTTPS(http.client.HTTPSConnection):
    """HTTPS connection pinned to a pre-validated IP while keeping SNI and certificate checks on the real host."""
    def __init__(self, ip, port, server_hostname, timeout):
        super().__init__(ip, port, timeout=timeout, context=ssl.create_default_context())
        self._server_hostname = server_hostname

    def connect(self):
        raw = socket.create_connection((self.host, self.port), self.timeout)
        self.sock = self._context.wrap_socket(raw, server_hostname=self._server_hostname)


def _one_get(parts, ip, timeout=None):
    timeout = TIMEOUT if timeout is None else timeout
    scheme = parts.scheme.lower()
    port = parts.port or (443 if scheme == "https" else 80)
    target = (parts.path or "/") + (f"?{parts.query}" if parts.query else "")
    h = f"[{parts.hostname}]" if ":" in parts.hostname else parts.hostname
    host_hdr = h if parts.port is None else f"{h}:{parts.port}"
    conn = _PinnedHTTPS(ip, port, parts.hostname, timeout) if scheme == "https" else http.client.HTTPConnection(ip, port, timeout=timeout)
    try:
        conn.request("GET", target, headers={"Host": host_hdr, "User-Agent": USER_AGENT, "Accept": "*/*", "Connection": "close"})
        resp = conn.getresponse()
        resp.read(MAX_READ)
        return resp.status, resp.getheader("Location")
    finally:
        conn.close()


def _fetch_site(url):
    """Run one GET following at most MAX_REDIRECTS redirects, validating every hop."""
    current = url
    for hop in range(MAX_REDIRECTS + 1):
        try:
            u, parts, port = _parse_site_url(current)
        except ValueError:
            if hop > 0:
                raise _Blocked from None
            raise
        ips = _check_target(parts.hostname, port, strict_dns=True)
        for ip in ips[:3]:
            try:
                status, location = _one_get(parts, ip)
                break
            except (OSError, http.client.HTTPException):
                if ip == ips[:3][-1]:
                    raise
        if status in (301, 302, 303, 307, 308) and location:
            if hop == MAX_REDIRECTS:
                return "too_many_redirects", status
            current = urljoin(u, location.strip())
            continue
        return "ok" if 200 <= status < 400 else "http_error", status
    return "too_many_redirects", 0


def _look_site(url):
    host = urlsplit(url).hostname or url
    last_kind = last_status = None
    for attempt in range(2):
        try:
            kind, status = _fetch_site(url)
        except _Blocked:
            return f"{host} points to a local address and cannot be checked"
        except (OSError, http.client.HTTPException, ssl.SSLError, ValueError):
            kind, status = "down", 0
        if kind == "ok":
            return ""
        last_kind, last_status = kind, status
        if attempt == 0 and RETRY_WAIT > 0:
            SLEEP(RETRY_WAIT)

    if last_kind == "http_error":
        return f"{host} answers with error {last_status}"
    if last_kind == "too_many_redirects":
        return f"{host} redirected too many times"
    if not PROBE():
        return None
    return f"{host} does not answer"


def _look_file(path, hours):
    name = os.path.basename(path.rstrip("/\\")) or path
    try:
        st = os.stat(path)
    except OSError:
        return f"the file {name} does not exist"
    if hours is not None:
        age = NOW() - st.st_mtime
        if age > hours * 3600:
            unit = "hour" if hours == 1 else "hours"
            return f"the file {name} was not changed in the last {hours} {unit}"
    return ""


def look(check):
    """Run a check. Returns '' when all is well, None if the PC has no internet, or one short plain sentence."""
    c = valid(check)
    if c["kind"] == "site":
        return _look_site(c["url"])
    return _look_file(c["path"], c.get("hours"))
