"""
Telnet command of the PoPT node CLI (sysop only, see NodeCLI.get_allowed_cmds):

    TNLOG [n] [call|ip-prefix]  last n entries of the telnet access log (default 20, max 200)
    TNLOG S                     telnet users online (all Telnet ports)
    TNLOG F                     only failed logins and rejected connections

Only the in-memory list of the running PoPT is read (fast, no file access in the port
thread); the full history is in data/telnet/access-YYYY-MM.jsonl and in the GUI.
"""
import time

from cli.cli_modulBase import CliModulBase
from cli.cli_help.registry import CliCmd, ACCESS_SYSOP, DENY_ALL

TNLOG_DEFAULT = 20
TNLOG_MAX = 200
FAIL_KINDS = ('login_fail', 'rejected')


def telnet_ports(popt_handler) -> dict:
    ports = getattr(getattr(popt_handler, 'port_manager', None), 'ax25_ports', {}) or {}
    return {port_id: port for port_id, port in dict(ports).items()
            if callable(getattr(port, 'get_telnet_sessions', None))}


class CliCmdTelnet(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py). TNLOG is not in the
    # right levels: NodeCLI.get_allowed_cmds() adds it after the SYS login.
    CLI_CMDS = (
        CliCmd('TNLOG', 2, 'cmd_tnlog',  # 2: 'TN'; 'T' is TALK like TNN since PRIO 9 E10
               short='Telnet access log (Sysop) [n|S|F] [call]', area='sysop',
               access=ACCESS_SYSOP, log_args='mask', deny=(DENY_ALL,)),
    )

    def _args(self) -> list:
        enc = self._get_encoding()[0]
        words = []
        for el in self._parameter:
            if isinstance(el, bytes):
                el = el.decode(enc, 'ignore')
            words += str(el).replace('\r', '').split()
        return words

    def _access_log(self):
        for port in telnet_ports(self._popt_handler).values():
            log = getattr(getattr(port, 'server', None), 'access_log', None)
            if log is not None:
                return log
        return None

    def cmd_tnlog(self):
        if not getattr(self._cliMain, 'is_sysop_login', False):          # SYS only (L13)
            return '\r # Sysop login (SYS) required\r'
        words = self._args()
        if words and words[0].upper() in ('S', 'SESSIONS'):
            return self._sessions()
        kinds = None
        if words and words[0].upper() in ('F', 'FAIL'):
            kinds = FAIL_KINDS
            words = words[1:]
        num = TNLOG_DEFAULT
        if words and words[0].isdigit():
            num = max(1, min(TNLOG_MAX, int(words[0])))
            words = words[1:]
        match = words[0] if words else ''
        log = self._access_log()
        if log is None:
            return '\r # No Telnet port active\r'
        from ax25.ax25_ports.telnet.access_log import format_entry
        entries = log.recent(num, match=match, kinds=kinds)
        if not entries:
            return '\r # Telnet access log: no entries\r'
        lines = ['', f' Telnet access log (last {len(entries)}):', '']
        lines += [' ' + format_entry(entry) for entry in entries]
        return '\r'.join(lines) + '\r'

    def _sessions(self) -> str:
        rows = []
        for port_id, port in sorted(telnet_ports(self._popt_handler).items()):
            for sess in port.get_telnet_sessions():
                minutes = int((time.time() - float(sess.get('since') or time.time())) // 60)
                rows.append(f" {port_id:>3} {sess['call']:<10} {sess['ip']:<39} {minutes:>5}m "
                            f"{sess['rx']:>8} {sess['tx']:>8}")
        if not rows:
            return '\r # No Telnet users online\r'
        head = [' Port Call       IP                                      Online    RX-B     TX-B']
        return '\r' + '\r'.join(head + rows) + '\r'
