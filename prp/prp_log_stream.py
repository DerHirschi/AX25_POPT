"""
PRP Log-Stream (OPT 28, Phase 4)

Die Gegenstation (Server) schickt ausgewählte Logzeilen als Datenstrom, wie der Remote-Monitor.
Gesteuert über State-Update (OPT 26): log_stream, log_level, log_src, log_wait.

Frame-Inhalt (vor LZHUF, ein Frame = mehrere Datensätze):
    [3 Byte BCD-Zeit HH:MM:SS][1 Byte Stufe(3 Bit) | Quelle(5 Bit)][UTF-8-Text][0x00]
Stufe 1..5 = DEBUG..CRITICAL. Stufe 0 = Meta-Datensatz, die Quelle ist dann der Meta-Typ:
    1 = Wiederholung: die vorige Zeile kam noch <Text> mal
    2 = Verworfen:    <Text> Zeilen fehlen (Puffer übergelaufen)

Bandbreite: Zeilen sammeln sich log_wait Sekunden (ERROR/CRITICAL sofort), dann ein komprimiertes Frame
höchstens so groß wie ein L2-Sendefenster, und nur, wenn weder Prio-Daten noch CLI warten
(PRPremote.can_send_stream). Ringpuffer je Sitzung; bei Überlauf lieber Lücke (Meta „verworfen“) als eine
verstopfte Frequenz. Gleiche Folgezeilen gehen als eine Zeile plus Wiederholungszähler.

Rückkopplungsschutz: Das Senden selbst erzeugt Logeinträge (PRP-Code loggt). Deshalb
    - Einträge aus prp/ unterhalb WARNING werden ignoriert,
    - ein thread-lokaler Schalter sperrt den Hub, während er selbst arbeitet oder eine Sitzung sendet,
    - der Ringpuffer begrenzt alles Übrige.

Client: empfangene Datensätze landen in einem Verlauf (Seq-Nummer), die GUI holt neue per rx_since().
"""
import collections
import datetime
import logging
import os
import re
import threading
import time
import weakref

from cfg.log_helpers import log_throttled, mask_host
from cfg.logger_config import logger
from fnc.str_fnc import version_tuple
from prp.prp_const import PRP_OPT_LOG_STREAM, PRP_OPT_21, PRP_VER_LOG_STREAM
from prp.prp_dec_fnc import pack_time_hms, unpack_time_hms_to_datetime

# Quellen: Bit i in log_src = Quelle i. (Schlüssel, Logger-Name)
LOG_SOURCES = (
    ('popt',    'PoPT'),
    ('bbs',     'BBS'),
    ('admin',   'PRP-Admin'),
    ('netrom',  'NetRomTraffic'),
    ('logbook', 'Logbook'),
)
_SRC_BY_LOGGER = {name: idx for idx, (_k, name) in enumerate(LOG_SOURCES)}
LOG_SRC_ALL = (1 << len(LOG_SOURCES)) - 1

LOG_LEVELS = (10, 20, 30, 40, 50)                  # erlaubte Werte für log_level
_LEVEL_CODE = {10: 1, 20: 2, 30: 3, 40: 4, 50: 5}
_CODE_LEVEL = {v: k for k, v in _LEVEL_CODE.items()}

META_REPEAT  = 1
META_DROPPED = 2

LOG_WAIT_RANGE = (0, 600)
RING_SIZE      = 200        # Zeilen je Sitzung, danach wird verworfen
TEXT_MAX       = 200        # Zeichen je Zeile (Sendezeit!)
RX_HISTORY     = 1000       # Client: so viele Zeilen behalten
URGENT_LEVEL   = 40         # ab ERROR nicht auf log_wait warten

_PRP_DIR = os.sep + 'prp' + os.sep

# IP addresses never go out over RF (e.g. security bans name the attacker's IP in the main log)
_IPV4_RE = re.compile(r'(?<![\w.])(?:\d{1,3}\.){3}\d{1,3}(?![\w.])')
_IPV6_RE = re.compile(r'(?<![\w:])(?:[0-9A-Fa-f]{0,4}:){2,7}[0-9A-Fa-f]{0,4}(?![\w:])')


def mask_ips(text: str) -> str:
    """ IPv4/IPv6 addresses in a log line -> host-<hash> (same mask as in the main log) """
    text = _IPV4_RE.sub(lambda m: mask_host(m.group(0)), text)
    # IPv6 only with '::' or all 8 groups, so times like 12:34:56 stay
    return _IPV6_RE.sub(lambda m: mask_host(m.group(0)) if ('::' in m.group(0) or m.group(0).count(':') == 7)
                        else m.group(0), text)


