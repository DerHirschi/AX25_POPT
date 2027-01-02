"""
S2 (Fern-GUI), order 3 part 4 (KOORDINATION>CORE-62, GUI>KOORDINATION-294 Q3/Q4, sketch §3.5): the QSO and the
monitor as streams with sequence numbers - not over the bus queue; the bus only says that there is something new.

    query   qso(ch_id, since)       -> {seq, entries, dropped, more}   the QSO of a channel, in exact order
    query   monitor(since)          -> {seq, entries, dropped, more}   every monitored frame
    command qso.note(ch_id, text)   a line of the window itself (an error of the connect dialog ...) into the QSO
                                    of the channel, in the same order as the core's lines
    events  qso_new(ch_id, seq), mon_new(seq)    at most one per channel/stream and core tasker round (coalesced)

QSO entry: {'dir': 'RX'|'TX'|'SYS'|'PRP_TX'|'PRP_RX', 'uid': the connection, 'gen', 'time': epoch,
           'call': the other station, 'my_call': the own station (its QSO colours), 'enc': its text encoding
           ('' = UTF-8) - A12: an ended connection's lines look as they did live -, then
           'raw': hex of the bytes (RX, TX: the window decodes them in 'enc', as before) or
           'text': str (SYS, PRP); 'restored': True for an entry of the last run (core/ui_port/history.py)}
    query   qso.history_index()     A12: [{ch_id, uid, gen, call, my_call, enc, last, dropped}] the ended QSOs
Monitor entry: {'port': id, 'tx': bool, 'raw': hex of the AX.25 frame, 'time': epoch, 'mod': 8|128,
                'axip': [host, port] or None, 'prp': the PRP monitor description (pack()ed) or None,
                'dist': {call: km} from USER_DB (mon_distances; the window gets no database),
                'pb': the PACSAT monitor line or '' (mon_pacsat; the window reads no FT config)}
decode_mon(entry) gives the window the frame conf of monitor_frame_inp() again (same codec).

Both streams switch on with their first read: until then the core leaves the buffers to the Tk window as before
(conn.rx_tx_buf_guiData, get_monitor_data); from then on the core drains them, the old path gets nothing - a window
moves to the stream as a whole. A12: a started core switches both on at its start (history.start), so the history
holds what came before any window read.
QSO: the connections with a channel (channel 0 stays with the QSO store). The ring
of a channel stays after a disconnect (the window shows the end) and goes on with the next connection (new uid).
The end of a connection ('*** Disconnected fm ...') is a SYS entry of the stream (Streams.end_line, user bug R82):
as the bus event 'sysmsg' it overtook the lines the window had not read yet; only with the stream off it is the event.
qso reaches the net since PRIO 108: below admin there only the channels of core/ui_port/net_chan.py; qso_new goes to
such a client only for those (events.Subscription._channel_ok); monitor and qso.note stay local only.
Tk-free (Python >= 3.8).
"""
import datetime
import logging
import threading
import time

from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from core.ui_port.commands import command
from core.ui_port.conn_gen import gen as conn_gen
from core.ui_port.jobs import JobFailed
from core.ui_port.dualport import SeqRing, mon_distances, mon_pacsat
from core.ui_port.queries import RESULT_MAX_BYTES, query

QSO_RING_MAX = 2000         # entries per channel
# GCV-79: one qso answer's entries at most so many bytes - room under the result limit for uid, masks and frame
QSO_ANSWER_BYTES = RESULT_MAX_BYTES * 3 // 4
MON_RING_MAX = 2000         # monitored frames
QSO_TEXT_DIRS = {'SYS': 'SYS'}
HISTORY_ADMIN_TEXT = 'ended QSOs: admin only from the net'      # A12, F2


