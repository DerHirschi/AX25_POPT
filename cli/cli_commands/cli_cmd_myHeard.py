"""
MH lists of the CLI. MH [port] [n] [call*] [+] (PRIO 9 E12, like TNN 'MH [anz] [call*] [+]'): the numbers keep
their old rule (port and count), a call filters (exact, with SSID; 'MD2*' = every call starting so), '+' gives the
long list (LMH) with the same filters. The words may come in any order.
"""
import re
from datetime import timedelta, datetime

from cfg.constant import BOOL_ON_OFF
from cfg.popt_config import POPT_CFG
from cli.cli_help.registry import CliCmd
from cli.cli_modulBase import CliModulBase
from cli.cli_units import fmt_distance
from fnc.str_fnc import get_timedelta_CLIstr, get_timedelta_str_fm_sec


MH_PATTERN = re.compile(r'^[A-Z0-9-]{1,10}\*?\Z')


def compact_rows(rows, right=(), gap=1, names=None) -> list:
    """ Lines of a list on the air (bytes on radio, user 2026-12-26): each column as wide as its widest value in
    this output, `right` columns right-aligned, `gap` blanks between columns, no blank at the end of a line.
    names: a header line first ('-' filled, each name over its column; the columns are at least that wide). """
    rows = [[str(cell) for cell in row] for row in rows]
    count = max([len(row) for row in rows] + [len(names or ())])
    widths = [max([len(row[i]) for row in rows if i < len(row)] + ([len(names[i])] if names and i < len(names) else [])
                  + [0]) for i in range(count)]
    out = []
    if names:
        head = [n.rjust(widths[i], '-') if i in right else n.ljust(widths[i], '-') for i, n in enumerate(names)]
        out.append('-' + ('-' * gap).join(head))
    for row in rows:
        cells = [cell.rjust(widths[i]) if i in right else cell.ljust(widths[i]) for i, cell in enumerate(row)]
        out.append(' ' + (' ' * gap).join(cells).rstrip(' ') if names else (' ' * gap).join(cells).rstrip(' '))
    return out


def mh_filter_args(words):
    """ raw CLI words (bytes/str) -> (numbers, pattern, long) or None for an invalid word.
        numbers: the digit words in their order (old rule); pattern: '' or the call filter; long: '+' given """
    numbers, pattern, long_list = [], '', False
    for w in words:
        w = (w.decode('latin-1') if isinstance(w, bytes) else str(w)).strip().upper()     # non-ASCII stays: refused
        if not w:
            continue
        if w == '+' and not long_list:
            long_list = True
        elif w.isascii() and w.isdigit() and len(numbers) < 2:
            numbers.append(w)
        elif not pattern and MH_PATTERN.match(w) and any('A' <= ch <= 'Z' for ch in w):
            pattern = w
        else:
            return None
    return numbers, pattern, long_list


def mh_match(pattern: str, call: str) -> bool:
    """ '' = every call; 'MD2*' = prefix; else exact (an SSID 0 is no SSID) """
    if not pattern:
        return True
    call = str(call or '').upper()
    if pattern.endswith('*'):
        return call.startswith(pattern[:-1])
    norm = lambda c: c[:-2] if c.endswith('-0') else c      # noqa: E731
    return norm(call) == norm(pattern)


