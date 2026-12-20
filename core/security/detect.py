"""
PoPT security: recognition of foreign protocols on a TCP service (bots, scanners).

probe(first_bytes, expect) looks at the first bytes a client sends and names the protocol if it
is clearly not what the service expects – e.g. an HTTP request or a TLS handshake on the
KISS port of the TNC emulator or on a Telnet port. Pure functions, no state, no I/O.

expect:
    'kiss'    KISS frames (TNC-EMU server): FEND 0xC0 or nothing yet
    'text'    line based text (Pipe server, Telnet before the login): printable text, Telnet IAC
    'any'     only the unambiguous signatures (TLS, SSH, HTTP, RDP, SMB …)
    'http'    web server (A2): HTTP is expected and never a probe. A TLS ClientHello on a plain listener
              is 'tls_on_plain' – a visitor who typed https:// – and NOT a probe (see SOFT). CONNECT
              (open proxy test) is 'http_connect'; SSH, SIP, RDP, SMB … stay probes.
"""

# Names that are no attack: the engine reports them as 'http_bad' (rule http_abuse, warn), never as
# protocol_probe (which bans at once by default).
SOFT = frozenset(('tls_on_plain',))

# Text protocols. Only complete protocol lines count, case-sensitive: packet radio users type
# "connect DB0XYZ", "get file" or "Options" as their first line, so a verb alone is never enough
# (review S1: that banned harmless users). A line counts if it starts with one of the prefixes and
# its first line contains the marker (e.g. "GET /x HTTP/1.1").
_TEXT_SIGNATURES = (
    # name, prefixes, marker that must be in the first line
    ('http', (b'GET ', b'POST ', b'HEAD ', b'PUT ', b'OPTIONS ', b'CONNECT ', b'DELETE ', b'PATCH ',
              b'PROPFIND ', b'TRACE '), b' HTTP/'),
    ('http', (b'PRI * HTTP/2',), b''),
    ('ssh', (b'SSH-1.', b'SSH-2.0-'), b''),
    ('sip', (b'INVITE sip:', b'REGISTER sip:', b'OPTIONS sip:'), b' SIP/2.0'),
    ('rtsp', (b'DESCRIBE rtsp://', b'OPTIONS rtsp://'), b' RTSP/1.0'),
    ('redis', (b'*1\r\n$4\r\nPING',), b''),
)


# A request line can be longer than one TCP segment (long path of a POST from a browser, review R19f):
# the first line is searched in up to MAX_LINE bytes; if it is cut off before its end, the request
# target alone decides (origin form '/…' or absolute form 'http(s)://…'), the marker cannot be seen yet.
MAX_LINE = 8192
BINARY_HEAD = 256
_HTTP_TARGETS = (b'/', b'http://', b'https://')


def _cut_http_request(data: bytes, prefix: bytes) -> bool:
    """ HTTP request whose line goes on beyond the bytes seen so far: no line end yet, at least
        BINARY_HEAD bytes, method followed by a request target. A typed text line is never this long. """
    if len(data) < BINARY_HEAD or b'\r' in data or b'\n' in data:
        return False
    if prefix == b'CONNECT ':
        return False                    # authority form host:port: short, its line end is always there
    return data[len(prefix):].startswith(_HTTP_TARGETS)


def _socks5(data: bytes) -> bool:
    """ Greeting VER=5, NMETHODS, METHODS: exactly 2+NMETHODS bytes, optionally followed at once by the
        request (VER=5 again). Any number of methods (review R19f), but no more bytes than that - a
        WA8DED host mode block '05 01 00 47' is no greeting (TNC>SECURITY-1). """
    if len(data) < 3 or data[0] != 0x05 or not 1 <= data[1] <= 16:
        return False
    end = 2 + data[1]
    if len(data) < end:
        return False
    methods = data[2:end]
    if not all(m <= 0x09 or 0x80 <= m <= 0xFE for m in methods):
        return False
    return len(data) == end or data[end] == 0x05


