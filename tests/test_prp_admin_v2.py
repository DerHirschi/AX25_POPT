"""
PRP-Admin Phase 3: schlanke v2-Antworten (Status-Byte, Hash/unverändert, Teile über die Stream-Queue,
CANCEL), inkrementelle Logs, binäre Datei-Bereiche, Mischbetrieb mit älteren Stationen.
"""
import json
import os
import zlib

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from prp.prp_admin.prpAdmin_v2 import (result_to_body, encode_response, parse_part, decode_body, body_hash,
                                       uvarint, read_uvarint, ST_OK, ST_ERROR, ST_UNCHANGED, RAW_KEY, PART_MIN,
                                       ADMIN_FLAG_V2)
from prp.prp_admin.prpAdmin_client import JOB_DONE, JOB_RECEIVING, JOB_CANCELLED, JOB_ERROR
from prp.prp_admin.prp_admin_modules import prpAdminMod_log, prpAdminMod_files
from prp.prp_admin.prp_admin_modules.prpAdminMod_log import AdminLogModule
from tests.test_prp_admin_client import _pair
from prp.prp_admin import prpAdmin_handler


def _encode_inline(monkeypatch, request):
    # Die Teil-/Fortschrittstests laufen Schritt für Schritt: Kodierung synchron im Aufrufer
    if 'background' not in request.node.name:
        monkeypatch.setattr(prpAdmin_handler, 'ENCODE_INLINE_MAX', 1 << 30)


# ======================================================================
# Codec
# ======================================================================
def _roundtrip(status, body, part_size=PART_MIN, client_hash=None):
    parts = encode_response(status, body, part_size, client_hash)
    decoded = [parse_part(p) for p in parts]
    data = b''.join(p['data'] for p in decoded)
    return parts, decode_body(decoded[0]['status'], decoded[0]['z'], data)


def test_uvarint():
    for n in (0, 1, 127, 128, 300, 70000):
        assert read_uvarint(uvarint(n) + b'x') == (n, len(uvarint(n)))


def test_small_ok_is_one_part_without_status_key():
    status, body = result_to_body({'status': 'ok', 'pong': 1})
    parts, (result, h) = _roundtrip(status, body)
    assert len(parts) == 1 and parts[0][0] == ST_OK
    assert b'status' not in parts[0]
    assert result == {'pong': 1, 'status': 'ok'} and h == body_hash(body)


def test_error_is_plain_text():
    status, body = result_to_body({'status': 'error', 'reason': 'key fehlt'})
    parts, (result, _h) = _roundtrip(status, body)
    assert status == ST_ERROR and parts[0] == bytes([ST_ERROR]) + b'key fehlt'
    assert result == {'status': 'error', 'reason': 'key fehlt'}


def test_hash_match_gives_three_byte_answer():
    status, body = result_to_body({'status': 'ok', 'value': list(range(400))})
    parts, (result, _h) = _roundtrip(status, body, client_hash=body_hash(body))
    assert parts == [bytes([ST_UNCHANGED])]
    assert result == {'status': 'unchanged'}
    # anderer Hash -> voller Inhalt
    parts, (result, _h) = _roundtrip(status, body, client_hash=body_hash(body) ^ 1)
    assert result['value'] == list(range(400))


def test_large_body_is_compressed_once_and_split():
    text = ''.join(f'2026-12-18 09:{i % 60:02d}:00 - WARNING - Port 1: kein Link zu DB0ABC-{i % 7}\n'
                   for i in range(300)).encode()
    status, body = result_to_body({'status': 'ok', 'file': 'popt.log'}, text)
    parts, (result, _h) = _roundtrip(status, body, part_size=200)
    assert len(parts) > 1 and all(len(p) <= 200 for p in parts)
    assert sum(len(p) for p in parts) < len(body) / 3                 # LZHUF über den ganzen Body
    assert result[RAW_KEY] == text and result['file'] == 'popt.log'
    hdr = parse_part(parts[1])
    assert hdr['multi'] and hdr['z'] and hdr['idx'] == 1 and hdr['total'] == len(parts)


def test_incompressible_binary_split_without_z():
    raw = os.urandom(1000)
    status, body = result_to_body({'status': 'ok'}, raw)
    parts, (result, _h) = _roundtrip(status, body, part_size=300)
    assert len(parts) == 4 and not parse_part(parts[0])['z']
    assert result[RAW_KEY] == raw


# ======================================================================
# Loopback Client <-> Server
# ======================================================================
def _feed(sv, rounds=200):
    for _ in range(rounds):
        if not sv.prp_admin.sending_parts:
            return
        sv.prp_admin.task()


