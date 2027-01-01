"""Helpers of the TW-243 blind AX.25 protocol tests (tests/test_proto_ax25_tw243_*.py).

raw_frame() builds any frame byte by byte (modulo 8 or 128, command/response, P/F, DAMA bit), without the product's
encoder, so the peer of a test can send frames the product cannot build itself (127 open modulo-128 frames, TEST,
UI with P, DAMA master frames). TapLink is the scripted-peer link of tests/test_proto_ax25_spec20 that also keeps
the raw bytes A sent, so A's modulo-128 frames can be read with two control octets. Calls MD<n>xxx.
"""
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from tests.test_proto_ax25_spec20 import Link
from tests.test_ax25_l2_two_station_sim import TICK

# control field, AX.25 2.2 section 4.3 (P/F bit 0x10 at modulo 8)
_U = {'SABM': 0x2F, 'SABME': 0x6F, 'DISC': 0x43, 'DM': 0x0F, 'UA': 0x63, 'UI': 0x03, 'TEST': 0xE3, 'FRMR': 0x87}
_S = {'RR': 0, 'RNR': 1, 'REJ': 2, 'SREJ': 3}


def _addr(call, c_bit, last, rbits=0x60):
    return bytes(ord(ch) << 1 for ch in call.ljust(6)) + bytes([(0x80 if c_bit else 0) | rbits | (1 if last else 0)])


def raw_frame(kind, src='MD2BBB', dst='MD1AAA', nr=0, ns=0, pf=False, cmd=True, payload=b'', pid=0xF0,
              modulo=8, dama=False):
    """ raw bytes (no flags, no FCS) of one frame from src to dst.
        cmd: command (destination C bit 1, source C bit 0) or response (the other way round).
        modulo 128: I/S frames with two control octets, source SSID bit 0x40 cleared (EAX marker, PE1CHL).
        dama: source SSID bit 0x20 cleared (frame of a DAMA master, TNN). """
    rbits = 0x60
    if modulo == 128:
        rbits &= ~0x40
    if dama:
        rbits &= ~0x20
    head = _addr(dst, cmd, False) + _addr(src, not cmd, True, rbits)
    if kind in _U:
        ctl = bytes([_U[kind] | (0x10 if pf else 0)])
        body = bytes(payload) if kind in ('UI', 'TEST', 'FRMR') else b''
        if kind == 'UI':
            body = bytes([pid]) + body
        return head + ctl + body
    if modulo == 128:
        b1 = ((nr & 0x7F) << 1) | (1 if pf else 0)
        if kind == 'I':
            return head + bytes([(ns & 0x7F) << 1, b1, pid]) + bytes(payload)
        return head + bytes([(_S[kind] << 2) | 0x01, b1])
    if kind == 'I':
        return head + bytes([((nr & 7) << 5) | (0x10 if pf else 0) | ((ns & 7) << 1), pid]) + bytes(payload)
    return head + bytes([((nr & 7) << 5) | (0x10 if pf else 0) | (_S[kind] << 2) | 0x01])


def decode(raw, modulo=8):
    """ (flag, ns, nr, pf, cmd, payload) of a raw frame, modulo 8 or 128; U frames always with one octet """
    f = AX25Frame()
    try:
        f.decode_ax25frame(bytes(raw), modulo=modulo)
    except Exception:
        f = AX25Frame()
        f.decode_ax25frame(bytes(raw))
    c = f.ctl_byte
    return dict(flag=c.flag, ns=c.ns, nr=c.nr, pf=bool(c.pf), cmd=bool(c.cmd), payload=bytes(f.payload or b''))


class TapLink(Link):
    """ spec20 Link (A against a scripted peer) that also keeps the raw frames A sent: raw_sent [(tick, raw)] """

    def __init__(self, **kw):
        super().__init__(**kw)
        self.raw_sent = []
        orig = self.chan.send

        def send(tick, src, dst, frame):
            if src == 'A':
                self.raw_sent.append((tick, bytes(frame.data_bytes)))
            return orig(tick, src, dst, frame)
        self.chan.send = send

    def send_raw(self, raw, delay_ticks=1):
        self.chan.queue.append((self.sim.tick + delay_ticks, 'A', bytes(raw)))

    def rmark(self):
        return len(self.raw_sent)

    def rsent(self, mark=0, modulo=None):
        """ A's frames since mark, decoded with A's modulo (or the one given): [(time s, dict)] """
        mod = modulo or getattr(self.a, 'modulo', 8)
        return [(t * TICK, decode(r, mod)) for t, r in self.raw_sent[mark:]]

    def now(self):
        return self.sim.tick * TICK