def _socks4(data: bytes) -> bool:
    """ VN=4, CD=1|2, port, IPv4, user id (printable) ended by NUL; SOCKS4a (IP 0.0.0.x, x > 0) adds a host
        name ended by NUL. The request ends there - the client waits for the answer, nothing follows. So
        several WA8DED host mode blocks in one write ('04 01 00 47 04 01 00 47 ...') are no SOCKS4
        (TNC>SECURITY-2): their 'user id' is not printable and bytes follow the NUL. """
    if len(data) < 9 or data[0] != 0x04 or data[1] not in (1, 2):
        return False
    end = data.find(b'\x00', 8)
    if end < 0 or not all(32 <= b < 127 for b in data[8:end]):
        return False
    end += 1
    if data[4:7] == b'\x00\x00\x00' and data[7] != 0:                  # SOCKS4a: host name follows
        host_end = data.find(b'\x00', end)
        if host_end <= end or not all(32 < b < 127 for b in data[end:host_end]):
            return False
        end = host_end + 1
    return len(data) == end


def _first_line(data: bytes) -> bytes:
    for sep in (b'\r', b'\n'):
        pos = data.find(sep)
        if pos >= 0:
            data = data[:pos]
    return data


def _binary_signature(data: bytes) -> str:
    if len(data) >= 3 and data[0] == 0x16 and data[1] == 0x03 and data[2] <= 0x04:
        return 'tls'
    if len(data) >= 6 and data[:2] == b'\x03\x00' and data[5] == 0xE0:     # TPKT + X.224 connect (RDP)
        return 'rdp'
    if b'\xffSMB' in data[:8] or b'\xfeSMB' in data[:8]:
        return 'smb'
    if data[:1] == b'\x10' and (b'MQTT' in data[:12] or b'MQIsdp' in data[:14]):
        return 'mqtt'
    if _socks5(data):
        return 'socks5'
    if _socks4(data):
        return 'socks4'
    return ''


def probe(data: bytes, expect: str = 'any') -> str:
    """ Name of a foreign protocol seen in the first bytes, '' if nothing suspicious. """
    if not data:
        return ''
    text = bytes(data[:MAX_LINE])
    data = text[:BINARY_HEAD]
    name = _binary_signature(data)
    if name:
        return 'tls_on_plain' if expect == 'http' and name == 'tls' else name
    line = _first_line(text)
    for name, prefixes, marker in _TEXT_SIGNATURES:
        for prefix in prefixes:
            if text.startswith(prefix) and (not marker or marker in line
                                            or (name == 'http' and _cut_http_request(text, prefix))):
                if expect == 'http' and name == 'http':
                    if prefix == b'CONNECT ':
                        return 'http_connect'
                    break                       # a request line: what the web server expects
                return name
    if expect == 'kiss':
        # KISS streams start with FEND (0xC0). Printable text on a KISS port is a client of the
        # wrong kind (or a scanner); only judged after a few bytes.
        if data[0] != 0xC0 and len(data) >= 4:
            printable = sum(1 for b in data[:64] if 32 <= b < 127 or b in (9, 10, 13))
            if printable >= len(data[:64]) * 0.9:
                return 'text_on_kiss'
    return ''


def describe(name: str) -> str:
    """ Short English label (GUI/CLI translate the rule, this is the detail). """
    return {
        'http': 'HTTP request', 'ssh': 'SSH handshake', 'sip': 'SIP request', 'rtsp': 'RTSP request',
        'redis': 'Redis command', 'tls': 'TLS handshake', 'rdp': 'RDP handshake',
        'smb': 'SMB request', 'mqtt': 'MQTT connect', 'socks5': 'SOCKS5 request', 'socks4': 'SOCKS4 request',
        'text_on_kiss': 'text on a KISS port',
        'tls_on_plain': 'TLS handshake on a plain HTTP port', 'http_connect': 'HTTP CONNECT (proxy test)',
    }.get(name, name)