class CliCmdMyHeard(CliModulBase):
    # Commands of this module (registry, cli/cli_help/registry.py)
    CLI_CMDS = (
        CliCmd('MH',     0, 'cmd_mh',         short='MYHeard List', area='mh', deny=('BOX', 'MCAST')),
        CliCmd('LMH',    0, 'cmd_mhl',        short='Long MYHeard List', area='mh', deny=('BOX', 'MCAST')),
        CliCmd('AXIP',   2, 'cmd_axip',       short='AXIP-MH List', area='mh', deny=('BOX', 'MCAST')),
        CliCmd('DXLIST', 2, 'cmd_dxlist',     short='DX/Tracer Alarm List', area='mh', subs=('RESET',),
               deny=('BOX', 'MCAST')),
        CliCmd('CHIST',  3, 'cmd_chist',      short_key='cmd_help_chist', area='stat', deny=('MCAST',)),
        CliCmd('ATR',    2, 'cmd_aprs_trace', short='APRS-Tracer', area='aprs', deny=('BOX', 'MCAST')),
    )

    def __init__(self, cli_main):
        super().__init__(cli_main=cli_main)
        self._mh = self._popt_handler.get_MH

    def _port_ids(self) -> set:
        try:
            return {int(pid) for pid in self._popt_handler.get_all_port_ids()}
        except (TypeError, ValueError, AttributeError):
            return set()

    def _port_groups(self) -> dict:
        """ port id -> {name, primary} of the running port groups (B24: "heard on" in LMH) """
        from ax25.ax25_ports.port_group import group_of_ports
        pm = getattr(self._popt_handler, 'port_manager', None)
        return group_of_ports(getattr(pm, 'ax25_ports', None) or {})

    # ==============================
    # MH
    def _mh_filters(self):
        """ takes call filter and '+' out of the parameters (E12); None = invalid input """
        args = mh_filter_args(self._parameter)
        if args is None:
            return None
        numbers, pattern, long_list = args
        self._cliMain.set_parameter([n.encode() for n in numbers])
        return pattern, long_list

    def cmd_mh(self):
        filters = self._mh_filters()
        if filters is None:
            return '\r # MH [port] [n] [call*] [+]\r'
        if filters[1]:
            return self.cmd_mhl(filters[0])
        pattern = filters[0]
        port_ids = self._port_ids()
        all_ports = not self._parameter     # no parameters: all ports (user decision 2026-12-19)

        self._decode_param(defaults=[
            0,  # Entry's
            -1,  # Port
        ])

        parm = self._parameter[0]
        if parm in port_ids:      # a port id, not the number of ports (ports 0, 1, 5: MH 5 = port 5)
            port = self._parameter[0]
            if self._parameter[1] == -1:
                parm = 20
            else:
                parm = self._parameter[1]
        else:
            port = self._parameter[1]
        if all_ports:
            parm, port = 20, -1
        ret = self._get_mh_out_cli(max_ent=parm, port_id=port, pattern=pattern)
        return ret + '\r'

    def _get_mh_out_cli(self, max_ent=20, port_id=-1, pattern=''):
        sort_list = self._mh.get_sort_mh_entry('last', False)
        if not sort_list:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        cells = []
        max_c = 0

        for call in list(sort_list.keys()):
            if (port_id == -1 or port_id == sort_list[call].port_id) and mh_match(pattern, sort_list[call].own_call):
                max_c += 1
                if max_c > max_ent:
                    break
                call_str = sort_list[call].own_call
                if sort_list[call].route:
                    call_str += '*'
                cells.append((get_timedelta_CLIstr(sort_list[call].last_seen, r_just=False),
                              f'P{sort_list[call].port_id}', call_str))
        if not cells:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        # two entries per line, columns as wide as this output needs (bytes on radio, user 2026-12-26)
        lines = compact_rows(cells, right={0, 1})
        width = max(map(len, lines))
        pairs = [lines[i].ljust(width) + '   ' + lines[i + 1] if i + 1 < len(lines) else lines[i]
                 for i in range(0, len(lines), 2)]
        return '\r' + ''.join(line.rstrip(' ') + '\r' for line in pairs)

    # ==============================
    # LMH
    def cmd_mhl(self, pattern=None):
        if pattern is None:                 # LMH itself: same filter words as MH ('+' changes nothing)
            filters = self._mh_filters()
            if filters is None:
                return '\r # LMH [port] [n] [call*]\r'
            pattern = filters[0]
        port_ids = self._port_ids()
        all_ports = not self._parameter     # no parameters: all ports (user decision 2026-12-19)

        self._decode_param(defaults=[
            0,  # Entry's
            -1,  # Port
        ])

        parm = self._parameter[0]
        if parm in port_ids:      # a port id, not the number of ports (ports 0, 1, 5: MH 5 = port 5)
            port = self._parameter[0]
            if self._parameter[1] == -1:
                parm = 10
            else:
                parm = self._parameter[1]
        else:
            port = self._parameter[1]

        if all_ports:
            parm, port = 10, -1
        ret = self._get_mh_long_out_cli(max_ent=parm, port_id=port, pattern=pattern)

        return ret + '\r'

    def _get_mh_long_out_cli(self, max_ent=10, port_id=-1, pattern=''):
        sort_list = self._mh.get_sort_mh_entry('last', False)
        if not sort_list:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        groups = self._port_groups()
        rows = []
        max_c = 0

        for call in list(sort_list.keys()):
            if (port_id == -1 or port_id == sort_list[call].port_id) and mh_match(pattern, sort_list[call].own_call):
                max_c += 1
                if max_c > max_ent:
                    break
                time_delta_str = get_timedelta_CLIstr(sort_list[call].last_seen, r_just=False)
                via = sort_list[call].route
                if via:
                    via = via[-1]
                else:
                    via = ''
                loc = ''
                dis = ''
                typ = ''
                userdb_ent = self._user_db.get_entry(sort_list[call].own_call, add_new=False)
                if userdb_ent:
                    loc = userdb_ent.LOC
                    dis = fmt_distance(userdb_ent.Distance)
                    typ = userdb_ent.TYP

                group = groups.get(sort_list[call].port_id)
                rows.append((time_delta_str, sort_list[call].port_id, sort_list[call].own_call, via, loc, dis, typ,
                             sort_list[call].pac_n, group['name'] if group else ''))
        if not rows:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        names = ('Time', 'Port', 'Call', 'via', 'LOC', 'Dist', 'Type', 'Packets', 'Group')
        if not any(r[-1] for r in rows):    # no port group heard: no empty column on radio (B24)
            rows, names = [r[:-1] for r in rows], names[:-1]
        lines = compact_rows(rows, right={0, 7}, names=names)
        return '\r' + ''.join(line + '\r' for line in lines)

    # ==============================
    # CHIST
    def cmd_chist(self):
        """Connection History der eigenen Station (letzte 30 Tage)"""
        mh = self._mh
        if not hasattr(mh, 'get_conn_hist'):
            return f"\r # {self._getTabStr_CLI('cli_no_data')}\r\r"

        # Nur abgeschlossene Verbindungen zu unserer eigenen Station
        own_call_base = self._my_call_str.split('-')[0].upper()

        now = datetime.now()
        start_time = now - timedelta(days=30)
        # Autosave V2: memory holds only the newest entries, the period comes from the database
        if hasattr(mh, 'get_conn_hist_since'):
            conn_hist = mh.get_conn_hist_since(start_time)
        else:
            conn_hist = mh.get_conn_hist()

        entries = []
        for e in conn_hist:
            if not e.get('disco', False):
                continue
            if e.get('own_call', '').split('-')[0].upper() != own_call_base:
                continue
            if 'Task:' in e.get('typ', ''):
                continue
            ts = e.get('time', None)
            if not ts or ts < start_time:
                continue
            entries.append(e)

        # Sortierung: neueste zuerst
        entries.sort(key=lambda x: x.get('time', datetime.min), reverse=True)

        if not entries:
            return f"\r # {self._getTabStr_CLI('cli_no_data')}\r\r"

        out = "\r"
        out += f" Connection-History {own_call_base} - {self._getTabStr_CLI('last_30_days')} ({len(entries)} {self._getTabStr_CLI('connections')})\r"
        out += "─" * 71 + "\r"
        out += self._getTabStr_CLI('cmd_chist_tab')
        out += "────────── ──────── ──────  ───────── ────  ──────────────────────\r"

        for e in entries:
            ts = e.get('time')
            duration = e.get('duration', timedelta())
            dur_str = f"{duration.seconds // 60:02d}:{duration.seconds % 60:02d}"
            if duration.days:
                dur_str = f"{duration.days}d {dur_str}"

            from_call = e.get('from_call', '???')
            port = e.get('port_id', '')
            db_ent = self._user_db.get_entry(from_call, add_new=False)

            loc_dist = ""
            if db_ent:
                if db_ent.LOC:
                    loc_dist = db_ent.LOC.ljust(8)
                dist_str = fmt_distance(db_ent.Distance)
                if dist_str:
                    loc_dist += f"  / {dist_str}"

            out += f"{ts.strftime('%d.%m.%Y')} {ts.strftime('%H:%M')}    {str(dur_str).ljust(6)}  {from_call.ljust(9)} {str(port).ljust(4)}  {loc_dist[:30]}\r"

        out += "─" * 79 + "\r"
        return out + "\r"

    # ==============================
    # AXIP
    def cmd_axip(self):
        parm = 10
        if self._parameter:
            try:
                parm = int(self._parameter[0])
            except ValueError:
                pass    # no number given by the user: keep the default
        ret = self._get_axip_out_cli(max_ent=parm)

        return ret + '\r'

    def _get_axip_out_cli(self, max_ent=10):
        ent = self._mh.get_sort_mh_entry('last', reverse=False)
        dbl_ent = []
        if not ent:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        max_c = 0
        rows = []
        for k in ent.keys():
            if ent[k].own_call not in dbl_ent:
                dbl_ent.append(ent[k].own_call)
                axip_add = self._mh.get_AXIP_fm_DB_MH(ent[k].own_call)
                if axip_add[0]:
                    max_c += 1
                    if max_c > max_ent:
                        break
                    rows.append((ent[k].own_call, axip_add[0] + ':' + str(axip_add[1]),
                                 get_timedelta_CLIstr(ent[k].last_seen, r_just=False)))
        lines = compact_rows(rows, right={2}, names=('Call', 'IP:Port', 'Last'))
        return '\r' + ''.join(line + '\r' for line in lines)

    # ==============================
    # DXLIST
    def cmd_dxlist(self):
        parm = 10
        if self._parameter:
            arg = self._parameter[0]
            if isinstance(arg, bytes):
                arg = arg.decode('ASCII', 'ignore')
            arg = str(arg).replace('\r', '').strip().upper()
            if arg and 'RESET'.startswith(arg) and not arg.isdigit():
                return self._dx_alarm_reset()
            try:
                parm = int(arg)
            except ValueError:
                pass    # no number given by the user: keep the default
        ret = self._get_alarm_out_cli(max_ent=parm)

        return ret + '\r'

    # Reset of the DX alarm (symbol, GPIO): sysop only (STATISTIK>CLI-6, user answer N16)
    SYSOP_REQUIRED = '\r # Sysop login (SYS) required\r'

    def _dx_alarm_reset(self):
        if not getattr(self._cliMain, 'is_sysop_login', False):          # SYS only (L13)
            return self.SYSOP_REQUIRED
        ack = getattr(self._mh, 'acknowledge_dx_alarm', None)
        if not callable(ack):
            return '\r # DX alarm reset not available\r'
        was_on = bool(getattr(self._mh, 'dx_alarm_trigger', False))
        ack()
        if was_on:
            return '\r # DX alarm reset\r'
        return '\r # No active DX alarm\r'

    # DX history 'reason' (MH list since ef076202): new | lastseen (+ days) | dist
    @staticmethod
    def _dx_reason(ent: dict) -> str:
        reason = str(ent.get('reason', '') or '')
        if reason == 'lastseen':
            days = ent.get('unseen_days', 0) or 0
            try:
                days = int(days)
            except (TypeError, ValueError):
                days = 0
            return f'seen {days}d' if days > 0 else 'seen'
        return reason or '-'

    def _get_alarm_out_cli(self, max_ent=10):
        alarm_his       = dict(self._mh.dx_alarm_perma_hist)
        aprs_main = self._popt_handler.get_aprs_ais()
        if hasattr(aprs_main, 'get_be_tracer_alarm_hist'):
            tracer_his = dict(aprs_main.get_be_tracer_alarm_hist())
            alarm_his.update(tracer_his)

        if not alarm_his:
            return f'\r # {self._getTabStr_CLI("cli_no_data")}\r'
        rows = []
        max_c = 0
        key_list = list(alarm_his.keys())
        key_list.sort(reverse=True)
        for k in key_list:
            max_c += 1
            if max_c > max_ent:
                break
            ent = alarm_his.get(k,{})

            td_ent = ent.get('ts', None)
            time_delta_str = get_timedelta_CLIstr(td_ent, r_just=False) if td_ent is not None else 'n.a.'

            via     = ent.get('via', '')
            loc     = ent.get('loc', '')
            dis     = fmt_distance(ent.get('dist', -1))
            typ     = ent.get('typ', '')
            port    = str(ent.get('port_id', -1))
            call    = ent.get('call_str', '')

            reason  = self._dx_reason(ent)

            rows.append((time_delta_str, port, call, via, loc, dis, typ, reason))

        lines = compact_rows(rows, right={0}, names=('Time', 'Port', 'Call', 'via', 'LOC', 'Dist', 'Type', 'Reason'))
        return '\r' + ''.join(line + '\r' for line in lines)

    # ==============================
    # ATR
    def cmd_aprs_trace(self):
        """APRS Tracer"""
        aprs_ais = self._popt_handler.get_aprs_ais()
        if aprs_ais is None:
            return f'\r # {self._getTabStr_CLI("cli_no_tracer_data")}\r\r'
        parm = 10
        if self._parameter:
            try:
                parm = int(self._parameter[0])
            except ValueError:
                pass    # no number given by the user: keep the default
        data = aprs_ais.tracer_traces_get()
        if not data:
            return f'\r # {self._getTabStr_CLI("cli_no_tracer_data")}\r\r'
        ais_cfg     = POPT_CFG.get_CFG_aprs_ais()
        intervall   = ais_cfg.get('be_tracer_interval', 5)
        active      = ais_cfg.get('be_tracer_active', 5)
        last_send   = aprs_ais.tracer_get_last_send()
        last_send   = get_timedelta_str_fm_sec(last_send, r_just=False)
        if not active:
            intervall_str = 'off'
        else:
            intervall_str = str(intervall)
        # out = '\r # APRS-Tracer Beacon\r\r'
        out = '\r'
        out += f"Tracer Port     : {ais_cfg.get('be_tracer_port', 0)}\r"
        out += f"Tracer Call     : {ais_cfg.get('be_tracer_station', 'NOCALL')}\r"
        out += f"Tracer WIDE Path: {ais_cfg.get('be_tracer_wide', 1)}\r"
        out += f'Tracer intervall: {intervall_str}\r'
        out += f"Auto Tracer     : {BOOL_ON_OFF.get(ais_cfg.get('be_auto_tracer_active', False), False).lower()}\r"
        # out += f'APRS-Server     : {constant.BOOL_ON_OFF.get(self._port_handler.aprs_ais., False).lower()}\r'
        out += f'Last Trace send : {last_send}\r\r'
        out += '-----Last-Port--Call------LOC-------------Path---------------------------------\r'
        max_c = 0
        for k in data:
            max_c += 1
            if max_c > parm:
                break
            ent = data[k][-1]
            td = get_timedelta_CLIstr(ent['rx_time'])
            # path = ', '.join(ent.get('path', []))
            loc = f'{ent.get("locator", "------")[:6]}({round(ent.get("distance", -1))}km)'
            call = ent.get('call', '')
            path_raw = ent.get('path', [])
            path = ''
            c = 0
            for _el in path_raw:
                path += f'{_el}> '
                c += 1
                if c == 3:
                    path += '\r' + ''.rjust(42, ' ')
                    c = 0

            out += f'{td.rjust(9):10}{ent.get("port_id", "-"):6}{call:10}{loc:16}'
            out += f'{path[:-2]}'
            out += '\r'

        return out + '\r'

