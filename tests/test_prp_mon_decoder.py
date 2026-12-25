"""
Phase 3a: PRP im Monitor mitlesbar. Frames werden mit dem echten Sender-Code gebaut (Kompression,
Escaping, CRC) und wie auf dem Band in I-Frames zerlegt: aufgeteilte Frames, Wiederholungen,
verpasste Frames, mehrere PRP-Frames pro I-Frame, ABORT, Fehlalarme im Klartext.
"""
import datetime
import json

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_util.ax25monitor import monitor_frame_inp, cli_monitor_frame_inp
from prp.prp_admin.prpAdmin_handler import ADMIN_SUB_OP
from prp.prp_admin.prpAdmin_v2 import ADMIN_FLAG_V2, encode_response, result_to_body
from prp.prp_const import PRP_ABORT_FRAME
from prp.prp_log_stream import encode_record
from prp.prp_mon_decoder import PRPMonDecoder, render_prp_mon
from prp.prp_protocol_handler import PRPProtocolHandler
from prp.prp_state_manager import PRPStateManager

MON = dict(port_name='P1', distance=False, aprs_dec=False, nr_dec=False, hex_out=False, decoding='Auto')
CLI_TEXT = ''.join(f'Zeile {i:02d}: DB0ABC-{i % 9} 145.{i:03d} MHz QRV\r' for i in range(30)).encode()


class _Enc:
    """ encode_frame ohne Verbindung """
    def __init__(self):
        self.h = PRPProtocolHandler.__new__(PRPProtocolHandler)

        class _Rx:
            def set_last_pack_meta(self, v):
                pass
        self.h._rx_process = _Rx()

    def frame(self, opt, tx, data, compress=True):
        return bytes(self.h.encode_frame(opt, tx, data, compress=compress))


ENC = _Enc()


def _conf(payload, ns, port=1, frm='MD1ABC', to='DB0XYZ', ctl='I', pid='0xf0'):
    return dict(ctl_flag=ctl, ctl_hex='0x00', pid_hex=pid, port=port, from_call_str=frm, to_call_str=to,
                ctl_ns=ns, payload=payload, payload_len=len(payload), rx_time=datetime.datetime.now(),
                tx=False, via_calls_str_c_bit=[], netrom_cfg=None, ax25_raw=b'')


def _split(data, paclen=128):
    return [data[i:i + paclen] for i in range(0, len(data), paclen)]


def _feed_all(dec, chunks, ns0=0, **kw):
    out = []
    for n, chunk in enumerate(chunks):
        c = _conf(chunk, (ns0 + n) % 8, **kw)
        dec.feed(c)
        out.append(c)
    return out


def _frames(confs):
    return [it for c in confs for it in (c.get('prp_mon') or {}).get('items', []) if it['k'] == 'frame']


# ======================================================================
def test_cli_esc_split_over_many_frames_is_reassembled():
    frame = ENC.frame(62, True, CLI_TEXT)
    chunks = _split(frame, 64)
    assert len(chunks) >= 3
    confs = _feed_all(PRPMonDecoder(), chunks)
    kinds = [it['k'] for c in confs for it in c['prp_mon']['items']]
    assert kinds[0] == 'head' and kinds[-1] == 'frame' and 'cont' in kinds
    done = _frames(confs)[0]
    assert done['z'] and done['parts'] == len(chunks)
    assert done['info']['lines'][0] == 'Zeile 00: DB0ABC-0 145.000 MHz QRV'
    assert len(done['info']['lines']) == 30
    # Folge-Frames: keine Binär-Ausgabe mehr, nur Kurzzeile
    text = monitor_frame_inp(confs[1], MON)
    assert 'part 2' in text and '%' in text and 'Hex' not in text
    assert '\\x' not in text and len(text.splitlines()) <= 3


def test_short_mode_truncates_text_full_shows_all():
    confs = _feed_all(PRPMonDecoder(), _split(ENC.frame(62, True, CLI_TEXT), 512))
    short = monitor_frame_inp(confs[-1], MON)
    full = monitor_frame_inp(confs[-1], dict(MON, prp_dec='full'))
    assert 'Zeile 09' in short and 'Zeile 10' not in short and '(+20 lines)' in short
    assert 'Zeile 29' in full
    off = monitor_frame_inp(confs[-1], dict(MON, prp_dec='off'))
    assert 'Zeile' not in off and 'PRP' in off


