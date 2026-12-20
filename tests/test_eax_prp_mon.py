"""
Review R17 rest (DEV-Plan-Protokoll, P0): PRP in an EAX.25 connection of other stations (source SSID bits
'01', modulo 128). core/popt_core.update_monitor() feeds the PRP monitor decoder BEFORE the monitors apply
eax_mon_view(); with the modulo-8 reading the second control octet is taken as PID (0x0a, not 0xf0) and N(S)
counts modulo 8. Expected: feed() uses the modulo-128 reading conf['eax'] (PID, payload, N(S) modulo 128)
and still writes conf['prp_mon'] into the conf it got.
"""
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from prp.prp_mon_decoder import PRPMonDecoder
from tests.test_prp_mon_decoder import ENC, CLI_TEXT, _split, _frames

HEAD = bytes(ord(c) << 1 for c in 'MD1ABC') + b'\xe0' + bytes(ord(c) << 1 for c in 'DB0XYZ')


def _eax_conf(chunk, ns, nr=3):
    frame = AX25Frame()
    frame.decode_ax25frame(HEAD + b'\x21' + bytes([(ns << 1) & 0xFE, (nr << 1) & 0xFE]) + b'\xf0' + chunk)
    conf = frame.get_frame_conf()
    conf.update(port=1, tx=False)
    return conf


def test_prp_in_eax_connection_over_the_modulo_8_wrap():
    chunks = _split(ENC.frame(62, True, CLI_TEXT), 64)
    assert len(chunks) >= 3
    dec = PRPMonDecoder()
    confs = []
    for n, chunk in enumerate(chunks):
        conf = _eax_conf(chunk, 6 + n)                          # N(S) 6, 7, 8, 9 ...: no gap at 7 -> 8
        assert 'eax' in conf and conf['pid_hex'] != '0xf0'      # the modulo-8 reading is the wrong one
        dec.feed(conf)
        confs.append(conf)
    kinds = [it['k'] for c in confs for it in (c.get('prp_mon') or {}).get('items', [])]
    assert 'gap' not in kinds
    done = _frames(confs)
    assert len(done) == 1 and done[0]['parts'] == len(chunks)
    assert done[0]['info']['lines'][0] == 'Zeile 00: DB0ABC-0 145.000 MHz QRV'


def test_remote_monitor_detail_shows_the_modulo_128_reading():
    # OPT remote monitor: the forwarded frame of an EAX connection is shown with N(S)/N(R) modulo 128
    frame = HEAD + b'\x21' + bytes([(9 << 1) & 0xFE, (70 << 1) & 0xFE]) + b'\xf0' + b'hallo'
    info = {}
    PRPMonDecoder._d_remote_mon(info, 0, False, b'\x00\x00\x00' + frame)
    assert '[EAX]' in info['detail'] and '5 B' in info['detail']
    eax = AX25Frame()
    eax.decode_ax25frame(frame)
    assert eax.get_frame_conf()['eax']['mon_str'] in info['detail']
    # normal frame: unchanged, no marker
    info = {}
    PRPMonDecoder._d_remote_mon(info, 0, True, b'\x00\x00\x00' + HEAD[:13] + b'\x61' + b'\x00\xf0hi')
    assert '[EAX]' not in info['detail'] and '2 B' in info['detail']


# unittest: run the test functions above (tests/fn_testcase.py)
from tests.fn_testcase import function_test_case  # noqa: E402

TestCase = function_test_case(globals())
