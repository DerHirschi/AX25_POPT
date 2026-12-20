"""
PRP Log-Stream (Phase 4, OPT 28): Kodierung, Puffer/Dedup/Verwerfen, Senden nur bei freiem Link,
Rückkopplungsschutz, State-Keys und Rechte, Ablehnung kommt beim Client als Ablehnung an.
"""
import datetime
import logging
import os
from types import SimpleNamespace

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

from fnc.lzhuf import LZHUF_Comp
from prp.prp_const import (PRP_OPT_LOG_STREAM, PRP_OPT_STATE_UPDATE, PRP_NACK, PRP_FESC_TFEND, PRP_FESC_TFESC,
                           PRP_FEND, PRP_FESC)
from prp.prp_dec_fnc import unpack_6bit_int_and_bool
from prp.prp_log_stream import (encode_entries, decode_records, PRPLogStream, LogStreamHub, META_DROPPED,
                                META_REPEAT, RING_SIZE, remote_supports_log_stream)
from prp.prp_protocol_handler import PRPProtocolHandler
from prp.prp_state_manager import PRPStateManager
from prp.prp_tx_buffer import PrpTxBuffer

T0 = datetime.datetime(2026, 12, 18, 9, 30, 5)


class _Root:
    """ Minimaler PRPremote für Log-Stream und State-Manager """

    def __init__(self, authenticated=True, allowed=True, budget=384):
        self.to_call_str = 'DL1ABC'
        self.uid = 'uid'
        self.sent = []                    # prp_tx-Aufrufe
        self.responses = []
        self._auth = authenticated
        self._allowed = allowed
        self._budget = budget
        self.free = True
        self.prp_tx_buffer = PrpTxBuffer()
        self.prp_state_manager = PRPStateManager(self)
        self.prp_auth = SimpleNamespace(is_authenticated=lambda call: self._auth)
        self.prp_rights = SimpleNamespace(is_function_allowed=lambda call, fnc: self._allowed)
        self.prp_protocol = SimpleNamespace(
            encode_frame=lambda *a, **kw: PRPProtocolHandler.encode_frame(SimpleNamespace(), *a, **kw))
        self.prp_remote_monitor = SimpleNamespace(abort=lambda: None)
        self.prp_log_stream = PRPLogStream(self, hub=LogStreamHub())

    def can_send_stream(self):
        return self.free and self.prp_tx_buffer.can_send_stream()

    def get_stream_frame_budget(self):
        return self._budget

    def prp_tx(self, opt_id, tx_flag, data, prio=False, compress=True, send_uncompressed=True):
        self.sent.append((opt_id, tx_flag, data, prio))
        return True

    def handle_response(self, opt_id, resp_ok=True):
        self.responses.append((opt_id, resp_ok))


def _frame_payload(frame: bytes) -> bytes:
    opt_id, tx, compressed = unpack_6bit_int_and_bool(frame[2:3])
    assert opt_id == PRP_OPT_LOG_STREAM and tx
    data = frame[5:-2].replace(PRP_FESC_TFEND, PRP_FEND).replace(PRP_FESC_TFESC, PRP_FESC)
    return LZHUF_Comp().decode(data) if compressed else data


def _queued_frames(root):
    return [f for opt, f in root.prp_tx_buffer._tx_buf_prp_Q.buffer_get if opt == PRP_OPT_LOG_STREAM]


def _activate(root, **states):
    cfg = dict(log_stream=True, log_level=20, log_src=0b11111, log_wait=30)
    cfg.update(states)
    for k, v in cfg.items():
        assert root.prp_state_manager.set_own(k, v)


# ======================================================================
def test_record_roundtrip_with_meta():
    entries = [
        {'meta': META_DROPPED, 'count': 7, 'ts': T0},
        {'ts': T0, 'level': 30, 'src': 1, 'text': 'BBS: Fwd mit DB0ABC fehlgeschlagen', 'repeat': 2},
        {'ts': T0, 'level': 40, 'src': 0, 'text': 'Ümlaut\x00Null', 'repeat': 0},
        {'ts': T0, 'level': 20, 'src': 2, 'text': 'nur Zähler', 'repeat': 1, 'send_text': False},
    ]
    recs = decode_records(encode_entries(entries))
    assert recs[0] == {'time': T0.replace(year=recs[0]['time'].year, month=recs[0]['time'].month,
                                          day=recs[0]['time'].day), 'meta': META_DROPPED, 'count': 7}
    assert (recs[1]['level'], recs[1]['src'], recs[1]['text']) == (30, 1, 'BBS: Fwd mit DB0ABC fehlgeschlagen')
    assert (recs[2]['meta'], recs[2]['count']) == (META_REPEAT, 2)
    assert recs[3]['text'] == 'Ümlaut Null'                 # 0x00 im Text bricht den Datensatz nicht
    assert (recs[4]['meta'], recs[4]['count']) == (META_REPEAT, 1)
    assert len(recs) == 5
    assert recs[1]['time'].strftime('%H:%M:%S') == '09:30:05'
    # Abgeschnittener Rest wird ignoriert
    assert len(decode_records(encode_entries(entries[1:2]) + b'\x12\x00')) == 2


