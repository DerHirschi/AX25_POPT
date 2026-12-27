"""
Adapter between the Testwache PACSAT protocol tests (tests/test_proto_pacsat_*.py) and the implementation.

The spec (doc/protokolle/PACSAT_BROADCAST.md, header "Code" and section 10) names the modules
ax25/ax25_ft/pacsat/{pb_frame,pfh,pb_store,pb_rx}.py (stage 1) and the planned pb_req.py / pb_tx.py. This file is
the ONE place where the real names are entered: BINDINGS maps a contract name to (module, attribute), the
attribute being a name in that module or a callable(module) -> object that wraps the real API into the contract
below. attribute None = not known yet -> get() returns None -> the tests of that contract are skipped.

Contract (the oracle tests/pacsat_ref.py implements the stateless half with the same signatures):

  crc16(data: bytes) -> int                          CRC-16/XMODEM register value
  decode_broadcast(info: bytes) -> (ok, counter, fields)
        ok bool; counter str|None ('crc_bad', 'crc_swapped', 'block_mode' are spec names and are checked; other
        drop reasons are free); fields dict with file_id, file_type, offset, data (bytes) when ok
  encode_broadcast(file_id, file_type, offset, data) -> bytes     (stage 3 sender, byte mode, no L/E)
  classify(dest: str, pid: int, is_ui: bool) -> 'broadcast'|'request'|'dir'|'dir_request'|None
  decode_request(info) -> dict(cc, file_id, block_size, holes=[(offset, length)]) | None
  encode_request(file_id, block_size, holes) -> bytes             (CC = 2)
  parse_pfh(data, pfh_max=1024) -> None | dict with at least file_number, name, ext (raw, space padded bytes),
        file_size, create_time, modified_time, seu, file_type, body_checksum, header_checksum, body_offset,
        header_sum_ok, items {id: [bytes, ...]}. None = incomplete or invalid; a wrong header checksum is a dict
        with header_sum_ok False. Called WITHOUT a size argument: the parse limit is 2^24 (PB-9 after PB-SPEC-3).
  config_defaults() -> dict                          the receiver's configuration with its defaults (section 11)

  make_receiver(cfg, clock, send, data_dir, mycall='MD1XYZ', paclen=None, rng=None) -> receiver
        cfg: dict of pacsat_cfg keys overriding the defaults; clock: callable -> float seconds (virtual clock,
        also used for "now" in the expire rule); send(dest, pid, info, port, digis): everything PoPT would put on
        the air; data_dir: the PoPT data directory (quarantine data/ft_pacsat/in/<CALL>/, parts
        data/ft_pacsat/part/ below it); paclen: {port: paclen}; rng: random.Random for the request delay.
     receiver.feed(src, dest, pid, info, port='0', ui=True, digis=())   one heard frame
     receiver.housekeeping()                         run timers at clock() (tests call it every virtual second)
     receiver.state(src, port, file_id) -> 'provisional'|'refused'|'active'|'complete'|None
                                                     (None = not known / forgotten; a dropped key is forgotten at
                                                     once, section 4 after PB-SPEC-5)
     receiver.counters() -> dict[str, int]           names of the spec: crc_bad, crc_swapped, block_mode, conflict,
                                                     duplicate; all other names come from DEV-FileTransfer
     receiver.connected_pending(port, flag)          optional: a connected frame waits on the port (3.5.4)

  make_receiver_hooks(cfg, clock, send, data_dir, mycall, paclen, rng, disk_low=None, history=None)
        as make_receiver, plus (names from DEV-FileTransfer, not the spec): disk_low() -> bool (True = less than
        5 % free disk, 3.2 rule 7), history(call, name, size, path) called for each FT history line (3.4).

  requests: stage 2 gate (3.5). The request tests use make_receiver with pb_req_* keys; they run only when this
        binding is not None (pb_req does not exist in stage 1).

  make_server(cfg, clock, send, data_dir, mycall='MD1XYZ', paclen=None, baud=None, maxframe=None) -> server
     server.feed(...), server.housekeeping(), server.counters(), server.connected_pending(port, flag)
     as above; files are taken from data_dir/ft_pacsat/out/.
     server.reports -> [(call, port, detail)]  the reports to the security system (3.6.12 request flood), in the
                                               order sent; in PoPT the same hook is pb_link.security_report

Calls in the tests: MD<n>xxx only; QST-1 is the broadcast destination of the spec.
"""
import importlib
import importlib.util
import unittest

PKG = 'ax25.ax25_ft.pacsat'

# contract name -> (module below PKG, attribute | callable(module) | None while unknown)
BINDINGS = {
    'crc16': ('pb_frame', 'crc16'),
    'decode_broadcast': ('pb_frame', 'decode_broadcast'),
    'encode_broadcast': ('pb_frame', 'encode_broadcast'),
    'classify': ('pb_frame', 'classify'),
    'decode_request': ('pb_frame', 'decode_request'),
    'encode_request': ('pb_frame', 'encode_request'),
    'parse_pfh': ('pfh', 'pfh_fields'),
    'config_defaults': ('pb_rx', 'config_defaults'),
    'make_receiver': ('pb_rx', 'make_receiver'),
    'make_receiver_hooks': ('pb_rx', 'ContractReceiver'),
    'requests': ('pb_req', 'RequestPlanner'),   # stage 2
    'make_server': ('pb_tx', 'make_server'),    # stage 3
}


def module_present(mod):
    try:
        return importlib.util.find_spec(PKG + '.' + mod) is not None
    except (ImportError, ValueError, AttributeError):
        return False


