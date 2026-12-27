"""
PRP over UI: answers of switching requests kept on disk (KOORDINATION, R72 load bug hunt L1; PRP_GPIO.md section 7).

The answer cache of the hub (prp.md B.4 point 7) lives in memory. A SET or PULSE whose answer was lost, followed by
a restart of PoPT at the answering station, would run again on the sender's repeat (its new counter is above the
last one, the cache is empty) - a PULSE pulses twice. A service registered with keep= (the GPIO service: SET and
PULSE) therefore has its cache entries written here:

    data/prp_ui_answers.json   {"version": 1, "entries": [{"peer", "service", "req_id", "data", "answer", "wall"}]}

- an entry is written BEFORE the service runs (answer null: running) and again with its answer; a write error
  means the service does not run (BUSY, fail closed);
- at most ENTRIES_MAX entries, each at most DUP_TTL_S old (wall clock); older ones are dropped on load and save;
- written atomically: <file>.new (O_EXCL, O_NOFOLLOW, 0600), fsync, os.replace, fsync of the folder; a link as the
  file or as <file>.new is never followed;
- loaded once at the start: entries younger than the TTL go back into the cache (a running one answers BUSY);
- an unreadable or broken file (or a link): for DUP_TTL_S after the start every request of a kept kind is answered
  BUSY instead of run, with a WARNING; after that the file is written anew.
Never raises out of load(); save() raises OSError to the caller.
"""
import json
import logging
import os
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from prp.prp_ui.ui_sig import _fsync_dir

FILE_NAME = 'prp_ui_answers.json'
FILE_VERSION = 1
ENTRIES_MAX = 256           # 16 per peer (DUP_CACHE) for 16 peers; the oldest go first
ANSWER_MAX = 200            # appendix B DATA


class AnswerKeep:
    def __init__(self, path, ttl_s, clock=time.time):
        self._path = str(path)
        self._ttl = float(ttl_s)
        self._clock = clock                 # wall clock: the entries must survive a restart
        self._lock = threading.Lock()
        self._entries = []                  # dicts as in the file, oldest first
        self.broken_until = None            # wall time: until then kept kinds are refused (unreadable file)

    # ------------------------------------------------------------------ load
    def load(self) -> list:
        """ -> [(peer, service, req_id, data, answer or None, age_s)] younger than the TTL; never raises """
        now = self._clock()
        with self._lock:
            try:
                entries = self._read()
            except Exception as ex:
                self._entries = []
                self.broken_until = now + self._ttl
                logger.warning(f"PRP-UI: {FILE_NAME} not readable ({type(ex).__name__}): switching requests "
                               f"are refused (BUSY) for {self._ttl:.0f} s, none runs twice after this start")
                return []
            self._entries = [e for e in entries if self._young(e, now)][-ENTRIES_MAX:]
            return [(e['peer'], e['service'], e['req_id'], bytes.fromhex(e['data']),
                     None if e['answer'] is None else bytes.fromhex(e['answer']), max(0.0, now - e['wall']))
                    for e in self._entries]

    def _read(self) -> list:
        if os.path.islink(self._path):
            raise OSError('link')
        if not os.path.exists(self._path):
            return []
        fd = os.open(self._path, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0))
        with os.fdopen(fd, 'r', encoding='utf-8') as f:
            data = json.load(f)
        if not isinstance(data, dict) or data.get('version') != FILE_VERSION or \
                not isinstance(data.get('entries'), list):
            raise ValueError('format')
        out = []
        for e in data['entries']:
            if not isinstance(e, dict) or not isinstance(e.get('peer'), str) or not e['peer'] \
                    or not _byte(e.get('service')) or not _byte(e.get('req_id')) \
                    or not isinstance(e.get('wall'), (int, float)) or not _hex(e.get('data'), ANSWER_MAX) \
                    or not (e.get('answer') is None or _hex(e.get('answer'), ANSWER_MAX)):
                raise ValueError('entry')
            out.append({'peer': e['peer'], 'service': int(e['service']), 'req_id': int(e['req_id']),
                        'data': e['data'], 'answer': e['answer'], 'wall': float(e['wall'])})
        return out

    def _young(self, e, now) -> bool:
        # a clock set back up to the TTL: kept (a repeat finds it, never runs twice); further in the future it is
        # an old leftover and goes (SECURITY>PRP-86 KANN 1) - the hub checks DUP_TTL_S by its own clock anyway
        return -self._ttl < now - e['wall'] < self._ttl

    # ------------------------------------------------------------------ state
    def refusing(self) -> bool:
        """ True while the file was unreadable at the start and the TTL since then has not passed """
        until = self.broken_until
        if until is None:
            return False
        if self._clock() < until:
            return True
        self.broken_until = None
        return False

    # ------------------------------------------------------------------ save
    def put(self, peer, service, req_id, data, answer):
        """ write the entry (answer None: running) and drop old ones; OSError when not written """
        now = self._clock()
        entry = {'peer': str(peer), 'service': int(service) & 0xFF, 'req_id': int(req_id) & 0xFF,
                 'data': bytes(data).hex(), 'answer': None if answer is None else bytes(answer).hex(), 'wall': now}
        with self._lock:
            entries = [e for e in self._entries if self._young(e, now) and not _same(e, entry)]
            entries.append(entry)
            entries = entries[-ENTRIES_MAX:]
            self._save(entries)
            self._entries = entries

    def _save(self, entries):
        tmp = self._path + '.new'
        if os.path.islink(self._path):
            raise OSError(f'{FILE_NAME} is a link')
        if os.path.lexists(tmp):
            os.remove(tmp)                      # a link or a leftover: removed itself, never followed
        text = json.dumps({'version': FILE_VERSION, 'entries': entries}, ensure_ascii=True)
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, 'O_NOFOLLOW', 0), 0o600)
        try:
            with os.fdopen(fd, 'w', encoding='utf-8') as f:
                f.write(text)
                f.flush()
                os.fsync(f.fileno())
        except BaseException:
            try:
                os.remove(tmp)
            except OSError:  # cleanup only: the error is raised below, the caller refuses
                pass
            raise
        os.replace(tmp, self._path)
        _fsync_dir(self._path)


def _same(a, b) -> bool:
    return (a['peer'], a['service'], a['req_id'], a['data']) == (b['peer'], b['service'], b['req_id'], b['data'])


def _byte(v) -> bool:
    return isinstance(v, int) and not isinstance(v, bool) and 0 <= v <= 0xFF


def _hex(v, max_bytes) -> bool:
    if not isinstance(v, str) or len(v) > 2 * max_bytes or len(v) % 2:
        return False
    try:
        bytes.fromhex(v)
    except ValueError:
        return False
    return True


def log_refused(peer, why):
    log_throttled(logger, logging.WARNING, ('prp_ui_keep_refused', str(peer)),
                  f"PRP-UI: switching request of {peer} refused (BUSY): {why}")