# ======================================================================
# Kodierung
# ======================================================================
def encode_record(ts: datetime.datetime, level_code: int, src: int, text: str) -> bytes:
    body = str(text).replace('\x00', ' ').encode('UTF-8', 'replace')
    return pack_time_hms(ts) + bytes([((level_code & 0x07) << 5) | (src & 0x1F)]) + body + b'\x00'


def encode_entries(entries) -> bytes:
    """ entries: dicts {ts, level, src, text, repeat} (Server-Puffer) """
    out = bytearray()
    for e in entries:
        if e.get('meta'):
            out += encode_record(e['ts'], 0, e['meta'], str(e['count']))
            continue
        if e.get('send_text', True):
            out += encode_record(e['ts'], _LEVEL_CODE.get(e['level'], 3), e['src'], e['text'])
        if e.get('repeat', 0) > 0:
            out += encode_record(e['ts'], 0, META_REPEAT, str(e['repeat']))
    return bytes(out)


def decode_records(payload: bytes) -> list:
    """ -> [{time, level, src, text} | {time, meta, count}], kaputte Reste werden übersprungen """
    res = []
    i, n = 0, len(payload)
    while i + 5 <= n:
        end = payload.find(b'\x00', i + 4)
        if end < 0:
            break
        try:
            ts = unpack_time_hms_to_datetime(payload[i:i + 3])
        except ValueError:
            ts = None
        code = payload[i + 3]
        level_code, src = code >> 5, code & 0x1F
        text = payload[i + 4:end].decode('UTF-8', 'replace')
        if level_code == 0:
            try:
                count = int(text)
            except ValueError:
                count = 0
            res.append({'time': ts, 'meta': src, 'count': count})
        else:
            res.append({'time': ts, 'level': _CODE_LEVEL.get(level_code, 30), 'src': src, 'text': text})
        i = end + 1
    return res


def remote_supports_log_stream(remote_identy) -> bool:
    """ Ältere PoPT kennen OPT 28 und die Log-States nicht (sie würden ein Update trotzdem quittieren) """
    # Jede PoPT-Kennung (PoPT, PoPTNode, PoPTBOX ...) ist dasselbe Programm - auch eine Node streamt Logs
    if remote_identy is None or not str(getattr(remote_identy, 'software', '')).startswith('PoPT'):
        return False
    try:
        return version_tuple(str(remote_identy.version)) >= version_tuple(PRP_VER_LOG_STREAM)
    except (ValueError, AttributeError):
        return False


# ======================================================================
# Hub: ein logging.Handler für alle Sitzungen
# ======================================================================
_guard = threading.local()


def _guarded():
    return getattr(_guard, 'on', False)


class _Guard:
    def __enter__(self):
        self._prev = _guarded()
        _guard.on = True

    def __exit__(self, *exc):
        _guard.on = self._prev
        return False


class LogStreamHub(logging.Handler):
    """ Hängt nur, solange es Abonnenten gibt: an Root (PoPT, BBS, PRP-Admin, Logbook) und NetRomTraffic """

    def __init__(self):
        super().__init__(level=logging.NOTSET)
        self._subs = weakref.WeakSet()
        self._lock_subs = threading.Lock()
        self._attached = False

    def _targets(self):
        return logging.getLogger(), logging.getLogger('NetRomTraffic')   # letzterer propagiert nicht

    def subscribe(self, session):
        with self._lock_subs:
            self._subs.add(session)
            if not self._attached:
                for lg in self._targets():
                    lg.addHandler(self)
                self._attached = True

    def unsubscribe(self, session):
        with self._lock_subs:
            self._subs.discard(session)
            if self._attached and not len(self._subs):
                for lg in self._targets():
                    lg.removeHandler(self)
                self._attached = False

    @property
    def subscriber_count(self):
        return len(self._subs)

    def emit(self, record):
        if _guarded():
            return
        src = _SRC_BY_LOGGER.get(record.name)
        if src is None:
            return
        if record.levelno < logging.WARNING and _PRP_DIR in (record.pathname or ''):
            return
        with _Guard():
            try:
                text = record.getMessage()
            except Exception:           # Format-Fehler fremder Aufrufer dürfen hier nichts kaputt machen
                text = str(record.msg)
            if record.exc_info and record.exc_info[1] is not None:
                text += f' [{type(record.exc_info[1]).__name__}: {record.exc_info[1]}]'
            text = mask_ips(' '.join(text.split()))[:TEXT_MAX]
            ts = datetime.datetime.fromtimestamp(record.created)
            for session in list(self._subs):
                session.offer(ts, record.levelno, src, text)


