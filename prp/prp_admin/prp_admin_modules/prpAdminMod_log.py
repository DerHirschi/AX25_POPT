import os
import re
import json
import stat
import time
import zlib
import logging
from datetime import datetime
from cfg.log_helpers import log_throttled
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import CFG_logging_path
from prp.prp_const import PRP_FNC_LOG_DL
from .prpAdminMod_Base import PRPAdminModuleBase
from .prpAdminMod_files import is_denied

logger = PRP_ADMIN_LOG

# v2 (Phase 3, W4): inkrementell ab Byte-Offset, gefiltert, Klartext statt JSON-Liste
TAIL_READ_MAX   = 256 * 1024   # beim ersten Abruf höchstens so viel vom Dateiende lesen
TEXT_MAX_BYTES  = 16000        # Obergrenze der Antwort (≈ 10 min bei 200 bit/s nach LZHUF)
LINES_MAX       = 500
_LEVELS = ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')
_LEVEL_RE = re.compile(r'\b(CRITICAL|ERROR|WARNING|INFO|DEBUG)\b')

# PRIO 17 P4: log download ('files' = list, 'fetch' = one range of one file, binary, v2 only).
# Only plain log files directly in the log folder: '<name>.log' and the rotated '<name>.log.<n>'. No sub
# folders, no symlinks, no debug bundles (*.zip), nothing of DENIED_NAMES (files module).
LOG_NAME_RE     = re.compile(r'^[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\.log(?:\.[0-9]{1,3})?$')
DL_RANGE_MAX    = 16 * 1024     # bytes of one fetch (like FILE_CHUNK_REQ v2), the answer is compressed (LZHUF)
DL_FILES_MAX    = 500           # entries of one 'files' answer
# Secrets never leave the station, even if a line carries one (key=value or key: value, also quoted).
# The log writers mask passwords already (cli_cmd_log); this is the second line. The match starts at the key
# word (whatever stands before it, 'prp_password' too), no open prefix: a line like 'a-a-a-...' from a remote
# station must not make the regex quadratic.
# 'pw' alone only as its own word ('PW:', 'sys_pw='), not inside 'pwr' or 'mpw'.
_SECRET_RE = re.compile(
    rb'(?i)((?:passw(?:or[dt])?|passwd|secret|token|api_?key|pw_hash|pwhash|priv_?key)[A-Za-z0-9_-]{0,20}'
    rb'|(?<![A-Za-z0-9])pw(?![A-Za-z0-9]))'
    rb'(["\']?\s*[=:]\s*)("[^"\r\n]*"|\'[^\'\r\n]*\'|[^\s,;)\]}]+)')
SECRET_MASK     = b'***'
SKIP_READ       = 64 * 1024     # reading ahead to the end of a cut line


def is_log_name(name) -> bool:
    """ P4: a name the log download hands out (and the client writes): plain log file, no path. """
    name = str(name or '')
    return bool(LOG_NAME_RE.fullmatch(name)) and not is_denied(name)


def scrub_secrets(data: bytes):
    """ -> (data with every secret value replaced by ***, count) """
    return _SECRET_RE.subn(lambda m: m.group(1) + m.group(2) + SECRET_MASK, bytes(data))


def parse_since(value):
    """ 'YYYY-MM-DD' -> local midnight as epoch seconds; '' / None -> 0. Raises ValueError. """
    if value in (None, ''):
        return 0
    return int(time.mktime(datetime.strptime(str(value), '%Y-%m-%d').timetuple()))

