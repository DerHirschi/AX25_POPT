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
  - GCV-69: 0xB0-0xDF are the frames and blocks of CP437 (C4 = ─). A frame pattern - a run of one such byte, or a
    corner/line/block byte that is no Latin-1 umlaut - is a CP437 hint, never Latin-1. A Latin-1 umlaut counts only
    in a word: a letter right before or after it, and not in a run of the same byte
    CP437 umlaut (frames or not)        -> CP437
    Latin-1 umlaut in a word, no frames -> LATIN_1
    anything else (both, frames only, an umlaut without a word) -> not clear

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


BOX_MIN, BOX_MAX = 0xB0, 0xDF                           # CP437 frames, lines and blocks


def _letter(b) -> bool:
    return b is not None and (0x41 <= b <= 0x5A or 0x61 <= b <= 0x7A)


def _scan(raw: bytes, final: bool = True):
    """ (cp437_umlaut, box, latin_word, waiting) of a text; waiting: the last byte is a Latin-1 umlaut that needs
        the next byte (a stream that may go on) """
    cp = box = la = False
    n = len(raw)
    for i, b in enumerate(raw):
        if b < 0x80:
            continue
        if b in CP437_UML:
            cp = True
            continue
        in_box = BOX_MIN <= b <= BOX_MAX
        if b not in LATIN_UML and not in_box:
            continue
        prev = raw[i - 1] if i else None
        nxt = raw[i + 1] if i + 1 < n else None
        if in_box and (b not in LATIN_UML or prev == b or nxt == b):
            box = True                      # a frame byte, or a run of one byte (───, ▀▀)
        elif prev == b or nxt == b:
            continue                        # a run of ä/ö/ü bytes: no word
        elif not final and nxt is None:
            return cp, box, la, True        # 'ab\xc4' at the frame end: the next byte decides
        elif _letter(prev) or _letter(nxt):
            la = True
    return cp, box, la, False


def _eight_bit(raw: bytes, final: bool = True):
    """ CP437 / LATIN_1 / None for bytes that are not UTF-8; 'wait' while a stream must go on """
    cp, box, la, waiting = _scan(raw, final)
    if waiting:
        return 'wait'
    if cp and not la:
        return CP437
    if la and not cp and not box:
        return LATIN_1
    return None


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
        return _eight_bit(raw)


class CharsetDetect:
    """ the stream form of detect_bytes (frames of one connection) """
    __slots__ = ('_dec', '_utf8_ok', '_raw', '_wait', 'result', 'done')
    KEEP = 4096                     # bytes of the connection kept for the context (frames over a frame border)

    def __init__(self):
        self._dec = codecs.getincrementaldecoder('utf-8')('strict')
        self._utf8_ok = True
        self._raw = bytearray()
        self._wait = False          # an umlaut at the frame end waits for the next byte
        self.result = None
        self.done = False           # True: clear answer, or a mixture (then result stays None)

    def feed(self, data: bytes):
        """ the answer once clear, else None. Never raises. """
        if self.done or not data:
            return self.result
        data = bytes(data)
        high = bytes(b for b in data if b > 0x7F)
        if not high and not self._wait and not (self._utf8_ok and self._dec.getstate()[0]):
            return None
        self._raw += data
        if len(self._raw) > self.KEEP:
            del self._raw[:-self.KEEP]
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
        cp, box, la, waiting = _scan(bytes(self._raw), final=False)
        self._wait = waiting
        if waiting:
            return None
        if cp and la:
            return self._end(None)          # a mixture: not clear, the detection ends
        if cp:
            return self._end(CP437)
        if la and box:
            return self._end(None)          # frames and a Latin-1 word: not clear
        if la:
            return self._end(LATIN_1)
        return None                         # frames only, or 8-bit bytes without a word: wait (nothing changes)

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