def test_v2_negotiated_per_answer():
    client, cl, sv = _pair()
    sent = []
    orig = sv.prp_admin.handle_admin_frame
    sv.prp_admin.handle_admin_frame = lambda data, is_tx: (sent.append(bytes(data)), orig(data, is_tx))
    job = client.request('PING', {'ts': 1.0})
    assert sent[0][0] & ADMIN_FLAG_V2
    assert job.state == JOB_DONE and job.v2 and client.remote_v2 is True
    assert job.result['ts_client'] == 1.0


def test_old_server_ignores_v2_bit():
    client, cl, sv = _pair()
    dec = sv.prp_admin._decoder
    real = dec.decode_payload
    dec.decode_payload = lambda payload: dict(real(payload), v2=False)       # Server vor Phase 3
    job = client.request('PING', {'ts': 2.0}, cache_key=('p',))
    assert job.state == JOB_DONE and not job.v2 and client.remote_v2 is False
    assert client.cached(('p',))['hash'] is None


def test_v1_client_gets_compact_json():
    client, cl, sv = _pair()
    got = []
    cl.prp_admin.send_admin_request_seq(15, b'{"ts":3}', callback=lambda op, data: got.append(data))
    assert got and isinstance(got[0], bytes)
    assert b', ' not in got[0] and b'": ' not in got[0]
    assert json.loads(got[0])['status'] == 'ok'


def test_cached_get_answers_unchanged(monkeypatch):
    client, cl, sv = _pair()
    job1 = client.request('GET_STATS', {'op': 'list'}, cache_key=('stats',))
    assert job1.state == JOB_DONE and not job1.unchanged
    first_wire = client.cached(('stats',))['wire_bytes']
    job2 = client.request('GET_STATS', {'op': 'list'}, cache_key=('stats',))
    assert job2.state == JOB_DONE and job2.unchanged and job2.ok
    assert job2.result == job1.result
    assert job2.rx_total <= 10 < first_wire or first_wire <= 10
    # lokal geänderter Cache -> Hash ungültig -> wieder voller Inhalt
    client.update_cache(('stats',), dict(job1.result))
    job3 = client.request('GET_STATS', {'op': 'list'}, cache_key=('stats',))
    assert not job3.unchanged


def _log_dir(tmp_path, monkeypatch, lines):
    monkeypatch.setattr(prpAdminMod_log, 'CFG_logging_path', str(tmp_path))
    # GET_LOGS only after PRP login (decision on SECURITY>PRP-3 KANN 2)
    monkeypatch.setattr(prpAdmin_handler.PRPAdminHandler, 'remote_logged_in', property(lambda s: True))
    path = tmp_path / 'popt_2026.log'
    path.write_text(''.join(lines))
    return path


def _line(i, level='WARNING'):
    return f'2026-12-18 09:{i // 60 % 60:02d}:{i % 60:02d},000 - {level} - [Port] PoPT: Zeile {i} DB0XYZ-{i % 9}\n'


def test_big_log_streams_in_parts_with_progress(tmp_path, monkeypatch):
    _log_dir(tmp_path, monkeypatch, [_line(i) + f'{os.urandom(20).hex()}\n' for i in range(400)])
    client, cl, sv = _pair()
    job = client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
    assert sv.prp_admin.sending_parts and job.state != JOB_DONE
    sv.prp_admin.task()                                      # ein Teil
    client.poll()
    assert job.state == JOB_RECEIVING and 0 < job.rx_bytes < job.rx_total
    sv.in_tx = True                                          # Teil liegt noch im TX-Puffer -> warten
    before = job.rx_bytes
    sv.prp_admin.task()
    client.poll()
    assert job.rx_bytes == before
    sv.in_tx = False
    _feed(sv)
    client.poll()
    assert job.state == JOB_DONE and job.v2
    text = job.result[RAW_KEY].decode()
    # 800 Zeilen à ~100 Byte: Obergrenze TEXT_MAX_BYTES greift, neueste Zeilen bleiben, ganze Zeilen
    assert job.result['cut'] and len(text.encode()) <= prpAdminMod_log.TEXT_MAX_BYTES
    assert 'Zeile 399 ' in text and text.endswith('\n') and job.result['append'] is False


