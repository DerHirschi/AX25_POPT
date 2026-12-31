"""
GCV-55 (user decision 31.12.): the charset of a station is found from what it sends.

    detect = CharsetDetect()
    detect.feed(frame_bytes)  -> None (not decided yet) | 'UTF-8' | 'CP437'

Rule: the first bytes above 0x7F decide. Is the text there valid UTF-8, the station sends UTF-8, else CP437.
A UTF-8 sequence cut by a frame end waits for the next frame (an umlaut over a frame border). Once decided, the
detector stays at its answer for the rest of the connection.

    decide(src, current, found, sid=None) -> (encoding, src) | None
        what the CLI does with a finding: a value set by hand (src 'manual') is never changed; the automatic
        finding wins over the hint of the station ID (sid); the same value only changes its source.

ENCODING_SRC values of the user DB field Client.encoding_src: '' (never set: class default or an old entry),
'sid' (from the digit of the station ID), 'auto' (found here), 'manual' (UM, ENCODER, the user DB window).

Standard library only, no Tk (Python >= 3.8).
"""
import codecs

UTF8, CP437 = 'UTF-8', 'CP437'
SRC_NONE, SRC_SID, SRC_AUTO, SRC_MANUAL = '', 'sid', 'auto', 'manual'
ENCODING_SRC = (SRC_NONE, SRC_SID, SRC_AUTO, SRC_MANUAL)
MAX_WAIT = 3            # bytes of a cut UTF-8 sequence that may wait for the next frame


def norm(enc) -> str:
    try:
        return codecs.lookup(str(enc or '')).name
    except LookupError:
        return str(enc or '').upper()


class CharsetDetect:
    __slots__ = ('_dec', 'result')

    def __init__(self):
        self._dec = codecs.getincrementaldecoder('utf-8')('strict')
        self.result = None

    def feed(self, data: bytes):
        """ the answer once found ('UTF-8' / 'CP437'), else None. Never raises. """
        if self.result is not None or not data:
            return self.result
        data = bytes(data)
        try:
            text = self._dec.decode(data)
        except UnicodeDecodeError:
            self.result = CP437
            return self.result
        if any(ord(c) > 0x7F for c in text):
            self.result = UTF8
        else:
            # only ASCII so far, or a cut sequence waiting (the decoder holds at most MAX_WAIT bytes)
            pending = self._dec.getstate()[0]
            if len(pending) > MAX_WAIT:
                self.result = CP437
        return self.result


def decide(src: str, current: str, found: str):
    """ (encoding, src) to store, or None to leave the entry as it is """
    if not found or src == SRC_MANUAL:
        return None
    if norm(current) == norm(found):
        return (current, SRC_AUTO) if src != SRC_AUTO else None
    return found, SRC_AUTO


def sid_may_set(src: str) -> bool:
    """ the digit of the station ID is a hint: it sets the charset unless a hand value or a finding is stored """
    return src not in (SRC_MANUAL, SRC_AUTO)