def test_retransmission_is_marked_and_not_counted_twice():
    chunks = _split(ENC.frame(62, True, CLI_TEXT), 64)
    dec = PRPMonDecoder()
    c0 = _conf(chunks[0], 0)
    c0_again = _conf(chunks[0], 0)
    c1 = _conf(chunks[1], 1)
    dec.feed(c0)
    dec.feed(c0_again)
    dec.feed(c1)
    assert c0_again['prp_mon']['dup']
    assert 'repeated' in monitor_frame_inp(c0_again, MON)
    rest = _feed_all(dec, chunks[2:], ns0=2)
    assert _frames(rest)[0]['info']['lines'][0].startswith('Zeile 00')


def test_missed_frame_marks_incomplete_and_resyncs_on_next_header():
    dec = PRPMonDecoder()
    chunks = _split(ENC.frame(62, True, CLI_TEXT), 64)
    dec.feed(_conf(chunks[0], 0))
    # Frame 1 verpasst, Frame 2 kommt mit N(S)=2
    c2 = _conf(chunks[2], 2)
    dec.feed(c2)
    assert c2['prp_mon']['items'][0]['k'] == 'gap'
    assert 'incomplete' in monitor_frame_inp(c2, MON)
    # nächstes vollständiges Frame wird wieder erkannt
    nxt = ENC.frame(26, True, PRPStateManager(None).encode_updates({'cli_esc': True}))
    c3 = _conf(chunks[3] if len(chunks) > 3 else b'', 3)
    dec.feed(c3)
    c4 = _conf(nxt, 4)
    dec.feed(c4)
    assert _frames([c4])[0]['info']['detail'] == 'cli_esc=True'


def test_several_frames_in_one_i_frame_with_text_between():
    a = ENC.frame(26, True, PRPStateManager(None).encode_updates({'log_level': 40}))
    b = ENC.frame(21, True, b'')
    c = _conf(b'Hallo\r' + a + b'mitten\r' + b, 0)
    PRPMonDecoder().feed(c)
    pm = c['prp_mon']
    assert [it['opt'] for it in pm['items']] == [26, 21]
    assert pm['rest'] == b'Hallo\rmitten\r'
    out = monitor_frame_inp(c, MON)
    assert 'log_level=40' in out and 'ABORT' in out and 'Hallo' in out


def test_abort_discards_started_frame():
    dec = PRPMonDecoder()
    frame = ENC.frame(62, True, CLI_TEXT)
    c0 = _conf(frame[:50], 0)
    c1 = _conf(PRP_ABORT_FRAME + ENC.frame(62, True, b'neu\r', compress=False), 1)
    dec.feed(c0)
    dec.feed(c1)
    kinds = [it['k'] for it in c1['prp_mon']['items']]
    assert kinds == ['abort', 'frame']
    assert c1['prp_mon']['items'][1]['info']['lines'] == ['neu']
    assert 'aborted' in monitor_frame_inp(c1, MON)


def test_flag_in_plain_text_is_not_prp():
    dec = PRPMonDecoder()
    # Flag + unbekannte OPT-ID (45; 29 ist seit S3e der User-DB-Sync) -> kein Kopf, Text bleibt Text
    c = _conf(b'abc\x8d\x81\x2dxyz', 0)
    res = dec.feed(c)
    assert res is None or res['rest'] == b'abc\x8d\x81\x2dxyz'
    # Flag + plausibler Kopf mit großer Länge: verschluckter Text kommt zurück, sobald das Escaping nicht passt
    dec = PRPMonDecoder()
    c0 = _conf(b'abc\x8d\x81\x3fxy', 0)
    c1 = _conf(b'weiter \x8d im Text\r', 1)
    dec.feed(c0)
    dec.feed(c1)
    assert c0['prp_mon']['items'][0]['k'] == 'head'
    assert c1['prp_mon']['items'][0]['k'] == 'crc'
    assert c1['prp_mon']['rest'].endswith(b'xyweiter \x8d im Text\r')
    # Flag + plausibler Kopf, aber CRC falsch -> 'crc', dann ganz normal weiter
    fake = bytearray(ENC.frame(26, True, b'\x08\x01\x01'))
    fake[-1] ^= 0xFF
    c = _conf(bytes(fake), 1)
    dec.feed(c)
    assert c['prp_mon']['items'][0]['k'] == 'crc'