# ------------------------------------------------------------------ plain packing of bytes and times
def pack(value, _depth: int = 0):
    """ plain data from values with bytes and datetimes: bytes -> {'__bytes__': hex}, datetime -> {'__time__':
        epoch}, tuples -> lists; anything else that is not plain: TypeError """
    if _depth > 16:
        raise TypeError('nested too deep')
    if type(value) in (type(None), bool, int, float, str):
        return value
    if isinstance(value, (bytes, bytearray)):
        return {'__bytes__': bytes(value).hex()}
    if isinstance(value, datetime.datetime):
        return {'__time__': value.timestamp()}
    if isinstance(value, dict):
        return {str(k): pack(v, _depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [pack(v, _depth + 1) for v in value]
    raise TypeError(f'not packable: {type(value).__name__}')


def unpack(value):
    if isinstance(value, dict):
        if set(value) == {'__bytes__'}:
            return bytes.fromhex(value['__bytes__'])
        if set(value) == {'__time__'}:
            return datetime.datetime.fromtimestamp(value['__time__'])
        return {k: unpack(v) for k, v in value.items()}
    if isinstance(value, list):
        return [unpack(v) for v in value]
    return value


def _epoch(value):
    if isinstance(value, datetime.datetime):
        return value.timestamp()
    return float(value) if type(value) in (int, float) else None


# ------------------------------------------------------------------ the core's streams
class Streams:
    """ held by the core (streams(core)) """

    def __init__(self):
        self._lock = threading.Lock()
        self.qso_on = False
        self.mon_on = False
        self.mon = SeqRing(MON_RING_MAX)
        self._qso = {}                  # ch_id -> SeqRing
        self._told = {}                 # ('qso', ch) / ('mon', None) -> last seq announced
        self._pump_lock = threading.Lock()   # a connection's buffer read + ring (core tasker, port threads)
        self.history = None             # A12: core/ui_port/history.History (files, pre-write texts)
        self.history_read = set()       # A12 MUSS 2: client ids of net logins with their 'history read' audit
        self.monitor_read = set()       # A12 (CORE-490): the same for 'monitor_read'

    def qso_ring(self, ch_id: int) -> SeqRing:
        with self._lock:
            ring = self._qso.get(ch_id)
            if ring is None:
                ring = self._qso[ch_id] = SeqRing(QSO_RING_MAX)
            return ring

    def qso_channels(self):
        with self._lock:
            return dict(self._qso)

    # ---- monitor: port threads (core.update_monitor), must be cheap and never raise
    def feed_monitor(self, conf: dict):
        if not self.mon_on:
            return
        try:
            axip = conf.get('axip_add')
            prp = conf.get('prp_mon')
            self.mon.extend([{
                'port': int(conf.get('port', -1)), 'tx': bool(conf.get('tx', False)),
                'raw': bytes(conf.get('ax25_raw') or b'').hex(), 'time': _epoch(conf.get('rx_time')),
                'mod': 128 if conf.get('modulo') == 128 else 8,
                'axip': [str(axip[0]), int(axip[1])] if axip and axip[0] else None,
                'prp': pack(prp) if prp is not None else None,
                'dist': mon_distances(conf), 'pb': mon_pacsat(conf),
            }])
        except Exception:
            return

    # ---- QSO: core tasker (ui_task), every round
    def pump_qso(self, core) -> int:
        if not self.qso_on:
            return 0
        n = 0
        try:
            conns = core.get_all_connections()
        except Exception:
            return 0
        now = time.time()
        for ch_id, conn in conns.items():
            n += self._pump_conn(ch_id, conn, now)
        return n

    def _pump_conn(self, ch_id, conn, now) -> int:
        """ the QSO buffer of one connection into the rings; read and ring under _pump_lock, so a line read by
        the core tasker is in the ring before end_line() of the port thread adds the end of the connection """
        buf = getattr(conn, 'rx_tx_buf_guiData', None)
        if not ch_id or buf is None or buf.is_empty:
            return 0
        n = 0
        uid = str(getattr(conn, 'uid', '') or '')
        gen = conn_gen(conn)
        who = conn_fields(conn)
        if _ch(getattr(conn, 'ch_index', 0)) != int(ch_id):
            # P151 diagnosis: the table and the connection disagree (moved between the scan and now)
            log_throttled(logger, logging.WARNING, ('qso_pump_ch', int(ch_id)),
                          f'UI streams: channel {ch_id} holds {uid}, which says channel '
                          f'{getattr(conn, "ch_index", "?")} - its lines go to the channel they were written on')
        with self._pump_lock:
            by_ch = {}
            for item in buf.buffer_read_all():
                try:
                    tag, data = item[0], item[1]
                except (TypeError, IndexError):
                    continue
                # P151: the channel the line was written on (a third field since R75); 0 or none: this channel
                written = _ch(item[2]) if len(item) > 2 else 0
                target = written or int(ch_id)
                entry = dict(who, dir=_qso_dir(tag), uid=uid, gen=gen, time=now)
                if isinstance(data, (bytes, bytearray)):
                    entry['raw'] = bytes(data).hex()
                else:
                    entry['text'] = str(data)
                by_ch.setdefault(target, []).append(entry)
            for target, entries in by_ch.items():
                if target != int(ch_id):
                    log_throttled(logger, logging.WARNING, ('qso_pump_moved', target, int(ch_id)),
                                  f'UI streams: {len(entries)} line(s) of {uid} written on channel {target}, the '
                                  f'connection is on channel {ch_id} now - kept on channel {target}')
                self.qso_ring(target).extend(entries)
                n += len(entries)
        return n

    def end_line(self, conn, ch_id: int, text: str, uid: str, gen) -> bool:
        """ the end of a connection ('*** Disconnected fm ...') into the QSO stream of its channel, behind all it
        received before: its buffer first (it left the connection table already, pump_qso no longer sees it).
        False: the stream is off, the caller tells the window by the sysmsg event as before. Never raises. """
        if self.qso_on is not True:
            return False
        try:
            ch_id = int(ch_id)
            self._pump_conn(ch_id, conn, time.time())
            with self._pump_lock:
                self.qso_ring(ch_id).extend([dict(conn_fields(conn), dir='SYS', uid=uid, gen=gen,
                                                  time=time.time(), text=str(text))])
            return True
        except Exception as ex:     # noqa: BLE001  the end of a link never fails for its QSO line
            log_throttled(logger, logging.WARNING, ('qso_end_line', type(ex).__name__),
                          f'UI streams: end line of {uid} not in the QSO stream: {ex!r}')
            return False

    def announce(self, events):
        """ core tasker: qso_new / mon_new for what is new since the last round """
        if events is None:
            return
        for ch_id, ring in self.qso_channels().items():
            seq = ring.seq
            if seq != self._told.get(('qso', ch_id)):
                self._told[('qso', ch_id)] = seq
                events.publish('qso_new', ch_id=ch_id, seq=seq)
        seq = self.mon.seq
        if self.mon_on and seq != self._told.get(('mon', None)):
            self._told[('mon', None)] = seq
            events.publish('mon_new', seq=seq)


def conn_fields(conn) -> dict:
    """ A12 (KOORDINATION>CORE-267 Auflage 1, GUI>CORE-48): the other station, the own one and its text encoding,
    with every entry - the window colours and decodes an ended connection's lines as it did live """
    try:
        from fnc.conn_charset import conn_encoding
        enc = conn_encoding(conn)       # R83-1 B6: the hand choice first
        return {'call': str(getattr(conn, 'to_call_str', '') or '')[:200],
                'my_call': str(getattr(conn, 'my_call_str', '') or '')[:200], 'enc': str(enc)[:200]}
    except Exception:       # noqa: BLE001  a half connection: the window takes its defaults
        return {'call': '', 'my_call': '', 'enc': ''}


def _ch(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def _qso_dir(tag) -> str:
    if tag in ('RX', 'TX', 'SYS'):
        return tag
    try:
        from cfg.constant import TAG_QSO_PRP_STATUS_TX, TAG_QSO_PRP_STATUS_RX
    except ImportError:
        return str(tag)
    if tag == TAG_QSO_PRP_STATUS_TX:
        return 'PRP_TX'
    if tag == TAG_QSO_PRP_STATUS_RX:
        return 'PRP_RX'
    return str(tag)


_streams_lock = threading.Lock()


def streams(core) -> Streams:
    """ the core's streams (made at the first use) """
    got = getattr(core, 'ui_streams', None)
    if got is None:
        with _streams_lock:
            got = getattr(core, 'ui_streams', None)
            if got is None:
                got = Streams()
                core.ui_streams = got
    return got


def ui_round(core):
    """ PoPTCore.ui_task: drain the QSO buffers into the rings and announce what is new """
    st = getattr(core, 'ui_streams', None)
    if st is None:
        return
    st.pump_qso(core)
    st.announce(getattr(core, 'ui_events', None))


def decode_mon(entry) -> dict:
    """ window side: a monitor entry -> the frame conf of monitor_frame_inp() ({} if not decodable) """
    from core.ui_port.dualport import decode_side
    conf = decode_side(entry)
    if not conf:
        return {}
    conf['tx'] = bool(entry.get('tx', False))
    conf['port'] = int(entry.get('port', -1))
    axip = _axip_of(entry.get('axip'))
    if axip is not None:
        conf['axip_add'] = axip
    if entry.get('prp') is not None:
        conf['prp_mon'] = unpack(entry['prp'])
    return conf


def _axip_of(value):
    """ PRIO 137: [host, port] -> (host, port); None for anything else - a network client below the reveal gets the
    address redacted ('***', leaks.redact_result): the frame is shown without it """
    if not isinstance(value, (list, tuple)) or len(value) != 2 or not isinstance(value[0], str) or not value[0]:
        return None
    port = value[1]
    if isinstance(port, bool) or not isinstance(port, int):
        return None
    return value[0], port


def decode_qso(entry, encoding: str = 'UTF-8') -> str:
    """ window side: the text of a QSO entry (RX/TX decoded like the window did: errors ignored) """
    if 'raw' in entry:
        return bytes.fromhex(entry['raw']).decode(encoding or 'UTF-8', 'ignore')
    return str(entry.get('text', ''))


# ------------------------------------------------------------------ the facade
@query('qso', role='operator', args={'ch_id': int, 'since': (int, 0)}, local_only=False, with_client=True)
def _qso(core, client, ch_id, since):
    """ the QSO of a channel after 'since' (the first read switches the QSO stream on). PRIO 108: from the net below
    admin only a channel of net_chan.net_chan_refusal, and of it only the entries of the connection there now (its
    uid): nothing of an earlier or a later connection on the same channel """
    from core.ui_port import net_chan
    rec = net_chan.client_rec(core, client)
    conn = None
    if net_chan.net_below_admin(rec):
        conn = core.get_all_connections().get(ch_id)
        if net_chan.net_chan_refusal(core, rec, conn, ch_id):
            raise JobFailed(net_chan.NOT_READABLE)
    st = streams(core)
    if not st.qso_on:
        st.qso_on = True
        st.pump_qso(core)
    got = st.qso_ring(ch_id).read(since, max_bytes=QSO_ANSWER_BYTES)
    now = conn if conn is not None else core.get_all_connections().get(ch_id)
    # G2 (GUI>CORE-27): the connection there now - a new uid means a new QSO, the window starts again
    got = dict(got, uid=str(getattr(now, 'uid', '') or '') if now is not None else '',
               gen=conn_gen(now))       # P151: a reconnect of the same pair has the same uid, a new gen
    if conn is not None:
        uid, gen = str(getattr(conn, 'uid', '') or ''), conn_gen(conn)
        got = dict(got, dropped=0,     # how much of other connections there was: not said either
                   entries=[e for e in got.get('entries', ()) if uid and e.get('uid') == uid
                            and e.get('gen', gen) == gen])
    elif rec is not None and rec.origin != 'local':
        live = (got['uid'], got['gen']) if now is not None else None
        ended = [e for e in got.get('entries', ()) if e.get('uid') and (e.get('uid', ''), e.get('gen', 0)) != live]
        if ended:
            _history_audit(st, rec, {ch_id}, len(ended))
    return _net_view(rec, got)


def _net_view(rec, got: dict) -> dict:
    """ A12 Auflage 7: an answer to a net login - host names and addresses in the text lines (SYS, PRP) masked,
    plain only for an admin on a safe transport (secret_gate.standing: TLS or loopback); the QSO bytes stay """
    if rec is None or rec.origin == 'local':
        return got
    from core.ui_port import secret_gate
    if secret_gate.standing(rec, rec.origin, rec.role) is not None:
        return got
    from core.ui_port.leaks import mask_addresses
    return dict(got, entries=[dict(e, text=mask_addresses(e['text'])) if isinstance(e.get('text'), str) else e
                              for e in got.get('entries', ())])


def _history_audit(st, rec, channels, n: int):
    """ A12 MUSS 2: one audit line 'history read' per net login (channels, count, no content), in the core """
    rid = str(getattr(rec, 'id', '') or '')
    if not rid or rid in st.history_read:
        return
    try:
        from core.security import get_security
        from cfg.log_helpers import safe_text
        get_security().audit('gui', 'history_read', by=safe_text(str(getattr(rec, 'account', '') or '?'), 12),
                             login=rid, channels=sorted(int(c) for c in channels)[:50], n=int(n))
    except Exception as ex:     # noqa: BLE001  the audit never breaks the read; the next read tries again
        log_throttled(logger, logging.WARNING, ('history_audit',), f'UI streams: history audit failed: {ex!r}')
        return
    if len(st.history_read) > 10000:
        st.history_read.clear()
    st.history_read.add(rid)        # review D4: only after the line is written


@query('qso.history_index', role='admin', local_only=False, with_client=True)
def _history_index(core, client):
    """ A12: [{ch_id, uid, gen, call, my_call, enc, last, dropped}] - every ended QSO (not the connection on
    its channel now) the core holds, also on channels without a connection; last: UTC epoch seconds of its last
    entry, dropped: entries the ring of the channel lost (per channel). From the net only admin (F2, MUSS 2) """
    from core.ui_port import net_chan
    rec = net_chan.client_rec(core, client)
    if net_chan.net_below_admin(rec):
        raise JobFailed(HISTORY_ADMIN_TEXT)
    st = streams(core)
    if not st.qso_on:
        st.qso_on = True
        st.pump_qso(core)
    conns = core.get_all_connections()
    rows, channels = [], set()
    for ch_id, ring in sorted(st.qso_channels().items()):
        if not ch_id:
            continue
        now = conns.get(ch_id)
        live = (str(getattr(now, 'uid', '') or ''), conn_gen(now)) if now is not None else None
        groups = {}
        for _seq, e in ring.pairs_since(0):
            key = (e.get('uid', ''), e.get('gen', 0))
            if key == live:
                continue
            g = groups.get(key)
            if g is None:
                g = groups[key] = {'ch_id': int(ch_id), 'uid': key[0], 'gen': key[1], 'call': '', 'my_call': '',
                                   'enc': '', 'last': None, 'dropped': 0}
            for field in ('call', 'my_call', 'enc'):
                if e.get(field):
                    g[field] = e[field]
            if isinstance(e.get('time'), (int, float)):
                g['last'] = e['time']
        if groups:
            dropped = ring.read(0, limit=0).get('dropped', 0)
            for g in groups.values():
                g['dropped'] = dropped
            rows.extend(groups.values())
            channels.add(ch_id)
    if rows and rec is not None and rec.origin != 'local':
        _history_audit(st, rec, channels, len(rows))
    return rows


@query('chan.mine', role='viewer', local_only=False, with_client=True)
def _chan_mine(core, client):
    """ G1 (PRIO 108): [ch_id, ...] the channels with a connection the calling client may use now (net_chan.mine:
    from the net below admin only those of the channel rule; computed at every call; nothing else) """
    from core.ui_port import net_chan
    return net_chan.mine(core, client)


@query('monitor', role='admin', args={'since': (int, 0)}, local_only=False, with_client=True)
def _monitor(core, since, client=''):
    """ the monitored frames after 'since' (the first read switches the monitor stream on). A12 (KOORDINATION
    CORE-271, the user's decision, N172): from the net an admin only (the decorator's role: operator and viewer refused
    before this runs), one audit line 'monitor_read' per login; addresses ('axip') '***' unless the admin is on TLS
    or loopback (the answer's redaction, secret_gate.standing) """
    st = streams(core)
    st.mon_on = True
    got = st.mon.read(since)
    if client and got.get('entries'):
        from core.ui_port import net_chan
        rec = net_chan.client_rec(core, client)
        if rec is not None and rec.origin != 'local':
            _monitor_audit(st, rec, len(got['entries']))
    return got


def _monitor_audit(st, rec, n: int):
    """ A12: one audit line 'monitor_read' per net login (the count of the first read, no content) """
    rid = str(getattr(rec, 'id', '') or '')
    said = st.monitor_read
    if not rid or rid in said:
        return
    try:
        from core.security import get_security
        from cfg.log_helpers import safe_text
        get_security().audit('gui', 'monitor_read', by=safe_text(str(getattr(rec, 'account', '') or '?'), 12),
                             login=rid, n=int(n))
    except Exception as ex:     # noqa: BLE001  the audit never breaks the read; the next read tries again
        log_throttled(logger, logging.WARNING, ('monitor_audit',), f'UI streams: monitor audit failed: {ex!r}')
        return
    if len(said) > 10000:
        said.clear()
    said.add(rid)


@command('qso.note', role='operator', local_only=True, args={'ch_id': int, 'text': str})
def _qso_note(core, ch_id, text):
    """ a line of the window itself into the QSO of a channel (in order with the core's lines) """
    if not text or len(text) > 4096:
        raise ValueError('text: 1-4096 characters')
    st = streams(core)
    st.pump_qso(core)                   # what the connection wrote before comes first
    st.qso_ring(ch_id).extend([{'dir': 'SYS', 'uid': '', 'gen': 0, 'call': '', 'my_call': '', 'enc': '',
                                'time': time.time(), 'text': text}])
