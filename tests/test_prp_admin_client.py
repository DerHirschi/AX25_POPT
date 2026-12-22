"""
Phase 5: Admin-Client (Aufträge, Cache, Linkrate), Dateibrowser (FILE_DOWNLOAD op=list)
und reine Hilfsfunktionen der neuen PRP-Admin-GUI.

Client und Server laufen über zwei echte PRPAdminHandler, die direkt verbunden sind (Loopback).
"""
import json
import time
from unittest.mock import Mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_const import PRP_OPT_PRP_ADMIN
from prp.prp_admin.prpAdmin_handler import PRPAdminHandler
from prp.prp_admin import prpAdmin_client as client_mod
from prp.prp_admin.prpAdmin_client import (PRPAdminClient, get_admin_client, JOB_QUEUED, JOB_SENT,
                                           JOB_RECEIVING, JOB_DONE, JOB_ERROR, JOB_CANCELLED)
from prp.prp_admin.prp_admin_modules import prpAdminMod_files
from prp.prp_admin.prp_admin_modules.prpAdminMod_files import AdminFileModule


# ======================================================================
# Loopback
# ======================================================================
class _Conn:
    def __init__(self):
        self.tx_byte_count = 0
        self.rx_byte_count = 0
        self.is_tx_buff_empty = True
        self._port_cfg = {'parm_baud': 1200}


class _RX:
    def __init__(self):
        self.next_pack_meta = None
        self.comp_pack_meta = None
        self.rest_buffer_len = 0
        self.last_pack_meta = None


class _Root:
    def __init__(self, call, uid, admin_ok=True):
        self.to_call_str = call
        self.uid = uid
        self.is_handshake = True
        self.prp_rights = Mock()
        self.prp_rights.is_function_allowed = Mock(return_value=admin_ok)
        self.connection = _Conn()
        self.prp_rx_processor = _RX()
        self.peer = None
        self.hold = False                   # Antworten zurückhalten (simuliert langsamen Link)
        self.held = []
        self.in_tx = False
        self.prp_admin = PRPAdminHandler(self)

    def prp_tx_reliable(self, opt_id, tx_flag, data, prio=False, pac_size=None):
        assert opt_id == PRP_OPT_PRP_ADMIN
        if self.hold:
            self.held.append((tx_flag, bytes(data)))
            return True
        self.peer.deliver(tx_flag, bytes(data))
        return True

    def deliver(self, tx_flag, data):
        # Wie PRPProtocolHandler: comp_pack_meta vor der Verarbeitung setzen (opt, prp_len, payload_len)
        self.prp_rx_processor.comp_pack_meta = (PRP_OPT_PRP_ADMIN, len(data), len(data))
        self.prp_admin.handle_admin_frame(data, is_tx=tx_flag)

    def release(self):
        held, self.held = self.held, []
        for tx_flag, data in held:
            self.peer.deliver(tx_flag, data)

    def is_tx_buffer(self):
        return False

    def is_prp_opt_id_in_tx_buff(self, opt):
        return self.in_tx

    def get_tx_stats(self):
        return {'prio_bytes': 0, 'stream_bytes': 0, 'open_rest': 0, 'raw_cli_bytes': 0}


def _pair(server_admin_ok=True):
    cl = _Root('MD2SAW', 'UID-C')
    sv = _Root('MD2BBS', 'UID-S', admin_ok=server_admin_ok)
    cl.peer, sv.peer = sv, cl
    return PRPAdminClient(cl), cl, sv


# ======================================================================
# Aufträge
# ======================================================================
def test_request_ping_roundtrip_runs_on_done_in_poll():
    client, cl, sv = _pair()
    done = []
    job = client.request('PING', {'ts': 1.0}, label='ping', on_done=done.append)
    # Antwort kam synchron (Loopback) - on_done erst in poll() (Tk-Thread)
    assert job.state == JOB_DONE and done == []
    finished = client.poll()
    assert finished == [job] and done == [job]
    assert job.ok and job.result['ts_client'] == 1.0
    assert client.admin_ok is True
    assert job.rx_total > 0


def test_request_cache_stores_value_and_wire_bytes():
    client, cl, sv = _pair()
    client.request('PING', {}, cache_key=('ping',))
    entry = client.cached(('ping',))
    assert entry['value']['status'] == 'ok'
    assert entry['wire_bytes'] > 0 and entry['ts'] <= time.time()
    client.update_cache(('ping',), {'status': 'ok', 'x': 1})
    assert client.cached(('ping',))['value']['x'] == 1
    client.drop_cache(('ping',))
    assert client.cached(('ping',)) is None


