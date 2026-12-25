"""
TNC terminal window, PRIO 35d (Tk free): readable lines from the host mode tap (ax25/ax25_ports/tnc_emu/hosttap.py).

  -> ch 1 CMD  C MD1ABC              computer -> TNC (WA8DED block: channel, command or data)
  -> ch 1 DATA 5: hallo^M
  <- ch 1 MSG  CONNECTED to MD1ABC   TNC -> computer (code names of the spec, §8.2)
Control bytes are shown as ^X, text as latin-1 (one byte per character, like the terminal). The decoder keeps
nothing but the partial block of each direction; the lines go to the window only (never to a log or file).
"""
from ax25.ax25_ports.tnc_emu.host_const import (
    C_OK, C_MSG, C_ERR, C_STATUS, C_MON_HEAD, C_MON_HEAD_INFO, C_MON_INFO, C_CONN_INFO, IN, OUT,
)
from ax25.ax25_ports.tnc_emu.hostmode import HostParser, HostReader   # block codec, no I/O (IMPORT_PURE, R62)

CODE_NAMES = {C_OK: 'OK', C_MSG: 'MSG', C_ERR: 'ERR', C_STATUS: 'STAT', C_MON_HEAD: 'MONH', C_MON_HEAD_INFO: 'MONHI',
              C_MON_INFO: 'MONI', C_CONN_INFO: 'DATA'}
POLL_CMDS = (b'G', b'G0', b'G1')        # general poll of the host program (spec §8.6)
ARROW = {IN: '->', OUT: '<-'}


def show(data: bytes) -> str:
    """ bytes -> one line of text: control bytes as ^X, 0x7F as ^?, the rest latin-1 """
    out = []
    for byte in bytes(data):
        if byte < 0x20:
            out.append('^' + chr(byte + 0x40))
        elif byte == 0x7F:
            out.append('^?')
        else:
            out.append(chr(byte))
    return ''.join(out)


class HostTrace:
    def __init__(self, hide_polls: bool = True):
        self.hide_polls = hide_polls
        self._parser = HostParser()
        self._reader = HostReader()
        self.hidden = 0             # polls and empty OK answers not shown

    def _line(self, direction, channel, kind, data=b'') -> str:
        text = f'{ARROW[direction]} ch{channel:>3} {kind:<5}'
        return f'{text} {show(data)}' if data else text.rstrip()

    def _in(self, data: bytes) -> list:
        lines = []
        for block in self._parser.feed(data):
            if block.is_cmd and self.hide_polls and block.data.strip().upper() in POLL_CMDS:
                self.hidden += 1
                continue
            if block.is_cmd:
                lines.append(self._line(IN, block.channel, 'CMD', block.data))
            else:
                lines.append(self._line(IN, block.channel, f'D{len(block.data)}', block.data))
        return lines

    def _out(self, data: bytes) -> list:
        lines = []
        try:
            answers = self._reader.feed(data)
        except ValueError:
            # not a host mode answer (the session just left host mode, or the tap began inside an answer)
            raw, self._reader = bytes(self._reader._buf), HostReader()
            return [f'{ARROW[OUT]} ?     {raw[:64].hex(" ")}']
        for channel, code, payload in answers:
            if code == C_OK and not payload and self.hide_polls:
                self.hidden += 1
                continue
            lines.append(self._line(OUT, channel, CODE_NAMES.get(code, str(code)), payload))
        return lines

    def decode(self, chunks) -> list:
        """ [(direction, bytes)] from HostTap.take() -> lines """
        lines = []
        for direction, data in chunks:
            lines += self._in(data) if direction == IN else self._out(data)
        return lines
