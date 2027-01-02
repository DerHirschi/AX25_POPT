"""
ANSI on the line (R82, doc/protokolle/cli_station_ident_login.md 2.5): the send filter for a peer that shows no
ANSI, and the decision whether a peer shows it. Tk-free, standard library only (Python >= 3.8).

The filter works on the bytes that go out and knows only the 7-bit ESC forms: in the station's encoding the bytes
0x80-0x9f are characters (CP437 letters, UTF-8 continuation bytes), not C1 controls - unlike the QSO window's
decoder (gui/gui_classes/ansi_model, which reads text), it never touches them.

    AnsiStrip().feed(data) -> bytes      one per connection: a sequence cut between two texts is held (PENDING_MAX)
                                         and removed with its rest; .removed tells whether a feed dropped anything
    strip_ansi_bytes(data, utf8) -> bytes   one text on its own (beacons): a sequence cut off at its end goes too
    peer_shows_ansi(user_ansi, ident, stored, station)   the decision of 2.5 (user DB 'ansi', this link's ID,
                                         software_str, the own station's switch 'send ANSI' - R83-2 D5)
    own_station_sends_ansi(conn)         that switch of the own station the connection runs over (factory: off)
    announce_peer_ansi(conn, events)     once per link: event peer_ansi when the peer has A or user DB 'yes'

With utf8=True (the station's user DB Encoding is UTF-8) the C1 controls as UTF-8 (C2 80..C2 9F) go too
(SECURITY>CORE-184 KANN); in another encoding those bytes are characters and stay. BB-03: the check holds after
every state (a byte ending a broken sequence is text from the normal state), and a C2 without a continuation byte
goes (invalid UTF-8) - every C2 that goes out is followed by A0..BF, the output never has C2 80..9F.
Removed: CSI  ESC [ params intermediates final,  OSC  ESC ] ... BEL or ESC \\,  DCS/SOS/PM/APC  ESC P|X|^|_ ... ESC \\,
the other escapes ESC intermediates final, and a single ESC. A CSI or two-byte escape broken by another byte (CR,
LF, a letter outside the grammar) ends there: the ESC part goes, the byte stays. Kept: every other byte (BEL, CR,
LF, TAB ...).
"""

from fnc.station_id_fnc import split_ident     # pure (no CLI): ansi_strip is loaded by pure modules (BBS beacon)

ESC = 0x1B
BEL = 0x07
PENDING_MAX = 64        # an unfinished sequence held between two texts; longer: dropped, the rest is text again
SW_IDS = ('PoPT', 'PoPTNode', 'PoPT-Conv')      # = cfg.constant.COMP_OFFER_SW_IDS (A only from these, like C)
ANSI_VALUES = ('auto', 'yes', 'no')
# R83-2 D5 (user 02.01.): switch 'send ANSI' of each own station (its station config, settings > station); on = auto
# as before (A in the peer's {..} / stored software_str), off or missing = no ANSI unless the user DB says 'yes'
STAT_ANSI_KEY = 'stat_parm_ansi'

_NORMAL, _ESC, _CSI, _STR, _STR_ESC, _C2 = range(6)
_STR_INTRO = (ord(']'), ord('P'), ord('X'), ord('^'), ord('_'))