def test_cancel_stops_remaining_parts(tmp_path, monkeypatch):
    _log_dir(tmp_path, monkeypatch, [_line(i) + f'{os.urandom(30).hex()}\n' for i in range(300)])
    client, cl, sv = _pair()
    client.request('PING', {})                               # remote_v2 bekannt
    job = client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
    sv.prp_admin.task()
    client.poll()
    assert sv.prp_admin.sending_parts
    assert client.cancel(job.id) and job.state == JOB_CANCELLED
    assert not sv.prp_admin.sending_parts                    # CANCEL kam an, Rest verworfen
    # Danach funktionieren weitere Requests (Seq-Reihenfolge stimmt)
    assert client.request('PING', {}).state == JOB_DONE


def test_disconnect_drops_parts(tmp_path, monkeypatch):
    _log_dir(tmp_path, monkeypatch, [_line(i) + f'{os.urandom(30).hex()}\n' for i in range(300)])
    client, cl, sv = _pair()
    client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
    assert sv.prp_admin.sending_parts
    sv.prp_admin.abort_responses()
    assert not sv.prp_admin.sending_parts


def test_logs_incremental_append_and_partial_line(tmp_path, monkeypatch):
    path = _log_dir(tmp_path, monkeypatch, [_line(i) for i in range(5)])
    client, cl, sv = _pair()
    j1 = client.request('GET_LOGS', {'log': 'popt', 'lines': 50})
    r1 = j1.result
    assert r1[RAW_KEY].decode().count('\n') == 5 and r1['off'] == os.path.getsize(path)
    with open(path, 'a') as fh:
        fh.write(_line(5) + _line(6, 'ERROR') + '2026-12-18 halb geschri')
    j2 = client.request('GET_LOGS', {'log': 'popt', 'lines': 50, 'f': r1['file'], 'off': r1['off']})
    r2 = j2.result
    assert r2['append'] is True
    assert r2[RAW_KEY].decode() == _line(5) + _line(6, 'ERROR')
    assert r2['off'] == os.path.getsize(path) - len('2026-12-18 halb geschri')
    # Nichts Neues -> leerer Text, nur Kopf
    j3 = client.request('GET_LOGS', {'log': 'popt', 'lines': 50, 'f': r2['file'], 'off': r2['off']})
    assert RAW_KEY not in j3.result and j3.result['n'] == 0
    # Andere Datei (rotiert) -> wieder ab Dateiende
    j4 = client.request('GET_LOGS', {'log': 'popt', 'lines': 2, 'f': 'popt_alt.log', 'off': 3})
    assert j4.result['append'] is False and j4.result['n'] == 2


def test_log_filter_keeps_continuation_lines():
    lines = [_line(1, 'INFO'), _line(2, 'ERROR'), 'Traceback (most recent call last):\n', '  File x\n',
             _line(3, 'INFO'), '  noch info\n', _line(4, 'WARNING')]
    assert AdminLogModule.filter_lines(lines, 'WARNING') == [lines[1], lines[2], lines[3], lines[6]]
    assert AdminLogModule.filter_lines(lines, '', 'zeile 3') == [lines[4]]
    assert AdminLogModule.filter_lines(lines, 'ERROR', 'zeile 4') == []


def test_file_range_binary_and_old_chunk_path(tmp_path, monkeypatch):
    monkeypatch.setattr(prpAdminMod_files, 'CFG_data_path', str(tmp_path) + '/')
    monkeypatch.setattr(prpAdmin_handler.PRPAdminHandler, 'remote_logged_in', property(lambda s: True))  # P2-M1
    blob = os.urandom(5000)
    (tmp_path / 'blob.bin').write_bytes(blob)
    client, cl, sv = _pair()
    info = client.request('FILE_DOWNLOAD', {'op': 'info', 'path': 'blob.bin'})
    assert info.result['range_max'] >= 4096 and 'mtime' in info.result
    got = b''
    while True:
        job = client.request('FILE_CHUNK_REQ', {'op': 'chunk', 'path': 'blob.bin', 'off': len(got), 'len': 3000})
        _feed(sv)
        client.poll()
        r = job.result
        data = r.get(RAW_KEY, b'')
        assert r['off'] == len(got) and format(zlib.crc32(data) & 0xFFFFFFFF, '08x') == r['crc32']
        got += data
        if r['eof']:
            break
    assert got == blob
    # Ältere Clients: Teil-Index + Base64 wie bisher
    v1 = []
    cl.prp_admin.send_admin_request_seq(13, b'{"op":"chunk","path":"blob.bin","chunk":1}',
                                        callback=lambda op, d: v1.append(json.loads(d)))
    assert v1[0]['chunk'] == 1 and 'data' in v1[0]


