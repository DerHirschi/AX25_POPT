import os
import re
import json
import logging
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import CFG_logging_path
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG

# v2 (Phase 3, W4): inkrementell ab Byte-Offset, gefiltert, Klartext statt JSON-Liste
TAIL_READ_MAX   = 256 * 1024   # beim ersten Abruf höchstens so viel vom Dateiende lesen
TEXT_MAX_BYTES  = 16000        # Obergrenze der Antwort (≈ 10 min bei 200 bit/s nach LZHUF)
LINES_MAX       = 500
_LEVELS = ('DEBUG', 'INFO', 'WARNING', 'ERROR', 'CRITICAL')
_LEVEL_RE = re.compile(r'\b(CRITICAL|ERROR|WARNING|INFO|DEBUG)\b')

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
            else:
                return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminLog: Fehler: {e}")
            self.send_nack()
            return b""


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
