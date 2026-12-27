import os
import json
import base64
import fnmatch
import zlib
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import CFG_data_path
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG

CHUNK_SIZE = 2000
LIST_MAX_ENTRIES = 200      # mehr Einträge kosten auf 1200 Bd Minuten; Rest wird als 'truncated' gemeldet
RANGE_MAX = 16 * 1024       # v2: max. Bytes pro Bereichs-Request (geht in Teilen, abbrechbar)

# R17 Nachprüfung P2-M1: never readable remotely, even after login (checked for every path part, case
# ignored, also for the target of a symlink): the user DB (passwords), pickled configs (*.popt, bypass the
# masking of GET_CONFIG), keys, locks, backups and the security store. Not shown in the file list either.
DENIED_NAMES = (
    'userdb*', 'popt_cfg*', '*.popt', '*.key', '*.pem', '*.lock', '*.bak', '*backup*', '*.tmp', 'security',
    'prp_rollback*',        # P3: old port settings waiting for their rollback (prp/prp_admin/port_guard.py)
    'prp_shell*',           # PRIO 104: shell keys and transcripts (prp/prp_shell, SECURITY>PRP-64 MUSS 1)
    'prp_ui_keys*',         # PRIO 76: pair keys of PRP over UI (prp/prp_ui/ui_sig.py, SECURITY>PRP-23)
)


def is_denied(rel_path) -> bool:
    parts = [p for p in str(rel_path).replace('\\', '/').lower().split('/') if p not in ('', '.')]
    return any(fnmatch.fnmatchcase(part, pat) for part in parts for pat in DENIED_NAMES)


