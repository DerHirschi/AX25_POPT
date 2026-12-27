"""
PoPT security: persistence in data/security/ (outside the SQL database and the pickled config).

    bans.json                 active bans + repeat counters (atomic: temp file, fsync, os.replace)
    events_YYYY-MM.jsonl      events, condensed per minute and (ip, service, kind, port)
    hours_YYYY-MM.jsonl       hour statistics (events per kind/service, bans) for the charts
    actions_YYYY-MM.jsonl     bans, unbans, alerts (who/why) – the ban history
    audit_YYYY-MM.jsonl       audit channel (A5): what a user did in a service (web admin, logins ...)

File modes (B-0481): the files hold IP addresses and the ban history - only the owner may read them. The
directory is 0700, every file 0600, whatever the umask; secure_dir() corrects older ones at the start
(no symlinks followed). Windows: nothing changed (its ACLs).

The jsonl files are written by one writer thread (append, flushed every few seconds) and removed
after `retention_days` (user decision 10: 360 days). Reading (load_range) is blocking file I/O:
callers run it in a worker, never in the Tk thread or a port thread.
"""
import json
import logging
import os
import queue
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger

MAX_EVENT_LINES_DAY = 100000    # event records per day (~15 MB) - flood of spoofed source IPs (review S4)
MAX_AUDIT_LINES_DAY = 20000     # audit records per day
# R73 (KOORDINATION after SECURITY>RECHTE-49 SOLL 1 b): two quotas for audit records, so neither a chatty remote
# GUI nor a flood of one kind fills the day alone - the other lines (step_up, secret_read, a ban, the lines of the
# other admins) still reach the disk and audit_healthy() stays True:
#   per source   (service, action), e.g. ('gui', 'net_command'): AUDIT_SOURCE_SHARE of MAX_AUDIT_LINES_DAY a day;
#   per account  (who, service, action), who = the record's call, else its ip, else '': AUDIT_WHO_SHARE - one loud
#                login never pushes out the lines of the same kind of another login (KOORDINATION after RECHTE).
# Over a quota: one 'audit_quota' line and one on_quota(...) call - per account and source for the account quota
# (at most AUDIT_SOURCE_SHARE / AUDIT_WHO_SHARE accounts can reach it), once per source for the source quota; the
# rest dropped and counted (quota_dropped, quota_full).
AUDIT_SOURCE_SHARE = 0.25
AUDIT_WHO_SHARE = 0.05
FLUSH_SEC = 5.0
MIN_FREE_BYTES = 4 * 1024 * 1024    # audit_healthy(): less free space than this on the archive's disk = not healthy
BEAT_MAX_S = 3 * FLUSH_SEC + 5.0    # the writer thread loops at least every FLUSH_SEC; older beat = stuck
MAX_LOAD_LINES = 200000         # guard for one load_range() call
NAMES = ('events', 'hours', 'actions', 'audit')


def _source_limit() -> int:
    """ audit records per source and day. Read at run time (tests change the constants). """
    return max(1, int(MAX_AUDIT_LINES_DAY * AUDIT_SOURCE_SHARE))


def _who_limit() -> int:
    """ audit records per account, source and day (never more than the source's own quota) """
    return max(1, min(_source_limit(), int(MAX_AUDIT_LINES_DAY * AUDIT_WHO_SHARE)))


def _audit_who(obj) -> tuple:
    """ (call, ip) of an audit record: the account a quota counts for; ('', '') when it names none """
    if not isinstance(obj, dict):
        return '', ''
    return str(obj.get('call', '') or '')[:12].upper(), str(obj.get('ip', '') or '')[:45]


def _audit_source(obj) -> tuple:
    """ (service, action) of an audit record; ('', '') for anything else (then one source of its own) """
    if not isinstance(obj, dict):
        return '', ''
    return str(obj.get('service', ''))[:32], str(obj.get('action', ''))[:40]


def _quota_line(source: tuple, who: tuple, scope: str, limit: int, t: float) -> dict:
    """ the one line per (who, source) and day when a quota is reached (service 'security', action 'audit_quota');
    scope 'account' (this login's share) or 'source' (all of this kind together) """
    return {'t': t, 'service': 'security', 'action': 'audit_quota', 'call': who[0], 'ip': who[1],
            'detail': {'source': f'{source[0]}/{source[1]}', 'scope': scope, 'limit': int(limit)}}


