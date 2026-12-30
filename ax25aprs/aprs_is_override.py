"""
PoPT's additions on top of aprslib (imported, not copied):

- parse(): aprslib.parse() plus formats aprslib rejects, which PoPT shows (receive/display only, see
  ax25aprs/aprs_dec.parse_aprs_with_fallback and APRS_FALLBACK_FORMATS):
    * 'T#...' telemetry report                 -> format 'telemetry', 'telemetry_raw' = body
    * '<...IGATE,...' IGate status             -> format 'igate', 'status' = body after '<', 'raw' = body only
    * other '<...' (station capabilities)     -> 'beacon' ('text' = body) to a destination aprslib takes for
                                                  a beacon, else aprslib's 'format is not supported'
    * other 'T...': read like a body without a data type identifier
  A body without a data type identifier (first character none of APRS_TYPE_IDS) is read the way aprslib
  reads it: a position found in the first characters ('!'), else aprslib's 'beacon'/'format is not
  supported'. PoPT turns those last two into format 'unknown' with 'body' = the body without its first
  character.
  Everything else is aprslib's result or aprslib's exception, unchanged.
- APRS_IS: aprslib.IS that uses parse() for the stream and a short connect timeout (CONNECT_TIMEOUT), so a
  login still running at shutdown ends quickly.
"""
import select
import socket

import aprslib
from aprslib.exceptions import ConnectionDrop, LoginError
from aprslib import ParseError, UnknownFormat  # noqa: F401  (re-exported for callers)
from aprslib.parsing import _unicode_packet, parse_header  # noqa: F401  (_unicode_packet: used by aprs_dec)
from ax25aprs import aprs_parse_safe

# APRS 1.0.1 data type identifiers (ch. 5) that aprslib parses or rejects by name, without the unused ones;
# '<' and 'T' are handled here (see parse()).
APRS_TYPE_IDS = frozenset("!#$%&'()*+,-./:;=>?@[\\]^_`{}")
TELEMETRY_PREFIX = 'T#'
IGATE_STATUS_TYPE = '<'
IGATE_STATUS_MARK = 'IGATE,'
# stands in for the first character when a body is to be read as one without a data type identifier
_NO_TYPE = '0'
# a body without a data type identifier and without a position: aprslib's answer tells beacon destinations
_BEACON_PROBE = _NO_TYPE + 'probe'


def _split(packet):
    """ (text, head, body) of a packet (str or bytes); text without the line end, like aprslib's 'raw' """
    if isinstance(packet, bytes):
        packet = _unicode_packet(packet)
    text = packet.rstrip('\r\n')
    head, _, body = text.partition(':')
    return text, head, body


def _for(error, text):
    """ an aprslib exception from a stand-in body, told about the real packet """
    error.packet = text
    return error


def _without_type(text, head, body):
    """ aprslib's reading of the body as one without a data type identifier: (result or None, UnknownFormat
    or None). ParseError is raised like aprslib does. """
    try:
        parsed = aprs_parse_safe.parse(f'{head}:{_NO_TYPE}{body[1:]}')
    except UnknownFormat as ex:
        return None, _for(ex, text)
    except ParseError as ex:
        raise _for(ex, text)
    parsed['raw'] = text
    if parsed.get('format') == 'beacon':
        parsed['text'] = body
    return parsed, None


def _capabilities(text, head, body):
    """ '<' other than IGate status: 'beacon' to a beacon destination, else UnknownFormat (aprslib's own) """
    try:
        aprs_parse_safe.parse(f'{head}:{_BEACON_PROBE}')
    except UnknownFormat as ex:
        return None, _for(ex, text)
    return dict(parse_header(head), raw=text, format='beacon', text=body), None


def parse(packet):
    """ aprslib.parse() with PoPT's additions (module docstring). Raises like aprslib.parse(). """
    try:
        parsed, error = aprs_parse_safe.parse(packet), None      # ParseError (header, empty body): raised as is
    except UnknownFormat as ex:
        parsed, error = None, ex
    text, head, body = _split(packet)
    kind = body[:1]
    if kind in APRS_TYPE_IDS:
        pass
    elif body.startswith(TELEMETRY_PREFIX):
        return dict(parse_header(head), raw=text, format='telemetry', telemetry_raw=body)
    elif kind == IGATE_STATUS_TYPE and IGATE_STATUS_MARK in body:
        return dict(parse_header(head), raw=body, format='igate', status=body[1:])
    else:
        if kind == IGATE_STATUS_TYPE:
            parsed, error = _capabilities(text, head, body)
        elif kind == 'T':
            parsed, error = _without_type(text, head, body)
        if kind != IGATE_STATUS_TYPE and (parsed is None or parsed.get('format') == 'beacon'):
            return dict(parse_header(head), raw=text, format='unknown', body=body[1:])
    if error is not None:
        raise error
    return parsed


