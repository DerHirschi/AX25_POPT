""" Converse window (CONVERSE>KOORDINATION-56): Tk-free model.

the picture comes from the facade (converse.win_state, converse/converse_ui_port.collect, R64); the *_rows() functions turn that into table rows of strings;
TraceBuffer keeps the protocol trace of the window. The trace holds user texts: memory only, never
a log or a file, emptied when the window closes (coordinator decision).
"""
import threading
import time
from collections import deque

from cfg.logger_config import logger
from gui.settings.converse_model import state_key

TRACE_MAX   = 500       # lines kept in the window
TOPIC_SHORT = 60        # characters of a topic in the channel table (the full text: tooltip, channel page)
TOPIC_MAX   = 512       # characters of a topic the window shows at all (a host may send anything)
UPS_WARN    = 10        # reconnects in 24 h from which the link detail marks the value
RATE_KEYS   = ('rate_host', 'rate_user', 'rate_channel', 'rate_window')
HISTORY_KEY = {'connecting': 'cw_ev_connecting', 'up': 'cw_ev_up', 'failed': 'cw_ev_failed',
               'down': 'cw_ev_down', 'held': 'cw_ev_held', 'released': 'cw_ev_released',
               'changed': 'cw_ev_changed'}
MODE_KEY    = {'l2': 'cv_mode_l2', 'l4': 'cv_mode_l4', 'accept': 'cv_mode_accept'}
RESULT_KEY  = {'held': 'cw_res_held', 'reconnect': 'cw_res_reconnect', 'accepting': 'cw_res_accepting',
               'restarted': 'cw_res_restarted', 'no such partner': 'cw_res_no_partner',
               'partner off': 'cw_res_off'}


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


def topic_text(c) -> str:
    """ the topic of a channel row as one printable line (Nutzer 27.12.: topic from win_state, DEV-Core): line
        breaks and control characters of other hosts become spaces, at most TOPIC_MAX characters; '' without """
    text = c.get('topic') if isinstance(c, dict) else ''
    if not isinstance(text, str) or not c.get('topic_set', True):
        return ''
    text = ''.join(ch if ch.isprintable() else ' ' for ch in text[:TOPIC_MAX * 2])
    return ' '.join(text.split())[:TOPIC_MAX]


def short_text(text: str, most: int = TOPIC_SHORT) -> str:
    """ text cut to most characters, '…' at the end when cut """
    return text if len(text) <= most else text[:most - 1].rstrip() + '…'


def topic_by_at(c) -> str:
    return f"{c['topic_by'] or '?'} {fmt_time(c['topic_time'])}" if c['topic_set'] else '-'


def channel_rows(data) -> list:
    """ (number, flags, members, topic (cut to TOPIC_SHORT), topic set by / at) """
    if not data:
        return []
    out = []
    for c in data['snapshot'].get('channels', []):
        out.append((str(c['number']), c['flags'] or '-', str(c['members']), short_text(topic_text(c)) or '-',
                    topic_by_at(c)))
    return out


def channel_topic(data, number: int) -> str:
    """ the whole topic of a channel ('' without data, channel or topic) """
    if not data:
        return ''
    c = next((c for c in data['snapshot'].get('channels', []) if c['number'] == number), None)
    return topic_text(c) if c is not None else ''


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
        """ user texts hidden: in the window and in a saved capture alike (F4) """
        _seq, when, direction, name, line = entry
        return f'{fmt_time(when)} {direction} {name}: {mask_line(line)}'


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


##########################################################
# Variant B (N118): tree on the left, details on the right
def tree_nodes(data, tr) -> list:
    """ (iid, parent, text) of the tree, in order. Partners 'link:<name>', channels 'chan:<n>' """
    out = [('schema', '', tr('cw_tab_schema')), ('links', '', tr('cw_tab_links'))]
    for r in (data or {}).get('rows', []):
        out.append((f"link:{r['name']}", 'links', r['name']))
    out.append(('channels', '', tr('cw_channels')))
    for c in (data or {}).get('snapshot', {}).get('channels', []):
        out.append((f"chan:{c['number']}", 'channels', tr('cw_node_channel').format(c['number'])))
    out += [('dests', '', tr('cw_tab_dests')), ('users', '', tr('cw_local_users')),
            ('rights', '', tr('cw_node_rights')), ('guard', '', tr('cw_node_guard')),
            ('stats', '', tr('cw_tab_stats')), ('trace', '', tr('cw_tab_trace'))]
    return out