def test_binary_answer_is_refused_for_v1_client(tmp_path, monkeypatch):
    """ Ein Modul, das (dict, raw) liefert, darf einem v1-Client keinen kaputten JSON-Mix schicken """
    client, cl, sv = _pair()
    got = []
    cl.prp_admin._pending_requests[7] = {'op': 13, 'ts': None, 'callback': lambda op, d: got.append(d)}
    sv.prp_admin.send_response(({'status': 'ok'}, b'\x00\x01'), sub_op_id=13, seq=7)
    assert json.loads(got[0])['status'] == 'error'


def test_adaptive_timeout_grows_with_expected_size():
    client, cl, sv = _pair()
    cl.hold = True
    small = client.request('PING', {})
    big = client.request('GET_LOGS', {'log': 'popt'}, expect_bytes=20000)
    assert small.timeout < big.timeout
    client.poll()
    big.activity -= big.timeout + 1
    client.poll()
    assert big.state == JOB_ERROR and big.error == 'timeout' and small.state != JOB_ERROR


def test_resume_offset_only_for_same_source(tmp_path):
    from gui.prp.admin.tab_files import resume_offset, PART_SUFFIX
    target = str(tmp_path / 'blob.bin')
    meta = {'call': 'DB0XYZ', 'path': 'blob.bin', 'size': 5000, 'mtime': 123}
    assert resume_offset(target, meta) == 0                          # nichts da
    with open(target + PART_SUFFIX, 'wb') as fh:
        fh.write(b'x' * 1200)
    with open(target + PART_SUFFIX + '.json', 'w') as fh:
        json.dump(meta, fh)
    assert resume_offset(target, meta) == 1200
    assert resume_offset(target, dict(meta, mtime=124)) == 0         # Datei auf der Station geändert
    assert resume_offset(target, dict(meta, size=1000)) == 0         # .part größer als die Datei
    assert resume_offset(target, dict(meta, call='DB0ABC')) == 0


def _wait_encoded(sv, timeout=20.0):
    import time
    end = time.time() + timeout
    while sv.prp_admin._encoding and time.time() < end:
        time.sleep(0.01)
    assert not sv.prp_admin._encoding


def test_background_encoding_keeps_port_thread_free(tmp_path, monkeypatch):
    """ Log 14:25: 168-Teile-Antwort blockierte Port 1 ~14 s (Kompression im Port-Thread) """
    import time
    _log_dir(tmp_path, monkeypatch, [_line(i) + f'{os.urandom(20).hex()}\n' for i in range(400)])
    client, cl, sv = _pair()
    monkeypatch.setattr(prpAdmin_handler, 'encode_response',
                        lambda *a, **k: (time.sleep(0.3), encode_response(*a, **k))[1])
    t0 = time.time()
    job = client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
    assert time.time() - t0 < 0.2, 'Aufrufer wartete auf die Kompression'
    assert sv.prp_admin.sending_parts                        # gilt als 'sendet' während der Kodierung
    _wait_encoded(sv)
    _feed(sv)
    client.poll()
    assert job.state == JOB_DONE and 'Zeile 399 ' in job.result[RAW_KEY].decode()


def test_background_cancel_while_encoding_sends_nothing(tmp_path, monkeypatch):
    import time
    _log_dir(tmp_path, monkeypatch, [_line(i) + f'{os.urandom(20).hex()}\n' for i in range(400)])
    client, cl, sv = _pair()
    client.request('PING', {})
    client.poll()
    assert client.remote_v2
    monkeypatch.setattr(prpAdmin_handler, 'encode_response',
                        lambda *a, **k: (time.sleep(0.3), encode_response(*a, **k))[1])
    job = client.request('GET_LOGS', {'log': 'popt', 'lines': 500})
    assert sv.prp_admin._encoding
    client.poll()                                            # QUEUED -> SENT
    assert client.cancel(job.id)
    time.sleep(0.5)
    assert not sv.prp_admin._encoding and not sv.prp_admin._out_parts


def test_background_too_big_response_is_refused(monkeypatch):
    monkeypatch.setattr(prpAdmin_handler, 'MAX_RESPONSE_BODY', 1000)
    client, cl, sv = _pair()
    client.request('PING', {})
    sv.prp_admin._v2_req[77] = {'h': None}
    sent = []
    sv.prp_admin._send_admin_frame = lambda request, data, prio=True: sent.append(data)
    sv.prp_admin.send_response(({'status': 'ok'}, os.urandom(5000)), sub_op_id=3, seq=77)
    assert len(sent) == 1 and b'too big' in sent[0]
    assert not sv.prp_admin._encoding


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals(), fixtures={'_encode_inline': _encode_inline}, autouse=('_encode_inline',))