def _day_limit(name: str):
    """ Records per day for `name` (None: no limit). Read at run time (tests change the constants). """
    return {'events': MAX_EVENT_LINES_DAY, 'audit': MAX_AUDIT_LINES_DAY}.get(name)


def _free_bytes(path: str) -> int:
    """ free bytes for this user on the disk of path (its nearest existing folder); 0 when not known """
    import shutil
    probe = os.path.abspath(path)
    while probe and not os.path.isdir(probe):
        parent = os.path.dirname(probe)
        if parent == probe:
            return 0
        probe = parent
    try:
        if hasattr(os, 'statvfs'):
            st = os.statvfs(probe)
            return int(st.f_bavail * st.f_frsize)
        return int(shutil.disk_usage(probe).free)
    except OSError:
        return 0


def month_key(ts: float) -> str:
    return time.strftime('%Y-%m', time.localtime(ts))


DIR_MODE = 0o700
FILE_MODE = 0o600
_POSIX = os.name != 'nt'


def _open_private(path: str, flags: int):
    """ os.open with FILE_MODE for a new file, no symlink followed (O_NOFOLLOW where there is one) """
    return os.open(path, flags | getattr(os, 'O_NOFOLLOW', 0), FILE_MODE)


def make_private_dir(path: str):
    """ Create the folder with DIR_MODE; an existing directory is tightened (B-0481).
        Only the last level is created: a missing parent (the data folder renamed or removed while PoPT runs)
        raises FileNotFoundError and is never created again - else bans, notices and the audit would land in a
        new, half data folder next to nothing else (disk hunt F, CORE>SECURITY-16). The callers log it. """
    if not os.path.isdir(path):
        parent = os.path.dirname(os.path.abspath(path))
        if not os.path.isdir(parent):
            raise FileNotFoundError(f'{parent} is missing (data folder moved?), {os.path.basename(path)} '
                                    f'not created')
        try:
            os.mkdir(path, DIR_MODE)
        except FileExistsError:
            pass                                    # created meanwhile
    if _POSIX:
        try:
            st = os.lstat(path)
            if not os.path.islink(path) and st.st_mode & 0o077:
                os.chmod(path, DIR_MODE)
        except OSError:
            pass                                    # not ours: the files themselves stay 0600


def secure_dir(path: str) -> int:
    """ B-0481 at the start: the directory to 0700, its regular files (not symlinks) to 0600 when group or
        others have a right. Returns how many were changed. Never raises. """
    if not _POSIX or not path:
        return 0
    changed = 0
    try:
        if not os.path.isdir(path) or os.path.islink(path):
            return 0
        if os.lstat(path).st_mode & 0o077:
            os.chmod(path, DIR_MODE)
            changed += 1
        for name in os.listdir(path):
            full = os.path.join(path, name)
            try:
                st = os.lstat(full)
                if (st.st_mode & 0o170000) == 0o100000 and st.st_mode & 0o077:     # regular file only
                    os.chmod(full, FILE_MODE)
                    changed += 1
            except OSError:
                continue
    except OSError as ex:
        log_throttled(logger, logging.ERROR, ('sec_store', 'modes'), f'Security: file modes of {path}: {ex}')
    if changed:
        logger.warning(f'Security: {changed} file(s) in {path} were readable by others, now owner only')
    return changed


# AP-10 S2: files that exist but could not be read at the start (rights, I/O). They are never overwritten
# until the next start, else the next save would replace the intact bans with an empty list.
_UNREADABLE = set()
# L29 (gap audit r42 part 2): files that failed at the start, so the user is told (Security Center, monitor):
# abspath -> 'broken' (moved to .bad, started empty) | 'unreadable' (left as it is, started empty)
_LOAD_PROBLEMS = {}


def load_problems(folder: str) -> list:
    """ [(file name, 'broken' | 'unreadable')] of the files in this folder that failed to load, sorted """
    folder = os.path.abspath(folder)
    return sorted((os.path.basename(path), kind) for path, kind in list(_LOAD_PROBLEMS.items())
                  if os.path.dirname(path) == folder)


