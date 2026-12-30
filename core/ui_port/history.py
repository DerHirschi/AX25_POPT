"""
A12 / PRIO 169 (KOORDINATION>CORE-267, sketch DEV-Web/entwurf/SKIZZE_P169_VERLAEUFE.md v2.1-v2.7): the core keeps
the QSO of every channel, the monitor and the pre-write text over a restart. Every user interface - the local GUI
as the remote one - starts empty and takes what it shows from the core (user decision 30.12.).

Files in data/history/ (folder 0700, files 0600, also after a compaction):
    qso.jsonl   one journal for all channels: {"v": 1, "ch": ch_id, "seq": n, "e": entry}, the entries of the QSO
                rings (core/ui_port/streams.py) as they are in the stream - masked before they got there
                (core/qso_secret.py: the password lines a CLI asked for, the secret lines the station sends)
    mon.jsonl   the last MON_KEEP monitored frames, written only at a clean stop, without addresses (axip)
    pre.json    the pre-write text of every channel: {"<ch_id>": {"text", "sent", "rev", "by"}}

Writes (PRIO 164, SD cards): never per line or frame. A checkpoint every CHECKPOINT_S, only when something
changed: the new QSO entries appended in one write, no fsync; pre.json whole when a text changed (temp + fsync +
rename). A journal with more than twice the lines the rings still hold (and at least COMPACT_MIN) is written anew
from the rings (temp + fsync + rename) - while the rings lose nothing, it is never rewritten. A clean stop is a
last checkpoint plus mon.jsonl. Idle writes nothing.

Loading is reading foreign input (Security SOLL 2, KOORDINATION>CORE-267 Auflage 6): at most LOAD_MAX bytes (the
end of a larger file), lines up to LINE_MAX, a schema per line, a broken or half last line is skipped; the log
says how many lines were skipped, never what was in them. Restored entries carry 'restored': True and their old
seq (the GUI's delta reads stay valid); conn_gen numbers go on above the restored ones.

pre.get / pre.set / event pre_changed: the shared pre-write text (sketch v2.3, GUI>CORE-45/47). Rights like the
QSO of the channel: local and network admin; a network operator only on his channels (net_chan); viewer no.
Channel 0 is not shared (GUI>CORE-45). Tk-free, standard library only (Python >= 3.8).
"""
import json
import logging
import os
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import CommandRefused, command
from core.ui_port.jobs import JobFailed
from core.ui_port.queries import query

HISTORY_DIR_NAME = 'history'
QSO_FILE = 'qso.jsonl'
MON_FILE = 'mon.jsonl'
PRE_FILE = 'pre.json'
FORMAT = 1
CHECKPOINT_S = 900.0            # 15 min, only when something changed
COMPACT_MIN = 1 << 20           # a journal below 1 MiB is never compacted
CH_BYTES_MAX = 1 << 20          # per channel at most 1 MiB of journal lines are restored
TOTAL_BYTES_MAX = 16 << 20      # all channels together
LOAD_MAX = 32 << 20             # a larger file: only its end is read
LINE_MAX = 64 << 10
MON_KEEP = 500
PRE_FILE_MAX = 8 << 20
CH_MAX = 10000                  # a channel id from the file above it is not taken
PRE_CH_MAX = 1000               # pre.* channels 1..PRE_CH_MAX-1 (review: no unbounded entries)
PRE_SETS_PER_MIN = 60           # pre.set from the net per account (its own bucket: chan.send keeps its budget)
PRE_LIMIT_TEXT = 'pre.set: too many changes, the next one in a moment'
PRE_AUDIT_EVERY_S = 60.0        # the audit line 'pre_set': at most one per login and channel and minute
DIRS = ('RX', 'TX', 'SYS', 'PRP_TX', 'PRP_RX')
TEXT_FIELDS = ('uid', 'call', 'my_call', 'enc')
FIELD_MAX = 200                 # uid / call / my_call / enc
TEXT_MAX = 64 << 10
NOT_SHARED_TEXT = 'channel 0 is not shared'
CTRL_OK = '\n\t'


