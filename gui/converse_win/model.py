""" Converse window (CONVERSE>KOORDINATION-56): Tk-free model.

collect() reads everything in one go (called in a background thread, never in the Tk thread: it
takes the engine and facade locks); the *_rows() functions turn that into table rows of strings;
TraceBuffer keeps the protocol trace of the window. The trace holds user texts: memory only, never
a log or a file, emptied when the window closes (coordinator decision).
"""
import threading
import time
from collections import deque

from cfg.logger_config import logger
from gui.settings.converse_model import state_key

TRACE_MAX   = 500       # lines kept in the window
HISTORY_KEY = {'connecting': 'cw_ev_connecting', 'up': 'cw_ev_up', 'failed': 'cw_ev_failed',
               'down': 'cw_ev_down', 'held': 'cw_ev_held', 'released': 'cw_ev_released',
               'changed': 'cw_ev_changed'}
MODE_KEY    = {'l2': 'cv_mode_l2', 'l4': 'cv_mode_l4', 'accept': 'cv_mode_accept'}
RESULT_KEY  = {'held': 'cw_res_held', 'reconnect': 'cw_res_reconnect', 'accepting': 'cw_res_accepting',
               'restarted': 'cw_res_restarted', 'no such partner': 'cw_res_no_partner',
               'partner off': 'cw_res_off'}


def collect(conv) -> dict:
    """ One picture of the converse; None while there is none (converse not running) """
    if conv is None:
        return None
    rows = conv.link_rows()
    return {'snapshot':   conv.engine.snapshot(),
            'rows':       rows,
            'status':     conv.host_status(),
            'conditions': conv.conditions(),
            'history':    {r['name']: conv.link_history(r['name']) for r in rows},
            'now':        conv.engine._clock()}


##########################################################
# Formatting
def fmt_age(seconds) -> str:
    """ 45s, 12m, 3h05, 2d04 """
    if seconds is None:
        return '-'
    s = max(0, int(seconds))
    if s < 60:
        return f'{s}s'
    if s < 3600:
        return f'{s // 60}m'
    if s < 86400:
        return f'{s // 3600}h{s % 3600 // 60:02d}'
    return f'{s // 86400}d{s % 86400 // 3600:02d}'


def fmt_time(epoch) -> str:
    if not epoch:
        return '-'
    return time.strftime('%H:%M:%S', time.localtime(epoch))


def fmt_pair(a, b) -> str:
    return f'{int(a or 0)}/{int(b or 0)}'


def fmt_rtt(rx, tx) -> str:
    """ PING/PONG time of a link (TNN rxtime/txtime, seconds); '-' before the first PONG """
    return '-' if not rx and not tx else fmt_pair(rx, tx)


##########################################################
# Tables. tr(key) -> text of the GUI language.
def link_rows(data, tr) -> list:
    """ One row per configured partner, joined with its engine link (peer = partner name):
    (name, call, type, state, since, tries / next try, PING/PONG, lines, bytes, dropped, users, reason) """
    if not data:
        return []
    now = data['now']
    links = {l['peer']: l for l in data['snapshot'].get('links', [])}
    out = []
    for r in data['rows']:
        link = links.get(r['name'], {})
        tries = str(r['tries']) if r['tries'] else '-'
        if r.get('next_try') is not None:
            tries += f" / {fmt_age(r['next_try'])}"
        out.append((r['name'], r['call'], tr(MODE_KEY.get(r['mode'], 'cv_mode_l2')),
                    tr(state_key(r)), fmt_age(now - r['since']) if r.get('since') else '-', tries,
                    fmt_rtt(link.get('rxtime'), link.get('txtime')),
                    fmt_pair(link.get('lines_rx'), link.get('lines_tx')) if link else '-',
                    fmt_pair(link.get('bytes_rx'), link.get('bytes_tx')) if link else '-',
                    str(link.get('dropped', 0)) if link else '-',
                    str(link.get('users', 0)) if link else '-',
                    str(r.get('reason') or '')))
    return out


def history_rows(data, name: str, tr) -> list:
    """ Newest first: (time, event, reason) """
    if not data:
        return []
    items = data['history'].get(name, [])
    return [(fmt_time(h['time']), tr(HISTORY_KEY.get(h['event'], 'cw_ev_changed')), h['reason'] or '')
            for h in reversed(items)]


def condition_rows(data, tr) -> list:
    """ (since, text) of the current problems, as conditions() reports them """
    if not data:
        return []
    out = []
    for c in data['conditions']:
        try:
            text = tr(c['title_key']).format(*c['params'])
        except (IndexError, KeyError, ValueError):
            text = c['key']
        out.append((fmt_time(c['since']), text))
    return out


def dest_rows(data, tr) -> list:
    """ (destination, via, runtime, version); runtime 0 = unreachable (TNN DEST rtt 0) """
    if not data:
        return []
    return [(d['name'], d['via'] or '-', str(d['rtt']) if d['rtt'] else tr('cw_unreachable'), d['rev'] or '-')
            for d in data['snapshot'].get('dests', [])]


