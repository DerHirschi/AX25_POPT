"""
Adapter between the Testwache PACSAT protocol tests (tests/test_proto_pacsat_*.py) and the implementation.

The spec (doc/protokolle/PACSAT_BROADCAST.md, header "Code") names the planned modules
ax25/ax25_ft/pacsat/{pb_frame,pfh,pb_store,pb_rx,pb_req,pb_tx}.py but no functions. This file is the ONE place
where the real names are entered once stage 1 exists: BINDINGS maps a contract name to (module, attribute), the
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
  parse_pfh(data, pfh_max=1024, max_size=2 MiB) -> None | dict with at least file_number, name, ext, file_size,
        create_time, modified_time, seu, file_type, body_checksum, header_checksum, body_offset, header_sum_ok,
        items {id: [bytes, ...]}
  config_defaults() -> dict                          the pacsat_cfg section with its defaults (section 11)

  make_receiver(cfg, clock, send, data_dir, mycall='MD1XYZ', paclen=None, rng=None) -> receiver
        cfg: dict of pacsat_cfg keys overriding the defaults; clock: callable -> float seconds (virtual clock,
        also used for "now" in the expire rule); send(dest, pid, info, port, digis): everything PoPT would put on
        the air; data_dir: the PoPT data directory (quarantine data/ft_pacsat/in/<CALL>/, parts
        data/ft_pacsat/part/ below it); paclen: {port: paclen}; rng: random.Random for the request delay.
     receiver.feed(src, dest, pid, info, port='0', ui=True, digis=())   one heard frame
     receiver.housekeeping()                         run timers at clock() (tests call it every virtual second)
     receiver.state(src, port, file_id) -> 'provisional'|'refused'|'active'|'complete'|'dropped'|None
                                                     (None = not known / forgotten)
     receiver.counters() -> dict[str, int]
     receiver.connected_pending(port, flag)          optional: a connected frame waits on the port (3.5.4)

  make_server(cfg, clock, send, data_dir, mycall='MD1XYZ', paclen=None, baud=None, maxframe=None) -> server
     server.feed(...), server.housekeeping(), server.counters(), server.connected_pending(port, flag)
     as above; files are taken from data_dir/ft_pacsat/out/.

Calls in the tests: MD<n>xxx only; QST-1 is the broadcast destination of the spec.
"""
import importlib
import importlib.util
import unittest

PKG = 'ax25.ax25_ft.pacsat'

# contract name -> (module below PKG, attribute | callable(module) | None while unknown)
BINDINGS = {
    'crc16': ('pb_frame', None),
    'decode_broadcast': ('pb_frame', None),
    'encode_broadcast': ('pb_frame', None),
    'classify': ('pb_frame', None),
    'decode_request': ('pb_frame', None),
    'encode_request': ('pb_frame', None),
    'parse_pfh': ('pfh', None),
    'config_defaults': ('pb_rx', None),
    'make_receiver': ('pb_rx', None),
    'make_server': ('pb_tx', None),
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

    def new_receiver(self, **cfg_more):
        cfg = dict(self.CFG_BASE)
        cfg.update(self.CFG)
        cfg.update(cfg_more)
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
