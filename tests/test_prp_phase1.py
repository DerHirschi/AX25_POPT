"""
PRP-Admin Phase 1 (Fixes ohne Protokolländerung), siehe ROADMAP_PRP_ADMIN.md:
B1 TX-Buffer, B2 Abort-Suche, B3 Monitor-Metadaten, B4 verzögerte Systemaktionen,
B7 Sub-OP-Dispatch, B10 TX-Meta, S1 RUN_COMMAND, S4 CLEAR_LOGS.
"""
import json
import logging
import os
from types import SimpleNamespace
from unittest.mock import Mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.

from fnc.crc_fnc import crc16_ccitt
from prp.prp_const import (PRP_FLAG, PRP_ABORT_FRAME, PRP_OPT_ESC_CLI, PRP_OPT_PRP_BATCH,
                           PRP_OPT_PRP_ADMIN, PRP_OPT_21)
from prp.prp_dec_fnc import pack_6bit_int_and_bool, decode_prp_metadata
from prp.prp_tx_buffer import PrpTxBuffer
from prp.prp_rx_processor import PRP_RX_Processor
from prp.prp_protocol_handler import PRPProtocolHandler
from prp.prp_admin.prpAdmin_handler import PRPAdminHandler, ADMIN_SUB_OP
from prp.prp_admin.prp_admin_modules import prpAdminMod_log
from prp.prp_admin.prp_admin_modules.prpAdminMod_system import AdminSystemModule


# ======================================================================
# Helper
# ======================================================================
def make_frame(opt_id: int, payload: bytes, tx=True) -> bytes:
    """ PRP-Frame wie encode_frame (ohne Kompression), Payload darf kein 8D/8F enthalten """
    body = bytearray(pack_6bit_int_and_bool(opt_id, flag1=tx, flag2=False))
    body += len(payload).to_bytes(2, 'little')
    body += payload
    return bytes(PRP_FLAG + body + crc16_ccitt(body))


def test_abort_frame_constant_matches_encoder():
    assert make_frame(PRP_OPT_21, b'', tx=False) == PRP_ABORT_FRAME


# ======================================================================
# B1 TX-Buffer
# ======================================================================
def test_b1_cli_esc_in_prio_queue_is_found_and_deleted():
    buf = PrpTxBuffer()
    buf.write_to_buffer((PRP_OPT_ESC_CLI, b'A' * 10), prio=True)
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, b'B' * 10), prio=True)
    buf.write_to_buffer((3, b'C' * 10))          # Remote-Monitor Port 3

    assert buf.is_prp_opt_id_in_tx_buff(PRP_OPT_ESC_CLI)
    buf.del_tx_buff(PRP_OPT_ESC_CLI)
    assert not buf.is_prp_opt_id_in_tx_buff(PRP_OPT_ESC_CLI)
    # Andere Frames bleiben
    assert buf.is_prp_opt_id_in_tx_buff(PRP_OPT_PRP_ADMIN)
    assert buf.is_prp_opt_id_in_tx_buff(3)


def test_b1_not_in_buffer_returns_false():
    buf = PrpTxBuffer()
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, b'B' * 10), prio=True)
    assert buf.is_prp_opt_id_in_tx_buff(PRP_OPT_ESC_CLI) is False


def test_b1_rest_buffer_of_aborted_opt_is_cleared():
    buf = PrpTxBuffer()
    buf.write_to_buffer((PRP_OPT_ESC_CLI, b'X' * 100), prio=True)
    first = buf.get_payload_fm_tx_buffer(40)
    assert len(first) == 40
    assert buf.is_prp_opt_id_in_tx_buff(PRP_OPT_ESC_CLI)   # nur noch im Rest-Buffer
    buf.del_tx_buff(PRP_OPT_ESC_CLI)
    assert not buf.is_tx_buffer
    assert buf.get_payload_fm_tx_buffer(40) == bytearray()


def test_b1_rest_buffer_of_other_opt_is_kept():
    buf = PrpTxBuffer()
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, b'X' * 100), prio=True)
    buf.get_payload_fm_tx_buffer(40)
    buf.del_tx_buff(PRP_OPT_ESC_CLI)
    assert buf.is_prp_opt_id_in_tx_buff(PRP_OPT_PRP_ADMIN)
    assert len(buf.get_payload_fm_tx_buffer(100)) == 60