def test_offer_filters_level_and_source_and_dedups():
    root = _Root()
    _activate(root, log_level=30, log_src=0b00011)
    ls = root.prp_log_stream
    ls.offer(T0, 20, 0, 'info zu leise')
    ls.offer(T0, 40, 2, 'Quelle nicht gewählt')
    ls.offer(T0, 30, 0, 'Warnung')
    ls.offer(T0, 30, 0, 'Warnung')
    ls.offer(T0, 30, 0, 'Warnung')
    ls.offer(T0, 40, 1, 'Fehler')
    assert ls.pending_lines == 2
    assert [e['repeat'] for e in ls._buf] == [2, 0]


def test_ring_overflow_sends_dropped_marker_first():
    root = _Root(budget=20000)
    _activate(root, log_wait=0)
    ls = root.prp_log_stream
    for i in range(RING_SIZE + 15):
        ls.offer(T0, 30, 0, f'Zeile {i}')
    assert ls.pending_lines == RING_SIZE
    ls.task()
    recs = decode_records(_frame_payload(_queued_frames(root)[0]))
    assert recs[0]['meta'] == META_DROPPED and recs[0]['count'] == 15
    assert recs[1]['text'] == 'Zeile 15'


def test_task_waits_for_timer_free_link_and_login():
    root = _Root()
    _activate(root, log_wait=30)
    ls = root.prp_log_stream
    ls.task()                                       # abonniert, Timer läuft
    ls.offer(T0, 30, 0, 'warte auf Timer')
    ls.task()
    assert not _queued_frames(root)
    ls.offer(T0, 40, 0, 'ERROR geht sofort')
    root.free = False                                # CLI wartet -> nichts senden
    ls.task()
    assert not _queued_frames(root)
    root.free = True
    ls.task()
    texts = [r['text'] for r in decode_records(_frame_payload(_queued_frames(root)[0]))]
    assert texts == ['warte auf Timer', 'ERROR geht sofort']
    assert ls.pending_lines == 0
    # Abmeldung beendet den Stream serverseitig
    root._auth = False
    ls.offer(T0, 40, 0, 'nach Logout')
    ls.task()
    assert root.prp_state_manager.get_own('log_stream') is False
    assert ls.pending_lines == 0 and not ls._subscribed


def test_frames_respect_budget_and_rest_stays_buffered():
    root = _Root(budget=160)
    _activate(root, log_wait=0)
    ls = root.prp_log_stream
    for i in range(80):
        ls.offer(T0, 30, i % 3, f'{i:03d} Verbindung DB0XYZ-{i % 16} getrennt nach Timeout {os.urandom(4).hex()}')
    ls.task()
    frames = _queued_frames(root)
    assert len(frames) == 1 and len(frames[0]) <= 160
    first = decode_records(_frame_payload(frames[0]))
    assert first and first[0]['text'].startswith('000')
    assert ls.pending_lines == 80 - len(first)
    # nächste Runde erst, wenn die Stream-Queue leer ist
    ls.task()
    assert len(_queued_frames(root)) == 1


def test_repeat_of_already_sent_line_sends_only_counter():
    root = _Root()
    _activate(root, log_wait=0)
    ls = root.prp_log_stream
    ls.offer(T0, 30, 0, 'Port 1: kein Link')
    ls.task()
    root.prp_tx_buffer.del_tx_buff(PRP_OPT_LOG_STREAM)
    ls.offer(T0, 30, 0, 'Port 1: kein Link')
    ls.offer(T0, 30, 0, 'Port 1: kein Link')
    ls.task()
    recs = decode_records(_frame_payload(_queued_frames(root)[0]))
    assert recs == [{'time': recs[0]['time'], 'meta': META_REPEAT, 'count': 2}]


def test_stop_aborts_open_frame():
    root = _Root(budget=4000)
    _activate(root, log_wait=0)
    ls = root.prp_log_stream
    for i in range(40):
        ls.offer(T0, 30, 0, f'Zeile {i} ' + 'x' * 60)
    ls.task()
    root.prp_tx_buffer.get_payload_fm_tx_buffer(32)            # Frame angefangen
    assert root.prp_tx_buffer.get_stats()['open_opt_id'] == PRP_OPT_LOG_STREAM
    ls.stop()
    assert not root.prp_tx_buffer.is_prp_opt_id_in_tx_buff(PRP_OPT_LOG_STREAM)
    assert root.sent and root.sent[-1][0] == 21                # ABORT
    assert ls.pending_lines == 0


