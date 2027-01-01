"""
PRIO 184 (rest c, idea.txt lines 67/203, sketch DEV-GUI/SKIZZE_P184_REST.md, agreed with DEV-Core CORE>GUI-61): the CLI
command log (cli/cli_cmd_log.py) for the window 'Command log' of the GUI - for admins only, also a remote admin (role
admin with local_only, as the Telnet access log: it names who sent which command from where).

    cmdlog.page   query, admin: {day, before, limit, res, cli, text} ->
                  {rows: [row, ...] newest first, more: bool, before: t of the last row, days: ['yymmdd', ...]}
                  day ''        the commands since this start of PoPT (a ring of RING_MAX in memory)
                  day 'yymmdd'  the file data/logs/cmd<yymmdd>.log (named after the day PoPT started; it may hold
                                several days). Read from its end in blocks, at most READ_MAX_BYTES per query; a broken
                                line is left out, never raised
                  before        only rows older than this time stamp (0: from the newest) - the next page of the ring
                  pos           a file: read before this byte offset (0: from its end) - the next page of a file;
                                the answer's pos is where the next page goes on (0 when there is none)
                  res / cli     only this result ('ok', 'denied', 'unknown', 'ambiguous') / this CLI ('BOX' = BBS)
                  text          part of call, command or arguments (case ignored, at most TEXT_MAX characters)
    cmd_log       event, admin: {row, dropped} - a new command; dropped = rows left out before it (more than
                  EVENT_RATE a second), so the window shows a gap

row: {t, port, ch, own, peer, cli, cmd, args, res, sysop, ip}. args only as cli_cmd_log masked them (CliCmd.log_args,
never the raw words); ip masked (cfg.log_helpers.mask_host, as the Telnet access log), '' from a file (the file line
has none). The file format belongs to DEV-Logs (cfg/logger_config.py); this module only reads what it knows of it.
Tk-free, Python >= 3.8.
"""
import collections
import os
import re
import threading
import time
from datetime import datetime

from cfg.logger_config import logger
from core.ui_port.queries import query

RING_MAX = 2000
LIMIT_MAX = 500
TEXT_MAX = 64
READ_MAX_BYTES = 4 * 1024 * 1024
BLOCK = 64 * 1024
EVENT_RATE = 20                 # rows a second as events; more are counted (dropped)
LISTENER_ERROR_S = 60.0
RESULTS = ('ok', 'denied', 'unknown', 'ambiguous')
DAY_RE = re.compile(r'\d{6}\Z')
FILE_RE = re.compile(r'cmd(\d{6})\.log\Z')
# one file line (cli_cmd_log._file_line behind the formatter '%(asctime)s.%(msecs)03d %(levelname)-8s %(message)s')
LINE_RE = re.compile(r'^(\d{4}-\d\d-\d\d \d\d:\d\d:\d\d)\.(\d{3}) \S+\s+(?P<ctx>.*?)\s*(?P<cli>\S+) '
                     r'cmd=(?P<cmd>\S*)(?: args="(?P<args>.*)")? res=(?P<res>\w+) sysop=(?P<sysop>[01])'
                     r'(?: via=(?P<via>\S+))?\Z')
# the context in front (cfg.log_helpers.log_ctx): 'Port 1 (name) CH 3 OWN>PEER:', every part may be missing
CTX_RE = re.compile(r'^(?:Port (?P<port>-?\d+)(?: \([^)]*\))?)?\s*(?:CH (?P<ch>\d+))?\s*(?P<who>\S+)?\Z')

_lock = threading.Lock()
_ring = collections.deque(maxlen=RING_MAX)
_rate = {'second': 0, 'sent': 0, 'dropped': 0}
_events = [None]
_listener_error = [0.0]


def _safe(value, max_len=80) -> str:
    from cfg.log_helpers import safe_text
    return safe_text(str(value or ''), max_len=max_len)


def row_of(event: dict) -> dict:
    """ the plain row of a cli_cmd_log event; args as the event has them (already masked) """
    from cfg.log_helpers import mask_host
    port = event.get('port')
    ch = event.get('ch')
    return {'t': float(event.get('time') or 0.0),
            'port': port if isinstance(port, int) and not isinstance(port, bool) else -1,
            'ch': ch if isinstance(ch, int) and not isinstance(ch, bool) else None,
            'own': _safe(event.get('own'), 16), 'peer': _safe(event.get('peer'), 16),
            'cli': _safe(event.get('cli_type'), 16), 'cmd': _safe(event.get('cmd'), 32),
            'args': _safe(event.get('args'), 200), 'res': _safe(event.get('res'), 12),
            'sysop': bool(event.get('sysop')), 'ip': mask_host(event.get('ip') or '') if event.get('ip') else ''}


def _on_command(event: dict):
    """ listener of the command log (CLI thread): into the ring, and as event - never raises """
    try:
        row = row_of(event)
        with _lock:
            _ring.append(row)
            second = int(time.monotonic())
            if second != _rate['second']:
                _rate['second'], _rate['sent'] = second, 0
            if _rate['sent'] >= EVENT_RATE:
                _rate['dropped'] += 1
                return
            _rate['sent'] += 1
            dropped, _rate['dropped'] = _rate['dropped'], 0
            events = _events[0]
        if events is not None:
            events.publish('cmd_log', row=row, dropped=dropped)
    except Exception as ex:     # noqa: BLE001 - a listener never stops a command
        now = time.monotonic()
        if now - _listener_error[0] >= LISTENER_ERROR_S:
            _listener_error[0] = now
            logger.warning(f'UI facade: command log row left out ({type(ex).__name__})')


