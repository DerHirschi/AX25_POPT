"""
Mesh chat command of the PoPT node CLI (sysop only, see DefaultCLI.get_allowed_cmds / _mesh_console_ok):

    MESH                         mesh ports (Meshtastic, MeshCore) with state; a configured port that does not
                                 run (e.g. its package missing) as 'not started' with the reason (GCV-94)
    MESH <port>                  last 20 lines of the mesh chat of that port
    MESH <port> S <text>         text to the mesh channel of the port
    MESH <port> D <call> <text>  direct message to a node of the port's table bridge_nodes

Who may: after the SYS login or with the right 'mesh_console' (decision DEV-Koordination, MESHTASTIC>CLI-1,
RECHTE>MESHTASTIC-1). MESH is in no right level; the handler checks again (fail closed). Mesh texts are user
data: shown here, never written to the CLI log (log_args='none': length only).
"""
import textwrap

from cli.cli_modulBase import CliModulBase
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL

MESH_LINES = 20
LINE_MAX = 79

SEND_TEXTS = {
    'ok': 'sent',
    'empty': 'no text',
    'no_port': 'no mesh port',
    'bridge_off': 'text bridge off (port settings)',
    'offline': 'device not connected',
    'unknown_dest': 'call not in the node table of the port',
    'limit': 'limit reached, try again later',
    'failed': 'sending failed',
}


class CliCmdMesh(CliModulBase):
    # MESH is not in the right levels: DefaultCLI.get_allowed_cmds() adds it after the SYS login or with
    # the right 'mesh_console' (CLI_RIGHT_MESH_CONSOLE).
    CLI_CMDS = (
        CliCmd('MESH', 4, 'cmd_mesh', short='Mesh chat (Sysop) [port [S text | D call text]]', area='sysop',
               access=ACCESS_SYSOP, log_args='none', deny=(DENY_ALL,)),
    )

    def _allowed(self) -> bool:
        check = getattr(self._cliMain, '_mesh_console_ok', None)
        if not callable(check):
            return False
        try:
            return check() is True
        except Exception:
            return False

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').replace('\n', ' ').split()
        return words

    def _model(self):
        from ax25.ax25_ports.mesh.chat_model import MeshChatModel
        return MeshChatModel(self._popt_handler)

    def cmd_mesh(self):
        if not self._allowed():
            return '\r # Sysop login (SYS) or right mesh_console required\r'
        words = self._args()
        model = self._model()
        ports = model.ports()
        stopped = model.stopped_ports()     # GCV-94: configured, but not running (e.g. a package missing)
        if not ports and not stopped:
            return '\r # No mesh port\r'
        if not words:
            return self._port_list(ports, stopped)
        if words[0].isdigit() and int(words[0]) in stopped:
            return f"\r # Mesh port {int(words[0])} {stopped[int(words[0])][1]}\r"
        if not words[0].isdigit() or int(words[0]) not in [row[0] for row in ports]:
            return '\r # Unknown mesh port. MESH lists them\r'
        port_id = int(words[0])
        if len(words) == 1:
            return self._history(model, port_id)
        mode = words[1].upper()
        if mode == 'S' and len(words) > 2:
            return self._send_result(model.send(port_id, ' '.join(words[2:])))
        if mode == 'D' and len(words) > 3:
            return self._send_result(model.send(port_id, ' '.join(words[3:]), words[2]))
        return '\r # MESH [port [S text | D call text]]\r'

    @staticmethod
    def _port_list(ports, stopped=None) -> str:
        rows = [(port_id, name, 'connected' if connected else 'offline', 'on' if bridge else 'off', '')
                for port_id, name, connected, bridge in ports]
        rows += [(port_id, name, 'not started', '-', reason) for port_id, (name, reason) in (stopped or {}).items()]
        lines = ['', ' Port Name             Device         Bridge']
        for port_id, name, device, bridge, reason in sorted(rows):
            lines.append(f" {port_id:>4} {str(name)[:16]:<16} {device:<14} {bridge}")
            if reason:
                lines += textwrap.wrap(reason, LINE_MAX - 6, initial_indent='      ', subsequent_indent='      ')
        return '\r'.join(lines) + '\r'

    def _history(self, model, port_id) -> str:
        model.port_id = port_id
        entries = model.history(MESH_LINES)
        if not entries:
            return f'\r # Mesh chat port {port_id}: no lines\r'
        own = self._my_call_str
        lines = ['', f' Mesh chat port {port_id} (last {len(entries)}):', '']
        for entry in entries:
            text = clean(model.format_line(entry, own))
            lines += textwrap.wrap(text, LINE_MAX - 1, initial_indent=' ', subsequent_indent='       ') or [' ']
        return '\r'.join(lines) + '\r'

    @staticmethod
    def _send_result(result: str) -> str:
        if result == 'ok':
            return '\r Mesh: sent\r'
        return f"\r # Mesh: {SEND_TEXTS.get(result, result)}\r"


def clean(text: str) -> str:
    """ No control characters or ANSI sequences from mesh text in the CLI output. """
    return ''.join(char if char.isprintable() else ' ' for char in str(text))
