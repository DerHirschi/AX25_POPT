"""
CONV sysop sub commands for the converse host links (TNN syntax, DEV-Converse V2b/V2c, user decision N27).

    CONV C                                  partner list
    CONV C <name> <call> <port> [via ...]   add / change a partner (AX.25)
    CONV C <name> <call> L4 | ACCEPT        over NET/ROM / accept only
    CONV C <name> <addr> [<tcp port>]       over TCP (PRIO 56, TNN form: the address has a '.' or ':';
                                            port default 3600; fallback and 'to radio' in the settings)
    CONV C - <name>                         remove a partner
    CONV C <name> ON | OFF                  switch a partner on / off (entry stays)
    CONV H [name | -]                       host name (- = node call)
    CONV R                                  /restart: unlock the partners, dial again
    CONV S [ON | OFF]                       status / main switch

Only parses and formats: checking, storing (POPT_CFG, request_save), reloading and the INFO log
are done by LocalConverse (DEV-Converse, feature/converse@38ccc50b, CONVERSE>CLI-4). Interface,
every method from any thread, changes return (ok: bool, text: str):
    link_rows() -> list of dicts (name, call, mode, port_id, via, state, locked, tries, next_try,
                   loops, reason, enabled)
    host_status() -> dict (enabled, hostname, ssid, links, up, locked, trace)
    set_link(entry) / remove_link(name or call) / enable_link(name, on)
    set_hostname(name) ('' or '-' = node call) / set_host_enabled(on) / restart_links()
A missing method answers 'not available' (the CLI works before and after V2b).
"""
import time

from cfg.logger_config import logger
from cli.cli_modulBase import CliModulBase

# accepted words -> sub command: only these, so 'CONV Hallo' still enters the converse (KOORDINATION>CLI-45)
SUB_WORDS = {'C': 'C', 'LINK': 'C', 'LINKS': 'C',
             'H': 'H', 'HOST': 'H', 'HOSTNAME': 'H',           # CONV HOSTNAME: TNN long form
             'R': 'R', 'RESTART': 'R',
             'S': 'S', 'STATUS': 'S'}
NOT_AVAILABLE = ' # Converse host links: not available\r'
NO_CONVERSE = ' # Converse is not available on this connection\r'
ONLINE_WORDS = ('O',)        # TNN 'convers o': who is online, without login
SYSOP_REQUIRED = ' # Sysop login (SYS) required\r'
MODES = {'L4': 'l4', 'ACCEPT': 'accept'}


def _ok_text(ret, done: str) -> str:
    """ (ok, text) of LocalConverse -> one answer line """
    try:
        ok, text = ret
    except (TypeError, ValueError):
        ok, text = bool(ret), ''
    if ok:
        return ' # {}\r'.format(done)
    return ' # Error: {}\r'.format(str(text or 'not done')[:60])