class AnsiStrip:
    """ the send filter of one connection (state survives between feeds) """

    def __init__(self, utf8: bool = False):
        self._utf8 = bool(utf8)  # SECURITY>CORE-184 KANN: the text is UTF-8 - C1 as C2 80..9F goes too
        self._state = _NORMAL
        self._osc = False
        self._held = 0          # bytes of the unfinished sequence so far
        self.removed = False    # the last feed dropped something

    def feed(self, data) -> bytes:
        out = bytearray()
        dropped = False
        for b in bytes(data):
            took, drop = self._step(b, out)
            dropped = dropped or drop
            if not took:        # the byte ended a broken sequence: it is text again - from the normal state, so
                dropped = True  # an ESC begins anew and the C1 check (C2 80..9F) holds for it too (BB-03)
                self._state = _NORMAL
                self._held = 0
                self._step(b, out)
        self.removed = dropped or self._state not in (_NORMAL, _C2)
        return bytes(out)

    def flush(self) -> bytes:
        """ end of the text (beacon): an unfinished sequence goes, nothing is held """
        self._state = _NORMAL
        self._held = 0
        return b''

    def _begin(self):
        self._state = _ESC
        self._held = 1

    def _step(self, b, out):
        """ -> (byte taken, something dropped) """
        st = self._state
        if st == _NORMAL:
            if b == ESC:
                self._begin()
                return True, True
            if b == 0xC2 and self._utf8:
                self._state, self._held = _C2, 1        # maybe U+0080..U+009F (C1): wait for the next byte
                return True, False
            out.append(b)
            return True, False
        if st == _C2:
            self._state, self._held = _NORMAL, 0
            if 0x80 <= b <= 0x9F:
                return True, True                       # a C1 control in UTF-8: both bytes go
            if 0xA0 <= b <= 0xBF:
                out.append(0xC2)                        # another character (U+00A0..U+00BF): as it was
                out.append(b)
                return True, False
            # BB-03: no continuation byte - C2 alone is no character (invalid UTF-8) and goes; otherwise a removed
            # sequence after it (C2 ESC 85) would join C2 with the byte that ends it into a C1 control
            took, _drop = self._step(b, out)
            return took, True
        self._held += 1
        if self._held > PENDING_MAX:
            return False, True                          # too long: dropped, this byte is text again
        if st == _ESC:
            if b == ord('['):
                self._state = _CSI
            elif b in _STR_INTRO:
                self._state, self._osc = _STR, b == ord(']')
            elif 0x20 <= b <= 0x2F:
                pass                                    # intermediate byte: the final one follows
            elif 0x30 <= b <= 0x7E:
                self._state, self._held = _NORMAL, 0    # ESC <final>: done
            else:
                return False, True
            return True, True
        if st == _CSI:
            if 0x20 <= b <= 0x3F:
                return True, True
            if 0x40 <= b <= 0x7E:
                self._state, self._held = _NORMAL, 0
                return True, True
            return False, True
        if st == _STR:
            if b == ESC:
                self._state = _STR_ESC
            elif b == BEL and self._osc:
                self._state, self._held = _NORMAL, 0
            return True, True
        # _STR_ESC: ESC \ ends the string; another byte after the ESC ends it too, an ESC starts anew
        if b == ord('\\'):
            self._state, self._held = _NORMAL, 0
            return True, True
        self._begin()                                   # the ESC began a new sequence: b is its next byte
        return self._step(b, out)


def strip_ansi_bytes(data, utf8: bool = False) -> bytes:
    """ one text on its own: without ESC sequences, a sequence cut off at its end included (utf8: also C1 as
    C2 80..9F; a lone C2 at the very end stays) """
    data = bytes(data)
    if ESC not in data and not (utf8 and b'\xc2' in data):
        return data
    filt = AnsiStrip(utf8=utf8)
    out = filt.feed(data)
    return out + b'\xc2' if filt._state == _C2 else out


def _ident_has_a(ident) -> bool:
    """ the '{sw-version-flags}' of a station: A from a PoPT name (2.1) """
    text = str(ident or '').strip()
    if not (text.startswith('{') and text.endswith('}')):
        return False
    parts = split_ident(text[1:-1])
    if not parts:
        return False
    software, _version, flags = parts
    return software in SW_IDS and 'A' in str(flags)


def peer_shows_ansi(user_ansi, ident=None, stored='', station: bool = True) -> bool:
    """ 2.5: user DB 'ansi' yes -> True, no -> False; auto (also unknown values): off when the own station does
    not send ANSI (station, D5), else the {..} of this link if it came (ident: its id string), else the
    software_str stored in the user DB; neither: False """
    value = str(user_ansi or 'auto').strip().lower()
    if value == 'yes':
        return True
    if value == 'no' or not station:
        return False
    if ident:
        return _ident_has_a(ident)
    return _ident_has_a(stored)


ANSI_SESSION_KEY = '_ansi_session'    # the CLI command ANSI of a guest / a call without entry: this connection only


def _user_ansi(conn, ue) -> str:
    """ the user DB 'ansi' of the peer - for this connection the value its ANSI command set if it is not stored """
    session = conn.__dict__.get(ANSI_SESSION_KEY)
    return session if session is not None else getattr(ue, 'ansi', 'auto')


def conn_shows_ansi(conn) -> bool:
    """ the decision of 2.5 for this connection (user DB / ANSI command, the peer's {..} or software_str, the own
    station's switch); never raises: any error is False (fail closed) """
    try:
        ue = getattr(conn, 'user_db_ent', None)
        return peer_shows_ansi(_user_ansi(conn, ue), _peer_ident(conn), getattr(ue, 'software_str', ''),
                               own_station_sends_ansi(conn))
    except Exception:   # noqa: BLE001  a broken stub or entry: no ANSI
        return False