def get(name):
    mod, attr = BINDINGS[name]
    if attr is None or not module_present(mod):
        return None
    module = importlib.import_module(PKG + '.' + mod)
    if callable(attr):
        return attr(module)
    return getattr(module, attr, None)


def available(*names):
    try:
        return all(get(n) is not None for n in names)
    except Exception:  # noqa: BLE001 - a broken import must not break test collection
        return False


def skip_unless(*names):
    return unittest.skipUnless(available(*names),
                               'PACSAT implementation not bound in tests/pacsat_spec_adapter.py: ' + ', '.join(names))


class FakeClock:
    """Virtual clock in seconds; start 2026-12-24 00:00 UTC (spec 2.7)."""

    def __init__(self, start=1798070400.0):
        self.now = float(start)

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


class SendLog:
    """send() target: records (dest, pid, info, port, digis)."""

    def __init__(self):
        self.frames = []

    def __call__(self, dest, pid, info, port='0', digis=()):
        self.frames.append((dest, pid, bytes(info), port, tuple(digis or ())))


# ------------------------------------------------------------------------------- shared test base (stateful)
SERVER = 'MD2ABC'           # broadcasting station in the tests
MYCALL = 'MD1XYZ'           # our station
RX_ON = {'pb_rx_enabled': True, 'pb_rx_ports': ['0']}


class RxBase(unittest.TestCase):
    """
    Receiver under test (contract make_receiver) on a temporary data directory with a virtual clock.
    CFG: overrides on top of RX_ON (use CFG_BASE = {} for the shipped defaults). tearDown checks PB-21 unless
    SENDS_ALLOWED.
    """
    CFG_BASE = RX_ON
    CFG = {}
    PACLEN = {'0': 256, '1': 256}
    SENDS_ALLOWED = False

    def setUp(self):
        import random
        import tempfile
        factory = get('make_receiver')
        if factory is None:
            self.skipTest('make_receiver not bound')
        self._tmp = tempfile.TemporaryDirectory(prefix='popt_pacsat_')
        self.addCleanup(self._tmp.cleanup)
        self.root = self._tmp.name
        self.data_dir = os_path_join(self.root, 'data')
        import os
        os.makedirs(self.data_dir)
        self.clock = FakeClock()
        self.sent = SendLog()
        self.rng = random.Random(53)
        self.rx = self.new_receiver()

    def new_receiver(self, hooks=None, **cfg_more):
        """hooks: dict(disk_low=..., history=...) -> contract make_receiver_hooks (skips if not bound)."""
        cfg = dict(self.CFG_BASE)
        cfg.update(self.CFG)
        cfg.update(cfg_more)
        if hooks:
            factory = get('make_receiver_hooks')
            if factory is None:
                self.skipTest('make_receiver_hooks not bound')
            return factory(cfg, self.clock, self.sent, self.data_dir, MYCALL, dict(self.PACLEN), self.rng, **hooks)
        return get('make_receiver')(cfg, self.clock, self.sent, self.data_dir, mycall=MYCALL,
                                    paclen=dict(self.PACLEN), rng=self.rng)

    def tearDown(self):
        if not self.SENDS_ALLOWED and hasattr(self, 'sent'):
            self.assertEqual(self.sent.frames, [], 'PB-21: the receiver sent frames')

    # -- feeding
    def feed(self, info, src=SERVER, dest='QST-1', pid=0xBB, port='0', ui=True, rx=None):
        (rx or self.rx).feed(src, dest, pid, bytes(info), port=port, ui=ui, digis=())

    def feed_pieces(self, file_bytes, file_id, pieces, src=SERVER, port='0', file_type=0, rx=None):
        """pieces: iterable of (offset, length)."""
        from_ref = _ref()
        for off, ln in pieces:
            self.feed(from_ref.encode_broadcast(file_id, file_type, off, file_bytes[off:off + ln]), src=src,
                      port=port, rx=rx)

    def feed_file(self, file_bytes, file_id, piece=200, order=None, **kw):
        pieces = [(off, piece) for off in range(0, len(file_bytes), piece)]
        if order == 'shuffle':
            self.rng.shuffle(pieces)
        self.feed_pieces(file_bytes, file_id, pieces, **kw)

    def run_for(self, seconds, step=1.0, rx=None):
        end = self.clock.now + seconds
        while self.clock.now < end:
            self.clock.advance(step)
            (rx or self.rx).housekeeping()

    # -- looking
    def state(self, file_id, src=SERVER, port='0'):
        return self.rx.state(src, port, file_id)

    def in_dir(self, call=SERVER):
        return os_path_join(self.data_dir, 'ft_pacsat', 'in', call)

    def quarantine(self, call=SERVER):
        """{name: bytes} of the received files (without the .pfh.json side files)."""
        import os
        folder = self.in_dir(call)
        out = {}
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if not name.endswith('.pfh.json'):
                    with open(os.path.join(folder, name), 'rb') as fh:
                        out[name] = fh.read()
        return out

    def all_files(self):
        """Every regular file below the temporary root, relative paths."""
        import os
        out = []
        for base, _, files in os.walk(self.root):
            for name in files:
                out.append(os.path.relpath(os.path.join(base, name), self.root))
        return out


def base_call(call):
    return call.split('-')[0].upper()


def os_path_join(*parts):
    import os
    return os.path.join(*parts)


def _ref():
    try:
        import pacsat_ref
    except ImportError:
        from tests import pacsat_ref
    return pacsat_ref
