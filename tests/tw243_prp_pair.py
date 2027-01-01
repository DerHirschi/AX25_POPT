"""TW-243: a real PRP pair for blind protocol tests (tests/test_proto_prp_tw243*.py).

Two NetRomL4Session objects with real PRPremote (as tests/test_prp_netrom_l4), connected by a fake engine that
keeps every frame with its sender. a = client MD1PRA, b = server MD2PRB. The engine can hold frames (hold=True),
so a test can answer in place of the other side with raw frames. Frames are read back byte by byte after
doc/protokolle/prp.md chapter 2 (flag, OPT, LEN, payload, CRC; escaping; F2 = LZHUF). Calls MD<n>xxx.
"""
import datetime
import hashlib
from collections import deque
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from ax25.ax25_l2.ax25dec_enc import AX25Frame
from ax25.ax25_netrom.l4_session import NetRomL4Session
from cli.cliStationIdent import get_station_id_obj
from fnc.lzhuf import LZHUF_Comp
from prp.prp_const import PRP_VER_ADM_SIG

CLIENT, SERVER = 'MD1PRA', 'MD2PRB'
PW_SHA256 = hashlib.sha256(b'geheim-tw243').hexdigest()
IDENT = '{PoPT-' + PRP_VER_ADM_SIG + '-4}'


def _cli(_sess):
    c = mock.Mock()
    c.call_unproven = lambda: False
    c.get_own_stat_identy = lambda: get_station_id_obj(IDENT)
    return c


class Engine:
    def __init__(self):
        self.peer = {}
        self.name = {}
        self.sent = []              # (sender name, bytes)
        self.hold = False
        self.disconnected = []

    def l4_send(self, cir, data):
        self.sent.append((self.name[id(cir)], bytes(data)))
        if not self.hold:
            self.peer[id(cir)].receive_netrom_data(bytes(data))
        return True

    def l4_disconnect(self, cir):
        self.disconnected.append(self.name[id(cir)])


class Pair:
    def __init__(self, entries=None):
        """ entries: {call: dict of UserDB fields} over the defaults (rights admin, PRP password, not blocked) """
        self.eng = eng = Engine()
        entries = entries or {}

        def entry(call, add_new=True):
            fields = dict(Encoding='UTF-8', Language=0, blocked=False, rights='admin', auth_password='geheim-tw243',
                          prp_pw_sha256=PW_SHA256, prp_auto_login=True)
            fields.update(entries.get(str(call).upper(), {}))
            return mock.MagicMock(**fields)
        conn_manager = SimpleNamespace(l4_sessions={})
        user_db = SimpleNamespace(get_entry=entry)

        def core():
            popt = mock.MagicMock()
            popt.connection_manager = conn_manager
            popt.userDB = user_db
            popt.get_routing_engine = lambda: eng
            popt.get_gui = lambda: None
            return popt
        with mock.patch.object(NetRomL4Session, '_init_cli', lambda s: setattr(s, 'cli', _cli(s))):
            self.a = NetRomL4Session(core(), SERVER, CLIENT)      # (dest_call, own_call)
            self.b = NetRomL4Session(core(), CLIENT, SERVER)
        for sess, name in ((self.a, 'a'), (self.b, 'b')):
            sess.circuit = SimpleNamespace(state=2, tx_in=deque(), numtx=0)
            eng.name[id(sess.circuit)] = name
        self.b._incoming_conn = True
        eng.peer[id(self.a.circuit)] = self.b
        eng.peer[id(self.b.circuit)] = self.a

    def pump(self, n=20):
        for _ in range(n):
            self.a.cron()
            self.b.cron()

    def mark(self):
        return len(self.eng.sent)

    def frames(self, who, since=0):
        """ PRP frames of one side since mark: [dict(opt, f1, f2, payload)] (payload unescaped, unpacked) """
        # one byte stream per side: the L4 session may split a PRP frame over two sends
        return parse_frames(b''.join(data for name, data in self.eng.sent[since:] if name == who))

    def inject(self, to, opt, f1, payload, compress=False):
        """ a raw PRP frame to one side (as if the other side had sent it) """
        sess = self.a if to == 'a' else self.b
        raw = bytes(sess.prp.prp_protocol.encode_frame(opt, f1, payload, compress=compress))
        sess.receive_netrom_data(raw)

    def handshake(self):
        self.a.prp.manual_handshake()
        self.pump(20)
        return self.a.prp.is_handshake and self.b.prp.is_handshake

    def logged_in(self):
        self.handshake()
        assert self.a.prp.get_rem_state_by_key('login_ok'), 'auto login failed'
        return self


def _unescape(body):
    return body.replace(b'\x8f\x92', b'\x8d').replace(b'\x8f\x9b', b'\x8f')


def parse_frames(data):
    """ all complete PRP frames in a byte string (no CRC check: our own test reads frames the product sent) """
    out = []
    i = 0
    data = bytes(data)
    while True:
        i = data.find(b'\x8d\x81', i)
        if i < 0 or i + 5 > len(data):
            return out
        opt = data[i + 2]
        ln = int.from_bytes(data[i + 3:i + 5], 'little')
        end = i + 5 + ln + 2
        if end > len(data):
            return out
        payload = _unescape(data[i + 5:i + 5 + ln])
        if opt & 0x80:
            payload = bytes(LZHUF_Comp().decode(payload))
        out.append(dict(opt=opt & 0x3F, f1=bool(opt & 0x40), f2=bool(opt & 0x80), payload=payload,
                        raw=data[i:end]))
        i = end


def mon_conf(port=0, frm='MD3ABC', to='MD4ABC', text=b'Hallo'):
    """ frame conf as the port hands it to the remote monitor """
    frame = AX25Frame(dict(from_call_str=frm, to_call_str=to, via_calls=[], axip_add=('', 0)))
    frame.ctl_byte.IcByte()
    frame.pid_byte.pac_types[0xF0]()
    frame.payload = text
    frame.encode_ax25frame()
    conf = frame.get_frame_conf()
    conf.update(tx=False, port=port, rx_time=datetime.datetime.now(), uid=f'{frm}:{to}')
    return conf


def mon_calls(frame):
    """ (port, from, to) of a monitor frame (OPT 0-19): 3 byte BCD time + raw AX.25 frame """
    ax = AX25Frame()
    ax.decode_ax25frame(frame['payload'][3:])
    return frame['opt'], ax.from_call.call_str, ax.to_call.call_str


def batch_inner(frame):
    """ inner PRP frames of a batch frame (OPT 63) """
    return parse_frames(frame['payload'])