LOGIN_FILTER_MAX = 512


def _one_line(value) -> str:
    """ value without control characters (login line, SECURITY>APRS-14) """
    return ''.join(ch for ch in str(value or '') if ch >= ' ' and ch != '\x7f')


class APRS_IS(aprslib.IS):
    """ aprslib.IS with PoPT's parse() and a short connect timeout """
    CONNECT_TIMEOUT = 5     # s; aprslib waits longer

    def __init__(self, callsign, passwd, host, port, skip_login):
        super().__init__(callsign, passwd=passwd, host=host, port=port, skip_login=skip_login)
        self._parse = parse

    def _send_login(self):
        """ aprslib 0.7.2 _send_login with 'vers PoPT <VER>' instead of 'vers aprslib 0.7.2' (B1, audit N8/13:
        APRS-IS servers show the software of a client); everything else as aprslib (one answer line, checks) """
        from cfg.constant import VER
        # SECURITY>APRS-14 KANN 1: no control character (a CR/LF would be a second line to the server), filter
        # at most LOGIN_FILTER_MAX characters
        call, passwd = _one_line(self.callsign), _one_line(self.passwd)
        flt = _one_line(self.filter)[:LOGIN_FILTER_MAX]
        login_str = f"user {call} pass {passwd} vers PoPT {VER}{(' filter ' + flt) if flt else ''}\r\n"
        self.logger.info("Sending login information")
        try:
            self._sendall(login_str)
            self.sock.settimeout(5)
            test = self.sock.recv(len(login_str) + 100)
            test = test.decode('latin-1').rstrip()
            self.logger.debug("Server: %s", test)
            _, _, callsign, status, _ = test.split(' ', 4)
            if callsign == "":
                raise LoginError("Server responded with empty callsign???")
            if callsign != self.callsign:
                raise LoginError("Server: %s" % test)
            if status != "verified," and self.passwd != "-1":
                raise LoginError("Password is incorrect")
            self.logger.info("Login successful (receive only)" if self.passwd == "-1" else "Login successful")
        except LoginError as e:
            self.logger.error(str(e))
            self.close()
            raise
        except Exception:
            self.close()
            self.logger.error("Failed to login")
            raise LoginError("Failed to login")

    def _open_socket(self):
        self.sock = socket.create_connection(self.server, self.CONNECT_TIMEOUT)

    def _socket_readlines(self, blocking=False):
        """ aprslib 0.7.2 logs a socket error of recv() and reads on. After our shutdown() (close, watchdog)
        Windows raises such an error (WSAESHUTDOWN) where Linux returns b'': the consumer looped for ever, its
        thread ais_rx_task stayed alive and every new login failed ('already running', R69 live log). Here every
        socket error ends the stream (ConnectionDrop, as aprslib does for b''); only 'nothing to read yet'
        reads on. Same lines as aprslib otherwise. """
        try:
            self.sock.setblocking(0)
        except (OSError, AttributeError) as ex:      # closed (fd -1) or no socket any more
            raise ConnectionDrop(f"connection dropped ({ex})")
        newline = b'\r\n'
        while True:
            try:
                select.select([self.sock], [], [], None if blocking else 0)
                short_buf = self.sock.recv(4096)
            except (BlockingIOError, InterruptedError):
                if not blocking and len(self.buf) == 0:
                    break
                continue
            except (OSError, ValueError, AttributeError) as ex:    # shut down, reset, closed under us
                raise ConnectionDrop(f"connection dropped ({ex})")
            if not short_buf:
                raise ConnectionDrop("connection dropped")
            self.buf += short_buf
            while newline in self.buf:
                line, self.buf = self.buf.split(newline, 1)
                yield line

    def _sendall(self, line):
        """ Fehlerjagd r42: aprslib.sendall() closes the socket on a send error. Under a running consumer
        that close() does not wake its select() on Linux (GUI>APRS-14): the consumer thread stayed blocked.
        Here the socket is shut down instead - the consumer wakes, ends and closes it; without a consumer the
        caller closes it (APRSmain.ais_tx). aprslib.ConnectionError is no socket error: aprslib passes it on
        without its own close(). """
        try:
            super()._sendall(line)
        except OSError as ex:
            self._connected = False
            sock = self.sock
            if sock is not None:
                try:
                    sock.shutdown(socket.SHUT_RDWR)
                except OSError:     # already shut down or never connected: nothing left to wake
                    pass
            raise aprslib.ConnectionError(str(ex))
