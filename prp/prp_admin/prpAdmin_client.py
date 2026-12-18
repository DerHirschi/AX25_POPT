# prp/prp_admin/prpAdmin_client.py
"""
Client-Seite von PRP-Admin für die GUI (Phase 5).

Die GUI arbeitet nur mit dieser Schicht, nicht mit Admin-Frames oder JSON:
    - Aufträge (Job) mit Zustand, Fortschritt, Restzeit und Abbruch
    - Cache der letzten Antworten mit Zeitstempel und Größe auf dem Band (Kosten für "Aktualisieren")
    - gemessene Linkrate und Umrechnung Bytes -> Sendezeit
    - Admin-Recht der Gegenstation (erst durch eine Antwort bekannt)

Threading: Antworten kommen im PRP-RX-Thread an. Der Client ändert dort nur seinen Zustand
(unter Lock) und reiht abgeschlossene Aufträge ein. Die GUI ruft poll() im Tk-Thread auf;
erst dort laufen die on_done-Callbacks der Aufträge.

Phase 3 (schlankes Admin-Format) ändert nur _encode_args()/_decode_payload() hier.
"""
import itertools
import json
import threading
import time
from collections import deque

from cfg.logger_config import PRP_ADMIN_LOG
from prp.prp_const import PRP_OPT_PRP_ADMIN
from .prpAdmin_handler import ADMIN_SUB_OP, SUB_OP_NAME, ADMIN_PENDING_TIMEOUT

logger = PRP_ADMIN_LOG

# Zustände eines Auftrags
JOB_QUEUED    = 'queued'      # im TX-Puffer
JOB_SENT      = 'sent'        # Request raus, warte auf Antwort
JOB_RECEIVING = 'receiving'   # Antwort-Frame wird empfangen
JOB_DONE      = 'done'
JOB_ERROR     = 'error'
JOB_CANCELLED = 'cancelled'
JOB_FINAL     = (JOB_DONE, JOB_ERROR, JOB_CANCELLED)

# Linkrate
RATE_FALLBACK_FACTOR = 0.15   # Nutzrate ≈ 15 % der Baudrate (Halbduplex, TXD, Quittungen) - konservativ
RATE_MIN_BPS         = 3.0    # Byte/s; nie schneller schätzen als gemessen, nie 0
RATE_EWMA            = 0.3

# Admin-Header (Flag + Seq) + PRP-Header/CRC
ADMIN_FRAME_OVERHEAD = 2 + 7


class AdminJob:
    _ids = itertools.count(1)

    def __init__(self, sub_op_id: int, args: dict, label: str, cache_key=None, on_done=None):
        self.id         = next(self._ids)
        self.sub_op_id  = sub_op_id
        self.sub_op     = SUB_OP_NAME.get(sub_op_id, str(sub_op_id))
        self.args       = dict(args or {})
        self.label      = label
        self.cache_key  = cache_key
        self.on_done    = on_done
        self.seq        = None
        self.state      = JOB_QUEUED
        self.created    = time.time()
        self.sent_at    = 0.0
        self.done_at    = 0.0
        self.tx_bytes   = 0         # Request auf dem Band (geschätzt)
        self.rx_total   = 0         # Antwort-Frame gesamt (sobald der Header da ist)
        self.rx_bytes   = 0         # davon schon empfangen
        self.result     = None      # dict
        self.error      = ''
        self.nack       = False

    @property
    def is_final(self):
        return self.state in JOB_FINAL

    @property
    def ok(self):
        return self.state == JOB_DONE and isinstance(self.result, dict) and self.result.get('status') == 'ok'