class History:
    """ held by the streams (Streams.history); folder: data/history """

    def __init__(self, streams, folder: str, clock=time.time):
        self.streams = streams
        self.folder = folder
        self.clock = clock
        self._lock = threading.Lock()
        self._written = {}              # ch_id -> last seq in the journal
        self._journal_lines = 0         # lines in the journal (load, appends, compaction)
        self._last_cp = clock()
        self.pre = {}                   # ch_id -> {'text', 'sent', 'rev', 'by'}
        self._pre_dirty = False
        self.stopped = False
        self.bytes_written = 0          # Auflage 4: what this process wrote into data/history
        self.loaded = {'qso': 0, 'mon': 0, 'pre': 0, 'skipped': 0}

    # ------------------------------------------------------------ files
    def _path(self, name: str) -> str:
        return os.path.join(self.folder, name)

    def _ensure_folder(self) -> bool:
        try:
            os.makedirs(self.folder, mode=0o700, exist_ok=True)
            if os.path.islink(self.folder):
                raise OSError(f'{self.folder} is a link')
            os.chmod(self.folder, 0o700)
            return True
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('history_folder',),
                          f'History: folder {self.folder} not usable, nothing is kept: {ex!r}')
            return False

    def _open_append(self, path: str):
        flags = os.O_WRONLY | os.O_CREAT | os.O_APPEND | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(path, flags, 0o600)
        try:
            os.chmod(path, 0o600)
        except OSError:
            pass            # a file system without modes (FAT, Windows): os.open gave 0600 where it can
        return os.fdopen(fd, 'ab')

    def _write_atomic(self, name: str, data: bytes):
        path = self._path(name)
        tmp = path + '.tmp'
        flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0)
        fd = os.open(tmp, flags, 0o600)
        try:
            os.chmod(tmp, 0o600)
        except OSError:
            pass            # as above: no modes on this file system
        with os.fdopen(fd, 'wb') as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
        self.bytes_written += len(data)

    # ------------------------------------------------------------ loading (foreign input)
    def load(self):
        """ at the start, before any connection: rings, monitor and pre-write texts of the last run """
        if os.path.islink(self.folder) or not os.path.isdir(self.folder):
            return self.loaded
        try:
            os.chmod(self.folder, 0o700)
        except OSError:
            pass            # loading only reads; the next write sets the mode (_ensure_folder)
        top_gen = 0
        rings = {}
        for rec in self._lines(QSO_FILE):
            got = _qso_line(rec)
            if got is None:
                self.loaded['skipped'] += 1
                continue
            ch_id, seq, entry, size = got
            kept = rings.setdefault(ch_id, {})
            kept[seq] = (entry, size)
            top_gen = max(top_gen, entry.get('gen', 0))
            if len(kept) > 2 * self._ring_max():        # review: never more than twice a ring in memory
                for old in sorted(kept)[:len(kept) - self._ring_max()]:
                    del kept[old]
        total = 0
        for ch_id in sorted(rings):
            pairs, ch_bytes = [], 0
            for seq in sorted(rings[ch_id], reverse=True):         # the newest first, within the limits
                entry, size = rings[ch_id][seq]
                if (len(pairs) >= self._ring_max() or ch_bytes + size > CH_BYTES_MAX
                        or total + size > TOTAL_BYTES_MAX):
                    break
                pairs.append((seq, entry))
                ch_bytes += size
                total += size
            pairs.reverse()
            ring = self.streams.qso_ring(ch_id)
            try:
                ring.restore(pairs, seq=max(rings[ch_id]))
            except RuntimeError:
                continue                    # a ring that is in use already: the old ones are not mixed in
            self._written[ch_id] = ring.seq
            self.loaded['qso'] += len(pairs)
        self._journal_lines = self.loaded['qso'] + self.loaded['skipped']
        mon = []
        for rec in self._lines(MON_FILE):
            entry = _mon_line(rec)
            if entry is None:
                self.loaded['skipped'] += 1
                continue
            mon.append(entry)
        mon = mon[-MON_KEEP:]
        if mon and not self.streams.mon.seq:
            self.streams.mon.restore(list(enumerate(mon, 1)))
            self.loaded['mon'] = len(mon)
        top_gen = max(top_gen, self._load_pre() or 0)
        if top_gen:
            from core.ui_port import conn_gen
            conn_gen.raise_floor(top_gen)
        if any(self.loaded.values()):
            logger.info(f"History: {self.loaded['qso']} QSO entries, {self.loaded['mon']} monitor frames, "
                        f"{self.loaded['pre']} pre-write texts restored, {self.loaded['skipped']} lines skipped")
        return self.loaded

    def _size(self, name: str) -> int:
        try:
            return os.path.getsize(self._path(name))
        except OSError:
            return 0

    def _ring_max(self) -> int:
        from core.ui_port.streams import QSO_RING_MAX
        return QSO_RING_MAX

    def _lines(self, name: str):
        """ the JSON objects of a journal, tolerant: at most LOAD_MAX bytes from its end; None for a bad line """
        path = self._path(name)
        try:
            if os.path.islink(path) or not os.path.isfile(path):
                return
            size = os.path.getsize(path)
            with _open_read(path) as f:
                if size > LOAD_MAX:
                    f.seek(size - LOAD_MAX)
                    f.readline()                    # the cut line
                    self.loaded['skipped'] += 1
                while True:
                    line = f.readline(LINE_MAX + 1)
                    if not line:
                        return
                    if len(line) > LINE_MAX:
                        while line and not line.endswith(b'\n'):    # the rest of the long line
                            line = f.readline(LINE_MAX + 1)
                        yield None
                        continue
                    if not line.endswith(b'\n'):
                        yield None                  # the half last line of a crash
                        return
                    try:
                        yield json.loads(line.decode('utf-8'))
                    except (ValueError, UnicodeDecodeError, RecursionError):     # review D3: [[[[... too
                        yield None
        except OSError as ex:
            log_throttled(logger, logging.WARNING, ('history_read', name),
                          f'History: {name} not readable, not restored: {type(ex).__name__}')

    def _load_pre(self):
        path = self._path(PRE_FILE)
        try:
            if os.path.islink(path) or not os.path.isfile(path) or os.path.getsize(path) > PRE_FILE_MAX:
                return
            with _open_read(path) as f:
                raw = json.loads(f.read().decode('utf-8'))
        except (OSError, ValueError, UnicodeDecodeError, RecursionError):
            self.loaded['skipped'] += 1
            return
        if not isinstance(raw, dict):
            self.loaded['skipped'] += 1
            return
        for key, rec in raw.items():
            got = _pre_rec(key, rec)
            if got is None:
                self.loaded['skipped'] += 1
                continue
            ch_id, value = got
            self.pre[ch_id] = value
            self.loaded['pre'] += 1
        return max([v['gen'] for v in self.pre.values()] + [0])

    # ------------------------------------------------------------ writing
    def tick(self, now: float = None):
        """ core tasker round: a checkpoint every CHECKPOINT_S (it writes only what changed) """
        now = self.clock() if now is None else now
        if now - self._last_cp < CHECKPOINT_S:
            return 0
        self._last_cp = now
        return self.checkpoint()

    def checkpoint(self) -> int:
        """ the new QSO entries into the journal (one write), pre.json if a text changed; bytes written """
        if self.stopped:
            return 0
        with self._lock:
            lines, upto = [], {}
            for ch_id, ring in sorted(self.streams.qso_channels().items()):
                if not ch_id:
                    continue
                pairs = ring.pairs_since(self._written.get(ch_id, 0))
                for seq, entry in pairs:
                    lines.append(_dump({'v': FORMAT, 'ch': int(ch_id), 'seq': int(seq), 'e': entry}))
                if pairs:
                    upto[ch_id] = pairs[-1][0]
            n = 0
            try:
                if lines or self._pre_dirty:
                    if not self._ensure_folder():
                        return 0
                if lines:
                    data = b''.join(lines)
                    with self._open_append(self._path(QSO_FILE)) as f:
                        f.write(data)
                    self._written.update(upto)      # only what is on the disk now (a failed write: next time)
                    self._journal_lines += len(lines)
                    self.bytes_written += len(data)
                    n += len(data)
                    if self._journal_lines > 2 * self._ring_lines() and self._size(QSO_FILE) > COMPACT_MIN:
                        n += self._compact()
                if self._pre_dirty:
                    data = _dump_pre(self.pre)
                    self._write_atomic(PRE_FILE, data)
                    self._pre_dirty = False
                    n += len(data)
            except OSError as ex:
                log_throttled(logger, logging.WARNING, ('history_write',),
                              f'History: checkpoint not written: {type(ex).__name__}: {ex.strerror or ex}')
            return n

    def _compact(self) -> int:
        """ the journal anew from the rings (what a restart would restore), atomically """
        lines = []
        for ch_id, ring in sorted(self.streams.qso_channels().items()):
            if not ch_id:
                continue
            for seq, entry in ring.pairs_since(0):
                lines.append(_dump({'v': FORMAT, 'ch': int(ch_id), 'seq': int(seq), 'e': entry}))
        data = b''.join(lines)
        self._write_atomic(QSO_FILE, data)
        self._journal_lines = len(lines)
        return len(data)

    def _ring_lines(self) -> int:
        return sum(len(ring.pairs_since(0)) for ch_id, ring in self.streams.qso_channels().items() if ch_id)

    def stop(self, save: bool = True) -> int:
        """ clean stop: a last checkpoint and the monitor (without addresses); save=False writes nothing """
        if self.stopped:
            return 0
        n = 0
        if save:
            n = self.checkpoint()
            mon = [_mon_plain(e) for _seq, e in self.streams.mon.pairs_since(0)][-MON_KEEP:]
            if mon:
                try:
                    if self._ensure_folder():
                        data = b''.join(_dump(e) for e in mon)
                        self._write_atomic(MON_FILE, data)
                        n += len(data)
                except OSError as ex:
                    log_throttled(logger, logging.WARNING, ('history_mon',),
                                  f'History: monitor not written: {type(ex).__name__}')
        self.stopped = True
        return n

    # ------------------------------------------------------------ pre-write text
    def pre_get(self, ch_id: int, live=None) -> dict:
        """ {text, sent, rev, by}. live: (uid, gen) of the connection a net caller below admin may see - the text
        of another (an ended) connection is not his (review D2): empty then, the rev stays """
        with self._lock:
            rec = self.pre.get(ch_id) or {'text': '', 'sent': 0, 'rev': 0, 'by': '', 'uid': '', 'gen': 0}
            if live is not None and (rec.get('uid', ''), rec.get('gen', 0)) != tuple(live):
                return {'text': '', 'sent': 0, 'rev': rec['rev'], 'by': ''}
            return {k: rec[k] for k in ('text', 'sent', 'rev', 'by')}

    def pre_set(self, ch_id: int, text: str, base_rev: int, sent: int, by: str, owner=('', 0)):
        """ -> ({'rev', 'overwrote'}, changed). The last writer wins; overwrote: base_rev was not the current rev.
        owner: (uid, gen) of the connection on the channel at the write """
        with self._lock:
            old = self.pre.get(ch_id) or {'text': '', 'sent': 0, 'rev': 0, 'by': '', 'uid': '', 'gen': 0}
            if not isinstance(sent, int) or isinstance(sent, bool) or not 0 <= sent <= len(text):
                sent = len(text)
            owner = (str(owner[0])[:FIELD_MAX], int(owner[1]))
            if old['text'] == text and old['sent'] == sent and (old.get('uid', ''), old.get('gen', 0)) == owner:
                return {'rev': old['rev'], 'overwrote': False}, False
            rev = old['rev'] + 1
            self.pre[ch_id] = {'text': text, 'sent': sent, 'rev': rev, 'by': by, 'uid': owner[0], 'gen': owner[1]}
            self._pre_dirty = True
            return {'rev': rev, 'overwrote': base_rev != old['rev']}, True


