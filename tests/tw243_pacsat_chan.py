"""
TW-243 (DEV-Testwache, R83): one virtual PACSAT channel for the blind tests tests/test_tw243_pacsat_*.py.

Any number of PoPT servers (contract make_server) and receivers (contract make_receiver) of
tests/pacsat_spec_adapter.py share one port '0' and one virtual clock. Whatever one station sends is heard by every
other station (servers hear foreign frames for their quiet time and requests addressed to them); a loss function
can drop frames on the way to a station. Nothing goes on the air. Calls MD<n>xxx only.
"""
import hashlib
import os
import random
import shutil
import tempfile

try:
    import pacsat_ref as ref
    import pacsat_spec_adapter as adapter
except ImportError:
    from tests import pacsat_ref as ref
    from tests import pacsat_spec_adapter as adapter


class Channel:
    def __init__(self, test, start=1_000_000.0):
        self.test = test
        self.root = tempfile.mkdtemp(prefix='popt_tw243_pb_')
        test.addCleanup(shutil.rmtree, self.root, True)
        self.clock = adapter.FakeClock(start)
        self.stations = {}          # call -> object with feed/housekeeping
        self.kind = {}
        self.dirs = {}
        self.air = []               # (src, dest, pid, info, digis) not yet delivered
        self.log = []               # (time, src, dest, pid, info, digis) everything sent
        self.loss = None            # loss(src, dest_station, frame) -> True = drop
        self.heard_via = {}         # station -> digis it hears on frames of src (simulates a digi on the way)

    def _sender(self, call):
        def send(dest, pid, info, port='0', digis=()):
            frame = (call, dest, pid, bytes(info), tuple(digis or ()))
            self.air.append(frame)
            self.log.append((self.clock(),) + frame)
            return True
        return send

    def data_dir(self, call):
        path = os.path.join(self.root, call.lower(), 'data')
        os.makedirs(path, exist_ok=True)
        self.dirs[call] = path
        return path

    def add_server(self, call, files, cfg=None, paclen=256, baud=9600, maxframe=7):
        """files: {name: bytes} put into data/ft_pacsat/out/ in this order (mtime ascending)"""
        data = self.data_dir(call)
        out = os.path.join(data, 'ft_pacsat', 'out')
        os.makedirs(out, exist_ok=True)
        for n, (name, body) in enumerate(files.items()):
            path = os.path.join(out, name)
            with open(path, 'wb') as fh:
                fh.write(body)
            os.utime(path, (1000 + n, 1000 + n))
        conf = dict(pb_tx_enabled=True, pb_tx_ports=['0'], pb_tx_max_size=16 * 1024 * 1024 - 1)
        conf.update(cfg or {})
        srv = adapter.get('make_server')(conf, self.clock, self._sender(call), data, mycall=call,
                                         paclen={'0': paclen}, baud={'0': baud}, maxframe={'0': maxframe})
        self.stations[call] = srv
        self.kind[call] = 'server'
        return srv

    def add_receiver(self, call, cfg=None, paclen=256, seed=53):
        data = self.data_dir(call)
        conf = dict(pb_rx_enabled=True, pb_rx_ports=['0'], pb_rx_max_size=16 * 1024 * 1024 - 1)
        conf.update(cfg or {})
        rcv = adapter.get('make_receiver')(conf, self.clock, self._sender(call), data, mycall=call,
                                           paclen={'0': paclen}, rng=random.Random(seed))
        self.stations[call] = rcv
        self.kind[call] = 'receiver'
        return rcv

    def deliver(self):
        while self.air:
            src, dest, pid, info, digis = self.air.pop(0)
            for call, st in self.stations.items():
                if call == src:
                    continue
                if self.loss is not None and self.loss(src, call, (dest, pid, info)):
                    continue
                st.feed(src, dest, pid, info, port='0', ui=True, digis=self.heard_via.get(call, digis))

    def run(self, seconds, until=None, every=10):
        for sec in range(int(seconds)):
            self.clock.advance(1)
            for st in self.stations.values():
                st.housekeeping()
            self.deliver()
            if until is not None and sec % every == 0 and until():
                return sec
        return None

    # ---- looking
    def quarantine(self, receiver, source):
        """{name: bytes} in data/ft_pacsat/in/<SOURCE base call>/ of the receiver"""
        folder = os.path.join(self.dirs[receiver], 'ft_pacsat', 'in', adapter.base_call(source))
        out = {}
        if os.path.isdir(folder):
            for name in os.listdir(folder):
                if not name.endswith('.pfh.json'):
                    with open(os.path.join(folder, name), 'rb') as fh:
                        out[name] = fh.read()
        return out

    def bodies(self, receiver, source):
        return {hashlib.sha256(b).hexdigest() for b in self.quarantine(receiver, source).values()}

    def sent(self, src=None, dest=None):
        return [f for f in self.log if (src is None or f[1] == src) and (dest is None or f[2].upper() == dest)]

    def broadcasts(self, src):
        out = []
        for _t, s, dest, pid, info, _digis in self.log:
            if s == src and pid == 0xBB and dest.upper() == 'QST-1':
                ok, counter, fields = ref.decode_broadcast(info)
                self.test.assertTrue(ok, counter)
                out.append(fields)
        return out

    def requests(self, src):
        return [(dest, ref.decode_request(info), digis) for _t, s, dest, pid, info, digis in self.log
                if s == src and pid == 0xBB and dest.upper() != 'QST-1']


def sha(body):
    return hashlib.sha256(body).hexdigest()


def random_body(size, seed):
    rnd = random.Random(seed)
    return bytes(rnd.getrandbits(8) for _ in range(size))
