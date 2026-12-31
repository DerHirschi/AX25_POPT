"""
The line end rule of PoPT (doc/protokolle/zeilenende.md, KOORDINATION>CORE-287): receiving, CR is the line end of
packet radio; CR LF (DOS) and LF CR are ONE line end, a bare LF (Unix) is one too. CR CR / CR LF CR LF stay an
empty line (data). Across frames the same: a frame ending in CR and the next starting with LF is one line end, a
piece without line end waits for the rest. Sending: CR on the line (callers keep the protocol exceptions).
Never for binary data (AutoBIN, YAPP, DIDADIT, 7PLUS raw, COMP): callers do not hand it in.
No Tk, no I/O; Python 3.8.
"""
import re

CR = b'\r'
LF = b'\n'
# leftmost alternative first: CR LF and LF CR are one line end each, then a single CR or LF
_EOL = re.compile(rb'\r\n|\n\r|\r|\n')
_PAIR = {13: 10, 10: 13}


def to_cr(data: bytes) -> bytes:
    """ Every line end (CR LF, LF CR, CR, LF) as one CR: the form PoPT sends and compares """
    return _EOL.sub(CR, bytes(data or b''))


def split_lines(data: bytes) -> tuple:
    """ (complete lines without their line end, tail without line end) of one piece of text """
    parts = _EOL.split(bytes(data or b''))
    return parts[:-1], parts[-1]


class LineSplitter:
    """ The rule across frames: feed() returns the complete lines (without line end) as soon as their line end
        is there - a line ending in CR runs at once, the LF of a CR LF cut by the frame border is dropped when it
        comes (and the CR of an LF CR). A piece without line end waits (tail). """

    def __init__(self):
        self._tail = b''
        self._open = None       # the single CR or LF that ended the last piece: its partner may follow

    @property
    def tail(self) -> bytes:
        return self._tail

    def reset(self):
        self._tail, self._open = b'', None

    def feed(self, data: bytes) -> list:
        data = bytes(data or b'')
        if not data:
            return []
        if self._open is not None and not self._tail and data[0] == _PAIR[self._open]:
            data = data[1:]
        self._open = None
        text = self._tail + data
        lines, self._tail = split_lines(text)
        if lines and not self._tail:
            last = None
            for last in _EOL.finditer(text):
                pass
            if last is not None and len(last.group()) == 1:
                self._open = text[-1]       # a single CR or LF at the very end: unpaired so far
        return lines
