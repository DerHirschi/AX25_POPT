"""
S2 facade of the converse (core/ui_port/REGISTRIEREN.md; Fern-GUI S2, CONFIG>KOORDINATION-140 D 9/10): the
converse settings page reads the state of the running LocalConverse and has the saved converse config taken over.

    query   converse.state()   -> None (no converse) | {l4_available, links, tcp_server, host, conditions}
    command converse.reload()  LocalConverse.reload_cfg(): takes over POPT_CFG['converse'] (dials, closes, renames);
                               in the core tasker: it does not wait (CORE>GUI-2-6 4) - bind/listen of the TCP server
                               are immediate, name lookups and dialing run in their own threads, closing goes to
                               the network thread

admin: the partner rows carry host, address and TCP port. Local only until DEV-Security releases it (S3).
Tk-free (Python >= 3.8).
"""
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query


def _conv(core):
    get = getattr(core, 'get_loConverse', None)
    return get() if callable(get) else None


def _lists(value):
    """ tuples (conditions: params, view) as lists - what arrives over the JSON wire anyway """
    if isinstance(value, dict):
        return {k: _lists(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_lists(v) for v in value]
    return value


def _read(fnc, default):
    """ one part of the state; a part the converse cannot say (old converse, broken row) is its default """
    if not callable(fnc):
        return default
    try:
        value = fnc()
    except Exception:       # noqa: diagnosis view, the page shows the default as before (GUI read it the same way)
        return default
    return value if isinstance(value, type(default)) else default


@query('converse.state', role='admin', local_only=True)
def _state(core):
    """ the converse state for its settings page: NET/ROM service there (l4_available), the configured partners
    (links: LocalConverse.link_rows), the TCP server (tcp_server: on, bind, port, error), the host status (host)
    and the current host link problems (conditions); None without a running converse """
    conv = _conv(core)
    if conv is None:
        return None
    return _lists({'l4_available': _read(getattr(conv, 'l4_available', None), True),
                   'links': _read(getattr(conv, 'link_rows', None), []),
                   'tcp_server': _read(getattr(conv, 'tcp_server_state', None), {}),
                   'host': _read(getattr(conv, 'host_status', None), {}),
                   'conditions': _read(getattr(conv, 'conditions', None), [])})


@command('converse.reload', role='admin', local_only=True, key='')
def _reload(core):
    """ the running converse takes over the saved converse config (LocalConverse.reload_cfg) """
    conv = _conv(core)
    if conv is None:
        raise JobFailed('no converse running')
    conv.reload_cfg()


# ====================================================================================== converse window (R64)
# The converse window (gui/converse_win) over the facade (KOORDINATION R64, SECURITY>GUI-2-16):
#     query    converse.win_state()        admin, slow: the window's picture (gui.converse_win.model.collect before)
#     query    converse.win_view()         operator, slow: the same without addresses (link host/addr, host ban values)
#     query    converse.trace(since)       admin: the protocol trace {seq, entries, dropped, more}; user texts, memory only
#     command  converse.trace_off()        admin: unsubscribe and empty the trace now
#     commands (result {'ok', 'text'}, who always LocalConverse.console_call(), never from the client):
#              converse.link_ping(name) operator; link_reconnect, link_disconnect, links_restart, console(line),
#              kick(call, reason), roles_set(admins, chanops), admin_needs_sys(on), guard_set(rates, filters),
#              ban_set(kind, value, reason, minutes, on) admin
# LocalConverse audits bans, roles, kick and admin_needs_sys itself; the facade audits the link actions and guard_set
# (security 'converse', no texts). The console line is never audited nor logged.
import re
import threading
import time

from core.ui_port.dualport import SeqRing

CONSOLE_MAX = 256
CALL_MAX = 9
NAME_MAX = 32               # a link partner's name
LIST_MAX = 32               # calls per roles list
REASON_MAX = 80             # cfg.converse_cfg.GUARD_REASON_LEN, kick as LocalConverse
BAN_VALUE_MAX = 64
BAN_MINUTES_MAX = 525600    # a year
TRACE_MAX = 500             # lines kept, as the window
TRACE_IDLE_S = 30.0         # no read for this long: unsubscribed and emptied
_CALL_RE = re.compile(r'^[A-Za-z0-9]{1,6}(-[0-9]{1,2})?\Z')


def _need(core):
    conv = _conv(core)
    if conv is None:
        raise JobFailed('no converse running')
    return conv


def _id_text(value):
    """ snapshot.links[].id: the uid of a connection (host links), never repr() of the object """
    if value is None or type(value) in (str, int, float, bool):
        return value
    return str(getattr(value, 'uid', '') or '')


def collect(conv) -> dict:
    """ the window's picture (was gui.converse_win.model.collect); None without a converse. A part the converse
        cannot give (an older one, a broken row) is its default, as converse.state """
    if conv is None:
        return None
    engine = getattr(conv, 'engine', None)
    rows = _read(getattr(conv, 'link_rows', None), [])
    snap = _read(getattr(engine, 'snapshot', None), {})
    for link in snap.get('links', []):
        if isinstance(link, dict) and 'id' in link:
            link['id'] = _id_text(link['id'])
    history = getattr(conv, 'link_history', None)
    clock = getattr(engine, '_clock', None)
    return _lists({'snapshot':   snap,
                   'rows':       rows,
                   'status':     _read(getattr(conv, 'host_status', None), {}),
                   'conditions': _read(getattr(conv, 'conditions', None), []),
                   'history':    {r['name']: _read(lambda n=r['name']: history(n), [])
                                  for r in rows if callable(history) and isinstance(r, dict) and 'name' in r},
                   'guard':      _read(getattr(conv, 'guard_state', None), {}),
                   'roles':      _read(getattr(conv, 'roles', None), {}),
                   'now':        clock() if callable(clock) else 0.0})     # 0.0: no engine clock (stand-ins)


def _redact_ban(ban):
    if isinstance(ban, dict) and ban.get('kind') == 'host':
        ban = dict(ban, value='')
    return ban


def _no_addr(row):
    """ a partner row without its address: no 'host' (name or address of the partner) and no 'addr' (TCP) """
    if not isinstance(row, dict):
        return row
    return {k: v for k, v in row.items() if k not in ('host', 'addr')}


def redact(pic: dict) -> dict:
    """ the picture for operator (SECURITY>GUI-2-16 SOLL 1): no value of a host ban, and no key the leak rule counts
        as an address (link host/addr, own hostname, remote users' host: stricter than SOLL 1, one rule); addresses
        in free texts (reason, error, channel topic) masked (KANN 2); no topic text of a secret or private channel
        (KOORDINATION>CORE-143) """
    if not isinstance(pic, dict):
        return pic
    pic = dict(pic)
    pic['rows'] = [_no_addr(r) for r in pic.get('rows', [])]
    guard = dict(pic.get('guard') or {})
    guard['bans'] = [_redact_ban(b) for b in guard.get('bans', [])]
    if isinstance(guard.get('cfg'), dict):
        guard['cfg'] = dict(guard['cfg'], bans=[_redact_ban(b) for b in guard['cfg'].get('bans', [])])
    pic['guard'] = guard
    snap = pic.get('snapshot')
    if isinstance(snap, dict) and isinstance(snap.get('channels'), list):
        pic['snapshot'] = dict(snap, channels=[_topic_seen(c) for c in snap['channels']])
    return _strip_addr_keys(pic)


HIDDEN_TOPIC_FLAGS = ('s', 'p')     # secret, private: like a non-member in Converse, no topic text below admin


def _topic_seen(channel):
    """ a channel row for operator: the topic text of a secret or private channel left empty (topic_set stays) """
    if not isinstance(channel, dict) or not any(f in str(channel.get('flags') or '') for f in HIDDEN_TOPIC_FLAGS):
        return channel
    return dict(channel, topic='')


def _strip_addr_keys(value):
    """ every key the leak rule counts as an address (core/ui_port/leaks.ADDR_KEY: host, addr, hostname ...) left
        out, at any depth - the same rule the facade contract test applies below admin """
    from core.ui_port.leaks import ADDR_KEY
    if isinstance(value, dict):
        return {k: _strip_addr_keys(v) for k, v in value.items() if not (isinstance(k, str) and ADDR_KEY.search(k))}
    if isinstance(value, list):
        return [_strip_addr_keys(v) for v in value]
    if isinstance(value, str):
        return mask_addresses(value)
    return value


# an IPv4 address (with net or port), an IPv6 address ([..]:port too): free texts of errors (reason, error)
_ADDR_TEXT = re.compile(r'\[?(?<![\w:.])(?:(?:\d{1,3}\.){3}\d{1,3}(?:/\d{1,2})?'
                        r'|(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4})(?![\w.])\]?(?::\d{1,5})?')


def mask_addresses(text: str) -> str:
    """ KANN 2 (SECURITY>GUI-2-17): addresses in a free text (an error 'host:port' in a link's reason) become the
        installation's host mask (cfg.log_helpers.mask_host) - also a later error text never leaks one to operator """
    if not text or not any(c.isdigit() for c in text):
        return text
    from cfg.log_helpers import mask_host

    def one(m):
        found = m.group(0)
        core_ = found.strip('[]').rsplit(']', 1)[0]
        if '.' in found:
            return mask_host(found)                     # IPv4 (net, port)
        if '::' in core_ or any(c in 'abcdefABCDEF' for c in core_):
            return mask_host(found)                     # IPv6; a time of day 12:30:45 stays
        return found
    return _ADDR_TEXT.sub(one, text)


# TW-P147-6 (KOORDINATION>TNC-34): a big converse (x10: 250 + 250 users) gave a picture over RESULT_MAX_BYTES; the
# slow job refused it and the window had no picture at all, also locally. fit() makes it smaller instead: the link
# history first, then the lists in this order (the local users last: the admin acts on them). 'cut' tells the
# window how many entries of each list are not in the picture ({} = all of it).
PICTURE_MAX_BYTES = 160 * 1024      # wire form; RESULT_MAX_BYTES (192 KiB) with room for the frame of the answer
HISTORY_KEEP = (20, 5, 0)           # entries per link, the newest
CUT_LISTS = ('dests', 'remote_users', 'channels', 'users')     # snapshot lists, the first one is cut first


def _wire_size(value) -> int:
    from core.ui_port import wire
    return len(wire.dumps(value).encode('utf-8'))


def _list_size(sizes, keep: int, tail: bool = False) -> int:
    """ wire size of the first (tail: last) keep items of a list whose items have these wire sizes: compact JSON,
        '[' ']' and one ',' between two items """
    part = sizes[len(sizes) - keep:] if tail else sizes[:keep]
    return 2 + sum(part) + max(0, len(part) - 1)


def fit(pic, limit: int = PICTURE_MAX_BYTES):
    """ the picture in at most limit bytes of wire form, with pic['cut'] = {list name: entries left out}
        ('history' counts the link history entries). Never raises: a picture it cannot judge stays as it is.
        P147-8 (x20 first picture and refresh): the same steps and the same result as _fit_exact, without the whole
        picture in wire form: each item of the lists that may be cut is sized once, the rest of the picture once,
        and a step changes the size only by its lists (compact JSON: a list is '[' items joined by ',' ']') """
    if not isinstance(pic, dict):
        return pic
    pic = dict(pic, cut={})
    try:
        history = pic.get('history') if isinstance(pic.get('history'), dict) else None
        snap = pic.get('snapshot') if isinstance(pic.get('snapshot'), dict) else None
        h_sizes = {k: [_wire_size(x) for x in v] for k, v in (history or {}).items() if isinstance(v, list)}
        s_sizes = {n: [_wire_size(x) for x in snap[n]] for n in CUT_LISTS
                   if snap is not None and isinstance(snap.get(n), list)}
        rest = dict(pic)
        if h_sizes:
            rest['history'] = {k: ([] if k in h_sizes else v) for k, v in history.items()}
        if s_sizes:
            rest['snapshot'] = dict(snap, **{n: [] for n in s_sizes})
        size = (_wire_size(rest) + sum(_list_size(v, len(v)) - 2 for v in h_sizes.values())
                + sum(_list_size(v, len(v)) - 2 for v in s_sizes.values()))
        if size <= limit:
            return pic
        cut = {}
        cut_size = _wire_size(cut)

        def cut_now():
            nonlocal size, cut_size
            new = _wire_size(cut)
            size += new - cut_size
            cut_size = new
        if history is not None:
            now = {k: _list_size(v, len(v)) for k, v in h_sizes.items()}
            for keep in HISTORY_KEEP:
                dropped = sum(max(0, len(v) - keep) for v in history.values() if isinstance(v, list))
                trimmed = {k: (v[len(v) - keep:] if keep else []) if isinstance(v, list) else v
                           for k, v in history.items()}
                if dropped:
                    cut['history'] = dropped
                pic['history'] = trimmed
                for k, v in h_sizes.items():
                    new = _list_size(v, min(keep, len(v)), tail=True)
                    size += new - now[k]
                    now[k] = new
                cut_now()
                if size <= limit:
                    break
        if size > limit and snap is not None:
            snap = pic['snapshot'] = dict(snap)
            for name in CUT_LISTS:
                items = snap.get(name)
                if size <= limit or not isinstance(items, list) or not items:
                    continue
                sizes = s_sizes[name]
                part = _list_size(sizes, len(items))
                room = limit - (size - part)
                keep = max(0, min(len(items), int(len(items) * room / part) - 1)) if part > 0 else len(items)
                shown = part
                while True:
                    snap[name] = items[:keep]
                    cut[name] = len(items) - keep
                    new = _list_size(sizes, keep)
                    size += new - shown
                    shown = new
                    cut_now()
                    if size <= limit or keep == 0:
                        break
                    keep = keep * 9 // 10
                if not cut[name]:
                    del cut[name]
                    cut_now()
        pic['cut'] = cut
        return pic
    except Exception as ex:     # noqa: BLE001 - the picture as it was; the job may still refuse it
        logger.debug(f"converse window: fit failed: {ex!r}")
        pic.pop('cut', None)
        return pic


def _fit_exact(pic, limit: int = PICTURE_MAX_BYTES):
    """ fit() the long way: the whole picture in wire form after each step (the reference of the tests) """
    if not isinstance(pic, dict):
        return pic
    pic = dict(pic, cut={})
    try:
        size = _wire_size(pic)
        if size <= limit:
            return pic
        cut = {}
        history = pic.get('history')
        if isinstance(history, dict):
            for keep in HISTORY_KEEP:
                dropped = sum(max(0, len(v) - keep) for v in history.values() if isinstance(v, list))
                trimmed = {k: (v[len(v) - keep:] if keep else []) if isinstance(v, list) else v
                           for k, v in history.items()}
                if dropped:
                    cut['history'] = dropped
                pic['history'] = trimmed
                size = _wire_size(dict(pic, cut=cut))
                if size <= limit:
                    break
        snap = pic.get('snapshot')
        if size > limit and isinstance(snap, dict):
            snap = pic['snapshot'] = dict(snap)
            for name in CUT_LISTS:
                items = snap.get(name)
                if size <= limit or not isinstance(items, list) or not items:
                    continue
                part = _wire_size(items)
                room = limit - (size - part)
                keep = max(0, min(len(items), int(len(items) * room / part) - 1)) if part > 0 else len(items)
                while True:
                    snap[name] = items[:keep]
                    cut[name] = len(items) - keep
                    size = _wire_size(dict(pic, cut=cut))
                    if size <= limit or keep == 0:
                        break
                    keep = keep * 9 // 10
                if not cut[name]:
                    del cut[name]
        pic['cut'] = cut
        return pic
    except Exception as ex:     # noqa: BLE001 - the picture as it was; the job may still refuse it
        logger.debug(f"converse window: fit failed: {ex!r}")
        pic.pop('cut', None)
        return pic


@query('converse.win_state', role='admin', local_only=True, slow=True)
def _win_state(core):
    """ the converse window's picture: engine snapshot, link rows, host status, conditions, link history, guard
        (with bans), roles, clock, cut (TW-P147-6: what fit() left out); None without a running converse """
    conv = _conv(core)
    return None if conv is None else fit(collect(conv))


@query('converse.win_view', role='operator', local_only=True, slow=True)
def _win_view(core):
    """ converse.win_state without addresses: no link host/addr, host ban values empty """
    conv = _conv(core)
    return None if conv is None else fit(redact(collect(conv)))


# ------------------------------------------------------------------ trace
class _Trace:
    """ the protocol trace of the window: subscribed with the first read, unsubscribed and emptied after
        TRACE_IDLE_S without a read, on trace_off and when the converse changes. Memory only """

    def __init__(self, start_watch=None):
        self.ring = SeqRing(TRACE_MAX)
        self.engine = None
        self.last_read = 0.0
        self.watch = None               # the idle watch thread; set and cleared only under _lock
        self._start_watch = start_watch     # start_watch(trace) -> a started thread
        self._lock = threading.Lock()

    def add(self, when, direction, link, line):
        self.ring.extend([{'time': when, 'dir': str(direction), 'link': str(link or ''), 'line': str(line)}])

    def read(self, engine, since, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            if self.engine is not engine:
                self._off()
                if engine is not None:
                    engine.trace_subscribe(self.add)
                    self.engine = engine
            if self.engine is not None and self.watch is None and self._start_watch is not None:
                # KANN 1 (SECURITY>GUI-2-17): a subscription never stays without its watch - the watch ends only
                # under this lock (watch_ends), so it cannot end between this check and the subscribe
                self.watch = self._start_watch(self)
            self.last_read = now
        return self.ring.read(since)

    def _off(self):
        if self.engine is not None:
            try:
                self.engine.trace_unsubscribe(self.add)
            finally:
                self.engine = None
        self.ring.clear()

    def off(self):
        with self._lock:
            self._off()

    def watch_ends(self, now=None) -> bool:
        """ the watch asks whether it may end: nothing subscribed; then it is gone (under the lock) """
        with self._lock:
            if self.engine is None:
                self.watch = None
                return True
            return False

    def idle_check(self, now=None):
        now = time.monotonic() if now is None else now
        with self._lock:
            if self.engine is not None and now - self.last_read > TRACE_IDLE_S:
                self._off()


def trace_of(core) -> _Trace:
    tr = getattr(core, '_converse_win_trace', None)
    if tr is None:
        tr = _Trace(lambda t: _start_idle_watch(core, t))
        core._converse_win_trace = tr
    return tr


def _start_idle_watch(core, tr):
    """ called by _Trace.read under its lock when it subscribes without a watch """
    def watch():
        while getattr(core, '_converse_win_trace', None) is tr:
            time.sleep(TRACE_IDLE_S / 3)
            tr.idle_check()
            if tr.watch_ends():
                return              # nothing subscribed: the next subscribe starts a new watch
        tr.watch_ends()
    thread = threading.Thread(target=watch, name='PoPT-ConverseTrace-Idle', daemon=True)
    thread.start()
    return thread


@query('converse.trace', role='admin', local_only=True, args={'since': (int, 0)})
def _trace(core, since):
    """ the protocol trace since a sequence number: {seq, entries: [{time, dir, link, line}], dropped, more}.
        Holds user texts: memory only, never a log or a file """
    tr = trace_of(core)
    conv = _conv(core)
    return tr.read(getattr(conv, 'engine', None), since)


@command('converse.trace_off', role='admin', local_only=True, key='')
def _trace_off(core):
    """ unsubscribe the trace and empty it now (the window closes or switches the trace off) """
    tr = getattr(core, '_converse_win_trace', None)
    if tr is not None:
        tr.off()


# ------------------------------------------------------------------ commands
def _answer(res) -> dict:
    try:
        ok, text = res
    except (TypeError, ValueError):
        ok, text = bool(res), ''
    return {'ok': bool(ok), 'text': str(text or '')[:400]}


def _audit(action, who, result, **detail):
    from cfg.logger_config import logger
    try:
        from core.security import get_security
        get_security().audit('converse', action, call=str(who or ''), result=result, **detail)
    except Exception as ex:
        logger.error(f"Converse: audit of {action} failed: {ex!r}")


def _run(core, fnc, *args, audit=None, with_who=False, **detail):
    conv = _need(core)
    who = conv.console_call()
    try:
        res = _answer(getattr(conv, fnc)(*args, who=who) if with_who else getattr(conv, fnc)(*args))
    except Exception:
        if audit:
            _audit(audit, who, 'error', **detail)
        raise
    if audit:
        _audit(audit, who, 'ok' if res['ok'] else 'refused', **detail)
    return res


def _text(value, limit, what):
    value = str(value)
    if len(value) > limit:
        raise JobFailed(f'{what} longer than {limit} characters')
    return value


def _name(name):
    name = _text(name, NAME_MAX, 'name')
    if not name or not name.isprintable():
        raise JobFailed('bad link name')
    return name


def _call(call):
    call = _text(call, CALL_MAX, 'call')
    if not _CALL_RE.match(call):
        raise JobFailed(f'bad call {call!r}')
    return call


def _printable(value, limit):
    return ''.join(c for c in str(value or '') if c.isprintable())[:limit]


def _calls(value):
    if value is None:
        return None
    if not isinstance(value, list) or len(value) > LIST_MAX:
        raise JobFailed(f'a list of at most {LIST_MAX} calls')
    return [_call(c) for c in value]


@command('converse.link_ping', role='operator', local_only=True, result=True, args={'name': str})
def _link_ping(core, name):
    """ PING to a host link partner now (no change) """
    return _run(core, 'ping_link', _name(name))


@command('converse.link_reconnect', role='admin', local_only=True, result=True, args={'name': str})
def _link_reconnect(core, name):
    """ dial a host link partner again """
    name = _name(name)
    return _run(core, 'reconnect_link', name, audit='link_reconnect', partner=name)


@command('converse.link_disconnect', role='admin', local_only=True, result=True, args={'name': str})
def _link_disconnect(core, name):
    """ hold a host link (disconnect, no redial) """
    name = _name(name)
    return _run(core, 'disconnect_link', name, audit='link_disconnect', partner=name)


@command('converse.links_restart', role='admin', local_only=True, result=True, key='')
def _links_restart(core):
    """ restart all host links """
    return _run(core, 'restart_links', audit='links_restart')


@command('converse.console', role='admin', local_only=True, result=True, key='', args={'line': str},
         secret_result=True)     # 421: a free host answer (users' addresses) - not to the network (until secret_read)
def _console(core, line):
    """ one host command line to the engine under the console call (not audited, not logged) """
    line = _text(line, CONSOLE_MAX, 'line')
    if any(not c.isprintable() and c != '\t' for c in line):
        raise JobFailed('control characters in the line')
    conv = _need(core)
    return _answer(conv.console(conv.console_call(), line))


@command('converse.kick', role='admin', local_only=True, result=True,
         args={'call': str, 'reason': (str, '')})
def _kick(core, call, reason):
    """ remove a local user from the converse (LocalConverse audits it) """
    return _run(core, 'kick_user', _call(call), _printable(reason, REASON_MAX), with_who=True)


@command('converse.roles_set', role='admin', local_only=True, result=True, key='',
         args={'admins': (list, None), 'chanops': (list, None)})
def _roles_set(core, admins, chanops):
    """ converse admins and fixed channel operators (None: unchanged; LocalConverse audits each change) """
    if chanops is not None:
        if not isinstance(chanops, list) or len(chanops) > LIST_MAX:
            raise JobFailed(f'a list of at most {LIST_MAX} channel operators')
    return _run(core, 'set_roles', _calls(admins), _chanops(chanops), with_who=True)


def _chanops(value):
    """ [{'call', 'channel'}, ...] as LocalConverse.roles gives them """
    if value is None:
        return None
    out = []
    for item in value:
        if not isinstance(item, dict) or type(item.get('channel')) is not int:
            raise JobFailed("a channel operator is {'call', 'channel'}")
        out.append({'call': _call(item.get('call', '')), 'channel': item['channel']})
    return out


@command('converse.admin_needs_sys', role='admin', local_only=True, result=True, key='', args={'on': bool})
def _admin_needs_sys(core, on):
    """ converse admins need the node sysop right (LocalConverse audits it) """
    return _run(core, 'set_admin_needs_sys', bool(on), with_who=True)


@command('converse.guard_set', role='admin', local_only=True, result=True, key='',
         args={'rates': (dict, None), 'filters': (list, None)})
def _guard_set(core, rates, filters):
    """ protection: rate limits (GUARD_RANGES) and filters (the engine checks regex_risky) """
    from cfg.converse_cfg import GUARD_FILTERS_MAX, GUARD_PATTERN_LEN, GUARD_RANGES
    if rates is not None:
        for key, value in rates.items():
            if key not in GUARD_RANGES:
                raise JobFailed(f'unknown rate {key!r}')
            low, high = GUARD_RANGES[key]
            if type(value) is not int or not low <= value <= high:
                raise JobFailed(f'{key}: a whole number {low}..{high}')
    if filters is not None and len(filters) > GUARD_FILTERS_MAX:
        raise JobFailed(f'at most {GUARD_FILTERS_MAX} filters')
    for f in filters or ():
        if not isinstance(f, dict):
            raise JobFailed('a filter is a dict')
        for value in f.values():
            if isinstance(value, str) and len(value) > GUARD_PATTERN_LEN:
                raise JobFailed(f'a filter text is longer than {GUARD_PATTERN_LEN} characters')
    return _run(core, 'set_guard_rules', rates, filters, with_who=True, audit='guard_set',
                rates=len(rates or {}), filters=-1 if filters is None else len(filters))


@command('converse.ban_set', role='admin', local_only=True, result=True,
         args={'kind': str, 'value': str, 'reason': (str, ''), 'minutes': (int, 0), 'on': (bool, True)},
         choices={'kind': ('host', 'call', 'channel')})
def _ban_set(core, kind, value, reason, minutes, on):
    """ set or lift a ban (LocalConverse audits it over the engine hook) """
    value = _text(value, BAN_VALUE_MAX, 'value')
    if not value or not value.isprintable():
        raise JobFailed('bad ban value')
    if not 0 <= minutes <= BAN_MINUTES_MAX:
        raise JobFailed(f'minutes 0..{BAN_MINUTES_MAX}')
    return _run(core, 'ban_set', kind, value, _printable(reason, REASON_MAX), minutes, bool(on), with_who=True)


# ====================================================================================== stored nick / text (R73)
# KOORDINATION>CORE-152 (user): the sysop sees, changes and deletes what converse/pers_store keeps.
#     query    converse.user_store(kind, offset, limit, match)  admin: {kind, rows, total, offset}, newest first
#     command  converse.user_store_set(name, host, nick, pers)  admin: a field None = kept, '' = cleared
#     command  converse.user_store_del(name, host, all_net)      admin: one entry (host '' = the local one), or
#                                                                 with all_net every entry learned from the net
# A local entry takes effect on a logged-in user at once (and goes to the host links like his own /nick or
# /pers); a net entry only changes the store. Class SECURITY>CORE-116: admin (the sysop), also from the network
# (N172: the remote admin may do all; converse texts go round the net anyway, no addresses in it), no step-up;
# LocalConverse audits each set/del (name, book, the texts cut to AUDIT_TEXT_MAX).
STORE_ROWS_MAX = 200
STORE_TEXT_MAX = 256            # converse.commands.PERS_MAX
STORE_HOST_MAX = 15             # hostproto.NAME_LEN


_STORE_WORD = re.compile(r'^[A-Za-z0-9._-]{1,15}\Z')     # SECURITY>CORE-116: names and hosts strict


def _store_name(name):
    name = _text(name, STORE_HOST_MAX, 'name')
    if not _STORE_WORD.match(name):
        raise JobFailed('bad name')
    return name


def _store_host(host):
    host = _text(host, STORE_HOST_MAX, 'host')
    if host and not _STORE_WORD.match(host):
        raise JobFailed('bad host')
    return host


@query('converse.user_store', role='admin', local_only=False,
       args={'kind': (str, 'local'), 'offset': (int, 0), 'limit': (int, 100), 'match': (str, '')})
def _user_store(core, kind, offset, limit, match):
    """ stored nicks and personal texts: kind 'local' (per login name) or 'net' (per name@host); None without a
        running converse (one without the store too) """
    if kind not in ('local', 'net'):
        raise ValueError("kind: 'local' or 'net'")
    if not 0 <= offset or not 0 < limit <= STORE_ROWS_MAX:
        raise ValueError(f'offset >= 0, limit 1..{STORE_ROWS_MAX}')
    rows = getattr(_conv(core), 'user_store_rows', None)
    if not callable(rows):          # no converse (or one without the store)
        return None
    match = _printable(match, STORE_HOST_MAX * 2 + 1)
    if match and not all(_STORE_WORD.match(part) for part in match.split('@') if part):
        raise ValueError('match: letters, digits, . _ - and @')
    return _lists(rows(kind, offset, limit, match))


def _store_run(core, client, fnc, *args):
    """ R78 F1 (SECURITY): the audit of a store change names who did it - from the net the GUI account and its
        address (by = origin, ip = address; as linkprobe._by), at the core's window the console call as before.
        F6: a refusal of the store is JobFailed with its text, as every other command here """
    conv = _need(core)
    who, by = conv.console_call(), None
    try:
        from core.ui_port.clients import registry
        rec = registry(core).get(client)
    except Exception:     # noqa: BLE001 - only the audit's who: an unknown client is not the local window
        rec = None
    if rec is None or getattr(rec, 'origin', '') != 'local':
        account = str(getattr(rec, 'account', '') or '')[:32]
        who = account or f'client:{str(client)[:32]}'
        by = {'by': str(getattr(rec, 'origin', '') or 'unknown')[:16], 'ip': str(getattr(rec, 'peer', '') or '')}
    res = _answer(getattr(conv, fnc)(*args, who=who, by=by))
    if not res['ok']:
        raise JobFailed(res['text'] or f'{fnc}: refused')
    return res


@command('converse.user_store_set', role='admin', local_only=False, result=True, with_client=True,
         args={'name': str, 'host': (str, ''), 'nick': (str, None), 'pers': (str, None)})
def _user_store_set(core, client, name, host, nick, pers):
    """ change a stored entry: nick / pers None = kept, '' = cleared (host '' = the local entry of the login
        name) """
    if nick is not None:
        nick = _text(nick, STORE_HOST_MAX, 'nick')
    if pers is not None:
        pers = _text(pers, STORE_TEXT_MAX, 'pers')
    return _store_run(core, client, 'user_store_set', _store_name(name), _store_host(host), nick, pers)


@command('converse.user_store_del', role='admin', local_only=False, result=True, with_client=True,
         args={'name': (str, ''), 'host': (str, ''), 'all_net': (bool, False)})
def _user_store_del(core, client, name, host, all_net):
    """ delete one stored entry (host '' = the local one); all_net: every entry learned from the net (name and
        host empty then) """
    if all_net:
        if name or host:
            raise JobFailed('all_net: no name or host')
        return _store_run(core, client, 'user_store_clear_net')
    return _store_run(core, client, 'user_store_del', _store_name(name), _store_host(host))
