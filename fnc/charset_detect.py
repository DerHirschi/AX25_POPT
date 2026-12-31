"""
GCV-55 / GCV-64 (user decision 31.12., KOORDINATION>PLAN-AUTOMATION-53/55): the charset of a station is found from
what it sends - only on a clear finding; when unclear nothing changes (better no change than a wrong one).

    detect_bytes(raw) -> 'UTF-8' | 'CP437' | 'LATIN_1' | None
        one text at once (also DEV-BBS, mails, PRIO 211). None: nothing above 0x7F, or not clear (a mixture of the
        CP437 and the Latin-1 umlauts, or 8-bit bytes that are neither)

    detect = CharsetDetect()
    detect.feed(frame_bytes)  -> the same answer for a stream of frames; a UTF-8 sequence cut by a frame end waits
        for the next frame. A clear answer stays for the rest of the connection; a mixture ends the detection (None).

Rules:
  - valid UTF-8 with bytes above 0x7F                                  -> UTF-8
  - else the German umlauts decide:  CP437   81 84 8E 94 99 9A E1      (ü ä Ä ö Ö Ü ß)
                                     Latin-1 C4 D6 DC E4 F6 FC DF      (Ä Ö Ü ä ö ü ß; cp1252 the same)
    only bytes of one set -> that set; both, or none of them -> not clear

    decide(src, current, found) -> (encoding, src) | None
        what the CLI stores: a value set by hand (src 'manual') is never changed, and so is an old entry (src '')
        whose charset is not the class default (stored before GCV-55, KOORDINATION>PLAN-AUTOMATION-55 point 1);
        the finding wins over the hint of the station ID ('sid').
    may_change(src, current) -> bool   the same rule for the session

ENCODING_SRC values of the user DB field Client.encoding_src: '' (never set: class default or an old entry),
'sid' (from the digit of the station ID), 'auto' (found here), 'manual' (UM, ENCODER, the user DB window).

Standard library only, no Tk (Python >= 3.8).
"""
import codecs

UTF8, CP437, LATIN_1 = 'UTF-8', 'CP437', 'LATIN_1'      # names as cfg.constant.STATION_ID_ENCODING
DEFAULT = CP437                                          # UserDB Client.Encoding (B19, frozen)
SRC_NONE, SRC_SID, SRC_AUTO, SRC_MANUAL = '', 'sid', 'auto', 'manual'
ENCODING_SRC = (SRC_NONE, SRC_SID, SRC_AUTO, SRC_MANUAL)
CP437_UML = frozenset(b'\x81\x84\x8e\x94\x99\x9a\xe1')
LATIN_UML = frozenset(b'\xc4\xd6\xdc\xe4\xf6\xfc\xdf')
MAX_WAIT = 3            # bytes of a cut UTF-8 sequence that may wait for the next frame


def norm(enc) -> str:
    name = str(enc or '')
    try:
        return codecs.lookup('latin-1' if name.upper().replace('-', '_') == 'LATIN_1' else name).name
    except LookupError:
        return name.upper()


def _eight_bit(high: bytes):
    cp = any(b in CP437_UML for b in high)
    la = any(b in LATIN_UML for b in high)
    if cp == la:
        return None
    return CP437 if cp else LATIN_1


def detect_bytes(raw):
    """ one whole text: 'UTF-8' | 'CP437' | 'LATIN_1' | None. Never raises. """
    try:
        raw = bytes(raw or b'')
    except (TypeError, ValueError):
        return None
    high = bytes(b for b in raw if b > 0x7F)
    if not high:
        return None
    try:
        raw.decode('utf-8', 'strict')
        return UTF8
    except UnicodeDecodeError:
        return _eight_bit(high)


class CharsetDetect:
    """ the stream form of detect_bytes (frames of one connection) """
    __slots__ = ('_dec', '_utf8_ok', '_high', 'result', 'done')

    def __init__(self):
        self._dec = codecs.getincrementaldecoder('utf-8')('strict')
        self._utf8_ok = True
        self._high = bytearray()
        self.result = None
        self.done = False           # True: clear answer, or a mixture (then result stays None)

    def feed(self, data: bytes):
        """ the answer once clear, else None. Never raises. """
        if self.done or not data:
            return self.result
        data = bytes(data)
        high = bytes(b for b in data if b > 0x7F)
        if not high and not (self._utf8_ok and self._dec.getstate()[0]):
            return None
        self._high += high
        if self._utf8_ok:
            try:
                text = self._dec.decode(data)
            except UnicodeDecodeError:
                self._utf8_ok = False
            else:
                if any(ord(c) > 0x7F for c in text):
                    return self._end(UTF8)
                if len(self._dec.getstate()[0]) <= MAX_WAIT:
                    return None             # a cut sequence waits for the next frame
                self._utf8_ok = False
        cp = any(b in CP437_UML for b in self._high)
        la = any(b in LATIN_UML for b in self._high)
        if cp and la:
            return self._end(None)          # a mixture: not clear, the detection ends
        if cp or la:
            return self._end(CP437 if cp else LATIN_1)
        return None                         # 8-bit bytes, but no umlaut yet: wait

    def _end(self, result):
        self.result, self.done = result, True
        return result


def may_change(src: str, current: str) -> bool:
    """ the finding may change this station's charset (session and entry) """
    return not (src == SRC_MANUAL or (src == SRC_NONE and norm(current) != norm(DEFAULT)))


def decide(src: str, current: str, found: str):
    """ (encoding, src) to store, or None to leave the entry as it is """
    if not found or not may_change(src, current):
        return None
    if norm(current) == norm(found):
        return (current, SRC_AUTO) if src != SRC_AUTO else None
    return found, SRC_AUTO


def sid_may_set(src: str) -> bool:
    """ the digit of the station ID is a hint: it sets the charset unless a hand value or a finding is stored """
    return src not in (SRC_MANUAL, SRC_AUTO)
