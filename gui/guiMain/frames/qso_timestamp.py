"""QSO window: time stamp before each line (sketch accepted by the user 22.12.; the checkbox was there but dead).

Per channel (ChVars.timestamp_opt, the 'Time' checkbox in the upper status bar, saved with the channel). A stamp is
put before the first character of every line that starts in the received or sent text - not before the
continuation lines the window wraps itself, and not into what is spoken (text to speech).
"""
import time

FORMAT = '%H:%M '


def now_text(now=None) -> str:
    return time.strftime(FORMAT, time.localtime(time.time() if now is None else now))


def stamp(text: str, at_line_start: bool, stamp_text: str):
    """ (text with stamps, whether the next text starts a line). CR, LF and CR LF end a line. """
    if not text:
        return text, at_line_start
    out = []
    for ch in text:
        if at_line_start and ch not in '\r\n':
            out.append(stamp_text)
            at_line_start = False
        out.append(ch)
        if ch in '\r\n':
            at_line_start = True
    return ''.join(out), at_line_start


class Stamper:
    """ the line state of each channel (does a new line start with the next text?) """
    def __init__(self):
        self._at_start = {}

    def apply(self, ch_index: int, text: str, now=None) -> str:
        out, self._at_start[ch_index] = stamp(text, self._at_start.get(ch_index, True), now_text(now))
        return out

    def apply_segments(self, ch_index: int, segments: list, now=None) -> list:
        """ ANSI segments [(text, style)]: the stamp is a segment of its own without style (R82 user screenshot:
            a colour without reset goes on in the next line, the stamp before it stays plain) """
        stamp_text = now_text(now)
        at_start = self._at_start.get(ch_index, True)
        out = []
        for seg, style in segments:
            part = []
            for ch in seg:
                if at_start and ch not in '\r\n':
                    if part:
                        out.append((''.join(part), style))
                        part = []
                    out.append((stamp_text, None))
                    at_start = False
                part.append(ch)
                if ch in '\r\n':
                    at_start = True
            if part:
                out.append((''.join(part), style))
        self._at_start[ch_index] = at_start
        return out

    def reset(self, ch_index: int):
        """ switched on: the next text starts a line with a stamp """
        self._at_start[ch_index] = True