def link_detail(data, name: str, tr) -> list:
    """ (label, value) key figures of one partner (B1) """
    if not data:
        return []
    row = next((r for r in data['rows'] if r['name'] == name), None)
    if row is None:
        return []
    now = data['now']
    link = next((l for l in data['snapshot'].get('links', []) if l['peer'] == name), {})
    tries = str(row['tries']) if row['tries'] else '-'
    if row.get('next_try') is not None:
        tries += f" / {fmt_age(row['next_try'])}"
    pong = row.get('pong_time') or link.get('pong_time')
    ups = int(row.get('ups_24h') or 0)
    return [
        (tr('cw_col_state'), tr(state_key(row))),
        (tr('cw_col_since'), fmt_age(now - row['since']) if row.get('since') else '-'),
        (tr('cv_call'), row['call'] or '-'),
        (tr('cv_mode'), tr(MODE_KEY.get(row['mode'], 'cv_mode_l2'))),
        (tr('cw_col_host'), link.get('host') or '-'),
        (tr('cw_col_rev'), ' '.join(x for x in (link.get('rev'), link.get('features')) if x) or '-'),
        (tr('cw_col_ping'), fmt_rtt(link.get('rxtime'), link.get('txtime'))),
        (tr('cw_last_pong'), fmt_age(now - pong) if pong else '-'),
        (tr('cw_ups_24h'), f"{ups}{' !' if ups >= UPS_WARN else ''}"),
        (tr('cw_col_tries'), tries),
        (tr('cw_col_lines'), fmt_pair(link.get('lines_rx'), link.get('lines_tx')) if link else '-'),
        (tr('cw_col_bytes'), fmt_pair(link.get('bytes_rx'), link.get('bytes_tx')) if link else '-'),
        (tr('cw_col_dropped'), str(link.get('dropped', 0)) if link else '-'),
        (tr('cw_col_users'), str(link.get('users', 0)) if link else '-'),
        (tr('cw_col_reason'), str(row.get('reason') or '-')),
    ]


def behind_rows(data, name: str) -> list:
    """ What is behind one partner: ('dest', name, rtt, version) and ('user', name@host, channels, '') """
    if not data:
        return []
    snap = data['snapshot']
    out = [(d['name'], str(d['rtt']) if d['rtt'] else '0', d['rev'] or '-')
           for d in snap.get('dests', []) if d['via'] == name]
    out += [(f"{r['name']}@{r['host']}", ' '.join(str(c) for c in r['channels']), '')
            for r in sorted(snap.get('remote_users', []), key=lambda x: (x['host'], x['name']))
            if r['via'] == name]
    return out


def channel_detail(data, number: int, tr) -> list:
    if not data:
        return []
    c = next((c for c in data['snapshot'].get('channels', []) if c['number'] == number), None)
    if c is None:
        return []
    return [(tr('cw_col_flags'), c['flags'] or '-'), (tr('cw_col_members'), str(c['members'])),
            (tr('cw_col_topic_by'), topic_by_at(c))]


def member_rows(data, number: int) -> list:
    """ (name, host, '@' for operators, idle, away) of a channel; local users first (call as name) """
    if not data:
        return []
    snap = data['snapshot']
    host = data['status'].get('hostname') or ''
    out = [(u['call'], host, '@' if number in u['ops'] else '', fmt_age(u['idle']), '*' if u['away'] else '')
           for u in sorted(snap.get('users', []), key=lambda x: x['call']) if number in u['channels']]
    out += [(r['name'], r['host'], '@' if number in r['ops'] else '', '', '*' if r['away'] else '')
            for r in sorted(snap.get('remote_users', []), key=lambda x: (x['host'], x['name']))
            if number in r['channels']]
    return out


def admin_rows(data) -> list:
    return [(c,) for c in ((data or {}).get('roles') or {}).get('admins', [])]


def chanop_rows(data) -> list:
    return [(c['call'], str(c['channel'])) for c in ((data or {}).get('roles') or {}).get('chanops', [])]


def filter_rows(data, tr) -> list:
    """ (kind, pattern, direction, action, on) of the text filters """
    rules = (((data or {}).get('guard') or {}).get('cfg') or {}).get('filters', [])
    return [(tr(f"cw_fk_{f['kind']}"), str(f['value']), tr(f"cw_fd_{f['dir']}"), tr(f"cw_fa_{f['action']}"),
             '' if f.get('on', True) else tr('cw_off')) for f in rules]


def ban_rows(data, tr) -> list:
    """ (kind, value, ends in, reason) of the bans in force """
    if not data:
        return []
    now = data['now']
    return [(tr(f"cw_bk_{b['kind']}"), b['value'], fmt_age(b['until'] - now) if b.get('until') else tr('cw_ban_ever'),
             b.get('reason') or '') for b in (data.get('guard') or {}).get('bans', [])]


def guard_rates(data) -> dict:
    cfg = ((data or {}).get('guard') or {}).get('cfg') or {}
    return {k: cfg.get(k) for k in RATE_KEYS}


# Capture: user texts are always hidden (coordinator decision F4). Words kept after the command.
_KEEP_WORDS = {'cmsg': 2, 'umsg': 2, 'away': 3, 'topi': 4, 'user': 5, 'uadd': 4, 'udat': 2}
HIDDEN = '<…>'


def mask_line(line: str) -> str:
    """ '/..CMSG md2bbb 5 hello' -> '/..CMSG md2bbb 5 <…>'; other lines unchanged """
    if not line.startswith('/..'):
        return line
    words = line[3:].split(' ')
    keep = _KEEP_WORDS.get(words[0].lower()[:4]) if words and words[0] else None
    if keep is None or len(words) <= keep + 1:
        return line
    rest = ' '.join(words[keep + 1:])
    if not rest.strip() or rest.strip() == '~~':
        return line
    return '/..' + ' '.join(words[:keep + 1]) + ' ' + HIDDEN