# ------------------------------------------------------------------ line formats
def _open_read(path: str):
    """ a history file for reading, never through a link (O_NOFOLLOW where the system has it) """
    fd = os.open(path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
    return os.fdopen(fd, 'rb')


def _dump(obj) -> bytes:
    return (json.dumps(obj, ensure_ascii=False, separators=(',', ':')) + '\n').encode('utf-8')


def _dump_pre(pre: dict) -> bytes:
    return json.dumps({str(k): v for k, v in sorted(pre.items())}, ensure_ascii=False).encode('utf-8')


def _is_int(value) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def _qso_line(rec):
    """ (ch_id, seq, entry, size) of a journal line, or None (schema) """
    if not isinstance(rec, dict) or rec.get('v') != FORMAT:
        return None
    ch_id, seq, e = rec.get('ch'), rec.get('seq'), rec.get('e')
    if not (_is_int(ch_id) and 0 < ch_id < CH_MAX and _is_int(seq) and seq > 0 and isinstance(e, dict)):
        return None
    entry = _qso_entry(e)
    if entry is None:
        return None
    return ch_id, seq, entry, len(_dump(rec))


def _qso_entry(e: dict):
    if e.get('dir') not in DIRS:
        return None
    entry = {'dir': e['dir']}
    for key in TEXT_FIELDS:
        value = e.get(key, '')
        if not isinstance(value, str) or len(value) > FIELD_MAX:
            return None
        entry[key] = value
    gen = e.get('gen', 0)
    if not _is_int(gen) or gen < 0:
        return None
    entry['gen'] = gen
    when = e.get('time')
    if when is not None and (not isinstance(when, (int, float)) or isinstance(when, bool)):
        return None
    entry['time'] = when
    if 'raw' in e:
        raw = e['raw']
        if not isinstance(raw, str) or len(raw) > TEXT_MAX or len(raw) % 2:
            return None
        try:
            bytes.fromhex(raw)
        except ValueError:
            return None
        entry['raw'] = raw
    elif isinstance(e.get('text'), str) and len(e['text']) <= TEXT_MAX:
        entry['text'] = e['text']
    else:
        return None
    entry['restored'] = True
    return entry


def _mon_plain(entry: dict) -> dict:
    """ a monitor entry for the file: without addresses (Security MUSS 1: no AXIP peer, no host:port) """
    out = {k: v for k, v in entry.items() if k not in ('axip', 'restored')}
    out['axip'] = None
    return out


def _mon_line(rec):
    if not isinstance(rec, dict):
        return None
    raw, port = rec.get('raw'), rec.get('port')
    if not isinstance(raw, str) or len(raw) > TEXT_MAX or len(raw) % 2 or not _is_int(port):
        return None
    try:
        bytes.fromhex(raw)
    except ValueError:
        return None
    when = rec.get('time')
    if when is not None and (not isinstance(when, (int, float)) or isinstance(when, bool)):
        return None
    dist = rec.get('dist')
    pb = rec.get('pb', '')
    return {'port': port, 'tx': bool(rec.get('tx', False)), 'raw': raw, 'time': when,
            'mod': 128 if rec.get('mod') == 128 else 8, 'axip': None,
            'prp': rec.get('prp') if isinstance(rec.get('prp'), (dict, type(None))) else None,
            'dist': dist if isinstance(dist, dict) else {}, 'pb': pb if isinstance(pb, str) else '',
            'restored': True}


def _pre_rec(key, rec):
    try:
        ch_id = int(key)
    except (TypeError, ValueError):
        return None
    if not 0 < ch_id < PRE_CH_MAX or not isinstance(rec, dict):
        return None
    text, sent, rev, by = rec.get('text'), rec.get('sent', 0), rec.get('rev', 0), rec.get('by', '')
    if not isinstance(text, str) or pre_refusal(text) or not _is_int(sent) or not _is_int(rev) or rev < 0:
        return None
    if not isinstance(by, str) or len(by) > FIELD_MAX:
        return None
    uid, gen = rec.get('uid', ''), rec.get('gen', 0)
    if not isinstance(uid, str) or len(uid) > FIELD_MAX or not _is_int(gen) or gen < 0:
        return None
    return ch_id, {'text': text, 'sent': sent if 0 <= sent <= len(text) else len(text), 'rev': rev, 'by': by,
                   'uid': uid, 'gen': gen}


def pre_refusal(text: str) -> str:
    """ '' if the text may be the pre-write text: at most PARAM_MAX_PRE_LEN characters, no control character but
    line end and tab (Security SOLL 1, KOORDINATION GUI-605: a limit in characters) """
    from cfg.constant import PARAM_MAX_PRE_LEN
    if len(text) > PARAM_MAX_PRE_LEN:
        return f'text: at most {PARAM_MAX_PRE_LEN} characters'
    if any((ord(c) < 32 or ord(c) == 127) and c not in CTRL_OK for c in text):
        return 'text: control characters (only line end and tab)'
    return ''


# ------------------------------------------------------------------ the core's history
def history_folder() -> str:
    from cfg.constant import CFG_data_path
    return os.path.join(CFG_data_path, HISTORY_DIR_NAME)


def start(core, folder: str = None):
    """ PoPTCore start: the streams on from the start (sketch v2.5, F3), the last run's history loaded """
    from core.ui_port.streams import streams
    st = streams(core)
    if getattr(st, 'history', None) is not None:
        return st.history
    hist = History(st, folder or history_folder())
    try:
        hist.load()
    except Exception as ex:     # noqa: BLE001  a broken history never stops the start
        logger.error(f'History: not restored: {type(ex).__name__}')
        _set_aside(hist)
    st.history = hist
    st.qso_on = True
    st.mon_on = True
    return hist


def _set_aside(hist):
    """ review D3: a journal that could not be loaded is not appended to (new seq 1.. would mix with the old
    ones at the next load): it becomes qso.jsonl.bad, the next run starts a new one """
    path = hist._path(QSO_FILE)
    try:
        if os.path.isfile(path) and not os.path.islink(path):
            os.replace(path, path + '.bad')
            logger.warning(f'History: {QSO_FILE} set aside as {QSO_FILE}.bad')
    except OSError as ex:
        logger.warning(f'History: {QSO_FILE} not set aside ({type(ex).__name__}), nothing is kept this run')
        hist.stopped = True


def stop(core, save: bool = True) -> int:
    st = getattr(core, 'ui_streams', None)
    hist = getattr(st, 'history', None)
    if hist is None:
        return 0
    if save and not hist.stopped:
        try:
            st.pump_qso(core)           # what the connections wrote last (the core tasker is stopped)
        except Exception as ex:     # noqa: BLE001  the rest is written all the same
            logger.warning(f'History: last QSO lines not taken: {ex!r}')
    return hist.stop(save=save)


def tick(core):
    st = getattr(core, 'ui_streams', None)
    hist = getattr(st, 'history', None)
    if hist is not None:
        hist.tick()


def _hist(core) -> History:
    from core.ui_port.streams import streams
    st = streams(core)
    hist = getattr(st, 'history', None)
    if hist is None:            # a core without start() (tests, tools): in memory, never written
        hist = st.history = History(st, '')
        hist.stopped = True
    return hist


def _pre_check(core, client, ch_id, refused):
    """ the channel rule of pre.*: channel 0 not shared; from the net below admin only a channel of net_chan.
    -> (rec, owner, live): owner (uid, gen) of the connection on the channel now; live: the same for a net
    caller below admin (he sees only the text of that connection), None for local and admin """
    if type(ch_id) is not int or not 0 < ch_id < PRE_CH_MAX:
        raise refused(NOT_SHARED_TEXT if ch_id == 0 else 'channel out of range')
    from core.ui_port import net_chan
    from core.ui_port.conn_gen import gen as conn_gen
    rec = net_chan.client_rec(core, client)
    conn = core.get_all_connections().get(ch_id)
    owner = (str(getattr(conn, 'uid', '') or ''), conn_gen(conn)) if conn is not None else ('', 0)
    live = None
    if net_chan.net_below_admin(rec):
        if net_chan.net_chan_refusal(core, rec, conn, ch_id):
            raise refused(net_chan.NOT_READABLE)
        live = owner
    return rec, owner, live


def _by(rec) -> str:
    """ the facade's client id of the writer ('local' for the local GUI), never a token """
    if rec is None or getattr(rec, 'origin', 'local') == 'local':
        return 'local'
    return str(getattr(rec, 'id', '') or 'net')[:FIELD_MAX]


@query('pre.get', role='operator', args={'ch_id': int}, local_only=False, with_client=True)
def _pre_get(core, client, ch_id):
    """ {text, sent, rev, by}: the pre-write text of a channel (rev 0: none yet) """
    _rec, _owner, live = _pre_check(core, client, ch_id, JobFailed)     # a refusal as qso's: no error line
    return _hist(core).pre_get(ch_id, live)


@command('pre.set', role='operator', local_only=False, with_client=True, result=True, key='ch_id',
         args={'ch_id': int, 'text': str, 'base_rev': (int, 0), 'sent': (int, 0)})
def _pre_set(core, client, ch_id, text, base_rev, sent):
    """ the pre-write text of a channel -> {rev, overwrote}; the last writer wins; event pre_changed """
    rec, owner, _live = _pre_check(core, client, ch_id, CommandRefused)
    why = pre_refusal(text)
    if why:
        raise CommandRefused(why)
    net = rec is None or rec.origin != 'local'
    if net and not _take_pre(rec):
        raise CommandRefused(PRE_LIMIT_TEXT)
    by = _by(rec)
    got, changed = _hist(core).pre_set(ch_id, text, base_rev, sent, by, owner)
    if net and changed:
        _audit_pre(rec, ch_id, len(text))
    events = getattr(core, 'ui_events', None)
    if changed and events is not None:
        new = _hist(core).pre_get(ch_id)
        events.publish('pre_changed', ch_id=ch_id, rev=got['rev'], by=by, sent=new['sent'])
    return got


_PRE_LOCK = threading.Lock()
_PRE_AUDIT = {}             # (login id, ch_id) -> [time of the last line, changes since]


def _take_pre(rec) -> bool:
    """ review D1: pre.set from the net costs one of PRE_SETS_PER_MIN per account (its own bucket) """
    from core.ui_port import net_chan
    key = net_chan.account_key(getattr(rec, 'account', '')) or f"client:{getattr(rec, 'id', '?')}"
    return _PRE_BUCKET.take(key, 1)


def _audit_pre(rec, ch_id: int, length: int, clock=time.monotonic):
    """ review D1 (as chan.send): its own audit line 'pre_set' - channel, length, the changes since the last
    line; never the text, at most one per login and channel per PRE_AUDIT_EVERY_S (commands.AUDIT_OWN_LINE) """
    key = (str(getattr(rec, 'id', '') or ''), int(ch_id))
    now = clock()
    with _PRE_LOCK:
        last = _PRE_AUDIT.get(key)
        if last is not None and now - last[0] < PRE_AUDIT_EVERY_S:
            last[1] += 1
            return
        since = last[1] if last is not None else 0
        if len(_PRE_AUDIT) > 4096:
            _PRE_AUDIT.clear()
        _PRE_AUDIT[key] = [now, 0]
    try:
        from core.security import get_security
        from cfg.log_helpers import safe_text
        get_security().audit('gui', 'pre_set', by=safe_text(str(getattr(rec, 'account', '') or '?'), 12),
                             login=key[0], channel=key[1], length=int(length), repeated=since)
    except Exception as ex:     # noqa: BLE001  the audit never breaks the write
        log_throttled(logger, logging.WARNING, ('history_pre_audit',), f'History: pre_set audit failed: {ex!r}')


def _pre_bucket():
    from core.ui_port.net_chan import _Bucket
    return _Bucket(PRE_SETS_PER_MIN / 60.0, PRE_SETS_PER_MIN)


_PRE_BUCKET = _pre_bucket()