def test_b1_remote_monitor_delete_keeps_ctrl_frames():
    buf = PrpTxBuffer()
    buf.write_to_buffer((PRP_OPT_PRP_BATCH, b'M' * 100))
    buf.write_to_buffer((5, b'm' * 10))
    buf.write_to_buffer((PRP_OPT_PRP_ADMIN, b'A' * 10), prio=True)
    buf.get_payload_fm_tx_buffer(20)                    # Admin raus, Batch angefangen
    buf.del_tx_buff(PRP_OPT_PRP_BATCH)
    assert not buf.is_prp_opt_id_in_tx_buff(PRP_OPT_PRP_BATCH)
    assert not buf.is_prp_opt_id_in_tx_buff(5)
    assert not buf.is_tx_buffer


def test_b1_disco_clears_everything():
    buf = PrpTxBuffer()
    buf.write_to_buffer((PRP_OPT_ESC_CLI, b'A' * 100), prio=True)
    buf.write_to_buffer((PRP_OPT_PRP_BATCH, b'M' * 10))
    buf.get_payload_fm_tx_buffer(20)
    buf.del_tx_buff(None)
    assert not buf.is_tx_buffer


# ======================================================================
# B2 RX-Processor / Abort
# ======================================================================
class _RxRoot:
    def __init__(self):
        self.frames = []
        self.prp_cli_esc = Mock()

    def prp_rx_process(self, frame):
        self.frames.append(bytes(frame))
        return b''


def test_b2_complete_frame_before_abort_is_kept():
    root = _RxRoot()
    rxp = PRP_RX_Processor(root)
    f1 = make_frame(PRP_OPT_PRP_ADMIN, b'hello')
    f2_partial = make_frame(PRP_OPT_ESC_CLI, b'0123456789')[:9]
    rxp.process(f1 + f2_partial + PRP_ABORT_FRAME)
    assert root.frames == [f1]                      # f1 nicht verworfen
    assert rxp.rest_buffer_len == 0                 # Teil-Frame verworfen


def test_b2_abort_mid_frame_discards_only_partial_and_continues():
    root = _RxRoot()
    rxp = PRP_RX_Processor(root)
    partial = make_frame(PRP_OPT_ESC_CLI, b'0123456789')[:8]
    f3 = make_frame(PRP_OPT_PRP_ADMIN, b'after')
    rest = rxp.process(partial + PRP_ABORT_FRAME + f3 + b'txt')
    assert root.frames == [f3]
    assert rest == b'txt'


def test_b2_split_frame_over_chunks_with_abort_in_second_chunk():
    root = _RxRoot()
    rxp = PRP_RX_Processor(root)
    frame = make_frame(PRP_OPT_ESC_CLI, b'A' * 50)
    rxp.process(frame[:20])
    assert root.frames == [] and rxp.rest_buffer_len == 20
    rxp.process(frame[20:30] + PRP_ABORT_FRAME)
    assert root.frames == [] and rxp.rest_buffer_len == 0


def test_b2_multiple_frames_and_plain_text_in_one_chunk():
    root = _RxRoot()
    rxp = PRP_RX_Processor(root)
    f1 = make_frame(1, b'one')
    f2 = make_frame(2, b'two')
    rest = rxp.process(b'ab' + f1 + b'cd' + f2 + b'ef')
    assert root.frames == [f1, f2]
    assert rest == b'abcdef'


def test_b2_frame_split_in_header():
    root = _RxRoot()
    rxp = PRP_RX_Processor(root)
    f1 = make_frame(PRP_OPT_PRP_ADMIN, b'payload')
    rxp.process(f1[:1])            # nur 8D
    rxp.process(f1[1:4])           # Header unvollständig
    rxp.process(f1[4:])
    assert root.frames == [f1]


# ======================================================================
# B3 Monitor-Metadaten
# ======================================================================
def test_b3_second_frame_header_is_decoded_at_its_offset():
    f1 = make_frame(PRP_OPT_PRP_ADMIN, b'abc')
    f2 = make_frame(5, b'0123456789', tx=False)
    frames, rest = decode_prp_metadata(b'xy' + f1 + f2)
    assert [f['opt_id'] for f in frames] == [PRP_OPT_PRP_ADMIN, 5]
    assert frames[1]['payload_len'] == 10
    assert frames[1]['tx'] is False
    assert rest == b'xy'


# ======================================================================
# B10 TX-Meta nur für CLI-ESC / Admin
# ======================================================================
def _protocol_handler():
    rxp = PRP_RX_Processor(_RxRoot())
    root = SimpleNamespace(prp_rx_processor=rxp, prp_state_manager=Mock(), prp_tx_buffer=Mock(),
                           prp_handshake=Mock(), prp_auth=Mock(), prp_cli_esc=Mock(),
                           prp_admin=Mock(), prp_transport=Mock())
    return PRPProtocolHandler(root), rxp