def test_nack_marks_job_and_admin_right():
    client, cl, sv = _pair(server_admin_ok=False)
    job = client.request('SYS_INFO', {})
    assert job.state == JOB_ERROR and job.nack
    assert client.admin_ok is False
    assert client.cached(('x',)) is None


def test_no_handshake_fails_without_sending():
    client, cl, sv = _pair()
    cl.is_handshake = False
    cl.hold = True
    job = client.request('PING', {})
    assert job.state == JOB_ERROR and cl.held == []


def test_unknown_request_is_error():
    client, cl, sv = _pair()
    job = client.request('NO_SUCH_OP', {})
    assert job.state == JOB_ERROR


def test_job_states_queued_sent_receiving_done():
    client, cl, sv = _pair()
    cl.hold = True
    cl.in_tx = True                         # Request liegt noch im TX-Puffer
    job = client.request('PING', {})
    client.poll()
    assert job.state == JOB_QUEUED
    cl.in_tx = False                        # raus
    client.poll()
    assert job.state == JOB_SENT
    cl.prp_rx_processor.next_pack_meta = (PRP_OPT_PRP_ADMIN, 93)   # Antwort-Frame kommt an
    cl.prp_rx_processor.rest_buffer_len = 40
    client.poll()
    assert job.state == JOB_RECEIVING and job.rx_total == 100 and job.rx_bytes == 40
    assert client.job_eta(job) > 0
    cl.prp_rx_processor.next_pack_meta = None
    cl.release()                            # Request erreicht den Server, Antwort kommt zurück
    client.poll()
    assert job.state == JOB_DONE


def test_cancel_drops_late_response():
    client, cl, sv = _pair()
    cl.hold = True
    done = []
    job = client.request('PING', {}, on_done=done.append)
    assert client.cancel(job.id)
    assert job.state == JOB_CANCELLED
    cl.release()                            # Antwort kommt trotzdem
    client.poll()
    assert job.state == JOB_CANCELLED and job.result is None
    assert done == [job]                    # on_done erfährt vom Abbruch
    assert not client.cancel(job.id)


def test_timeout_finishes_job(monkeypatch):
    client, cl, sv = _pair()
    cl.hold = True
    job = client.request('PING', {})
    client.poll()
    assert job.state == JOB_SENT
    # R4: kleiner Request -> kurzes Timeout (Grundzeit + erwartete Sendezeit), nicht pauschal 1 h
    assert client_mod.TIMEOUT_BASE <= job.timeout < client_mod.ADMIN_PENDING_TIMEOUT
    job.activity -= job.timeout + 1
    client.poll()
    assert job.state == JOB_ERROR and job.error == 'timeout'


def test_history_is_bounded():
    client, cl, sv = _pair()
    for _ in range(80):
        client.request('PING', {})
    client.poll()
    assert len(client.get_jobs()) <= 30
    assert not client.has_active_jobs()


def test_get_admin_client_is_per_connection():
    cl = _Root('MD2SAW', 'UID-C')
    assert get_admin_client(cl) is get_admin_client(cl)


# ======================================================================
# Linkrate
# ======================================================================
def test_link_rate_fallback_from_baud():
    client, cl, sv = _pair()
    rate, measured = client.link_rate()
    assert not measured and abs(rate - 1200 * client_mod.RATE_FALLBACK_FACTOR / 8) < 1e-9
    assert abs(client.seconds_for(225) - 225 / rate) < 1e-9


def test_link_rate_measured_only_while_busy(monkeypatch):
    client, cl, sv = _pair()
    now = [1000.0]
    monkeypatch.setattr(client_mod.time, 'time', lambda: now[0])
    client._update_rate()                  # Ruhe: nur Bezugspunkt
    cl.connection.rx_byte_count = 5000
    now[0] += 60
    client._update_rate()                  # Link ruhig -> keine Messung
    assert client.link_rate()[1] is False
    cl.prp_rx_processor.next_pack_meta = (PRP_OPT_PRP_ADMIN, 500)   # jetzt wird empfangen
    client._update_rate()
    cl.connection.rx_byte_count += 250
    now[0] += 10
    client._update_rate()
    rate, measured = client.link_rate()
    assert measured and abs(rate - 25.0) < 1e-9


