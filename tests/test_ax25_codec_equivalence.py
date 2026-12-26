"""
Byte-exact equivalence of the live AX.25 codec (ax25/ax25_l2/ax25dec_enc.py) against the
frozen reference copy (tests/legacy/ax25dec_enc_legacy.py, ai-dev 2.127.24).

The codec ran in the field without known errors, so any difference is a behaviour change.
Intended changes must be named here explicitly (with the finding id of
DEV-AX25/berichte/BERICHT_AX25_ANALYSE.md) and tested on their own.
"""
import logging
import random
import string
import unittest

import cli  # noqa: import order (circular imports in PoPT)
from ax25.ax25Error import AX25DecodingERROR, AX25EncodingERROR
from ax25.ax25_l2 import ax25dec_enc as live
from tests.legacy import ax25dec_enc_legacy as legacy

CTL_ATTRS = ('mon_str', 'type', 'flag', 'pf', 'cmd', 'nr', 'ns', 'pid', 'info', 'hex')
CALL_CHARS = string.ascii_uppercase + string.digits
FRAME_FLAGS = ['I', 'RR', 'RNR', 'REJ', 'SREJ', 'SABM', 'DISC', 'DM', 'UA', 'UI', 'FRMR', 'TEST', 'XID']


def _rand_call_str(rng):
    call = ''.join(rng.choice(CALL_CHARS) for _ in range(rng.randint(1, 6)))
    ssid = rng.choice([0, 0, 0] + list(range(1, 16)))
    return f'{call}-{ssid}' if ssid else call


def _ctl_state(cbyte):
    return {attr: getattr(cbyte, attr) for attr in CTL_ATTRS}


class _Lines(logging.Handler):
    def __init__(self):
        super().__init__(logging.WARNING)
        self.lines = []

    def emit(self, record):
        self.lines.append((record.levelname, record.getMessage()))


def _outcome(fnc, *args):
    """ (result, log lines >= WARNING) of fnc(*args); an exception gives ('EXC', class name, str).
    Exceptions and log lines are part of the behaviour (the ports log one line per bad frame).
    The lines are kept away from the console. """
    logger = logging.getLogger('PoPT')
    handler = _Lines()
    old_handlers, old_propagate = logger.handlers[:], logger.propagate
    logger.handlers, logger.propagate = [handler], False
    try:
        try:
            result = fnc(*args)
        except Exception as e:  # noqa: the exception itself is part of the behaviour
            result = 'EXC', type(e).__name__, str(e)
    finally:
        logger.handlers, logger.propagate = old_handlers, old_propagate
    return result, handler.lines


def _decode(module, raw):
    def run():
        frame = module.AX25Frame()
        frame.decode_ax25frame(raw)
        conf = frame.get_frame_conf()
        conf.pop('rx_time')
        # PLAN_PROTOKOLL P0: extra keys only when a reserved SSID bit is cleared (passive EAX/DAMA
        # reading for the monitor); every key the legacy codec has must stay identical
        conf.pop('eax', None)
        conf.pop('dama', None)
        return conf
    return _outcome(run)


def _pid_l3_intended(res_legacy, res_live):
    """ Intended change (Cleanup r42 hunt): legacy never recognised AX.25 layer-3 PIDs (yy01yyyy, yy10yyyy,
        3-char slice compared with 2-char strings) and called them 'Unknown PID'; live names them 'AX.25 (L3)'. """
    a, b = res_legacy[0], res_live[0]
    if isinstance(a, dict) and isinstance(b, dict) and a.get('pid_flag') == 'Unknown PID' \
            and b.get('pid_flag') == 'AX.25 (L3)' and a.get('pid_hex') == b.get('pid_hex'):
        return (dict(a, pid_flag=b['pid_flag']),) + tuple(res_legacy[1:])
    return res_legacy


def _xid_intended(res_legacy, res_live):
    """ Intended change (PLAN_PROTOKOLL P4a): the legacy decoder dropped the information field of XID
        frames (ctl_info False, payload empty); the live one keeps it. Everything else stays equal. """
    res_legacy = _pid_l3_intended(res_legacy, res_live)
    a, b = res_legacy[0], res_live[0]
    if isinstance(a, dict) and isinstance(b, dict) and b.get('ctl_flag') == 'XID' and a.get('ctl_flag') == 'XID':
        assert a['payload'] == b'' and not a['ctl_info'], a
        a = dict(a, ctl_info=b['ctl_info'], payload=b['payload'], payload_len=b['payload_len'])
        return (a, res_legacy[1])
    return _frmr_intended(res_legacy, res_live)