class AdminFileModule(PRPAdminModuleBase):
    SUB_OP_ID = 12  # FILE_DOWNLOAD

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        # P2-M1: files only after PRP login (sender calls are not authenticated in AX.25)
        refusal = self.login_refusal()
        if refusal:
            return refusal
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op', 'info')
            if op == 'info':
                return self._handle_info(req)
            elif op == 'chunk':
                return self._handle_chunk(req)
            elif op == 'list':
                return self._handle_list(req)
            else:
                return json.dumps({"status": "error", "reason": f"unbekannte op: {op}"}).encode('utf-8')
        except (json.JSONDecodeError, KeyError, TypeError, ValueError) as e:
            logger.error(f"AdminFile: Fehler: {e}")
            self.send_nack()
            return b""

    @staticmethod
    def _sanitize_path(requested_path):
        if not requested_path:
            return None
        norm = os.path.normpath(str(requested_path)).replace('\\', '/')
        if os.path.isabs(norm) or '..' in norm.split('/'):
            return None
        # Pfade werden relativ zu data/ interpretiert. Ein optionales
        # fuehrendes "data/" wird entfernt, damit sowohl "port1.popt" als
        # auch "data/port1.popt" funktionieren (kein data/data/... mehr).
        if norm.startswith('data/'):
            norm = norm[len('data/'):]
        if not norm or norm == '.':
            return None
        return AdminFileModule._inside_data_root(norm)

    @staticmethod
    def _inside_data_root(norm):
        # realpath: auch Symlinks dürfen nicht aus data/ herausführen
        data_root = os.path.realpath(CFG_data_path)
        full_path = os.path.realpath(os.path.join(data_root, norm))
        if full_path != data_root and not full_path.startswith(data_root + os.sep):
            return None
        # gesperrte Namen: angefragter Pfad und (bei Symlinks) das Ziel
        if is_denied(norm) or is_denied(os.path.relpath(full_path, data_root)):
            logger.warning(f"AdminFile: access to '{norm}' refused (protected file)")
            return None
        return full_path

    @staticmethod
    def _sanitize_dir(requested_path):
        """ Ordner relativ zu data/; leer, '.', '/' oder 'data' = data/ selbst """
        norm = os.path.normpath(str(requested_path or '.')).replace('\\', '/').strip('/')
        if norm in ('', '.', 'data'):
            norm = '.'
        elif norm.startswith('data/'):
            norm = norm[len('data/'):]
        if os.path.isabs(norm) or '..' in norm.split('/'):
            return None
        return AdminFileModule._inside_data_root(norm)

    def _handle_list(self, req):
        """
        Ordnerinhalt, kompakt: entries = [[name, ist_ordner(0/1), größe, mtime], ...]
        Ordner zuerst, dann Dateien, jeweils nach Namen.
        """
        full_dir = self._sanitize_dir(req.get('path', ''))
        if full_dir is None:
            return json.dumps({"status": "error", "reason": "pfad nicht erlaubt"}).encode('utf-8')
        if not os.path.isdir(full_dir):
            return json.dumps({"status": "error", "reason": "ordner nicht gefunden"}).encode('utf-8')
        entries = []
        try:
            with os.scandir(full_dir) as it:
                for entry in it:
                    if is_denied(entry.name):
                        continue
                    try:
                        is_dir = entry.is_dir()
                        st = entry.stat()
                    except OSError:
                        continue
                    entries.append([entry.name, 1 if is_dir else 0, 0 if is_dir else int(st.st_size),
                                    int(st.st_mtime)])
        except OSError as e:
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')
        entries.sort(key=lambda e: (-e[1], e[0].lower()))
        data_root = os.path.realpath(CFG_data_path)
        rel = os.path.relpath(full_dir, data_root).replace('\\', '/')
        return json.dumps({
            "status": "ok",
            "path": '' if rel == '.' else rel,
            "entries": entries[:LIST_MAX_ENTRIES],
            "total": len(entries),
            "truncated": len(entries) > LIST_MAX_ENTRIES,
            "chunk_size": CHUNK_SIZE,
        }, separators=(',', ':')).encode('utf-8')

    def _handle_info(self, req):
        path = req.get('path', '')
        if not path:
            return json.dumps({"status": "error", "reason": "path fehlt"}).encode('utf-8')

        full_path = self._sanitize_path(path)
        if full_path is None:
            return json.dumps({"status": "error", "reason": "pfad nicht erlaubt"}).encode('utf-8')

        if not os.path.isfile(full_path):
            return json.dumps({"status": "error", "reason": "datei nicht gefunden"}).encode('utf-8')

        size = os.path.getsize(full_path)
        name = os.path.basename(full_path)
        chunks = (size + CHUNK_SIZE - 1) // CHUNK_SIZE

        resp = {
            "status": "ok",
            "name": name,
            "size": size,
            "chunks": chunks,
            "chunk_size": CHUNK_SIZE,
            "path": path
        }
        if self._v2:
            resp['mtime'] = int(os.path.getmtime(full_path))
            resp['range_max'] = RANGE_MAX
        return json.dumps(resp).encode('utf-8')

    def _handle_range_v2(self, req):
        """
        v2 (Phase 3, W6): Bereich {path, off, len} binär, ohne Base64.
        Antwort: ({off, n, size, mtime, crc32, eof}, Bytes). Der Client setzt nach einem Abbruch
        bei seinem Stand fort (Resume) und prüft mtime/size, ob die Datei sich geändert hat.
        """
        path = req.get('path', '')
        if not path:
            return json.dumps({"status": "error", "reason": "path fehlt"}).encode('utf-8')
        full_path = self._sanitize_path(path)
        if full_path is None or not os.path.isfile(full_path):
            return json.dumps({"status": "error", "reason": "datei nicht gefunden"}).encode('utf-8')
        off = int(req.get('off', 0))
        length = max(1, min(int(req.get('len', RANGE_MAX)), RANGE_MAX))
        st = os.stat(full_path)
        if off < 0 or off > st.st_size:
            return json.dumps({"status": "error", "reason": "offset ausserhalb der datei"}).encode('utf-8')
        with open(full_path, 'rb') as fh:
            fh.seek(off)
            data = fh.read(length)
        return ({'status': 'ok', 'off': off, 'n': len(data), 'size': st.st_size, 'mtime': int(st.st_mtime),
                 'crc32': format(zlib.crc32(data) & 0xFFFFFFFF, '08x'), 'eof': off + len(data) >= st.st_size},
                data)

    def _handle_chunk(self, req):
        if self._v2 and 'off' in req:
            return self._handle_range_v2(req)
        path = req.get('path', '')
        chunk_idx = int(req.get('chunk', 0))

        if not path:
            return json.dumps({"status": "error", "reason": "path fehlt"}).encode('utf-8')

        full_path = self._sanitize_path(path)
        if full_path is None or not os.path.isfile(full_path):
            return json.dumps({"status": "error", "reason": "datei nicht gefunden"}).encode('utf-8')

        try:
            with open(full_path, 'rb') as fh:
                fh.seek(chunk_idx * CHUNK_SIZE)
                chunk_data = fh.read(CHUNK_SIZE)

            if not chunk_data:
                return json.dumps({"status": "error", "reason": "chunk ausserhalb der datei"}).encode('utf-8')

            b64_data = base64.b64encode(chunk_data).decode('ascii')
            crc = zlib.crc32(chunk_data) & 0xFFFFFFFF
            size = os.path.getsize(full_path)
            total_chunks = (size + CHUNK_SIZE - 1) // CHUNK_SIZE
            is_last = (chunk_idx + 1) >= total_chunks

            return json.dumps({
                "status": "ok",
                "chunk": chunk_idx,
                "data": b64_data,
                "crc32": format(crc, '08x'),
                "last": is_last
            }).encode('utf-8')

        except (OSError, ValueError, IndexError) as e:
            return json.dumps({"status": "error", "reason": str(e)}).encode('utf-8')
