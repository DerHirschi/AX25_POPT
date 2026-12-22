"""
DAMA diagnosis of the node CLI (PRIO 46 without GUI, R40; sketch DEV-Plan-Protokoll/berichte/SKIZZE_PRIO46_DAMA_DIAGNOSE.md),
sysop, read only:

    DAMA              ports with DAMA (slave or master on, or a DAMA master heard) and their state
    DAMA <port>       slave: head and heard masters; master: head and users of the cycle
    DAMA <port> E     the last 20 events of slave and master of the port

The same model as the window Net > DAMA diagnosis (ax25/ax25_ports/dama_diag.py), texts in the language of
the CLI. SYS login only (CLI_SYSOP_ONLY_CMDS): it shows calls and the timing of other stations.
"""
from cli.cli_help.registry import ACCESS_SYSOP, DENY_ALL, CliCmd
from cli.cli_modulBase import CliModulBase

EVENT_LINES = 20
LINE_MAX = 79
SYSOP_REQUIRED = '\r # Sysop login (SYS) required\r'
USAGE = '\r # DAMA [<port> [E]]\r'

# CLI columns: (string key of the header, width); the last column takes the rest of the line
SLAVE_CLI_COLS = (('dd_c_call', 10), ('dd_c_last', 9), ('dd_c_polls', 6), ('dd_c_proof', 8), ('dd_c_active', 7),
                  ('dd_c_why', 0))
MASTER_CLI_COLS = (('dd_c_call', 10), ('dd_c_state', 9), ('dd_c_prio', 6), ('dd_c_polls', 6), ('dd_c_tries', 6),
                   ('dd_c_frames', 10), ('dd_c_violations', 6), ('dd_c_next', 0))
EVENT_CLI_COLS = (('dd_c_age', 9), ('dd_c_side', 7), ('dd_c_kind', 12), ('dd_c_call', 10), ('dd_c_detail', 0))


def _model():
    """ the model, imported on use: cli is imported by the ports package (circular at load time) """
    from ax25.ax25_ports import dama_diag
    return dama_diag


def clean(text) -> str:
    """ no control characters from snapshot texts (calls and details come from the air) """
    return ''.join(char if char.isprintable() else ' ' for char in str(text))


def table(tr, cols, rows) -> list:
    """ fixed columns, cut to LINE_MAX; header from the string table, cut to the column width """
    def line(cells):
        out = ''
        for (_key, width), cell in zip(cols, cells):
            cell = clean(cell)
            out += f'{cell[:width - 1]:<{width}}' if width else cell
        return (' ' + out.rstrip())[:LINE_MAX]
    return [line([tr(key) for key, _w in cols])] + [line(row) for row in rows]


def head(pairs) -> list:
    width = max((len(label) for label, _v in pairs), default=0)
    return [(f' {clean(label):<{width}} : {clean(value)}')[:LINE_MAX] for label, value in pairs]


class CliCmdDama(CliModulBase):
    # in no right level: DefaultCLI.get_allowed_cmds() adds it after the SYS login (CLI_SYSOP_ONLY_CMDS)
    CLI_CMDS = (
        CliCmd('DAMA', 4, 'cmd_dama', short='DAMA diagnosis (Sysop) [port [E]]', area='sysop',
               access=ACCESS_SYSOP, deny=(DENY_ALL,)),
    )

    def _tr(self, key: str) -> str:
        return self._getTabStr_CLI(key)

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', ' ').replace('\n', ' ').split()
        return words

    def _ax25_ports(self) -> dict:
        port_manager = getattr(self._popt_handler, 'port_manager', None)
        try:
            return dict(getattr(port_manager, 'ax25_ports', None) or {})
        except Exception:      # noqa: BLE001 - a port shutting down: no ports this time (display only)
            return {}

    def _mh_masters(self) -> dict:
        m = _model()
        try:
            mh = self._popt_handler.get_MH          # a property (core/popt_core.py), not a method
            return m.mh_masters_by_port(mh.MH_db, lambda ent: mh.proto_flags(ent)['dama_master'])
        except Exception:      # noqa: BLE001 - no MH list: nothing heard (display only)
            return {}

    def _ports(self) -> list:
        m = _model()
        return m.diag_ports(m.port_snapshots(self._ax25_ports()), self._mh_masters())

    def cmd_dama(self):
        if not self._cliMain.sysop_right(''):
            return SYSOP_REQUIRED
        words = self._args()
        ports = self._ports()
        if not words:
            return self._port_list(ports)
        if not words[0].isdigit() or len(words) > 2 or (len(words) == 2 and words[1].upper() != 'E'):
            return USAGE
        port = next((p for p in ports if p['port_id'] == int(words[0])), None)
        if port is None:
            return f"\r # Port {int(words[0])}: {self._tr('dd_side_off')}\r"
        if len(words) == 2:
            return self._events(port)
        return self._port(port)

    def _port_list(self, ports) -> str:
        m, tr = _model(), self._tr
        if not ports:
            return f"\r # {tr('dd_no_ports')}\r"
        lines = ['', f" {tr('dd_ports')}:"] + [(' ' + clean(m.port_label(tr, p)))[:LINE_MAX] for p in ports]
        return '\r'.join(lines) + '\r'

    def _port(self, port) -> str:
        m, tr = _model(), self._tr
        lines = ['', (' ' + clean(m.port_label(tr, port)))[:LINE_MAX]]
        for title, snap, head_fn, rows_fn, cols in (
                ('dd_tab_slave', port.get('slave'), m.slave_head, m.slave_rows, SLAVE_CLI_COLS),
                ('dd_tab_master', port.get('master'), m.master_head, m.master_rows, MASTER_CLI_COLS)):
            lines += ['', f' -- {tr(title)} --']
            if snap is None:
                lines.append(f" {tr('dd_side_off')}")
                continue
            lines += head(head_fn(tr, snap))
            rows = rows_fn(tr, snap)
            if rows:
                lines += [''] + table(tr, cols, rows)
        return '\r'.join(lines) + '\r'

    def _events(self, port) -> str:
        m, tr = _model(), self._tr
        rows = m.event_rows(tr, port.get('slave'), port.get('master'), limit=EVENT_LINES)
        lines = ['', f" {tr('dd_tab_events')}, port {port['port_id']}:"]
        lines += table(tr, EVENT_CLI_COLS, rows) if rows else [' -']
        return '\r'.join(lines) + '\r'