def attach(events):
    """ the core's start (PoPTCore._init_parts): rows from now on; returns the detach function """
    from cli import cli_cmd_log
    _events[0] = events
    cli_cmd_log.add_listener(_on_command)

    def detach():
        cli_cmd_log.remove_listener(_on_command)
        if _events[0] is events:
            _events[0] = None
    return detach


# ------------------------------------------------------------------ files
def _folder() -> str:
    from cfg.constant import CFG_logging_path
    return CFG_logging_path


def days() -> list:
    """ the days of the command log files there, newest first """
    try:
        names = os.listdir(_folder())
    except OSError:
        return []
    return sorted((m.group(1) for m in map(FILE_RE.match, names) if m), reverse=True)


def _file_of(day: str) -> str:
    from fnc.path_fnc import inside
    folder = _folder()
    path = os.path.join(folder, f'cmd{day}.log')        # the name is built here, never taken from the input
    if not inside(folder, path):
        raise ValueError('day: no such file')
    return path


def parse_line(line: str):
    """ a file line as row, None for a line this module does not know (left out) """
    m = LINE_RE.match(line.rstrip('\r\n'))
    if not m:
        return None
    try:
        t = datetime.strptime(m.group(1), '%Y-%m-%d %H:%M:%S').timestamp() + int(m.group(2)) / 1000.0
    except ValueError:
        return None
    ctx = CTX_RE.match(m.group('ctx').strip().rstrip(':').strip())
    if ctx is None:
        return None
    own, peer = '', ''
    who = ctx.group('who') or ''
    if '>' in who:
        own, peer = who.split('>', 1)
    elif who:
        own = who
    return {'t': t, 'port': int(ctx.group('port')) if ctx.group('port') else -1,
            'ch': int(ctx.group('ch')) if ctx.group('ch') else None, 'own': _safe(own, 16), 'peer': _safe(peer, 16),
            'cli': _safe(m.group('cli'), 16), 'cmd': _safe(m.group('cmd'), 32),
            'args': _safe(m.group('args') or '', 200), 'res': _safe(m.group('res'), 12),
            'sysop': m.group('sysop') == '1', 'ip': ''}


def _lines_backwards(path: str, end: int = 0):
    """ the lines of a file before the byte offset end (0: its end), newest first, at most READ_MAX_BYTES read;
    yields (line, start) - start: the offset of the line, the cursor for the next page; (None, start) when the
    budget ends the read before the start of the file """
    with open(path, 'rb') as f:
        f.seek(0, os.SEEK_END)
        size = f.tell()
        pos = size if end <= 0 or end > size else end
        read, rest = 0, b''
        while pos > 0:
            if read >= READ_MAX_BYTES:
                yield None, pos + len(rest)
                return
            step = min(BLOCK, pos)
            pos -= step
            f.seek(pos)
            chunk = f.read(step) + rest
            read += step
            parts = chunk.split(b'\n')
            rest = parts[0]
            offset = pos + len(chunk)
            for raw in reversed(parts[1:]):
                offset -= len(raw) + 1
                if raw:
                    yield raw.decode('utf-8', 'replace'), offset + 1
        if rest:
            yield rest.decode('utf-8', 'replace'), 0


def _match(row: dict, res: str, cli: str, text: str) -> bool:
    if res and row['res'] != res:
        return False
    if cli and row['cli'].upper() != cli:
        return False
    if text:
        hay = ' '.join((row['own'], row['peer'], row['cmd'], row['args'])).lower()
        if text not in hay:
            return False
    return True


@query('cmdlog.page', role='admin', local_only=True, slow=True,
       args={'day': (str, ''), 'before': (float, 0.0), 'pos': (int, 0), 'limit': (int, 200), 'res': (str, ''),
             'cli': (str, ''), 'text': (str, '')})
def _page(core, day, before, pos, limit, res, cli, text):
    """ {rows (newest first), more, before, pos, days} - see the module text """
    if day and not DAY_RE.match(day):
        raise ValueError('day: yymmdd or empty')
    if not 1 <= limit <= LIMIT_MAX:
        raise ValueError(f'limit: 1..{LIMIT_MAX}')
    if res and res not in RESULTS:
        raise ValueError('res: ' + ', '.join(RESULTS))
    cli = cli.strip().upper()
    if len(cli) > 16:
        raise ValueError('cli: at most 16 characters')
    text = text.strip().lower()
    if len(text) > TEXT_MAX:
        raise ValueError(f'text: at most {TEXT_MAX} characters')
    if before < 0 or pos < 0:
        raise ValueError('before, pos: >= 0')
    rows, more, cursor = [], False, 0
    if not day:
        with _lock:
            ring = list(_ring)
        for row in reversed(ring):
            if before and row['t'] >= before:
                continue
            if _match(row, res, cli, text):
                if len(rows) == limit:
                    more = True
                    break
                rows.append(row)
    else:
        path = _file_of(day)
        if os.path.isfile(path):
            for line, start in _lines_backwards(path, pos):
                if line is None:            # the read budget: the next page goes on from here
                    more, cursor = True, start
                    break
                row = parse_line(line)
                if row is None or (before and row['t'] >= before) or not _match(row, res, cli, text):
                    cursor = start
                    continue
                if len(rows) == limit:
                    more = True
                    break
                rows.append(row)
                cursor = start
            if not more:
                cursor = 0
    return {'rows': rows, 'more': more, 'before': rows[-1]['t'] if rows else before, 'pos': cursor,
            'days': days()}