def test_b10_monitor_frame_does_not_touch_tx_meta():
    proto, rxp = _protocol_handler()
    proto.encode_frame(PRP_OPT_ESC_CLI, True, b'hello ' * 20)
    meta = rxp.last_pack_meta
    assert meta is not None
    proto.encode_frame(3, True, b'monitor data ' * 20)
    assert rxp.last_pack_meta == meta
    proto.encode_frame(PRP_OPT_PRP_BATCH, True, b'batch data ' * 30)
    assert rxp.last_pack_meta == meta
    proto.encode_frame(PRP_OPT_PRP_ADMIN, False, b'admin resp ' * 30)
    assert rxp.last_pack_meta != meta


# ======================================================================
# Admin-Handler (B4, B7, S1, S4)
# ======================================================================
class _FakeConn:
    """ Wie ax25Connection: is_tx_buff_empty ist eine Property """
    def __init__(self):
        self.l2_empty = True

    @property
    def is_tx_buff_empty(self):
        return self.l2_empty


class _FakeCore:
    """ CORE>PRP-7: the restart goes through core.request_restart (records the calls) """
    def __init__(self, result=True):
        self.restarts = []
        self.result = result
        self.can_restart = True

    def request_restart(self, by='', call=''):
        self.restarts.append((by, call))
        return self.result


class _AdminRoot:
    def __init__(self, admin_ok=True):
        self.to_call_str = 'MD2SAW'
        self.uid = 'TEST-UID'
        self.sent = []                          # (tx_flag, data)
        self.tx_busy = False
        self.prp_rights = Mock()
        self.prp_rights.is_function_allowed = Mock(return_value=admin_ok)
        self.connection = _FakeConn()
        self.port_handler = _FakeCore()

    def prp_tx_reliable(self, opt_id, tx_flag, data, prio=False, pac_size=None):
        assert opt_id == PRP_OPT_PRP_ADMIN
        self.sent.append((tx_flag, bytes(data)))
        return True

    def is_tx_buffer(self):
        return self.tx_busy


def _admin(logged_in=True):
    root = _AdminRoot()
    # N41: Restart/Reboot/Shutdown/RUN_COMMAND nur nach Login
    root.prp_state_manager = SimpleNamespace(get_own=lambda k: logged_in if k == 'login_ok' else None)
    root.prp_auth = SimpleNamespace(login_valid=lambda: logged_in)     # P5/P6: the admin asks the auth handler
    return PRPAdminHandler(root), root


def _last_response(root):
    tx_flag, data = root.sent[-1]
    assert tx_flag is False
    flag, seq, payload = data[0], data[1], data[2:]
    return {'nack': bool(flag & 0x40), 'sub_op_id': flag & 0x1F, 'seq': seq,
            'json': json.loads(payload) if payload else None}


def test_b7_op_defaults_to_sub_op(tmp_path, monkeypatch):
    monkeypatch.setattr(prpAdminMod_log, 'CFG_logging_path', str(tmp_path))
    (tmp_path / 'bbs_old.log').write_text('x')
    admin, root = _admin()
    # CLEAR_LOGS ohne 'op' -> clear (früher: GET)
    admin.execute_sub_op('u', ADMIN_SUB_OP['CLEAR_LOGS'], b'{"log":"bbs"}', request_seq=4)
    resp = _last_response(root)
    assert resp['sub_op_id'] == ADMIN_SUB_OP['CLEAR_LOGS'] and resp['seq'] == 4
    assert resp['json']['deleted'] == 1
    assert not (tmp_path / 'bbs_old.log').exists()


def test_b7_conflicting_op_is_rejected(tmp_path, monkeypatch):
    monkeypatch.setattr(prpAdminMod_log, 'CFG_logging_path', str(tmp_path))
    (tmp_path / 'bbs_old.log').write_text('x')
    admin, root = _admin()
    admin.execute_sub_op('u', ADMIN_SUB_OP['GET_LOGS'], b'{"op":"clear","log":"bbs"}')
    resp = _last_response(root)
    assert resp['json']['status'] == 'error'
    assert (tmp_path / 'bbs_old.log').exists()