# ======================================================================
# Dateibrowser: FILE_DOWNLOAD op=list
# ======================================================================
def _file_module(tmp_path, monkeypatch):
    monkeypatch.setattr(prpAdminMod_files, 'CFG_data_path', str(tmp_path) + '/')
    handler = Mock()
    handler.has_admin_access = True
    return AdminFileModule(handler)


def _list(mod, path):
    return json.loads(mod.handle(json.dumps({'op': 'list', 'path': path}).encode()))


def test_list_root_dirs_first_sorted(tmp_path, monkeypatch):
    (tmp_path / 'logs').mkdir()
    (tmp_path / 'Bbs').mkdir()
    (tmp_path / 'b.txt').write_bytes(b'12345')
    (tmp_path / 'a.txt').write_bytes(b'x')
    (tmp_path / 'A.popt').write_bytes(b'x')          # protected (pickled config): not listed
    mod = _file_module(tmp_path, monkeypatch)
    for path in ('', '.', '/', 'data', 'data/'):
        res = _list(mod, path)
        assert res['status'] == 'ok' and res['path'] == ''
        names = [(e[0], e[1]) for e in res['entries']]
        assert names == [('Bbs', 1), ('logs', 1), ('a.txt', 0), ('b.txt', 0)]
    sizes = {e[0]: e[2] for e in _list(mod, '')['entries']}
    assert sizes['b.txt'] == 5 and sizes['logs'] == 0


def test_list_subfolder_and_errors(tmp_path, monkeypatch):
    (tmp_path / 'logs').mkdir()
    (tmp_path / 'logs' / 'x.log').write_text('a')
    mod = _file_module(tmp_path, monkeypatch)
    res = _list(mod, 'data/logs')
    assert res['path'] == 'logs' and [e[0] for e in res['entries']] == ['x.log']
    assert _list(mod, '../')['status'] == 'error'
    assert _list(mod, '/etc')['status'] == 'error'
    assert _list(mod, 'nope')['status'] == 'error'
    assert _list(mod, 'logs/x.log')['status'] == 'error'       # Datei, kein Ordner


def test_list_symlink_cannot_escape(tmp_path, monkeypatch):
    data = tmp_path / 'data'
    data.mkdir()
    outside = tmp_path / 'outside'
    outside.mkdir()
    (outside / 'secret').write_text('s')
    (data / 'link').symlink_to(outside)
    mod = _file_module(data, monkeypatch)
    assert _list(mod, 'link')['status'] == 'error'
    info = json.loads(mod.handle(json.dumps({'op': 'info', 'path': 'link/secret'}).encode()))
    assert info['status'] == 'error'


def test_list_truncates(tmp_path, monkeypatch):
    monkeypatch.setattr(prpAdminMod_files, 'LIST_MAX_ENTRIES', 3)
    for i in range(5):
        (tmp_path / f'f{i}').write_text('x')
    res = _list(_file_module(tmp_path, monkeypatch), '')
    assert len(res['entries']) == 3 and res['truncated'] and res['total'] == 5


def test_list_allowed_through_handler_op_table(tmp_path, monkeypatch):
    """ B7-Normalisierung darf op=list für FILE_DOWNLOAD nicht abweisen """
    monkeypatch.setattr(prpAdminMod_files, 'CFG_data_path', str(tmp_path) + '/')
    monkeypatch.setattr(PRPAdminHandler, 'remote_logged_in', property(lambda s: True))   # P2-M1: files need login
    (tmp_path / 'f').write_text('x')
    client, cl, sv = _pair()
    job = client.request('FILE_DOWNLOAD', {'op': 'list', 'path': ''})
    assert job.ok and job.result['entries'][0][0] == 'f'


# ======================================================================
# GUI-Hilfsfunktionen (ohne Display)
# ======================================================================
def test_console_parser():
    from gui.prp.admin.tab_console import parse_console_line
    assert parse_console_line('sys_info') == ('SYS_INFO', {})
    assert parse_console_line('GET_CONFIG op=get key=gui') == ('GET_CONFIG', {'op': 'get', 'key': 'gui'})
    assert parse_console_line('GET_LOGS lines=20 log="bbs"') == ('GET_LOGS', {'lines': 20, 'log': 'bbs'})
    assert parse_console_line('GET_LOGS {"log": "bbs"}') == ('GET_LOGS', {'log': 'bbs'})
    for bad in ('', 'FOO', 'GET_LOGS lines', 'GET_LOGS [1]'):
        try:
            parse_console_line(bad)
        except ValueError:
            continue
        raise AssertionError(bad)