def write_json_atomic(path: str, obj):
    if os.path.abspath(path) in _UNREADABLE:
        raise OSError(f'{path} could not be read at the start, not overwritten (fix the file rights, restart)')
    tmp = path + '.tmp'
    fd = _open_private(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
    if _POSIX:
        os.fchmod(fd, FILE_MODE)                    # an old .tmp keeps its mode with O_CREAT: set it
    with os.fdopen(fd, 'w', encoding='utf-8') as file:
        json.dump(obj, file, ensure_ascii=False, separators=(',', ':'))
        file.flush()
        os.fsync(file.fileno())
    os.replace(tmp, path)


def read_json(path: str, default=None):
    try:
        with open(path, encoding='utf-8') as file:
            return json.load(file)
    except FileNotFoundError:
        return default
    except ValueError as ex:                        # broken JSON (also bad UTF-8): keep it aside, start empty
        logger.error(f'Security: {path} not readable: {ex}')
        _LOAD_PROBLEMS[os.path.abspath(path)] = 'broken'
        try:
            os.replace(path, path + '.bad')
            logger.error(f'Security: {path} moved to {path}.bad')
        except OSError:
            pass
        return default
    except OSError as ex:                           # file may be intact (rights, I/O): leave it, never overwrite
        _UNREADABLE.add(os.path.abspath(path))
        _LOAD_PROBLEMS[os.path.abspath(path)] = 'unreadable'
        logger.error(f'Security: {path} not readable ({ex}) - left as it is and not overwritten until the '
                     f'next start; fix the file rights')
        return default


class SecurityStore:
    def __init__(self, path: str, retention_days: int = 360):
        self.path = path
        self.retention_days = int(retention_days)
        self._q = queue.SimpleQueue()
        self._thread = None
        self.errors = 0
        self.written = 0
        self.dropped = 0                # archive lines not written (daily limit, unserializable)
        # audit_healthy() (SECURITY>PRP-67 SOLL 1): the last flush failed / the audit's day limit / writer alive
        self.write_ok = True
        self.audit_full_day = ''
        self.quota_dropped = 0          # audit lines dropped by the quota per source (AUDIT_SOURCE_SHARE)
        self.quota_full = set()         # today's (who, source, scope) over a quota: ((call, ip), (service, action), scope)
        self.on_quota = None            # callable(source, who, scope, limit) once per quota_full entry; never raises here
        self.beat = 0.0

    @property
    def bans_file(self) -> str:
        return os.path.join(self.path, 'bans.json')

    # ------------------------------------------------------------------ bans
    def load_bans(self) -> dict:
        data = read_json(self.bans_file, {})
        return data if isinstance(data, dict) else {}

    def save_bans(self, data: dict) -> bool:
        try:
            make_private_dir(self.path)
            write_json_atomic(self.bans_file, data)
            return True
        except OSError as ex:
            self.errors += 1
            log_throttled(logger, logging.ERROR, ('sec_store', 'bans'), f'Security: saving bans failed: {ex}')
            return False

    # ------------------------------------------------------------------ archive (writer thread)
    def put(self, name: str, obj: dict):
        if name in NAMES:
            self._q.put((name, obj))

    def start(self):
        if self._thread is not None:
            return
        self._thread = threading.Thread(target=self._writer, name='PoPT-SecurityStore', daemon=True)
        self._thread.start()

    def stop(self, timeout: float = 3.0):
        if self._thread is None:
            return
        self._q.put(None)
        self._thread.join(timeout=timeout)
        self._thread = None

    def _writer(self):
        buffer, first, last_cleanup = {}, None, 0.0
        day, day_lines, day_warned, src_lines = '', {}, set(), {}
        while True:
            self.beat = time.monotonic()        # before the wait: get() blocks at most FLUSH_SEC
            try:
                item = self._q.get(timeout=FLUSH_SEC)
            except queue.Empty:
                item = False
            self.beat = time.monotonic()
            stop = item is None
            # Every step guarded: an exception must never end this thread (review S9) – the queue
            # would then grow without limit.
            try:
                if item:
                    name, obj = item
                    today = time.strftime('%Y-%m-%d')
                    if today != day:
                        day, day_lines, day_warned, src_lines = today, {}, set(), {}
                        self.quota_full = set()
                    limit = _day_limit(name)
                    if name == 'audit' and self._over_quota(obj, src_lines, buffer, day_lines, limit):
                        first = first or time.monotonic()
                    elif limit is not None and day_lines.get(name, 0) >= limit:
                        self.dropped += 1
                        if name == 'audit':
                            self.audit_full_day = day
                        if name not in day_warned:
                            day_warned.add(name)
                            logger.warning(f'Security: archive limit of {limit} {name} records '
                                           f'per day reached, more are dropped today')
                    else:
                        line = json.dumps(obj, separators=(',', ':'), ensure_ascii=False, default=str)
                        fname = f'{name}_{month_key(float(obj.get("t") or time.time()))}.jsonl'
                        buffer.setdefault(fname, []).append(line)
                        first = first or time.monotonic()
                        if limit is not None:
                            day_lines[name] = day_lines.get(name, 0) + 1
                if buffer and (stop or time.monotonic() - first >= FLUSH_SEC
                               or sum(map(len, buffer.values())) > 500):
                    self._flush(buffer)
                    buffer, first = {}, None
                if time.time() - last_cleanup > 86400:
                    last_cleanup = time.time()
                    self.cleanup()
            except Exception as ex:
                self.errors += 1
                self.dropped += 1
                self.write_ok = False
                logger.error(f'Security: archive writer: {ex!r}')
                if buffer and first and time.monotonic() - first >= 10 * FLUSH_SEC:
                    buffer, first = {}, None        # do not retry a broken buffer forever
            if stop:
                return

    def _over_quota(self, obj, src_lines: dict, buffer: dict, day_lines: dict, limit) -> bool:
        """ True when this audit record is dropped by a quota (the writer thread only): first its account's share of
        its source, then the source's. The first time today for that (who, source, scope): one 'audit_quota' line
        goes into the buffer instead (inside the day limit) and on_quota is told. """
        source, who = _audit_source(obj), _audit_who(obj)
        who_key, src_key = ('who', who, source), ('src', source)
        if src_lines.get(who_key, 0) >= _who_limit():
            scope, quota = 'account', _who_limit()
        elif src_lines.get(src_key, 0) >= _source_limit():
            # the source is full for everybody: one mark for it, not one per account - fresh calls or addresses
            # (a login_fail flood) must not make a line and a notice each (they would fill the day again)
            scope, quota, who = 'source', _source_limit(), ('', '')
        else:
            src_lines[who_key] = src_lines.get(who_key, 0) + 1
            src_lines[src_key] = src_lines.get(src_key, 0) + 1
            return False
        self.dropped += 1
        self.quota_dropped += 1
        mark = (who, source, scope)
        if mark in self.quota_full:
            return True
        self.quota_full.add(mark)
        logger.warning(f'Security: audit quota ({scope}, {quota} lines a day) reached for {source[0]}/{source[1]}'
                       f'{" of " + who[0] if who[0] else ""}, more of it are dropped today')
        if limit is None or day_lines.get('audit', 0) < limit:
            t = obj.get('t') if isinstance(obj, dict) else None
            ent = _quota_line(source, who, scope, quota, float(t or time.time()))
            line = json.dumps(ent, separators=(',', ':'), ensure_ascii=False, default=str)
            buffer.setdefault(f'audit_{month_key(ent["t"])}.jsonl', []).append(line)
            day_lines['audit'] = day_lines.get('audit', 0) + 1
        hook = self.on_quota
        if callable(hook):
            try:
                hook(source, who, scope, quota)
            except Exception as ex:     # noqa: BLE001 - the writer thread must go on
                log_throttled(logger, logging.ERROR, ('sec_store_quota_hook', type(ex).__name__),
                              f'Security: audit quota notice failed ({type(ex).__name__})')
        return True

    def _flush(self, buffer: dict):
        try:
            make_private_dir(self.path)
            for fname, lines in buffer.items():
                fd = _open_private(os.path.join(self.path, fname), os.O_WRONLY | os.O_CREAT | os.O_APPEND)
                with os.fdopen(fd, 'a', encoding='utf-8') as file:
                    file.write('\n'.join(lines) + '\n')
                self.written += len(lines)
            self.write_ok = True
        except OSError as ex:
            self.errors += 1
            self.write_ok = False
            log_throttled(logger, logging.ERROR, ('sec_store', 'write'),
                          f'Security: archive write to {self.path} failed: {ex}')

    def healthy(self, now=None) -> bool:
        """ SECURITY>PRP-67 SOLL 1: may a caller count on its audit line reaching the disk? False when the writer
        thread is not running or stuck, the last write failed, the audit's day limit was reached today, or the
        disk has less than MIN_FREE_BYTES free. put() itself never tells: the line only goes into the queue. """
        now = time.monotonic() if now is None else now
        thread = self._thread
        if thread is None or not thread.is_alive():
            return False
        if not self.beat or now - self.beat > BEAT_MAX_S:
            return False
        if not self.write_ok or self.audit_full_day == time.strftime('%Y-%m-%d'):
            return False
        return _free_bytes(self.path) >= MIN_FREE_BYTES

    def cleanup(self, now=None):
        """ Delete month files whose month ended more than retention_days ago. """
        now = time.time() if now is None else now
        limit = month_key(now - self.retention_days * 86400)
        try:
            names = os.listdir(self.path)
        except OSError:
            return
        for name in names:
            if not name.endswith('.jsonl') or '_' not in name:
                continue
            month = name.rsplit('_', 1)[1][:-6]
            if len(month) == 7 and month < limit:
                try:
                    os.remove(os.path.join(self.path, name))
                    logger.info(f'Security: {name} removed (older than {self.retention_days} days)')
                except OSError as ex:
                    logger.error(f'Security: {name} not removed: {ex}')

    # ------------------------------------------------------------------ reading (blocking)
    def load_range(self, name: str, since: float, until=None, match=None, limit: int = MAX_LOAD_LINES) -> list:
        """ Records of `name` with since <= t < until; match(obj) -> bool filters (e.g. one IP). """
        if name not in NAMES:           # never a path from outside
            return []
        until = time.time() if until is None else until
        ret = []
        for month in _months(since, until):
            try:
                with open(os.path.join(self.path, f'{name}_{month}.jsonl'), encoding='utf-8') as file:
                    for line in file:
                        try:
                            obj = json.loads(line)
                        except ValueError:
                            continue
                        ts = obj.get('t', 0)
                        if since <= ts < until and (match is None or match(obj)):
                            ret.append(obj)
                            if len(ret) >= limit:
                                return ret
            except FileNotFoundError:
                continue
            except OSError as ex:
                logger.error(f'Security: reading {name}_{month} failed: {ex}')
        return ret

    def iter_newest(self, name: str, since: float, until=None, match=None):
        """ Records of `name` with since <= t < until, newest file and newest line first (files are written in
            time order). A generator: the caller stops when its budget is spent, nothing is kept in memory. """
        if name not in NAMES:
            return
        until = time.time() if until is None else until
        for month in reversed(list(_months(since, until))):
            try:
                for raw in _lines_backwards(os.path.join(self.path, f'{name}_{month}.jsonl')):
                    try:
                        obj = json.loads(raw)
                    except ValueError:
                        continue
                    ts = obj.get('t', 0) if isinstance(obj, dict) else 0
                    if since <= ts < until and (match is None or match(obj)):
                        yield obj
            except FileNotFoundError:
                continue
            except OSError as ex:
                logger.error(f'Security: reading {name}_{month} failed: {ex}')

    def oldest(self, name: str):
        """ Smallest time 't' in the oldest month file of `name` (written in time order, but robust against
            clock changes) or None. Meant for the small 'hours' archive. """
        prefix = f'{name}_'
        try:
            files = sorted(f for f in os.listdir(self.path)
                           if f.startswith(prefix) and f.endswith('.jsonl') and len(f) == len(prefix) + 13)
        except OSError:
            return None
        for fname in files:
            found = None
            try:
                with open(os.path.join(self.path, fname), encoding='utf-8') as file:
                    for line in file:
                        try:
                            ts = float(json.loads(line).get('t'))
                        except (ValueError, TypeError, AttributeError):
                            continue
                        found = ts if found is None else min(found, ts)
            except OSError:
                continue
            if found is not None:
                return found
        return None


def _lines_backwards(path: str, chunk: int = 65536):
    """ Lines of a text file from the last to the first, read in blocks from the end. """
    with open(path, 'rb') as file:
        file.seek(0, os.SEEK_END)
        pos = file.tell()
        rest = b''
        while pos > 0:
            step = min(chunk, pos)
            pos -= step
            file.seek(pos)
            parts = (file.read(step) + rest).split(b'\n')
            rest = parts[0]
            for line in reversed(parts[1:]):
                if line.strip():
                    yield line.decode('utf-8', 'replace')
        if rest.strip():
            yield rest.decode('utf-8', 'replace')


def _months(since: float, until: float) -> list:
    result, ts = [], since
    last = month_key(until)
    while True:
        key = month_key(ts)
        if key not in result:
            result.append(key)
        if key >= last:
            return result
        ts += 86400 * 27