def _frmr_intended(res_legacy, res_live):
    """ Intended change (live report 21.12., DEV-AX25/berichte/BEFUND_EAX_XID_FRMR_TNN.md): the monitor text of
        FRMR. Legacy read 3 octets as control/PID/data and logged a WARNING 'FRMR received with invalid I-field
        length N' for any other length (EAX.25 sends 5); live reads 3 or 5 octets (decode_frmr_info) and writes
        one line naming the rejected frame, V(S)/V(R) and W/X/Y/Z, with no WARNING. Everything else stays equal. """
    a, lines = res_legacy
    lines = [ln for ln in lines if not (ln[0] == 'WARNING' and ln[1].startswith('FRMR received with invalid'))]
    b = res_live[0]
    if isinstance(a, dict) and isinstance(b, dict) and a.get('ctl_flag') == 'FRMR' and b.get('ctl_flag') == 'FRMR':
        a = dict(a, payload=b['payload'], payload_len=b['payload_len'])
        a = _frmr_f_intended(a, b)
    return (a, lines)


def _frmr_f_intended(a, b):
    """ Intended change (KOORDINATION B3, live corpus): control 0x97 is FRMR with F = 1; the legacy preset
        FRMRcByte left pf False (monitor 'FRMR-', a digipeated FRMR went out as 0x87). Only pf and its monitor
        text differ. """
    for key in ('ctl_pf', 'ctl_mon_str', 'pf', 'mon_str'):
        if key in a and key in b:
            a = dict(a, **{key: b[key]})
    return a


def _encode(module, conf, flag, pf, cmd, pid, payload, nr, ns, digi):
    def run():
        frame = module.AX25Frame(dict(conf))
        frame.ctl_byte.flag = flag
        frame.ctl_byte.pf, frame.ctl_byte.cmd = pf, cmd
        frame.ctl_byte.nr, frame.ctl_byte.ns = nr, ns
        if flag in ('I', 'UI'):
            frame.ctl_byte.pid = frame.ctl_byte.info = True
            frame.pid_byte.pac_types[pid]()
            frame.payload = bytearray(payload)
        frame.encode_ax25frame(digi=digi)
        return (bytes(frame.data_bytes), frame.addr_uid,
                [(c.call_str, c.c_bit) for c in frame.via_calls], _ctl_state(frame.ctl_byte))
    return _outcome(run)


class TestReferenceCopy(unittest.TestCase):
    def test_same_exception_classes(self):
        """ The copy must raise the live exception classes, or the port code would not catch them """
        self.assertIs(legacy.AX25DecodingERROR, AX25DecodingERROR)
        self.assertIs(legacy.AX25EncodingERROR, AX25EncodingERROR)


class TestControlField(unittest.TestCase):
    def test_decode_all_256_values(self):
        for value in range(256):
            res = []
            for module in (legacy, live):
                cb = module.CByte()
                res.append(_outcome(lambda: (cb.dec_cbyte(value), _ctl_state(cb))[1]))
            if value in (0xAF, 0xBF):
                # intended change (P4a): XID carries an information field (decoder kept nothing before)
                res[0][0]['info'] = True
            if value == 0x97:
                # intended change (KOORDINATION B3): FRMR with F = 1 (see _frmr_f_intended)
                res[0] = (dict(res[0][0], pf=True, mon_str='FRMR+'), res[0][1])
            self.assertEqual(res[0], res[1], hex(value))

    def test_encode_all_flags(self):
        for flag in FRAME_FLAGS + ['SABME', '']:
            for pf in (False, True):
                for nr in (-1, 0, 3, 7, 9):
                    for ns in (-1, 0, 5, 7, 8):
                        res = []
                        for module in (legacy, live):
                            cb = module.CByte()
                            cb.flag, cb.pf, cb.nr, cb.ns = flag, pf, nr, ns
                            res.append(_outcome(lambda: (cb.enc_cbyte(), _ctl_state(cb))[1]))
                        if flag == 'SABME':
                            # intended change (PLAN_PROTOKOLL P2): the legacy codec could not encode
                            # SABME at all ('0x0'/'0x10'); now 0x6F/0x7F, everything else equal
                            res[0][0]['hex'] = hex(0x7F if pf else 0x6F)
                        self.assertEqual(res[0], res[1], (flag, pf, nr, ns))

    def test_presets(self):
        names = ['IcByte', 'RRcByte', 'RNRcByte', 'REJcByte', 'SREJcByte', 'SABMcByte',
                 'DISCcByte', 'DMcByte', 'UAcByte', 'UIcByte', 'FRMRcByte']
        for name in names:
            a, b = legacy.CByte(), live.CByte()
            a.nr = b.nr = 5
            a.ns = b.ns = 2
            getattr(a, name)()
            getattr(b, name)()
            if name == 'FRMRcByte':
                a.pf, a.mon_str = True, 'FRMR+'             # intended change (KOORDINATION B3)
            self.assertEqual(_ctl_state(a), _ctl_state(b), name)
        self.assertEqual(set(legacy.CByte().pac_types), set(live.CByte().pac_types))