def test_b7_module_nack_uses_requested_sub_op():
    admin, root = _admin()
    # 1. Recht-Check im Handler ok, 2. im Modul verweigert -> Modul-NACK
    root.prp_rights.is_function_allowed = Mock(side_effect=[True, False])
    admin.execute_sub_op('u', ADMIN_SUB_OP['PING'], b'{}', request_seq=9)
    assert len(root.sent) == 1                      # nur NACK, keine zusätzliche Leer-Antwort
    resp = _last_response(root)
    assert resp['nack'] and resp['sub_op_id'] == ADMIN_SUB_OP['PING'] and resp['seq'] == 9


def test_b7_non_json_payload_nacks():
    admin, root = _admin()
    admin.execute_sub_op('u', ADMIN_SUB_OP['PING'], b'\xff\x00garbage', request_seq=1)
    resp = _last_response(root)
    assert resp['nack'] and resp['sub_op_id'] == ADMIN_SUB_OP['PING']


def test_b4_restart_runs_only_after_tx_done(monkeypatch):
    calls = []
    monkeypatch.setattr(AdminSystemModule, '_do_restart', staticmethod(lambda core, call: calls.append('restart')))
    admin, root = _admin()
    root.tx_busy = True
    admin.execute_sub_op('u', ADMIN_SUB_OP['RESTART_POPT'], b'{}')
    resp = _last_response(root)
    assert resp['json'] == {"status": "ok", "action": "restart"}
    admin.task()
    assert calls == []                              # Antwort noch nicht raus
    root.tx_busy = False
    root.connection.l2_empty = False
    admin.task()
    assert calls == []                              # L2 noch unbestätigt
    root.connection.l2_empty = True
    admin.task()
    assert calls == ['restart']
    admin.task()
    assert calls == ['restart']                     # nur einmal


def test_b4_deferred_action_timeout(monkeypatch):
    calls = []
    admin, root = _admin()
    root.tx_busy = True
    admin.schedule_after_tx('X', lambda: calls.append(1), timeout=-1)
    admin.task()
    assert calls == [1]


def test_s1_run_command_disabled_by_default():
    from cfg.default_config import getNew_PRP_cfg
    cfg = getNew_PRP_cfg()
    assert cfg['admin_run_cmd'] is False
    admin, root = _admin()
    admin.execute_sub_op('u', ADMIN_SUB_OP['RUN_COMMAND'], b'{"cmd":"echo hi"}')
    resp = _last_response(root)
    assert resp['json']['status'] == 'error'


def test_s1_run_command_whitelist(monkeypatch):
    monkeypatch.setattr(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (True, ['echo'])))
    args, reason = AdminSystemModule.check_run_command('ls -la')
    assert args is None and 'whitelist' in reason
    args, reason = AdminSystemModule.check_run_command('echo hi; rm -rf /')
    assert args == ['echo', 'hi;', 'rm', '-rf', '/']     # keine Shell: ';' ist nur ein Argument
    args, reason = AdminSystemModule.check_run_command('/bin/echo hi')
    assert args is None and 'whitelist' in reason        # N41 b: Name ohne Pfad erlaubt keinen Pfad


def test_s1_run_command_runs_async(monkeypatch):
    import threading
    monkeypatch.setattr(AdminSystemModule, 'run_command_policy', staticmethod(lambda: (True, ['echo'])))
    admin, root = _admin()
    admin.execute_sub_op('u', ADMIN_SUB_OP['RUN_COMMAND'], b'{"cmd":"echo hi"}', request_seq=3,
                         signed=True)                       # N41 e: nur signiert
    for t in threading.enumerate():
        if t.name == 'PRP-Admin-RunCmd':
            t.join(5)
    assert len(root.sent) == 1                      # genau eine Antwort (aus dem Thread)
    resp = _last_response(root)
    assert resp['seq'] == 3 and resp['sub_op_id'] == ADMIN_SUB_OP['RUN_COMMAND']
    assert resp['json']['output'].strip() == 'hi'


def test_s4_clear_logs_skips_open_log(tmp_path, monkeypatch):
    monkeypatch.setattr(prpAdminMod_log, 'CFG_logging_path', str(tmp_path))
    (tmp_path / 'bbs_old.log').write_text('x')
    open_path = tmp_path / 'bbs_today.log'
    lg = logging.getLogger('test_s4_open_log')
    fh = logging.FileHandler(str(open_path))
    lg.addHandler(fh)
    try:
        admin, root = _admin()
        admin.execute_sub_op('u', ADMIN_SUB_OP['CLEAR_LOGS'], b'{"log":"bbs"}')
        resp = _last_response(root)
        assert resp['json']['skipped_open'] == ['bbs_today.log']
        assert open_path.exists()
        assert not (tmp_path / 'bbs_old.log').exists()
    finally:
        lg.removeHandler(fh)
        fh.close()


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