class PRPAdminClient:
    def __init__(self, prp_root):
        self._prp_root  = prp_root
        self._admin     = prp_root.prp_admin
        self._lock      = threading.RLock()
        self._jobs      = {}                 # id -> AdminJob (offen + zuletzt abgeschlossene)
        self._history   = deque(maxlen=30)   # abgeschlossene Job-IDs
        self._finished  = deque()            # abgeschlossen, on_done noch nicht im Tk-Thread gelaufen
        self._cache     = {}                 # key -> {'ts', 'value', 'wire_bytes'}
        self.admin_ok   = None               # None = unbekannt, True/False nach Antwort/NACK
        self.run_cmd_ok = None               # RUN_COMMAND auf der Gegenstation freigegeben?
        # Linkrate
        self._rate_bps      = 0.0            # gemessen (Byte/s), 0 = noch keine Messung
        self._rate_sample   = None           # (ts, bytes_total)

    # ======================================================================
    # Aufträge
    # ======================================================================
    def request(self, sub_op: str, args: dict = None, label: str = '', cache_key=None, on_done=None):
        """
        Admin-Request als Auftrag senden.
        :param sub_op:    Name aus ADMIN_SUB_OP, z.B. 'GET_CONFIG'
        :param args:      Parameter (dict)
        :param label:     Text für die Auftragszeile in der GUI
        :param cache_key: Antwort unter diesem Schlüssel cachen (nur bei status ok)
        :param on_done:   callable(job) - läuft im Tk-Thread (aus poll())
        :return: AdminJob (state JOB_ERROR, wenn nicht gesendet werden konnte)
        """
        sub_op_id = ADMIN_SUB_OP.get(sub_op)
        job = AdminJob(sub_op_id if sub_op_id is not None else -1, args, label or sub_op,
                       cache_key=cache_key, on_done=on_done)
        if sub_op_id is None:
            self._finish(job, JOB_ERROR, error=f'unknown request {sub_op}')
            return job
        if not self._prp_root.is_handshake:
            self._finish(job, JOB_ERROR, error='no PRP handshake')
            return job
        payload = self._encode_args(job.args)
        job.tx_bytes = len(payload) + ADMIN_FRAME_OVERHEAD
        with self._lock:
            self._jobs[job.id] = job
        seq = self._admin.send_admin_request_seq(
            sub_op_id, payload,
            callback=lambda _sid, data, j=job: self._on_response(j, data))
        if seq is None:
            with self._lock:
                self._jobs.pop(job.id, None)
            self._finish(job, JOB_ERROR, error='send failed')
            return job
        job.seq = seq
        logger.debug(f"PRP-Admin-Client [{self._prp_root.uid}]: Job {job.id} {job.sub_op} seq {seq}")
        return job

    def cancel(self, job_id: int):
        """
        Auftrag lokal abbrechen: Die Antwort wird verworfen. Die Gegenstation sendet eine bereits
        angefangene Antwort trotzdem zu Ende (Abbruch von Admin-Antworten: Phase 3, R3).
        """
        with self._lock:
            job = self._jobs.get(job_id)
            if job is None or job.is_final:
                return False
        if job.seq is not None:
            self._admin.cancel_request(job.seq)
        self._finish(job, JOB_CANCELLED)
        return True

    def get_jobs(self, include_final=True):
        with self._lock:
            jobs = sorted(self._jobs.values(), key=lambda j: j.id)
        return [j for j in jobs if include_final or not j.is_final]

    def has_active_jobs(self):
        return any(not j.is_final for j in self.get_jobs())

    def _on_response(self, job: AdminJob, data: bytes):
        """ PRP-RX-Thread """
        if job.is_final:
            return
        result = self._decode_payload(data)
        rxp = self._prp_root.prp_rx_processor
        meta = rxp.comp_pack_meta             # (opt_id, prp_len, payload_len) des gerade dekodierten Frames
        wire = 0
        if meta and meta[0] == PRP_OPT_PRP_ADMIN:
            wire = int(meta[1]) + 7
        job.rx_total = job.rx_bytes = wire or job.rx_total
        if result is None:
            self._finish(job, JOB_ERROR, error='invalid response')
            return
        job.result = result
        job.nack = bool(result.get('nack'))
        if job.nack:
            self.admin_ok = False
        elif result.get('status') == 'ok':
            self.admin_ok = True
        if job.sub_op == 'RUN_COMMAND':
            self.run_cmd_ok = result.get('status') == 'ok' or 'disabled' not in str(result.get('reason', ''))
        if result.get('status') == 'ok':
            if job.cache_key is not None:
                with self._lock:
                    self._cache[job.cache_key] = {'ts': time.time(), 'value': result, 'wire_bytes': wire}
            self._finish(job, JOB_DONE)
        else:
            self._finish(job, JOB_ERROR, error=str(result.get('reason', '')))

    def _finish(self, job: AdminJob, state: str, error=''):
        with self._lock:
            if job.is_final:
                return
            job.state   = state
            job.error   = error or job.error
            job.done_at = time.time()
            self._jobs[job.id] = job
            self._history.append(job.id)
            self._finished.append(job)
            # Alte abgeschlossene Aufträge vergessen
            keep = set(self._history)
            for jid in [jid for jid, j in self._jobs.items() if j.is_final and jid not in keep]:
                del self._jobs[jid]

    # ======================================================================
    # Tk-Thread
    # ======================================================================
    def poll(self):
        """
        Im Tk-Thread aufrufen (GUI-Tasker): Fortschritt/Zustände aktualisieren,
        Linkrate messen, on_done abgeschlossener Aufträge ausführen.
        :return: Liste der seit dem letzten Aufruf abgeschlossenen Jobs
        """
        self._update_rate()
        self._update_progress()
        with self._lock:
            finished = list(self._finished)
            self._finished.clear()
        for job in finished:
            if callable(job.on_done):
                try:
                    job.on_done(job)
                except Exception as e:     # GUI-Callback darf den Tasker nicht abbrechen
                    logger.error(f"PRP-Admin-Client: on_done Fehler ({job.sub_op}): {e}")
        return finished

    def _update_progress(self):
        prp = self._prp_root
        in_tx = prp.is_prp_opt_id_in_tx_buff(PRP_OPT_PRP_ADMIN)
        rxp = prp.prp_rx_processor
        npm = rxp.next_pack_meta
        receiving = bool(npm and npm[0] == PRP_OPT_PRP_ADMIN)
        with self._lock:
            open_jobs = sorted((j for j in self._jobs.values() if not j.is_final), key=lambda j: j.id)
            now = time.time()
            for job in open_jobs:
                if job.state == JOB_QUEUED and not in_tx:
                    job.state = JOB_SENT
                    job.sent_at = now
                if job.sent_at and now - job.sent_at > ADMIN_PENDING_TIMEOUT:
                    self._admin.cancel_request(job.seq)
                    self._finish(job, JOB_ERROR, error='timeout')
            open_jobs = [j for j in open_jobs if not j.is_final]
            # Antworten kommen in Request-Reihenfolge: der älteste gesendete Auftrag empfängt
            waiting = [j for j in open_jobs if j.state in (JOB_SENT, JOB_RECEIVING)]
            if waiting:
                job = waiting[0]
                if receiving:
                    job.state    = JOB_RECEIVING
                    job.rx_total = 7 + int(npm[1])
                    job.rx_bytes = min(rxp.rest_buffer_len, job.rx_total)
                elif job.state == JOB_RECEIVING:
                    job.rx_bytes = job.rx_total   # Frame komplett, wird verarbeitet

    # ======================================================================
    # Cache
    # ======================================================================
    def cached(self, key):
        """ -> {'ts', 'value', 'wire_bytes'} oder None """
        with self._lock:
            entry = self._cache.get(key)
            return dict(entry) if entry else None

    def update_cache(self, key, value):
        """ Gecachten Wert lokal nachziehen (z.B. nach erfolgreichem SET), Alter/Größe bleiben """
        with self._lock:
            if key in self._cache:
                self._cache[key]['value'] = value

    def drop_cache(self, key=None):
        with self._lock:
            if key is None:
                self._cache.clear()
            else:
                self._cache.pop(key, None)

    # ======================================================================
    # Linkrate / Kosten
    # ======================================================================
    def _conn_bytes(self):
        conn = self._prp_root.connection
        try:
            return int(conn.tx_byte_count) + int(conn.rx_byte_count)
        except (AttributeError, TypeError, ValueError):
            return None

    def _is_link_busy(self):
        prp = self._prp_root
        conn = prp.connection
        try:
            l2_busy = not bool(conn.is_tx_buff_empty)
        except (AttributeError, TypeError):
            l2_busy = False
        return bool(prp.is_tx_buffer() or l2_busy or prp.prp_rx_processor.next_pack_meta)

    def _update_rate(self):
        """ Nutzrate nur messen, solange auf dem Link tatsächlich Daten anstehen """
        total = self._conn_bytes()
        if total is None:
            return
        now = time.time()
        busy = self._is_link_busy()
        if self._rate_sample is None or not busy:
            self._rate_sample = (now, total)
            return
        t0, b0 = self._rate_sample
        dt = now - t0
        if dt < 5.0:
            return
        rate = (total - b0) / dt
        self._rate_sample = (now, total)
        if rate <= 0:
            return
        if not self._rate_bps:
            self._rate_bps = rate
        else:
            self._rate_bps = (1 - RATE_EWMA) * self._rate_bps + RATE_EWMA * rate

    def link_rate(self):
        """ -> (Byte/s, gemessen: bool) """
        if self._rate_bps:
            return max(RATE_MIN_BPS, self._rate_bps), True
        conn = self._prp_root.connection
        try:
            baud = int(conn._port_cfg.get('parm_baud', 1200))
        except (AttributeError, TypeError, ValueError):
            baud = 1200
        return max(RATE_MIN_BPS, baud * RATE_FALLBACK_FACTOR / 8), False

    def seconds_for(self, nbytes: int):
        rate, _ = self.link_rate()
        return float(nbytes) / rate if nbytes else 0.0

    def job_eta(self, job: AdminJob):
        """ Restzeit eines Auftrags in s, None wenn unbekannt """
        if job.is_final:
            return 0.0
        if job.state == JOB_RECEIVING and job.rx_total:
            return self.seconds_for(job.rx_total - job.rx_bytes)
        if job.cache_key is not None:
            entry = self.cached(job.cache_key)
            if entry and entry.get('wire_bytes'):
                return self.seconds_for(entry['wire_bytes'])
        return None

    def tx_stats(self):
        return self._prp_root.get_tx_stats()

    # ======================================================================
    # Payload-Format (Phase 3 ändert nur diese beiden Funktionen)
    # ======================================================================
    @staticmethod
    def _encode_args(args: dict) -> bytes:
        return json.dumps(args or {}, separators=(',', ':')).encode('utf-8')

    @staticmethod
    def _decode_payload(data: bytes):
        try:
            result = json.loads(bytes(data).decode('utf-8')) if data else {}
        except (UnicodeDecodeError, json.JSONDecodeError):
            return None
        return result if isinstance(result, dict) else None


def get_admin_client(prp_root):
    """ Ein Client pro PRP-Verbindung (lebt so lange wie die Verbindung, Cache inklusive) """
    client = getattr(prp_root, '_prp_admin_client', None)
    if client is None:
        client = PRPAdminClient(prp_root)
        prp_root._prp_admin_client = client
    return client
