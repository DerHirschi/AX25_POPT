""" R63 (KOORDINATION>PRP): the frames, distances and switches of the monitor identity test
(tests/test_mon_identity_r63.py). The golden outputs in mon_identity_golden.json were made on ece799b1e (before
USER_DB / POPT_CFG left ax25monitor and aprs_dec) with old_outputs() and the patches of PATCHES_OLD. """
import datetime

RX_TIME = datetime.datetime(2026, 12, 24, 12, 0, 5)
OWN_LOC = 'JO31NF'
DIST = {'MD1AAA': 151.6, 'MD4BBB': 12.4, 'MD2DIG': 33.0, 'MD3DIG': 0.4, 'APRS': 0}
PACSAT0 = ('022301000000000000aa550100042301000002000854455354202020200300035458540400046200000005')

CONFS = {
    'full': dict(distance=True, aprs_dec=True, nr_dec=True, prp_dec='1', hex_out=False, decoding='Auto'),
    'bare': dict(distance=False, aprs_dec=False, nr_dec=False, prp_dec='', hex_out=True, decoding='Auto'),
}


def fake_distance(call):
    return float(DIST.get(call, 0))


def _enc(frm, to, vias=(), h=(), flag='UI', pid=0xF0, payload=b''):
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    f = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=list(vias), axip_add=('', 0)))
    getattr(f.ctl_byte, flag + 'cByte')()
    if flag in ('SABM',):
        f.ctl_byte.cmd, f.ctl_byte.pf = True, True
    else:
        f.pid_byte.hex = pid
        f.payload = payload
    for i, ca in enumerate(f.via_calls):
        ca.c_bit = i in h
    f.encode_ax25frame(digi=True)
    return bytes(f.data_bytes)


def raw_frames() -> dict:
    return {
        'aprs_pos': _enc('MD1AAA', 'APRS', ('MD2DIG', 'MD3DIG'), (0,),
                         payload=b'!5130.00N/00730.00E-PoPT test'),
        'aprs_msg': _enc('MD1AAA', 'APRS', ('MD3DIG',), (0,), payload=b':MD4BBB   :Hallo{12'),
        'i_text': _enc('MD1AAA', 'MD4BBB', flag='I', payload=b'Hallo Welt\r'),
        'sabm_via': _enc('MD4BBB', 'MD1AAA', ('MD2DIG',), (0,), flag='SABM'),
        'pacsat': _enc('MD1SRV', 'QST-1', pid=0xBB, payload=bytes.fromhex(PACSAT0)),
        'no_dist': _enc('MD9ZZZ', 'MD8YYY', flag='UI', payload=b'beacon'),
    }


def frame_conf(raw: bytes) -> dict:
    from ax25.ax25_l2.ax25dec_enc import AX25Frame
    f = AX25Frame()
    f.decode_ax25frame(raw)
    f.rx_time = RX_TIME
    return f.get_frame_conf()


def ft_cfg_on():
    from cfg import ft_cfg
    return dict(ft_cfg.getNew_ft_cfg(), pb_monitor=True)