def test_hub_feedback_protection_and_attach():
    hub = LogStreamHub()
    root = _Root()
    _activate(root, log_level=10)
    ls = root.prp_log_stream
    ls._hub = hub
    ls.start()
    assert hub in logging.getLogger().handlers
    prp_file = os.path.join(os.sep, 'x', 'prp', 'prp_tx_buffer.py')

    def rec(name, level, path, msg):
        return logging.LogRecord(name, level, path, 1, msg, None, None)
    hub.handle(rec('PoPT', logging.INFO, prp_file, 'PRP sendet'))           # Rückkopplung: ignoriert
    hub.handle(rec('PoPT', logging.WARNING, prp_file, 'PRP Warnung'))       # Warnung aus prp/: durch
    hub.handle(rec('matplotlib', logging.ERROR, '/x/y.py', 'fremd'))        # unbekannte Quelle
    hub.handle(rec('BBS', logging.INFO, '/x/bbs/bbs.py', 'Fwd ok'))
    assert [e['text'] for e in ls._buf] == ['PRP Warnung', 'Fwd ok']
    ls.stop()
    assert hub not in logging.getLogger().handlers


def test_state_keys_roundtrip_and_validation():
    sm = _Root().prp_state_manager
    upd = {'log_stream': True, 'log_level': 40, 'log_src': 0b10101, 'log_wait': 300}
    assert sm.decode_payload(sm.encode_updates(upd)) == upd
    assert not sm.set_own('log_level', 25)
    assert not sm.set_own('log_wait', 601)
    # Neue Keys hängen hinten: alte Key-IDs bleiben gleich
    assert sm._ordered_keys == ['stat_identy', 'cli_rem_mon', 'gui_rem_mon', 'rem_mon_port', 'rem_mon_incl',
                                'rem_mon_excl', 'batch_mode', 'batch_wait', 'cli_esc', 'login_ok',
                                'log_stream', 'log_level', 'log_src', 'log_wait']


def _server_rx_update(root, updates):
    root.prp_state_manager.rx_remote_state_update(root.prp_state_manager.encode_updates(updates))
    return root.sent[-1]


def test_server_refuses_log_stream_without_login_with_nack():
    root = _Root(authenticated=False)
    opt, tx, data, _prio = _server_rx_update(root, {'log_stream': True})
    assert (opt, tx, data) == (PRP_OPT_STATE_UPDATE, False, PRP_NACK)
    assert root.prp_state_manager.get_own('log_stream') is False
    # Ausschalten ist immer erlaubt
    root2 = _Root(authenticated=False)
    root2.prp_state_manager._own_states['log_stream'] = True
    _server_rx_update(root2, {'log_stream': False, 'log_level': 40})
    assert root2.prp_state_manager.get_own('log_stream') is False


def test_server_partial_accept_and_start():
    root = _Root(authenticated=True)
    started = []
    root.prp_log_stream.start = lambda: started.append(1)
    _opt, _tx, data, _ = _server_rx_update(root, {'log_stream': True, 'log_level': 40})
    assert root.prp_state_manager.decode_payload(data) == {'log_stream': True, 'log_level': 40}
    assert started == [1]


def test_client_does_not_mark_refused_keys_as_accepted():
    """ Pauschal-ACK im Protokoll-Handler darf abgelehnte Keys nicht als übernommen eintragen """
    client = _Root()
    sm = client.prp_state_manager
    sm.add_pending(PRP_OPT_STATE_UPDATE, {'log_stream': True, 'log_level': 40})
    handler = PRPProtocolHandler.__new__(PRPProtocolHandler)
    handler._prp_root = client
    handler._state_manager = sm
    handler._rx_process = SimpleNamespace(set_comp_pack_meta=lambda m: None)
    handler._handler_map = {PRP_OPT_STATE_UPDATE: handler._handle_state_update}
    # Server hat nur log_level übernommen
    body = sm.encode_updates({'log_level': 40})
    from tests.test_prp_phase2 import make_frame
    handler.decode_and_dispatch(make_frame(PRP_OPT_STATE_UPDATE, body, tx=False))
    assert sm.get_remote('log_level') == 40
    assert sm.get_remote('log_stream') is False
    assert not sm.pending_states


def test_client_rx_history():
    root = _Root()
    ls = root.prp_log_stream
    payload = encode_entries([{'ts': T0, 'level': 30, 'src': 0, 'text': f'z{i}', 'repeat': 0} for i in range(3)])
    ls.handle_rx(payload)
    seq, recs = ls.rx_since(0)
    assert seq == 3 and [r['text'] for r in recs] == ['z0', 'z1', 'z2']
    ls.handle_rx(payload[:len(payload) // 3 + 1])
    seq2, recs2 = ls.rx_since(seq)
    assert seq2 == 4 and recs2[0]['text'] == 'z0'


def test_version_gate():
    ident = lambda sw, ver: SimpleNamespace(software=sw, version=ver)
    assert remote_supports_log_stream(ident('PoPT', '2.127.15'))
    assert remote_supports_log_stream(ident('PoPT', '2.130.1'))
    assert not remote_supports_log_stream(ident('PoPT', '2.127.14'))   # ai-dev-Stand ohne Log-Stream
    assert not remote_supports_log_stream(ident('BPQ', '6.0.24'))
    assert not remote_supports_log_stream(ident('PoPT', 'dev'))
    assert not remote_supports_log_stream(None)


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
