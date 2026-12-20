"""
CONV sysop sub commands for the converse host links (TNN syntax, DEV-Converse V2b/V2c, user decision N27).

    CONV C                                  partner list
    CONV C <name> <call> <port> [via ...]   add / change a partner (AX.25)
    CONV C <name> <call> L4 | ACCEPT        over NET/ROM / accept only
    CONV C - <name>                         remove a partner
    CONV C <name> ON | OFF                  switch a partner on / off (entry stays)
    CONV H [name | -]                       host name (- = node call)
    CONV R                                  /restart: unlock the partners, dial again
    CONV S [ON | OFF]                       status / main switch

Only parses and formats: checking, storing (POPT_CFG) and reloading are done by LocalConverse
(DEV-Converse). Interface, every method from any thread, changes return (ok: bool, text: str):
    links() -> list of dicts (name, call, mode, port_id, via, state, locked, tries, next_try, reason, enabled)
    status() -> dict (enabled, hostname, ssid, links, up, locked)
    set_link(entry) / remove_link(name) / link_up(name) / link_down(name)
    set_hostname(name) / set_host_enabled(on) / restart_links()
A missing method answers 'not available' (the CLI works before and after V2b).
"""
from cfg.logger_config import logger
from cli.cli_modulBase import CliModulBase

SUBS = ('C', 'H', 'R', 'S')
NOT_AVAILABLE = ' # Converse host links: not available\r'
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
        out.append('{:<9} {:<9} {:<18} {:<6} {:>5} {:<6} {}'.format(
            str(r.get('name', ''))[:9], str(r.get('call', ''))[:9], _way(r)[:18], state[:6],
            r.get('tries', '') if r.get('tries') is not None else '', _mmss(r.get('next_try')),
            note[:20]).rstrip())
    if len(out) == 1:
        out.append('(no partners)')
    return out


def status_lines(st: dict) -> list:
    st = st or {}
    return ['Host links : {}'.format('on' if st.get('enabled') else 'off'),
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
            return bool(self._cliMain.is_sysop_auth)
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
        """ 'C' / 'H' / 'R' / 'S' if the first word is a sysop sub command, else '' (channel, O, ...) """
        if not args:
            return ''
        word = args[0].upper()
        if word[:1] in SUBS and word.isalpha():
            return word[:1]
        return ''

    def cmd_sub(self, sub: str, args: list) -> str:
        if not self._sysop():
            return '\r' + SYSOP_REQUIRED
        ret = getattr(self, '_sub_' + sub.lower())(args[1:])
        return '\r' + ret

    # CONV C
    def _sub_c(self, args) -> str:
        if not args:
            rows = self._call('links')
            if rows is None:
                return NOT_AVAILABLE
            return '\r'.join(link_table(rows)) + '\r'
        if args[0] == '-':
            if len(args) != 2:
                return ' # CONV C - <name>\r'
            return self._change('remove_link', 'Partner {} removed', args[1].lower())
        name = args[0].lower()
        if len(args) == 2 and args[1].upper() in ('ON', 'OFF'):
            fnc = 'link_up' if args[1].upper() == 'ON' else 'link_down'
            return self._change(fnc, 'Partner {} ' + args[1].lower(), name)
        if len(args) < 3:
            return ' # CONV C <name> <call> <port> [via ...] | L4 | ACCEPT\r'
        call, way = args[1].upper(), args[2].upper()
        entry = dict(name=name, call=call, mode='l2', port_id=-1, via=[], enabled=True)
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

    # CONV H
    def _sub_h(self, args) -> str:
        if not args:
            st = self._call('status')
            if st is None:
                return NOT_AVAILABLE
            return ' # Host name: {}\r'.format(st.get('hostname', '') or '-')
        name = '' if args[0] == '-' else args[0].lower()
        return self._change('set_hostname', 'Host name {}', name, label=name or '= node call')

    # CONV R
    def _sub_r(self, args) -> str:
        fnc = getattr(self._conv(), 'restart_links', None)
        if not callable(fnc):
            return NOT_AVAILABLE
        self._call('restart_links')
        logger.info(self._logTag + 'CONV R: host links restarted by {}'.format(self._to_call_str))
        return ' # Host links: locks cleared, dialing again\r'

    # CONV S
    def _sub_s(self, args) -> str:
        if args and args[0].upper() in ('ON', 'OFF'):
            on = args[0].upper() == 'ON'
            return self._change('set_host_enabled', 'Host links {}', on, label='on' if on else 'off')
        st = self._call('status')
        if st is None:
            return NOT_AVAILABLE
        return '\r'.join(status_lines(st)) + '\r'

    def _change(self, method: str, done: str, arg, label=None) -> str:
        if not callable(getattr(self._conv(), method, None)):
            return NOT_AVAILABLE
        ret = self._call(method, arg)
        label = arg if label is None else label
        answer = _ok_text(ret, done.format(label))
        if answer.startswith(' # Error'):
            return answer
        logger.info(self._logTag + 'CONV {}({}) by {}'.format(method, label, self._to_call_str))
        return answer
