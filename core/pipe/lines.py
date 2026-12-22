"""
Line ends of a pipe in line mode 'text' (PRIO 60 S8, cfg/pipe_cfg.LINE_MODES, pipe_parm_line_mode).

On air the line end is CR (packet radio); at the backend it is LF. A CR LF pair becomes one line end in either
direction, also when the pair is split over two chunks (the converter keeps whether the last byte was CR).
Never longer than the input, so a converted chunk always fits where the raw one did. Python >= 3.8.
"""
CR, LF = 0x0D, 0x0A


class LineEnds:
    """ one direction: every CR, LF and CR LF becomes `end` (one byte) """
    def __init__(self, end: bytes):
        self._end = end[0]
        self._after_cr = False

    def convert(self, data: bytes) -> bytes:
        out = bytearray()
        after_cr = self._after_cr
        for byte in data:
            if byte == LF and after_cr:
                after_cr = False                # second half of CR LF: already written
                continue
            after_cr = byte == CR
            out.append(self._end if byte in (CR, LF) else byte)
        self._after_cr = after_cr
        return bytes(out)


def to_backend() -> LineEnds:
    """ AX.25 -> backend: CR / CR LF -> LF """
    return LineEnds(b'\n')


def to_ax25() -> LineEnds:
    """ backend -> AX.25: LF / CR LF -> CR """
    return LineEnds(b'\r')