class TestPID(unittest.TestCase):
    def test_pac_types(self):
        self.assertEqual(set(legacy.PIDByte().pac_types), set(live.PIDByte().pac_types))

    def test_decode_all_256_values(self):
        for value in range(256):
            pa, pb = legacy.PIDByte(), live.PIDByte()
            pa.decode(value)
            pb.decode(value)
            if value not in pa.pac_types and (value >> 4) & 0x3 in (1, 2):
                # Legacy compared a 3-char slice with 2-char strings, so yy01yyyy/yy10yyyy were never
                # recognised (fixed in live, see test_ax25_pid_l3.py).
                self.assertEqual((pa.flag, pb.flag), ('Unknown PID', 'AX.25 (L3)'), hex(value))
                self.assertEqual((pa.hex, pa.escape), (pb.hex, pb.escape), hex(value))
                continue
            self.assertEqual((pa.hex, pa.flag, pa.escape), (pb.hex, pb.flag, pb.escape), hex(value))


class TestFrames(unittest.TestCase):
    @staticmethod
    def _random_args(rng, pids):
        vias = []
        for _v in range(rng.randint(0, 8)):
            vias.append(_rand_call_str(rng) + ('*' if rng.random() < 0.4 else ''))
        digi_call = vias[rng.randrange(len(vias))].replace('*', '') if vias and rng.random() < 0.3 else ''
        conf = dict(from_call_str=_rand_call_str(rng), to_call_str=_rand_call_str(rng),
                    via_calls=vias, digi_call=digi_call)
        return (conf, rng.choice(FRAME_FLAGS), rng.random() < 0.5, rng.random() < 0.5, rng.choice(pids),
                bytes(rng.randrange(256) for _ in range(rng.randint(0, 256))),
                rng.randint(0, 7), rng.randint(0, 7), rng.random() < 0.2)

    def test_random_frames_encode_decode(self):
        rng = random.Random(4711)
        pids = sorted(live.PIDByte().pac_types)
        for i in range(3000):
            args = self._random_args(rng, pids)
            enc_a, enc_b = _encode(legacy, *args), _encode(live, *args)
            self.assertEqual(enc_a, enc_b, (i, args[:2]))
            if enc_a[0][0] == 'EXC':
                continue
            dec_b = _decode(live, enc_b[0][0])
            self.assertEqual(_xid_intended(_decode(legacy, enc_a[0][0]), dec_b), dec_b, (i, args[:2]))

    def test_mutated_frames_decode(self):
        """ Valid frames with flipped bits and cut ends: reaches far more decoder paths than random bytes """
        rng = random.Random(1234)
        pids = sorted(live.PIDByte().pac_types)
        done = 0
        while done < 3000:
            enc = _encode(legacy, *self._random_args(rng, pids))
            if enc[0][0] == 'EXC':
                continue
            raw = bytearray(enc[0][0])
            for _f in range(rng.randint(1, 3)):
                pos = rng.randrange(len(raw))
                raw[pos] ^= 1 << rng.randrange(8)
            if rng.random() < 0.3:
                raw = raw[:rng.randint(0, len(raw))]
            raw = bytes(raw)
            dec_b = _decode(live, raw)
            self.assertEqual(_xid_intended(_decode(legacy, raw), dec_b), dec_b, raw.hex())
            done += 1

    def test_random_raw_bytes_decode(self):
        rng = random.Random(42)
        for _ in range(5000):
            raw = bytes(rng.randrange(256) for _ in range(rng.randint(0, 40)))
            dec_b = _decode(live, raw)
            self.assertEqual(_xid_intended(_decode(legacy, raw), dec_b), dec_b, raw.hex())

    def test_via_calls_fm_str(self):
        conv = (lambda r: r if r is False else [(c.call_str, bytes(c.hex_str)) for c in r])
        for text in ('', 'MD1ABC', 'md1abc md2def-3', 'MD1ABC  MD2DEF\r\n'):
            a = legacy.via_calls_fm_str(text)
            b = live.via_calls_fm_str(text)
            self.assertEqual(conv(a), conv(b), text)
        # R67 (CORE-114): a call the port cannot send is refused now; the legacy code gave broken address octets
        for text in ('MD1ABCDEFG', 'MD1-X', 'MD1ABC MD2DEF-16'):
            self.assertIs(live.via_calls_fm_str(text), False, text)


if __name__ == '__main__':
    unittest.main()
