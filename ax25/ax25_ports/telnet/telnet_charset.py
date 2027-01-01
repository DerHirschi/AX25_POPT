"""
KOORDINATION>CORE-325 (user 01.01., live): the charset of an onward link of a Telnet user. A Telnet client is a UTF-8
terminal; a node or box the user connects onward from the node sends CP437 or Latin-1, and the link passed those bytes
on as they were - the terminal dropped every umlaut ("nchste", "Kanle").

    bridge = LinkCharset()                      # one per link of a Telnet user (the pair telnet conn <-> station)
    to_client = bridge.down(data)               # station -> Telnet client
    to_station = bridge.up(data)                # Telnet client -> station

down: the data of the station are sorted by fnc/charset_detect.CharsetDetect (UTF-8, CP437 or Latin-1, only on a
clear finding; a finding stays for the rest of the link, later ASCII changes nothing). Found CP437 or Latin-1: the
text goes to the client in CLIENT (UTF-8). up: the input of the client (UTF-8) goes to the station in its found charset
(a character it does not have: '?'). Nothing found yet, UTF-8 found, or not clear: both ways unchanged (as before).

Text only: a file transfer or binary protocol head in either direction (#BIN# AutoBIN, #DIDADIT#, YAPP ENQ SOH,
7PLUS go_7+., //COMP and #HUF# compression) ends the conversion for the rest of the link; so does off() (the link
runs TRANSMIT-BINARY, a transfer or a forward, checked by the connection). Better no change than a wrong one.
Standard library and fnc only, no Tk (Python >= 3.8). Never raises.
"""
import codecs

from cfg.logger_config import logger
from fnc.charset_detect import CharsetDetect, UTF8, norm

CLIENT = 'UTF-8'                # the Telnet client's charset (R83: fixed, the option of the port is R84)
# heads of data that must go byte for byte (the same as the gate of the file transfer heads, comp.md 3.x / 7plus.md)
BINARY_HEADS = (b'#BIN#', b'#DIDADIT#', b'\x05\x01', b' go_7+.', b'//COMP 1', b'//COMP ON', b'#HUF:')
_TAIL = max(len(head) for head in BINARY_HEADS) - 1        # a head cut by the chunk border


class LinkCharset:
    def __init__(self, client: str = CLIENT, tag: str = ''):
        self.client = client
        self._tag = tag
        self._detect = CharsetDetect()
        self.station = None             # the found charset of the station (None: not yet / not clear)
        self.active = True              # False: no conversion any more (binary head or off())
        self._tails = {'down': b'', 'up': b''}
        self._up_dec = codecs.getincrementaldecoder('utf-8')('strict')

    # ------------------------------------------------------------------ API
    def off(self, why: str):
        if self.active:
            self.active = False
            logger.info(f'{self._tag}Telnet charset: off ({why}), the link passes bytes unchanged')

    def down(self, data) -> bytes:
        """ station -> client """
        data = bytes(data or b'')
        if not data or not self._text(data, 'down'):
            return data
        try:
            if not self._detect.done:
                found = self._detect.feed(data)
                if found is not None:
                    self.station = found
                    logger.info(f'{self._tag}Telnet charset: the station sends {found}')
            if not self._converts():
                return data
            return data.decode(self._codec(self.station), 'replace').encode(self.client, 'replace')
        except Exception as ex:     # noqa: BLE001  the data go on unchanged
            logger.error(f'{self._tag}Telnet charset down: {ex!r}')
            return data

    def up(self, data) -> bytes:
        """ client -> station """
        data = bytes(data or b'')
        if not data or not self._text(data, 'up'):
            return data
        if not self._converts():
            return data
        try:
            text = self._up_dec.decode(data)
        except UnicodeDecodeError:
            self._up_dec.reset()
            return data             # the client sends no UTF-8: as it is
        try:
            return text.encode(self._codec(self.station), 'replace')
        except Exception as ex:     # noqa: BLE001
            logger.error(f'{self._tag}Telnet charset up: {ex!r}')
            return data

    # ------------------------------------------------------------------ helpers
    def _converts(self) -> bool:
        return self.active and self.station is not None and norm(self.station) not in (norm(UTF8), norm(self.client))

    def _text(self, data: bytes, way: str) -> bool:
        """ False once a binary head was seen (this chunk included) """
        if not self.active:
            return False
        seen = self._tails[way] + data
        self._tails[way] = seen[-_TAIL:]
        for head in BINARY_HEADS:
            if head in seen:
                self.off(f'{way}: {head!r}')
                return False
        return True

    @staticmethod
    def _codec(enc: str) -> str:
        return 'latin-1' if norm(enc) == norm('LATIN_1') else str(enc)


def link_charset(conn, other):
    """ the LinkCharset of a link of a Telnet user: (bridge, telnet_side_is_conn) or (None, False). The bridge lives
        on the telnet side connection and belongs to this one link (a new LINK_Connection gets a new one). Both ends
        on a Telnet port (two UTF-8 clients), or neither: None. """
    tn_conn = _is_telnet(conn)
    tn_other = _is_telnet(other)
    if tn_conn == tn_other:
        return None, False
    side = conn if tn_conn else other
    peer = other if tn_conn else conn
    bridge = side.__dict__.get('_tn_charset')
    if bridge is None or bridge[0] is not peer:
        bridge = (peer, LinkCharset(tag=f"{getattr(side, 'to_call_str', '')}: "))
        side.__dict__['_tn_charset'] = bridge
    lc = bridge[1]
    if lc.active:
        why = _binary_now(side, peer)
        if why:
            lc.off(why)
    return lc, tn_conn


def _is_telnet(conn) -> bool:
    return getattr(getattr(conn, 'own_port', None), 'port_kind', '') == 'TELNET'


def _binary_now(side, peer) -> str:
    """ a reason the link runs no text now, '' else """
    port = getattr(side, 'own_port', None)
    transparent = getattr(port, 'prp_transparent', None)
    try:
        if callable(transparent) and transparent(getattr(side, 'to_call_str', '')):
            return 'TRANSMIT-BINARY'
    except Exception:       # noqa: BLE001  a port without sessions: no binary mode
        pass
    for conn in (side, peer):
        if getattr(conn, 'ft_obj', None) is not None:
            return 'file transfer'
        if getattr(conn, 'pipe', None) is not None:
            return 'pipe'
        if getattr(conn, 'bbs_connection', None) is not None:
            return 'forward'
    return ''