def _mmss(sec) -> str:
    if sec is None:
        return ''
    sec = int(sec)
    if sec >= 3600:
        return '{}:{:02d}h'.format(sec // 3600, (sec % 3600) // 60)
    return '{}:{:02d}'.format(sec // 60, sec % 60)


def _way(row: dict) -> str:
    mode = str(row.get('mode', 'l2'))
    if mode == 'tcp':
        addr = str(row.get('addr', ''))
        way = '{}:{}'.format('[' + addr + ']' if ':' in addr else addr, row.get('tcp_port', ''))
        if row.get('way') == 'fallback':
            way = '>' + str(row.get('fallback', '')).upper() + ' ' + way    # bridged by the fallback now
        return way
    if mode == 'l4':
        return 'L4'
    if mode == 'accept':
        return 'accept'
    via = list(row.get('via') or ())
    way = str(row.get('port_id', ''))
    return way + (' via ' + ' '.join(via) if via else '')


def link_table(rows) -> list:
    """ Lines of CONV C (<= 79 chars) """
    out = ['{:<9} {:<9} {:<18} {:<6} {:>5} {:<6} {}'.format('Name', 'Call', 'Way', 'State', 'Tries',
                                                         'Next', 'Note')]
    for r in rows or ():
        state = str(r.get('state', ''))
        if r.get('enabled') is False:
            state = 'off'
        note = 'locked' if r.get('locked') else ''
        if r.get('reason'):
            note = (note + ' ' + str(r['reason'])).strip()
        elif r.get('host') and str(r['host']).lower() != str(r.get('name', '')).lower():
            note = (note + ' host ' + str(r['host'])).strip()      # partner calls itself so (learned)
        out.append('{:<9} {:<9} {:<18} {:<6} {:>5} {:<6} {}'.format(
            str(r.get('name', ''))[:9], str(r.get('call', ''))[:9], _way(r)[:18], state[:6],
            r.get('tries', '') if r.get('tries') is not None else '', _mmss(r.get('next_try')),
            note[:20]).rstrip())
    if len(out) == 1:
        out.append('(no partners)')
    return out


def status_lines(st: dict) -> list:
    st = st or {}
    state = str(st.get('state', '') or '')
    since = st.get('since')          # time.time() since when the longest waiting partner is not up
    if state and isinstance(since, (int, float)):
        state += ' for ' + _mmss(max(0.0, time.time() - since))
    return ['Host links : {}'.format('on' if st.get('enabled') else 'off'),
            'State      : {}'.format(state or '-'),
            'Host name  : {}'.format(st.get('hostname', '') or '-'),
            'SSID       : {}'.format(st.get('ssid', 0)),
            'Links      : {} up / {}'.format(st.get('up', 0), st.get('links', 0)),
            'Locked     : {}'.format(st.get('locked', 0))]


class CliCmdConv(CliModulBase):
    """ CONV <sub>: called from DefaultCLI._cmd_conv for C/H/R/S, everything else enters the converse. """

    def __init__(self, cli_main):
        CliModulBase.__init__(self, cli_main)

    def _args(self) -> list:
        enc = self._get_encoding()
        return [p.decode(enc[0], 'ignore').strip() for p in self._parameter if p.strip()]

    def _sysop(self) -> bool:
        try:
            return bool(self._cliMain.is_sysop_login)                    # SYS only (L13)
        except Exception:
            return False

    def _conv(self):
        try:
            return self._popt_handler.get_loConverse()
        except Exception:
            return None

    def _call(self, name, *args):
        """ LocalConverse.<name>(*args); None if the method is missing or fails (logged) """
        fnc = getattr(self._conv(), name, None)
        if not callable(fnc):
            return None
        try:
            return fnc(*args)
        except Exception as ex:
            logger.warning(self._logTag + 'CONV {}: {}'.format(name, ex))
            return None

    @staticmethod
    def sub_of(args) -> str:
        """ 'C' / 'H' / 'R' / 'S' if the first word is a sysop sub command (SUB_WORDS), else ''
            (channel, O, or any other word: CONV enters the converse as before) """
        if not args:
            return ''
        return SUB_WORDS.get(args[0].upper(), '')

    @staticmethod
    def is_online(args) -> bool:
        """ CONV O: list of the converse users, no login (TNN 'convers o') """
        return len(args) == 1 and args[0].upper() in ONLINE_WORDS

    @staticmethod
    def channel_of(args):
        """ CONV <number> -> the number as int (LocalConverse checks 0..32767, else channel 0, like
            TNN); None = default channel (no word, or a word that is no number) """
        if not args or not args[0].isdigit():
            return None
        return int(args[0])

    def online(self) -> str:
        """ CONV O: LocalConverse.online_text(sysop, encoding) -> bytes; hidden channels only for a sysop """
        enc = self._get_encoding()[0]
        fnc = getattr(self._conv(), 'online_text', None)
        if not callable(fnc):
            return '\r' + NO_CONVERSE
        try:
            text = fnc(sysop=self._sysop(), encoding=enc)
        except Exception as ex:
            logger.error(self._logTag + 'CONV O: online_text failed: {}'.format(ex))
            return '\r' + NO_CONVERSE
        if isinstance(text, bytes):
            text = text.decode(enc, 'ignore')
        text = str(text or '').replace('\r\n', '\r').replace('\n', '\r')
        return '\r' + text if text.endswith('\r') else '\r' + text + '\r'

    def cmd_sub(self, sub: str, args: list) -> str:
        if not self._sysop():
            return '\r' + SYSOP_REQUIRED
        ret = getattr(self, '_sub_' + sub.lower())(args[1:])
        return '\r' + ret

    # CONV C
    def _sub_c(self, args) -> str:
        if not args:
            rows = self._call('link_rows')
            if rows is None:
                return NOT_AVAILABLE
            return '\r'.join(link_table(rows)) + '\r'
        if args[0] == '-':
            if len(args) != 2:
                return ' # CONV C - <name>\r'
            return self._change('remove_link', 'Partner {} removed', args[1].lower())
        name = args[0].lower()
        if len(args) == 2 and args[1].upper() in ('ON', 'OFF'):
            on = args[1].upper() == 'ON'
            return self._change('enable_link', 'Partner {} ' + args[1].lower(), name, on)
        if len(args) == 2 and ('.' in args[1] or ':' in args[1]):
            return self._tcp_partner(name, [], args[1])
        if len(args) < 3:
            return ' # CONV C <name> <call> <port> [via ...] | L4 | ACCEPT | <addr> [<tcp port>]\r'
        if '.' in args[1] or ':' in args[1]:
            return self._tcp_partner(name, args[2:], args[1])
        call, way = args[1].upper(), args[2].upper()
        entry = dict(name=name, call=call, mode='l2', port_id=-1, via=[])     # 'enabled' kept by set_link
        if way in MODES:
            if len(args) > 3:
                return ' # No digis with {}\r'.format(way)
            entry['mode'] = MODES[way]
        else:
            try:
                entry['port_id'] = int(way)
            except ValueError:
                return ' # CONV C <name> <call> <port> [via ...] | L4 | ACCEPT\r'
            entry['via'] = [v.upper() for v in args[3:] if v.upper() != 'VIA']
        return self._change('set_link', 'Partner {} set', entry, label=name)

    def _tcp_partner(self, name: str, rest: list, addr: str) -> str:
        """ CONV C <name> <addr> [<tcp port>] (TNN: CONV C <cname> <hostname> <port>) """
        from cfg.converse_cfg import parse_tcp_target, TCP_PORT_DEFAULT
        if len(rest) > 1:
            return ' # CONV C <name> <addr> [<tcp port>]\r'
        target = parse_tcp_target(addr if not rest else '{}:{}'.format(
            '[' + addr + ']' if ':' in addr and not addr.startswith('[') else addr, rest[0]))
        if target is None:
            return ' # Error: address or TCP port invalid (port 1..65535, default {})\r'.format(TCP_PORT_DEFAULT)
        rows = self._call('link_rows') or []
        old = next((r for r in rows if r.get('name') == name and r.get('mode') == 'tcp'), {})
        # a changed address keeps call, fallback and 'to radio' of the partner (set in the settings)
        entry = dict(name=name, call=old.get('call', ''), mode='tcp', port_id=old.get('port_id', -1),
                     via=list(old.get('via') or []), addr=target[0], tcp_port=target[1],
                     fallback=old.get('fallback', ''), to_radio=old.get('to_radio', False))
        return self._change('set_link', 'Partner {} set', entry, label=name)

    # CONV H
    def _sub_h(self, args) -> str:
        if not args:
            st = self._call('host_status')
            if st is None:
                return NOT_AVAILABLE
            return ' # Host name: {}\r'.format(st.get('hostname', '') or '-')
        name = '' if args[0] == '-' else args[0].lower()
        return self._change('set_hostname', 'Host name {}', name, label=name or '= node call', use_text=True)

    # CONV R
    def _sub_r(self, args) -> str:
        return self._change('restart_links', 'Host links: locks cleared, dialing again', label='')

    # CONV S
    def _sub_s(self, args) -> str:
        if args and args[0].upper() in ('ON', 'OFF'):
            on = args[0].upper() == 'ON'
            return self._change('set_host_enabled', 'Host links {}', on, label='on' if on else 'off')
        st = self._call('host_status')
        if st is None:
            return NOT_AVAILABLE
        return '\r'.join(status_lines(st)) + '\r'

    def _change(self, method: str, done: str, *args, label=None, use_text=False) -> str:
        """ A change in LocalConverse (it checks, stores and logs on INFO) -> one answer line.
            use_text: the answer shows the text LocalConverse returns (e.g. the host name now valid) """
        if not callable(getattr(self._conv(), method, None)):
            return NOT_AVAILABLE
        ret = self._call(method, *args)
        label = (args[0] if args else '') if label is None else label
        if use_text and isinstance(ret, tuple) and len(ret) == 2 and ret[0] and ret[1]:
            label = ret[1]
        return _ok_text(ret, done.format(label))