def remote_rows(data) -> list:
    """ (name, host, channels, via, away) of the users at other hosts """
    if not data:
        return []
    return [(r['name'], r['host'], ' '.join(str(c) for c in r['channels']), r['via'] or '-',
             '*' if r['away'] else '')
            for r in sorted(data['snapshot'].get('remote_users', []), key=lambda x: (x['host'], x['name']))]


def user_rows(data) -> list:
    """ (call, nick, channels, idle, away, lines rx/tx, dropped) of the local users """
    if not data:
        return []
    out = []
    for u in sorted(data['snapshot'].get('users', []), key=lambda x: x['call']):
        chans = ' '.join(f"{c}{'@' if c in u['ops'] else ''}" for c in u['channels']) or str(u['channel'])
        out.append((u['call'], u['nick'] or '', chans, fmt_age(u['idle']), '*' if u['away'] else '',
                    fmt_pair(u['rx'], u['tx']), str(u['dropped'])))
    return out


def channel_rows(data) -> list:
    """ (number, flags, members, topic set by / at); the topic text is not shown """
    if not data:
        return []
    out = []
    for c in data['snapshot'].get('channels', []):
        topic = f"{c['topic_by'] or '?'} {fmt_time(c['topic_time'])}" if c['topic_set'] else '-'
        out.append((str(c['number']), c['flags'] or '-', str(c['members']), topic))
    return out


def stat_rows(data, tr) -> list:
    """ (label, value) """
    if not data:
        return []
    snap = data['snapshot']
    st = snap.get('stats', {})
    links = snap.get('links', [])
    rows = data['rows']
    loops = ', '.join(f"{r['name']} {r['loops']}" for r in rows if r.get('loops')) or '-'
    return [
        (tr('cw_st_hostname'), data['status'].get('hostname') or '-'),
        (tr('cw_st_uptime'), fmt_age(snap.get('uptime'))),
        (tr('cw_st_links'), f"{data['status'].get('up', 0)} / {len(rows)}"),
        (tr('cw_st_dests'), str(len(snap.get('dests', [])))),
        (tr('cw_st_users'), f"{len(snap.get('users', []))} / {len(snap.get('remote_users', []))}"),
        (tr('cw_st_logins'), fmt_pair(st.get('logins'), st.get('logouts'))),
        (tr('cw_st_msgs'), fmt_pair(st.get('msgs'), st.get('privmsgs'))),
        (tr('cw_st_link_lines'), fmt_pair(sum(l['lines_rx'] for l in links), sum(l['lines_tx'] for l in links))),
        (tr('cw_st_dropped'), str(st.get('dropped', 0) + sum(l['dropped'] for l in links))),
        (tr('cw_st_rejected'), str(st.get('rejected', 0))),
        (tr('cw_st_loops'), str(st.get('loops', 0))),
        (tr('cw_st_partner_loops'), loops),
    ]


def result_text(name: str, ok: bool, text: str, tr) -> str:
    """ Answer of reconnect_link / disconnect_link / restart_links for the status line """
    key = RESULT_KEY.get(text)
    if key is None:
        return tr('cw_res_fail').format(name or '-', text)
    return tr(key).format(name)


##########################################################
class TraceBuffer:
    """ Protocol trace of the window. add() is the engine subscriber (any thread, appends only);
    lines(after) gives the lines with a sequence number above `after` for the Tk thread. """

    def __init__(self, size: int = TRACE_MAX):
        self._lines = deque(maxlen=size)
        self._seq = 0

    def add(self, when, direction, name, line):
        # called by the engine's delivery (_flush, one at a time); deque.append is atomic
        self._seq += 1
        self._lines.append((self._seq, when, direction, name, line))

    def lines(self, after: int = 0, link: str = '') -> list:
        return [e for e in list(self._lines) if e[0] > after and (not link or e[3] == link)]

    def links(self) -> list:
        return sorted({e[3] for e in list(self._lines)})

    def clear(self):
        self._lines.clear()

    @property
    def last(self) -> int:
        return self._seq

    @staticmethod
    def text(entry) -> str:
        _seq, when, direction, name, line = entry
        return f'{fmt_time(when)} {direction} {name}: {line}'


class Poller:
    """ Runs fnc in a daemon thread of its own: get() never waits, it starts a run when none is busy
    and returns the last finished value (the Tk thread never takes a core lock) """

    def __init__(self, fnc, start=None):
        self._fnc = fnc
        self._start = start or (lambda target: threading.Thread(target=target, name='PoPT-ConverseWin',
                                                                daemon=True).start())
        self._lock = threading.Lock()
        self._busy = False
        self._value = None

    def get(self):
        with self._lock:
            run = not self._busy
            self._busy = True
        if run:
            self._start(self._run)
        with self._lock:
            return self._value

    def _run(self):
        try:
            value = self._fnc()
        except Exception as ex:
            logger.warning(f"Converse window: reading the converse failed: {ex}")
            value = None
        with self._lock:
            self._value = value
            self._busy = False