class AdminLogModule(PRPAdminModuleBase):
    SUB_OP_ID = 6  # GET_LOGS / CLEAR_LOGS (Sub-OP 7 via op-Parameter)

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    @staticmethod
    def _get_log_files(log_name):
        return {
            'admin': sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('admin') and f.endswith('.log')),
            'popt':  sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('popt') and f.endswith('.log')),
            'bbs':   sorted(f for f in os.listdir(CFG_logging_path) if f.startswith('bbs') and f.endswith('.log')),
        }.get(log_name, [])

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op', 'get')

            if op == 'get':
                return self._handle_get(req)
            elif op == 'clear':
                # R17b P3-M1: deletes files - only after PRP login (also checked in the handler)
                return self.login_refusal() or self._handle_clear(req)
            elif op in ('files', 'fetch'):
                refusal = self._log_dl_refusal()
                if refusal:
                    return refusal
                return self._handle_dl_files(req) if op == 'files' else self._handle_dl_fetch(req)
            else:
                return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminLog: Fehler: {e}")
            self.send_nack()
            return b""


    # ======================================================================
    # PRIO 17 P4: log download
    # ======================================================================
    @staticmethod
    def _dl_error(reason):
        return json.dumps({"status": "error", "reason": reason}).encode('utf-8')

    def _log_dl_refusal(self):
        """ -> None if this request may fetch logs, else the error answer. Fail closed: login on this
        connection, v2 (binary ranges) and the own right prp_log_dl; an error in the rights check refuses. """
        refusal = self.login_refusal()
        if refusal:
            return refusal
        if not self._v2:
            return self._dl_error('log download needs PoPT with admin v2')
        call = getattr(self._prp_admin_root, 'remote_key', '')
        try:
            allowed = self.rights.is_function_allowed(call, PRP_FNC_LOG_DL) is True
        except Exception as ex:     # noqa: BLE001 - fail closed (B-0318)
            log_throttled(logger, logging.ERROR, ('prp_log_dl_right', type(ex).__name__),
                          f"AdminLog [{self._uid}]: right check failed ({type(ex).__name__}), log download refused")
            allowed = False
        if not allowed:
            logger.warning(f"AdminLog [{self._uid}]: log download for {call} refused (right {PRP_FNC_LOG_DL})")
            return self._dl_error(f'log download not allowed (right {PRP_FNC_LOG_DL})')
        return None

    @staticmethod
    def _log_root():
        return os.path.realpath(CFG_logging_path)

    @classmethod
    def _dl_path(cls, name):
        """ Full path of a downloadable log file, else None (name rule, no symlink, regular file, inside). """
        if not is_log_name(name):
            return None
        root = cls._log_root()
        full = os.path.join(root, name)
        try:
            st = os.lstat(full)
        except OSError:
            return None
        if not stat.S_ISREG(st.st_mode) or os.path.dirname(os.path.realpath(full)) != root:
            return None
        return full

    def _handle_dl_files(self, req):
        """ {since: 'YYYY-MM-DD'} -> {files: [[name, size, mtime], ...] oldest first, total, bytes, range_max} """
        try:
            since = parse_since(req.get('since'))
        except (TypeError, ValueError):
            return self._dl_error("since: date as YYYY-MM-DD")
        root = self._log_root()
        files = []
        try:
            with os.scandir(root) as it:
                for entry in it:
                    if not is_log_name(entry.name):
                        continue
                    try:
                        if entry.is_symlink() or not entry.is_file(follow_symlinks=False):
                            continue
                        st = entry.stat(follow_symlinks=False)
                    except OSError:
                        continue
                    if int(st.st_mtime) < since:
                        continue
                    files.append([entry.name, int(st.st_size), int(st.st_mtime)])
        except OSError as ex:
            logger.warning(f"AdminLog [{self._uid}]: log folder not readable ({type(ex).__name__})")
            return self._dl_error('log folder not readable')
        files.sort(key=lambda f: (f[2], f[0]))
        total = len(files)
        files = files[-DL_FILES_MAX:]       # the newest, if ever more
        logger.info(f"AdminLog [{self._uid}]: log list for {self._prp_admin_root.remote_key}: {total} files"
                    f"{' since ' + str(req.get('since')) if since else ''}")
        return {'status': 'ok', 'files': files, 'total': total, 'truncated': total > len(files),
                'bytes': sum(f[1] for f in files), 'range_max': DL_RANGE_MAX}, b''

    def _handle_dl_fetch(self, req):
        """
        {f: name, off, len} -> ({f, off, n, next, size, mtime, crc32, eof, masked, cut}, text)
        Every range starts at a line start and ends after a newline, so a secret is never split and the
        masking always sees the key word (SECURITY>PRP-16 MUSS-1): off must be 0 or follow a newline - checked
        on the file, not taken from the client. A line longer than a range is cut (SOLL-1): its first
        len bytes are sent (masked), the rest up to its newline is skipped, cut=True, next behind the line.
        n = raw bytes covered (next - off). Only the end of the file may be an unfinished line.
        """
        name = str(req.get('f', ''))
        full = self._dl_path(name)
        if full is None:
            logger.warning(f"AdminLog [{self._uid}]: log download of {name[:100]!r} refused (not a log file)")
            return self._dl_error('not a log file')
        off = req.get('off', 0)
        length = req.get('len', DL_RANGE_MAX)
        if (not isinstance(off, int) or not isinstance(length, int) or isinstance(off, bool)
                or isinstance(length, bool) or off < 0):
            return self._dl_error('off/len: integers')
        length = max(1, min(length, DL_RANGE_MAX))
        cut = False
        try:
            # O_NOFOLLOW + fstat: a file swapped for a symlink after the check is not followed (no TOCTOU)
            fd = os.open(full, os.O_RDONLY | getattr(os, 'O_NOFOLLOW', 0) | getattr(os, 'O_BINARY', 0))
            with os.fdopen(fd, 'rb') as fh:
                st = os.fstat(fh.fileno())
                if not stat.S_ISREG(st.st_mode):
                    raise OSError('not a regular file')
                size = int(st.st_size)
                if off > size:
                    # behind the end: the log was rotated (a new, shorter file under the name) - an empty
                    # answer with the size tells the client so
                    data, nxt = b'', off
                else:
                    if off > 0:
                        fh.seek(off - 1)
                        if fh.read(1) != b'\n':
                            logger.warning(f"AdminLog [{self._uid}]: log {name}: offset {off} is no line start, "
                                           f"refused")
                            return self._dl_error('off: line start')
                    fh.seek(off)
                    data = fh.read(length)
                    nxt = off + len(data)
                    if nxt < size:
                        end = data.rfind(b'\n') + 1
                        if end:
                            data, nxt = data[:end], off + end
                        else:
                            # one line longer than a range: send its start, skip the rest of it
                            cut = True
                            while nxt < size:
                                chunk = fh.read(SKIP_READ)
                                if not chunk:
                                    break
                                pos = chunk.find(b'\n')
                                if pos >= 0:
                                    nxt += pos + 1
                                    break
                                nxt += len(chunk)
        except OSError as ex:
            logger.warning(f"AdminLog [{self._uid}]: log {name} not readable ({type(ex).__name__})")
            return self._dl_error('log file not readable')
        text, masked = scrub_secrets(data)
        if masked:
            logger.info(f"AdminLog [{self._uid}]: log {name}: {masked} secret value(s) masked in the download")
        return ({'status': 'ok', 'f': name, 'off': off, 'n': nxt - off, 'next': nxt, 'size': size,
                 'mtime': int(st.st_mtime), 'crc32': format(zlib.crc32(text) & 0xFFFFFFFF, '08x'),
                 'eof': nxt >= size, 'masked': masked, 'cut': cut}, text)

    def _handle_get(self, req):
        if self._v2:
            return self._handle_get_v2(req)
        log_name = req.get('log', 'admin')
        lines = min(int(req.get('lines', 50)), 500)

        files = self._get_log_files(log_name)
        if not files:
            return json.dumps({"status": "ok", "log": log_name, "lines": []}).encode('utf-8')

        log_path = os.path.join(CFG_logging_path, files[-1])
        with open(log_path, 'r', encoding='utf-8', errors='replace') as fh:
            tail = fh.readlines()[-lines:]
            return json.dumps({"status": "ok", "file": files[-1], "lines": tail}).encode('utf-8')

    @staticmethod
    def filter_lines(lines, min_level='', grep=''):
        """
        Zeilen ohne Stufe (Traceback, Fortsetzung) gehören zur Zeile davor und teilen ihr Schicksal.
        """
        min_idx = _LEVELS.index(min_level) if min_level in _LEVELS else 0
        grep = (grep or '').lower()
        if not min_idx and not grep:
            return list(lines)
        out, keep = [], False
        for line in lines:
            m = _LEVEL_RE.search(line)
            if m:
                keep = _LEVELS.index(m.group(1)) >= min_idx and (not grep or grep in line.lower())
            elif grep and not min_idx:
                keep = grep in line.lower()
            if keep:
                out.append(line)
        return out

    def _handle_get_v2(self, req):
        """
        Request:  log, lines (max. Zeilen), f + off (Datei und Ende des letzten Abrufs),
                  lvl (Mindeststufe), grep (Text), max (max. Bytes)
        Antwort:  ({file, size, off, append, n, cut}, Text)
                  append=True: Text sind nur die neuen Zeilen seit off. off zeigt immer hinter die
                  letzte vollständige Zeile, eine halb geschriebene kommt beim nächsten Mal.
        """
        log_name = req.get('log', 'admin')
        lines_max = max(1, min(int(req.get('lines', 50)), LINES_MAX))
        max_bytes = max(256, min(int(req.get('max', TEXT_MAX_BYTES)), TEXT_MAX_BYTES))
        files = self._get_log_files(log_name)
        if not files:
            return {'status': 'ok', 'file': '', 'size': 0, 'off': 0, 'append': False, 'n': 0}, b''
        fname = files[-1]
        path = os.path.join(CFG_logging_path, fname)
        size = os.path.getsize(path)
        off = req.get('off')
        append = (req.get('f') == fname and isinstance(off, int) and 0 <= off <= size)
        start = off if append else max(0, size - TAIL_READ_MAX)
        with open(path, 'rb') as fh:
            fh.seek(start)
            data = fh.read(size - start)
        end = data.rfind(b'\n') + 1                # nur vollständige Zeilen
        data = data[:end]
        lines = data.decode('utf-8', errors='replace').splitlines(keepends=True)
        if not append and start > 0 and lines:
            lines = lines[1:]                        # erste Zeile ist angeschnitten
        lines = self.filter_lines(lines, str(req.get('lvl', '')).upper(), str(req.get('grep', '')))
        cut = len(lines) > lines_max
        lines = lines[-lines_max:]
        text = ''.join(lines).encode('utf-8')
        if len(text) > max_bytes:
            cut = True
            text = text[-max_bytes:]
            text = text[text.find(b'\n') + 1:]
        return ({'status': 'ok', 'file': fname, 'size': size, 'off': start + end, 'append': append,
                 'n': text.count(b'\n'), 'cut': cut}, text)

    @staticmethod
    def _open_log_files():
        """ Dateinamen (basename) aller Logdateien, in die gerade ein FileHandler schreibt. """
        loggers = [logging.getLogger()] + [l for l in logging.root.manager.loggerDict.values()
                                           if isinstance(l, logging.Logger)]
        open_files = set()
        for lg in loggers:
            for h in lg.handlers:
                path = getattr(h, 'baseFilename', None)
                if path:
                    open_files.add(os.path.basename(path))
        return open_files

    def _handle_clear(self, req):
        log_name = req.get('log', 'admin')
        date_filter = req.get('date', '')

        all_files = self._get_log_files(log_name)
        if date_filter:
            to_delete = [f for f in all_files if date_filter in f]
        else:
            to_delete = all_files
        # S4: Das aktuell offene Log (FileHandler aktiv) niemals löschen
        open_files = self._open_log_files()
        skipped    = [f for f in to_delete if f in open_files]
        to_delete  = [f for f in to_delete if f not in open_files]

        deleted = 0
        for fname in to_delete:
            try:
                os.remove(os.path.join(CFG_logging_path, fname))
                deleted += 1
            except OSError as e:
                logger.warning(f"AdminLog: Konnte {fname} nicht löschen: {e}")

        resp = {"status": "ok", "deleted": deleted, "files": to_delete}
        if skipped:
            resp['skipped_open'] = skipped
        return json.dumps(resp).encode('utf-8')