def test_non_prp_links_are_untouched():
    dec = PRPMonDecoder()
    c = _conf(b'Hallo Welt\r', 0)
    assert dec.feed(c) is None and 'prp_mon' not in c
    ui = _conf(ENC.frame(62, True, b'x'), 0, ctl='UI')
    assert dec.feed(ui) is None


def test_directions_are_separate_links():
    dec = PRPMonDecoder()
    req = _split(ENC.frame(62, True, CLI_TEXT), 64)
    resp = ENC.frame(26, False, b'')
    c0 = _conf(req[0], 0)
    c_resp = _conf(resp, 0, frm='DB0XYZ', to='MD1ABC')
    dec.feed(c0)
    dec.feed(c_resp)
    assert _frames([c_resp])[0]['opt'] == 26
    rest = _feed_all(dec, req[1:], ns0=1)
    assert _frames(rest)[0]['opt'] == 62


def test_admin_v1_request_and_v2_response_are_described():
    req = bytes([ADMIN_SUB_OP['GET_LOGS'] | ADMIN_FLAG_V2, 12]) + json.dumps({'op': 'get', 'n': 50}).encode()
    c = _conf(ENC.frame(27, True, req), 0)
    PRPMonDecoder().feed(c)
    info = _frames([c])[0]['info']
    assert info['detail'].startswith('REQ GET_LOGS #12')
    full = monitor_frame_inp(c, dict(MON, prp_dec='full'))
    assert '"op":"get"' in full
    status, body = result_to_body({'status': 'ok', 'pong': 1})
    part = encode_response(status, body, 256)[0]
    resp = bytes([ADMIN_SUB_OP['GET_LOGS'] | ADMIN_FLAG_V2, 12]) + part
    c = _conf(ENC.frame(27, False, resp), 0, frm='DB0XYZ', to='MD1ABC')
    PRPMonDecoder().feed(c)
    assert _frames([c])[0]['info']['detail'].startswith('RESP GET_LOGS #12 ok')


def test_log_stream_summary():
    ts = datetime.datetime(2026, 12, 18, 9, 30, 0)
    data = encode_record(ts, 3, 0, 'Port 1 kein Link') + encode_record(ts, 4, 1, 'BBS: Fehler')
    c = _conf(ENC.frame(28, True, data), 0)
    PRPMonDecoder().feed(c)
    info = _frames([c])[0]['info']
    assert info['detail'] == '2 lines, up to ERROR, BBS, PoPT'
    assert 'BBS: Fehler' in monitor_frame_inp(c, dict(MON, prp_dec='full'))


def test_login_shows_no_secret_material():
    secret = b'\x13\x37' * 16
    c = _conf(ENC.frame(24, True, secret), 0)
    PRPMonDecoder().feed(c)
    out = monitor_frame_inp(c, dict(MON, prp_dec='full'))
    assert 'response' in out and '1337' not in out.replace(' ', '') and '\x13' not in out


def test_decompression_bomb_is_not_unpacked():
    # LZHUF-Kopf behauptet 10 MB
    fake = (10_000_000).to_bytes(4, 'little') + b'\x00' * 20
    frame = bytearray(ENC.frame(62, True, fake, compress=False))
    frame[2] |= 0x80          # compressed-Flag setzen, CRC neu
    from fnc.crc_fnc import crc16_ccitt
    frame = bytes(frame[:-2]) + crc16_ccitt(bytes(frame[2:-2]))
    c = _conf(frame, 0)
    PRPMonDecoder().feed(c)
    assert 'not unpacked' in _frames([c])[0]['info']['detail']


def test_limits_links_and_frame_size():
    from prp import prp_mon_decoder as m
    dec = PRPMonDecoder()
    head = ENC.frame(62, True, CLI_TEXT)[:20]
    for n in range(m.MAX_LINKS + 10):
        dec.feed(_conf(head, 0, frm=f'X{n}'))
    assert len(dec._links) == m.MAX_LINKS


def test_cli_monitor_uses_same_renderer():
    confs = _feed_all(PRPMonDecoder(), _split(ENC.frame(62, True, CLI_TEXT), 64))
    out = cli_monitor_frame_inp(confs[1], dict(MON))
    assert 'part 2' in out
    text, rest = render_prp_mon(confs[-1]['prp_mon'], 'short', False, 80)
    assert 'Zeile 00' in text and rest == b''