def own_station_sends_ansi(conn) -> bool:
    """ D5: the switch 'send ANSI' of the own station this connection runs over (its station config, my_call).
    A call without an own station entry (the borrowed config of a node/digi call, the L4 default) and a missing
    or odd value: off. """
    d = conn.__dict__
    if d.get('_stat_cfg_borrowed'):
        return False
    cfg = d.get('_stat_cfg')
    return isinstance(cfg, dict) and cfg.get(STAT_ANSI_KEY) is True


def _peer_ident(conn) -> str:
    ident = getattr(getattr(conn, 'cli', None), 'stat_identifier', None)
    return str(getattr(ident, 'id_str', '') or '') if ident is not None else ''


def _utf8(ue) -> bool:
    """ the station's text goes as UTF-8 (user DB Encoding; none or another: no - CP437 has letters there) """
    return str(getattr(ue, 'Encoding', '') or '').upper().replace('_', '-') in ('UTF-8', 'UTF8')


def conn_text_out(conn, data) -> bytes:
    """ send_data of a connection (AX.25 and NET/ROM L4), text only (not file_trans): its own text without ESC
    sequences for a peer that shows no ANSI (2.5). A link that carries other stations' bytes (digi/node link,
    pipe, app binding, BBS forward) is never touched. One QSO note per connection. Never raises: any error sends
    the text filtered (fail closed). """
    data = bytes(data)
    try:
        d = conn.__dict__
        if getattr(conn, 'is_link', False) or getattr(conn, 'pipe', None) or \
                getattr(conn, 'bbs_connection', None) is not None or d.get('app_bind') is not None:
            return data
        filt = d.get('_ansi_strip')
        ue = getattr(conn, 'user_db_ent', None)
        if filt is None and ESC not in data and not (_utf8(ue) and b'\xc2' in data):
            return data                                 # the common case: nothing to look at
        if peer_shows_ansi(_user_ansi(conn, ue), _peer_ident(conn), getattr(ue, 'software_str', ''),
                           own_station_sends_ansi(conn)):
            d.pop('_ansi_strip', None)
            return data
        if filt is None or filt._utf8 != _utf8(ue):
            filt = d['_ansi_strip'] = AnsiStrip(utf8=_utf8(ue))
    except Exception:   # noqa: BLE001  a broken stub or entry: filter all the same (fail closed)
        return strip_ansi_bytes(data)
    out = filt.feed(data)
    if filt.removed and not d.get('_ansi_noted'):
        d['_ansi_noted'] = True
        note = getattr(conn, '_send_gui_QSO_sysMsg', None)
        if callable(note):
            note(f"*** ANSI removed: {getattr(conn, 'to_call_str', '')} shows no ANSI")
    return out


def peer_announces_ansi(user_ansi, ident='') -> bool:
    """ the channel's ANSI display switches on (2.5): user DB 'yes', or 'auto' (or unknown) and A in this link's
    {..}; the stored software_str only decides the filter, it switches nothing on """
    value = str(user_ansi or 'auto').strip().lower()
    if value == 'yes':
        return True
    return value != 'no' and _ident_has_a(ident)


def announce_peer_ansi(conn, events) -> bool:
    """ once per connection: the UI event 'peer_ansi' (ch_id, uid, gen) when the peer shows ANSI - at the connect
    (user DB 'yes') and when its {..} came (A). A channel 0 link (no window) and a link that carries other
    stations' bytes get none. Never raises. """
    try:
        d = conn.__dict__
        if events is None or d.get('_ansi_announced'):
            return False
        ch_id = int(getattr(conn, 'ch_index', 0) or 0)
        if not ch_id or getattr(conn, 'is_link', False) or getattr(conn, 'pipe', None) or \
                getattr(conn, 'bbs_connection', None) is not None or d.get('app_bind') is not None:
            return False
        ue = getattr(conn, 'user_db_ent', None)
        if not peer_announces_ansi(getattr(ue, 'ansi', 'auto'), _peer_ident(conn)):
            return False
        from core.ui_port.conn_gen import gen as conn_gen     # lazy: fnc does not load the core at import
        d['_ansi_announced'] = True
        events.publish('peer_ansi', ch_id=ch_id, uid=str(getattr(conn, 'uid', '') or ''), gen=conn_gen(conn))
        return True
    except Exception:   # noqa: BLE001  only the display switch: the filter decides by itself
        return False
