"""
Helpers of the DEV-Testwache digipeater tests R83 (KOORDINATION>TESTWACHE-237, doc/protokolle/digipeater.md).
Not a test module itself (no test_ prefix).

- raw_frame(): an AX.25 2.2 frame built byte by byte from the spec (section 3.12 of AX.25 2.2), independent of
  PoPT's encoder: address octets (call shifted left, SSID octet 0b CRRSSID0 with the reserved bits 1, C/H bit in
  bit 7, extension bit on the last address), control (1 or 2 octets), PID, information.
- Repeater: a foreign plain L2 digi on the simulated channel (sets its H bit in the raw frame, nothing else).
- MultiHopSim: tests/digi_sim.py with the path A - MD4XXA - D - MD4XXB - C (A and C hear only their foreign digi,
  the foreign digis hear D).
- EchoNodeSim: tests/node_e2e_sim.py (real port, AX25Conn, ConnectionManager) where D hears every frame it sends
  again after ECHO_S on its receiving port (other port of the same channel, full-duplex radio, AXIP loop).
Calls are free inventions (MD<n>xxx).
"""
from portgroup_sim import Radio, decode
from digi_sim import DigiSim
from node_e2e_sim import NodeSim

FOREIGN_A = 'MD4XXA'
FOREIGN_B = 'MD4XXB'


def _split(call):
    if '-' in call:
        base, ssid = call.split('-')
        return base, int(ssid)
    return call, 0


def addr(call, last=False, bit7=False):
    base, ssid = _split(call)
    out = bytes((ord(c) << 1) for c in base.ljust(6))
    return out + bytes([(0x80 if bit7 else 0) | 0x60 | (ssid << 1) | (1 if last else 0)])


def raw_frame(src, dst, vias=(), h=(), ctl=b'\x03', pid=0xF0, info=b'', cmd=True):
    """ cmd True: command (destination C bit 1, source C bit 0), False: response (AX.25 2.2 6.1.2) """
    vias = list(vias)
    out = addr(dst, bit7=cmd) + addr(src, last=not vias, bit7=not cmd)
    for i, v in enumerate(vias):
        out += addr(v, last=i == len(vias) - 1, bit7=i in h)
    out += bytes(ctl)
    if pid is not None:
        out += bytes([pid])
    return out + bytes(info)


# control octets (AX.25 2.2 4.3); P/F bit 0x10 (modulo 8)
def ctl_u(flag, pf=True):
    base = dict(SABM=0x2F, SABME=0x6F, DISC=0x43, DM=0x0F, UA=0x63, UI=0x03)[flag]
    return bytes([base | (0x10 if pf else 0)])


def ctl_i8(ns, nr, p=False):
    return bytes([(nr << 5) | (0x10 if p else 0) | (ns << 1)])


def ctl_rr8(nr, pf=False):
    return bytes([(nr << 5) | (0x10 if pf else 0) | 0x01])


def ctl_i128(ns, nr, p=False):
    return bytes([ns << 1, (nr << 1) | (1 if p else 0)])


def ctl_rr128(nr, pf=False):
    return bytes([0x01, (nr << 1) | (1 if pf else 0)])


def path_str(frame):
    return ','.join(ca.call_str + ('*' if ca.c_bit else '') for ca in frame.via_calls)


def set_h(raw, index):
    """ the H bit of via number index set in a raw frame (AX.25 2.2: bit 7 of the SSID octet) """
    b = bytearray(raw)
    b[14 + 7 * index + 6] |= 0x80
    return bytes(b)


def vias_of(raw):
    """ [(call, H)] of the raw frame's repeater entries, read byte by byte """
    out = []
    i = 14
    if raw[13] & 1:
        return out
    while True:
        chunk = raw[i:i + 7]
        call = ''.join(chr(c >> 1) for c in chunk[:6]).strip()
        ssid = (chunk[6] >> 1) & 0x0F
        out.append((f'{call}-{ssid}' if ssid else call, bool(chunk[6] & 0x80)))
        if chunk[6] & 1:
            return out
        i += 7


class Repeater:
    """ a plain foreign L2 digi: repeats a frame when its call is the first entry without H bit """

    def __init__(self, sim, name, call, baud=1200):
        self.call = call
        self.heard = []
        self.sent = []
        self.radio = sim.medium.add(Radio(name, baud=baud), self._rx)

    def _rx(self, raw):
        raw = bytes(raw)
        self.heard.append(raw)
        for i, (call, h) in enumerate(vias_of(raw)):
            if h:
                continue
            if call == self.call:
                out = set_h(raw, i)
                self.sent.append(out)
                self.radio.send(out)
            return


class MultiHopSim(DigiSim):
    """ A - MD4XXA - D - MD4XXB - C, A's path MD4XXA, MD2DIG-1, MD4XXB """

    def __init__(self, **kw):
        kw.setdefault('a_via', None)
        super().__init__(**kw)
        self.a.via_calls = [FOREIGN_A, self.digi_call, FOREIGN_B]
        for key in list(self.medium.links):
            if 'A' in key or 'C' in key:
                del self.medium.links[key]
        self.rep_a = Repeater(self, 'XA', FOREIGN_A)
        self.rep_b = Repeater(self, 'XB', FOREIGN_B)
        self.medium.link('A', 'XA')
        self.medium.link('C', 'XB')
        for pid in self.ports:
            self.medium.link('XA', f'D{pid}')
            self.medium.link('XB', f'D{pid}')


class EchoNodeSim(NodeSim):
    """ NodeSim where every frame D sends comes back to D's receiving port after ECHO_S (own repeat heard) """
    ECHO_S = 0.2

    def __init__(self, echo=True, **kw):
        super().__init__(**kw)
        self.echo = echo
        self._echo_due = []
        self.echoes = []
        for pid, port in self.ports.items():
            orig = port.tx_out

            def tx_out(fr, ch=0, orig=orig):
                orig(fr, ch)
                if self.echo:
                    self._echo_due.append((self.clock.now + self.ECHO_S, bytes(fr.data_bytes)))
            port.tx_out = tx_out

    def hear(self, raw):
        """ D hears raw on its receiving port now """
        self.echoes.append(bytes(raw))
        self._d_rx(self.ports[self.mh_port], bytes(raw))

    def step(self):
        due = [r for t, r in self._echo_due if t <= self.clock.now]
        self._echo_due = [(t, r) for t, r in self._echo_due if t > self.clock.now]
        for raw in due:
            self.hear(raw)
        super().step()

    def d_sent(self):
        return [t.raw for t in self.medium.log if t.sender.startswith('D')]


def decoded(raw):
    return decode(bytes(raw))