# ======================================================================
# Senderseite
# ======================================================================
def test_cli_esc_only_with_real_saving():
    # kurzer Text: Frame wäre länger als Klartext -> None (geht normal und lesbar raus)
    assert ENC.h.encode_frame(62, True, b'OK\r', compress=True, send_uncompressed=False) is None
    assert ENC.h.encode_frame(62, True, b'Connected to DB0XYZ\r', compress=True, send_uncompressed=False) is None
    frame = ENC.h.encode_frame(62, True, CLI_TEXT, compress=True, send_uncompressed=False)
    assert frame is not None and len(frame) + 16 <= len(CLI_TEXT)
    # andere OPT-IDs unverändert: kleine Frames gehen weiter unkomprimiert
    assert ENC.h.encode_frame(26, True, b'\x08\x01\x01') is not None


def test_loopback_tx_and_rx_copy_are_not_repeats():
    """ Fehlerbericht: bei Loopback zeigte die RX-Kopie nur '[PRP] repeated frame (already shown)' """
    frame = ENC.frame(62, True, CLI_TEXT)
    dec = PRPMonDecoder()
    tx = _conf(frame, 0)
    tx['tx'] = True
    rx = _conf(frame, 0)
    dec.feed(tx)
    dec.feed(rx)
    for c in (tx, rx):
        assert not c['prp_mon']['dup']
        out = monitor_frame_inp(c, MON)
        assert 'repeated' not in out and 'Zeile 00' in out


def test_repeated_plain_text_is_always_shown():
    """ Klartext auf einem Link mit PRP: eine L2-Wiederholung wird normal angezeigt, nicht ausgeblendet """
    dec = PRPMonDecoder()
    dec.feed(_conf(ENC.frame(62, True, CLI_TEXT), 0))
    text = b'Hallo, normaler Text\r'
    first, again = _conf(text, 1), _conf(text, 1)
    dec.feed(first)
    dec.feed(again)
    assert 'prp_mon' not in again
    assert 'Hallo, normaler Text' in monitor_frame_inp(again, MON)


# unittest: run the test functions above (tests/fn_testcase.py)
def _ui_dgram(answer=False, data=b'Relais 1 an'):
    from prp.prp_ui.frame import Datagram, encode
    return encode(Datagram(1, 7, 42, data, b'\xaa' * 6, answer, 41 if answer else None))


def test_ui_datagram_readable():
    """ PRIO 76 U4: PRP over UI (OPT 40) in the monitor - kind, service, id, counter, data in plain text """
    dec = PRPMonDecoder()
    c = _conf(_ui_dgram(), None, ctl='UI', to='MD2XYZ')
    dec.feed(c)
    item = c['prp_mon']['items'][0]
    assert item['k'] == 'dgram' and item['service'] == 1 and item['req_id'] == 7 and item['counter'] == 42
    text, rest = render_prp_mon(c['prp_mon'], 'short', False, 80)
    assert '[PRP-UI] request, service 1, id 7, #42, 11 B, signed' in text and 'Relais 1 an' in text
    assert rest == b''
    c = _conf(_ui_dgram(answer=True, data=bytes(range(20))), None, ctl='UI')
    dec.feed(c)
    text, _rest = render_prp_mon(c['prp_mon'], 'full', False, 80)
    assert 'answer to #41' in text and '00 01 02 03' in text
    out = monitor_frame_inp(c, MON)
    assert '[PRP-UI] answer to #41' in out


def test_ui_datagram_other_frames_untouched():
    dec = PRPMonDecoder()
    for c in (_conf(b'CQ CQ de MD1ABC', None, ctl='UI'), _conf(_ui_dgram(), None, ctl='UI', pid='0xcf')):
        assert dec.feed(c) is None and 'prp_mon' not in c
    bad = bytearray(_ui_dgram())
    bad[-1] ^= 0xFF                                                     # CRC broken
    c = _conf(bytes(bad), None, ctl='UI')
    dec.feed(c)
    assert c['prp_mon']['items'][0]['k'] == 'dgram_bad'
    assert 'not a valid datagram (crc)' in render_prp_mon(c['prp_mon'], 'short', False, 80)[0]
    assert dec._links == {} or not dec._links                          # no link state for UI


from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
