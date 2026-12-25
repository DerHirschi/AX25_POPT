"""Test interface for the UDS1 PRP transport (OPT 29, PRIO 91 S3e), also for DEV-Testwache.

Two PRP ends with the real OPT 29 code (prp/prp_userdb_sync.PRPUserDBSync) and the real PRP frame code
(PRPProtocolHandler.encode_frame / decode_and_dispatch: flag, OPT byte, length, escaping, CRC). Every frame is
kept as bytes on the wire, so a test can count frames and bytes (byte budget incl. PRP frame). The rest of PRP
(handshake, login, rights) is set by hand: identity, login in either direction, the right userdb_sync.

    a, b = PrpEnd('MD1AAA', hub_a), PrpEnd('MD2BBB', hub_b)
    link = Link(a, b)                 # a.peer_call = 'MD2BBB' ...
    a.we_logged_in = True             # a logged in at b
    b.peer_logged_in = True           # b: the peer proved the password here
    link.task()                       # both PRP taskers: the hubs get their senders
    hub_a.fetch('MD2BBB')
    link.pump()                       # deliver until the wire is quiet
    link.wire                         # [(sender_call, frame_bytes), ...]

No PoPT, no ports, no threads. Calls invented (MD<n>xxx).
"""
from types import SimpleNamespace

from prp.prp_const import PRP_VER_USERDB_SYNC
from prp.prp_dec_fnc import unpack_6bit_int_and_bool
from prp.prp_protocol_handler import PRPProtocolHandler
from prp.prp_userdb_sync import PRPUserDBSync

PRP_FRAME_BYTES = 7     # flag 2 + OPT 1 + length 2 + CRC 2 (escaping comes on top)


class _States:
    def __init__(self, end):
        self._end = end

    def get_remote(self, key):
        if key == 'stat_identy':
            return self._end.identy
        if key == 'login_ok':
            return self._end.we_logged_in
        return None

    def get_own(self, key):
        return self._end.peer_logged_in if key == 'login_ok' else None


class PrpEnd:
    """ one PRP link end (a minimal PRPremote) with OPT 29 """

    def __init__(self, own_call, hub, peer_version=PRP_VER_USERDB_SYNC, software='PoPT'):
        self.own_call = own_call
        self.to_call_str = ''
        self.uid = own_call
        self.identy = SimpleNamespace(software=software, version=peer_version)
        self.peer_logged_in = False         # the peer logged in here (own login_ok)
        self.we_logged_in = False           # we logged in at the peer (remote login_ok)
        self.right = True                   # the peer has the PRP right userdb_sync here
        self.right_calls = []               # (call, function) of every rights check
        self.out = []                       # frames this end put into its TX buffer
        self.connection = SimpleNamespace(my_call_str=own_call)
        self.prp_state_manager = _States(self)
        self.prp_auth = SimpleNamespace(login_valid=lambda: self.peer_logged_in)
        self.prp_rights = SimpleNamespace(is_function_allowed=self._allowed)
        self.prp_rx_processor = SimpleNamespace(set_comp_pack_meta=lambda meta: None,
                                                set_last_pack_meta=lambda meta: None)
        self.prp_transport = SimpleNamespace(use_transporter=False)
        for name in ('prp_tx_buffer', 'prp_handshake', 'prp_cli_esc', 'prp_admin'):
            setattr(self, name, None)
        self.prp_userdb_sync = PRPUserDBSync(self, hub_fn=lambda: hub, clock=lambda: 0.0)
        self.prp_protocol = PRPProtocolHandler(self)

    def _allowed(self, call, function):
        self.right_calls.append((call, function))
        return self.right

    def handle_response(self, opt_id, resp_ok=True):
        raise AssertionError(f'OPT 29 needs no response handling (opt {opt_id})')

    def prp_tx(self, opt_id, tx_flag, data, prio=False, compress=True, send_uncompressed=True):
        frame = self.prp_protocol.encode_frame(opt_id, tx_flag, data, compress, send_uncompressed)
        if not frame:
            return False
        self.out.append(bytes(frame))
        return True

    def rx(self, frame: bytes):
        self.prp_protocol.decode_and_dispatch(frame)


class Link:
    """ a <-> b over a list. pump() delivers frame by frame (no reentrance), tap(sender, frame) may change or
    drop a frame (return None) on its way. """

    def __init__(self, a: PrpEnd, b: PrpEnd, tap=None):
        a.to_call_str, b.to_call_str = b.own_call, a.own_call
        self.a, self.b, self.tap = a, b, tap
        self.wire = []

    def task(self):
        self.a.prp_userdb_sync.task()
        self.b.prp_userdb_sync.task()

    def pump(self, max_frames=1000) -> int:
        n = 0
        while n < max_frames:
            for src, dst in ((self.a, self.b), (self.b, self.a)):
                if src.out:
                    frame = src.out.pop(0)
                    break
            else:
                return n
            self.wire.append((src.own_call, frame))
            if self.tap is not None:
                frame = self.tap(src.own_call, frame)
            if frame is not None:
                dst.rx(frame)
            n += 1
        raise AssertionError('wire never got quiet')

    def bytes_from(self, call=None) -> int:
        return sum(len(f) for c, f in self.wire if call is None or c == call)

    def frames_from(self, call=None) -> int:
        return sum(1 for c, _f in self.wire if call is None or c == call)


def frame_opt(frame: bytes) -> tuple:
    """ (opt_id, tx_flag, compressed) of a wire frame """
    return unpack_6bit_int_and_bool(frame[2:3])