def test_editor_value_helpers():
    from gui.prp.admin.tab_editor import parse_value, encode_for_save, decode_typed, nested_set
    assert parse_value('42', int) == 42
    assert parse_value('1,5', float) == 1.5
    assert parse_value('a, b,,c', tuple) == ('a', 'b', 'c')
    assert parse_value('a,b', list) == ['a', 'b']
    try:
        parse_value('x', int)
        raise AssertionError
    except ValueError:
        pass
    for value in (('a', 'b'), {1, 2}, b'xy'):
        assert decode_typed(json.loads(json.dumps(encode_for_save(value)))) == value
    d = {}
    nested_set(d, ['a', 'b'], 1)
    assert d == {'a': {'b': 1}}


def test_file_browser_paths():
    from gui.prp.admin.tab_files import norm_folder, parent_path, join_path
    assert norm_folder('data/') == '' and norm_folder('/data/logs/') == 'logs' and norm_folder('logs\\x') == 'logs/x'
    assert parent_path('a/b') == 'a' and parent_path('a') == ''
    assert join_path('', 'f') == 'f' and join_path('a', 'f') == 'a/f'


def test_format_helpers():
    from gui.prp.admin.theme import fmt_duration
    assert fmt_duration(7) == '7 s' and fmt_duration(65) == '1:05' and fmt_duration(7300) == '2 h 01 min'
    assert fmt_duration(None) == '?'


def test_prp_admin_strings_complete_in_all_languages():
    import re
    import glob
    from cfg.string_tab_prp import STR_TABLE_PRP, _TR_PRPA
    used = set()
    for f in glob.glob('gui/prp/admin/*.py'):
        used.update(re.findall(r"'(prpa_[a-z0-9_]+)'", open(f, encoding='utf-8').read()))
    keys = {k for k in STR_TABLE_PRP if k.startswith('prpa_')}
    assert used <= keys
    assert set(_TR_PRPA) == keys
    for key in keys:
        texts = STR_TABLE_PRP[key]
        assert len(texts) == 11 and all(texts), key
        assert len({t.count('{}') for t in texts}) == 1, key
    for key, tr in _TR_PRPA.items():
        assert len(tr) == 9, key


def test_monitor_helpers():
    import datetime
    from gui.prp.admin.tab_monitor import calls_from_text, tree_row, COLUMNS
    assert calls_from_text(' db0abc,dl1xyz-2   oe1a ') == ['DB0ABC', 'DL1XYZ-2', 'OE1A']
    assert calls_from_text('') == []
    pack = {'tx': True, 'rx_time': datetime.datetime(2026, 12, 18, 9, 5, 7), 'port': 1,
            'from_call_str': 'DB0XYZ', 'to_call_str': 'CQ', 'via_calls_str_c_bit': [('DB0RLY', True), ('WIDE2', False)],
            'ctl_flag': 'UI', 'pid_flag': 'TEXT', 'payload': b'hallo\rwelt\n'}
    row = tree_row(pack)
    assert len(row) == len(COLUMNS)
    assert row[:6] == ['TX', '09:05:07', 1, 'DB0XYZ', 'CQ', 'DB0RLY*>WIDE2']
    assert row[8] == 11 and row[9] == 'hallo welt '
    # Fehlende Felder brechen die Liste nicht
    assert tree_row({})[0] == 'RX'


def test_monitor_tree_row_decodes_like_the_main_monitor():
    """ fnc/mon_decode fall back chain (2535dd1e): CP437/Latin-1 text readable, binary as <BIN> """
    from gui.prp.admin.tab_monitor import tree_row
    latin = 'Grüße aus Köln'.encode('latin-1')
    assert tree_row({'payload': latin})[9] == 'Grüße aus Köln'
    art = '┌──┐ ░▒▓'.encode('cp437')
    assert tree_row({'payload': art})[9] == '┌──┐ ░▒▓'
    assert tree_row({'payload': 'Grüße'.encode('utf-8')}, 'UTF-8')[9] == 'Grüße'
    binary = b'PK\x03\x04' + bytes(range(40))
    assert tree_row({'payload': binary})[9] == f'<BIN> {len(binary)} Bytes'
    assert tree_row({'payload': b'a\x00b\x00c'})[9].startswith('<BIN>')
    # explicit choice is tried first, then the chain
    assert tree_row({'payload': latin}, 'UTF-8')[9] == 'Grüße aus Köln'

# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
