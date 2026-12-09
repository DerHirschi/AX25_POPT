import os
import json
import base64
import zlib
from cfg.logger_config import PRP_ADMIN_LOG
from cfg.constant import CFG_data_path
from .prpAdminMod_Base import PRPAdminModuleBase

logger = PRP_ADMIN_LOG

CHUNK_SIZE = 2000


class AdminFileModule(PRPAdminModuleBase):
    SUB_OP_ID = 12  # FILE_DOWNLOAD

    def get_sub_op_id(self):
        return self.SUB_OP_ID

    def handle(self, payload: bytes):
        if not self.has_admin_rights:
            self.send_nack()
            return b""
        try:
            req = json.loads(payload.decode('utf-8'))
            op = req.get('op', 'info')
            if op == 'info':
                return self._handle_info(req)
            elif op == 'chunk':
                return self._handle_chunk(req)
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
        data_root = os.path.abspath(CFG_data_path)
        full_path = os.path.abspath(os.path.join(data_root, norm))
        if full_path != data_root and not full_path.startswith(data_root + os.sep):
            return None
        return full_path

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

        return json.dumps({
            "status": "ok",
            "name": name,
            "size": size,
            "chunks": chunks,
            "chunk_size": CHUNK_SIZE,
            "path": path
        }).encode('utf-8')

    def _handle_chunk(self, req):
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
