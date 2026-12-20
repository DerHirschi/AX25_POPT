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
    if data[:5] == b'\x05\x01\x00' or data[:3] == b'\x05\x02\x00':
        return 'socks5'
    if data[:1] == b'\x04' and data[1:2] in (b'\x01', b'\x02') and len(data) >= 9:
        return 'socks4'
    return ''


def probe(data: bytes, expect: str = 'any') -> str:
    """ Name of a foreign protocol seen in the first bytes, '' if nothing suspicious. """
    if not data:
        return ''
    data = bytes(data[:256])
    name = _binary_signature(data)
    if name:
        return 'tls_on_plain' if expect == 'http' and name == 'tls' else name
    line = _first_line(data)
    for name, prefixes, marker in _TEXT_SIGNATURES:
        for prefix in prefixes:
            if data.startswith(prefix) and (not marker or marker in line):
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