LOG_HUB = LogStreamHub()


# ======================================================================
# Sitzung (je PRPremote): Server-Puffer + Client-Empfang
# ======================================================================
class PRPLogStream:
    def __init__(self, prp_root, hub=LOG_HUB):
        self._prp_root = prp_root
        self._sm = prp_root.prp_state_manager
        self._tx_buffer = prp_root.prp_tx_buffer
        self._protocol = prp_root.prp_protocol
        self._hub = hub
        self._tx_buffer.requeue_opt_ids.add(PRP_OPT_LOG_STREAM)   # nach Preemption neu senden, nie verwerfen

        # == Server
        self._lock = threading.Lock()
        self._buf = collections.deque()
        self._dropped = 0
        self._last_sent_key = None
        self._subscribed = False
        self._closed = False         # set by close(): connection is gone, never subscribe again (F3)
        self._timer = 0.0
        self._ratio = 2.5            # geschätzte Kompression roh/komprimiert
        self.tx_frames = 0
        self.tx_lines = 0
        self.tx_bytes = 0

        # == Client
        self._rx_lock = threading.Lock()
        self._rx = collections.deque(maxlen=RX_HISTORY)
        self._rx_seq = 0
        self.rx_frames = 0
        self.rx_bytes = 0

    # ------------------------------------------------------------------
    # Server
    # ------------------------------------------------------------------
    def _own(self, key):
        return self._sm.get_own(key)

    @property
    def is_active(self):
        return bool(self._own('log_stream'))

    def offer(self, ts, levelno, src, text):
        """ Aus beliebigem Thread (Hub). Nur puffern, nie senden. """
        if levelno < (self._own('log_level') or 30):
            return
        if not (int(self._own('log_src') or 0) >> src) & 1:
            return
        key = (levelno, src, text)
        with self._lock:
            if self._buf:
                last = self._buf[-1]
                if not last.get('meta') and (last['level'], last['src'], last['text']) == key:
                    last['repeat'] += 1
                    return
            elif key == self._last_sent_key:
                # Wiederholung einer bereits gesendeten Zeile: nur den Zähler schicken
                self._buf.append({'ts': ts, 'level': levelno, 'src': src, 'text': text, 'repeat': 1,
                                  'send_text': False})
                self._last_sent_key = None
                return
            if len(self._buf) >= RING_SIZE:
                self._buf.popleft()
                self._dropped += 1
            self._buf.append({'ts': ts, 'level': levelno, 'src': src, 'text': text, 'repeat': 0,
                              'send_text': True})

    def start(self):
        if self._closed:
            return
        if not self._subscribed:
            self._hub.subscribe(self)
            self._subscribed = True
        self._timer = time.time() + self._wait()

    def stop(self):
        """ Abschalten (State aus, Logout, Disconnect): Puffer weg, angefangenes Frame abbrechen """
        if self._subscribed:
            self._hub.unsubscribe(self)
            self._subscribed = False
        with self._lock:
            self._buf.clear()
            self._dropped = 0
            self._last_sent_key = None
        open_frame = self._tx_buffer.get_stats().get('open_opt_id') == PRP_OPT_LOG_STREAM
        self._tx_buffer.del_tx_buff(PRP_OPT_LOG_STREAM)
        if open_frame:
            # Empfänger verwirft das angefangene Frame
            self._prp_root.prp_tx(opt_id=PRP_OPT_21, tx_flag=False, data=b'', prio=True)

    def close(self):
        """ Connection is gone (conn_cleanup): leave the hub, drop buffers. No OPT 21 frame - nobody to send it to.
            Idempotent. Final: start() and task() do nothing afterwards. """
        self._closed = True
        if self._subscribed:
            self._hub.unsubscribe(self)
            self._subscribed = False
        with self._lock:
            self._buf.clear()
            self._dropped = 0
            self._last_sent_key = None
        self._tx_buffer.del_tx_buff(PRP_OPT_LOG_STREAM)

    def _wait(self):
        try:
            return max(LOG_WAIT_RANGE[0], min(LOG_WAIT_RANGE[1], int(self._own('log_wait'))))
        except (TypeError, ValueError):
            return 30

    def _authorized(self):
        """ login and (P4, R43) the prp_admin right: a lower level, a block or 'remote access off' end the
        stream, too. Error -> no (B-0318). """
        call = self._prp_root.to_call_str
        try:
            return bool(self._prp_root.prp_auth.is_authenticated(call)
                        and self._prp_root.prp_rights.is_function_allowed(call, 'prp_admin'))
        except Exception as ex:     # fail-closed: the stream ends
            log_throttled(logger, logging.WARNING, ('prp_log_stream_auth', str(call)),
                          f"PRP Log-Stream: rights check failed, stream ends ({call}): {ex!r}")
            return False

    def task(self):
        """ PRP-Tasker (ax25Conn-Thread) """
        if self._closed:
            # A tasker tick after conn_cleanup must not re-attach the hub (F3)
            return
        if not self.is_active:
            if self._subscribed:
                self.stop()
            return
        if not self._authorized():
            # Abgemeldet: Stream endet hier, nicht erst beim nächsten State-Update
            self._sm.set_own('log_stream', False)
            self.stop()
            return
        if not self._subscribed:
            self.start()
        with self._lock:
            if not self._buf and not self._dropped:
                return
            urgent = any(e['level'] >= URGENT_LEVEL for e in self._buf if not e.get('meta'))
        if time.time() < self._timer and not urgent:
            return
        if not self._prp_root.can_send_stream():
            return
        with _Guard():
            self._send_frame()
        self._timer = time.time() + self._wait()

    def _send_frame(self):
        budget = self._prp_root.get_stream_frame_budget()
        with self._lock:
            entries = list(self._buf)
            dropped = self._dropped
        if not entries and not dropped:
            return False
        lead = [{'ts': datetime.datetime.now(), 'meta': META_DROPPED, 'count': dropped}] if dropped else []
        # Grob nach geschätzter Kompression vorauswählen, dann bei Bedarf halbieren
        take, raw = 0, len(encode_entries(lead))
        for e in entries:
            size = len(encode_entries([e]))
            if take and raw + size > budget * self._ratio:
                break
            take += 1
            raw += size
        frame = None
        for _try in range(4):
            data = encode_entries(lead + entries[:take])
            frame = self._protocol.encode_frame(PRP_OPT_LOG_STREAM, True, data, compress=True)
            if frame is None:
                return False
            if len(frame) <= budget or take <= 1:
                break
            take = max(1, take // 2)
        if frame is None:
            return False
        if data:
            self._ratio = 0.7 * self._ratio + 0.3 * max(1.0, len(data) / max(1, len(frame)))
        self._tx_buffer.write_to_buffer((PRP_OPT_LOG_STREAM, frame), prio=False)
        with self._lock:
            sent = entries[:take]
            sent_ids = {id(e) for e in sent}
            # nur wirklich gesendete entfernen (Überlauf kann inzwischen links etwas verworfen haben)
            while self._buf and id(self._buf[0]) in sent_ids:
                self._buf.popleft()
            self._dropped = max(0, self._dropped - dropped)
            if sent:
                last = sent[-1]
                self._last_sent_key = (last['level'], last['src'], last['text'])
        self.tx_frames += 1
        self.tx_lines += take
        self.tx_bytes += len(frame)
        return True

    @property
    def pending_lines(self):
        with self._lock:
            return len(self._buf)

    # ------------------------------------------------------------------
    # Client
    # ------------------------------------------------------------------
    def handle_rx(self, payload: bytes):
        """ RX-Thread: Datensätze in den Verlauf """
        records = decode_records(payload)
        with self._rx_lock:
            self.rx_frames += 1
            self.rx_bytes += len(payload)
            for rec in records:
                self._rx_seq += 1
                self._rx.append((self._rx_seq, rec))
        return records

    def rx_since(self, seq: int):
        """ -> (neueste Seq, [Datensätze nach seq]) für die GUI (Tk-Thread) """
        with self._rx_lock:
            if not self._rx:
                return self._rx_seq, []
            return self._rx_seq, [rec for s, rec in self._rx if s > seq]

    def rx_after(self, seq: int, limit: int):
        """ -> (newest seq, [(seq, record)] after seq, at most limit) - the facade (prp.log_lines), any thread """
        with self._rx_lock:
            return self._rx_seq, [(s, rec) for s, rec in self._rx if s > seq][:limit + 1]

    def clear_rx(self):
        with self._rx_lock:
            self._rx.clear()

    def remote_supports(self) -> bool:
        return remote_supports_log_stream(self._sm.get_remote('stat_identy'))
