""" CLI of a converse host link (Ping-Pong) on an AX.25 connection.

Set by cli/LocalConverse.py on outgoing links (we dial the partner) and by ConverseCLI for
incoming ones (the partner typed 'convers'). It only assembles lines and hands them to the
converse; nothing is answered by a CLI. The bytes are not decoded here (0xFF 0x80 framing).
"""
from cli.cli_frontends.cliNONE import NoneCLI

CLI_TYP_CONV_LINK = 'Task: CONV'
LINK_MAX_LINE     = 2048        # TNN cnvinbuf


class LineAssembler:
    """ Complete lines from frames (CR, LF or CRLF), rest kept; BS deletes, ESC dropped (TNN) """

    def __init__(self, max_line: int = LINK_MAX_LINE):
        self._buf = b''
        self._max = max_line

    def feed(self, data: bytes) -> list:
        data = self._buf + bytes(data).replace(b'\r\n', b'\r').replace(b'\n', b'\r')
        parts = data.split(b'\r')
        self._buf = parts.pop()
        if len(self._buf) > self._max:
            parts.append(self._buf[:self._max])
            self._buf = b''
        return [self._edit(line) for line in parts if line]

    def reset(self):
        """ Drop an incomplete line (e.g. the node prompt of the partner, it has no CR) """
        self._buf = b''

    @staticmethod
    def _edit(line: bytes) -> bytes:
        if b'\x08' not in line and b'\x1b' not in line:
            return line
        out = bytearray()
        for c in line:
            if c == 0x08:
                if out:
                    out.pop()
            elif c != 0x1b:
                out.append(c)
        return bytes(out)


class ConverseLinkCLI(NoneCLI):
    cli_name    = CLI_TYP_CONV_LINK
    service_cli = True

    def __init__(self, connection, converse):
        self._converse   = converse
        self._lines      = LineAssembler()
        self._connection = connection
        super().__init__(connection)

    def reset_input(self):
        self._lines.reset()

    def cli_exec(self, inp=b''):
        for line in self._lines.feed(inp):
            if not self._converse.link_line(self._connection, line):
                break
        return ''

    def change_cli_state(self, state: int):
        return      # no C-text, no prompt

    def cli_cron(self):
        return

    def cli_conn_cleanup(self):
        self._converse.link_lost(self._connection)
