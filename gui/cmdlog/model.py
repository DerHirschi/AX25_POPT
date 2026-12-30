"""
PRIO 184 (rest c, sketch DEV-GUI/SKIZZE_P184_REST.md): the model of the window 'Command log' (gui/cmdlog/window.py) -
the filters, the rows as the table shows them, the live rows of the event cmd_log. The data comes from the core's
cmdlog.page and the event cmd_log (core/ui_port/cmdlog_port.py); admin only, also a remote admin.
Tk-free, Python >= 3.8.
"""
from datetime import datetime

from fnc import date_fmt

QUERY = 'cmdlog.page'
LIVE = ''                       # source: the commands since the start of PoPT (the core's ring)
BBS = 'BOX'                     # cli of the BBS (cfg.constant.CLI_TYP_BOX): the filter 'only BBS'
RESULTS = ('', 'ok', 'denied', 'unknown', 'ambiguous')      # '' = every result
PAGE = 200
ROWS_MAX = 2000                 # rows the table keeps (live rows push the oldest out)
TEXT_MAX = 64
TIME_FMT = '%d.%m.%y %H:%M:%S'
# (column, title key, width, stretch)
COLUMNS = (('t', 'cl_c_time', 125, False), ('port', 'cl_c_port', 45, False), ('ch', 'cl_c_ch', 35, False),
           ('call', 'cl_c_call', 150, False), ('cli', 'cl_c_cli', 65, False), ('cmd', 'cl_c_cmd', 80, False),
           ('args', 'cl_c_args', 200, True), ('res', 'cl_c_res', 75, False), ('sysop', 'cl_c_sysop', 45, False),
           ('ip', 'cl_c_ip', 110, False))
RES_TAG = {'denied': 'denied', 'unknown': 'unknown', 'ambiguous': 'unknown'}


class Filter:
    """ what the window asks for; the same test for the live rows as the core does for a page """
    __slots__ = ('day', 'only_bbs', 'res', 'text')

    def __init__(self, day: str = LIVE, only_bbs: bool = False, res: str = '', text: str = ''):
        self.day = day if isinstance(day, str) and (day == LIVE or (len(day) == 6 and day.isdigit())) else LIVE
        self.only_bbs = bool(only_bbs)
        self.res = res if res in RESULTS else ''
        self.text = str(text or '').strip()[:TEXT_MAX]

    def args(self, limit: int = PAGE, before: float = 0.0, pos: int = 0) -> dict:
        """ the arguments of cmdlog.page """
        args = {'day': self.day, 'limit': int(limit), 'res': self.res, 'cli': BBS if self.only_bbs else '',
                'text': self.text}
        if self.day == LIVE:
            args['before'] = float(before)
        else:
            args['pos'] = int(pos)
        return args

    def matches(self, row: dict) -> bool:
        """ a live row of the event: shown with this filter (the core's test, cmdlog_port._match) """
        if self.day != LIVE:
            return False
        if self.res and row.get('res') != self.res:
            return False
        if self.only_bbs and str(row.get('cli') or '').upper() != BBS:
            return False
        if self.text:
            hay = ' '.join(str(row.get(k) or '') for k in ('own', 'peer', 'cmd', 'args')).lower()
            if self.text.lower() not in hay:
                return False
        return True


def clean_row(row) -> dict:
    """ a row of the core as plain dict with the keys the table needs; None for anything else """
    if not isinstance(row, dict):
        return None
    try:
        t = float(row.get('t') or 0.0)
    except (TypeError, ValueError):
        return None
    out = {'t': t}
    for key in ('own', 'peer', 'cli', 'cmd', 'args', 'res', 'ip'):
        out[key] = str(row.get(key) or '')
    port, ch = row.get('port'), row.get('ch')
    out['port'] = port if isinstance(port, int) and not isinstance(port, bool) else -1
    out['ch'] = ch if isinstance(ch, int) and not isinstance(ch, bool) else None
    out['sysop'] = bool(row.get('sysop'))
    return out


def cells(row: dict) -> tuple:
    """ the values of the table columns (COLUMNS) """
    call = f"{row['own']}>{row['peer']}" if row['own'] and row['peer'] else (row['own'] or row['peer'])
    return (date_fmt.strftime(TIME_FMT, row['t']) if row['t'] else '',
            str(row['port']) if row['port'] >= 0 else '', '' if row['ch'] is None else str(row['ch']),
            call, row['cli'], row['cmd'], row['args'], row['res'], '✓' if row['sysop'] else '', row['ip'])


def tag_of(row: dict) -> str:
    return RES_TAG.get(row['res'], '')


def answer_rows(answer) -> list:
    """ the rows of a cmdlog.page answer (newest first), broken ones left out """
    rows = answer.get('rows') if isinstance(answer, dict) else None
    return [r for r in (clean_row(x) for x in rows or ()) if r is not None]


def answer_days(answer) -> list:
    days = answer.get('days') if isinstance(answer, dict) else None
    return [d for d in days or () if isinstance(d, str) and len(d) == 6 and d.isdigit()]


def day_text(day: str) -> str:
    """ the name of a file day 'yymmdd' in the chosen date format (fnc/date_fmt) """
    try:
        return date_fmt.strftime('%d.%m.%y', datetime.strptime(day, '%y%m%d'))
    except (TypeError, ValueError):
        return str(day)
