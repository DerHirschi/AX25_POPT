"""
KOORDINATION>TESTWACHE-204 (extra, Pi 1 read only): the timing of the 1-Wire sensors (DS18B20, ~750 ms per read).

    real bus (Pi 1 only, skipped without /sys/devices/w1_bus_master1): read time per sensor; a heartbeat thread (as
        the core loop / Tk after) must not freeze over FREEZE_MAX_S while the sensor thread reads; the source's
        interval stays exact, also with CPU load of own short nice processes (ended in tearDown)
    simulated (any host): several slow sensors and a short interval - reads never overlap or come twice in a
        round; onewire.sensors asked from many threads at once - one bus read, the others get the cache / 'busy'
        at once (no queue); faulty sensors (I/O error as a CRC fault gives it, the 85 degC power-on value, a sensor
        listed but gone) - nothing blocks, the good sensor keeps its value, the bad one has no value

Nothing on the system is changed: the real bus is only read; faults come from a fake w1 folder of the test (patch
of fnc.one_wire_fnc.ONE_WIRE_PATH) and a mock on the read level. Report lines: GC1W.
"""
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path[:0] = [ROOT, HERE]
import cli  # noqa: F401,E402  (import order)
from automation import sensors  # noqa: E402
from fnc import one_wire_fnc as ow  # noqa: E402

REAL = '/sys/devices/w1_bus_master1'
FREEZE_MAX_S = 0.2
BEAT_S = 0.01
SLOW_READ_S = 0.75
INTERVAL_TOL_S = 0.6            # the manager ticks every 0.5 s: a round starts at most one tick late


def say(text):
    print(f'GC1W {text}', file=sys.stderr)


class Heart:
    """ a thread that should tick every BEAT_S: the largest lateness is the freeze another thread caused """
    def __init__(self):
        self.max_late = 0.0
        self.beats = 0
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        last = time.monotonic()
        while not self._stop.is_set():
            time.sleep(BEAT_S)
            now = time.monotonic()
            self.max_late = max(self.max_late, now - last - BEAT_S)
            self.beats += 1
            last = now

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(2)


def _slaves():
    try:
        with open(os.path.join(REAL, 'w1_master_slaves')) as fh:
            return [s for s in fh.read().split() if ow.is_1wire_device_id(s)]
    except OSError:
        return []


class Load:
    """ n busy processes at nice 19 for at most seconds (own processes of the test, ended on exit) """
    def __init__(self, n, seconds):
        self.n, self.seconds, self.procs = n, seconds, []

    def __enter__(self):
        code = f'import time\nend=time.time()+{self.seconds}\nwhile time.time()<end: pass\n'
        for _ in range(self.n):
            self.procs.append(subprocess.Popen(['nice', '-n', '19', sys.executable, '-c', code]))
        return self

    def __exit__(self, *exc):
        for p in self.procs:
            if p.poll() is None:
                p.kill()
            p.wait(10)


@unittest.skipUnless(os.path.isdir(REAL) and _slaves(), 'needs a real 1-Wire bus (Pi 1)')
class TestRealBus(unittest.TestCase):
    def test_read_time_per_sensor_and_no_freeze(self):
        worst = 0.0
        with Heart() as heart:
            for dev in _slaves():
                times, values = [], []
                for _ in range(3):
                    t0 = time.monotonic()
                    values.append(ow.get_1wire_temperature(dev))
                    times.append(time.monotonic() - t0)
                say(f'read {dev}: {[round(t * 1000) for t in times]} ms, values {[v[0] if v else None for v in values]}')
                worst = max(worst, max(times))
        say(f'real reads in the test thread: heartbeat max late {round(heart.max_late * 1000)} ms '
            f'({heart.beats} beats), slowest read {round(worst * 1000)} ms')
        self.assertLess(heart.max_late, FREEZE_MAX_S, 'a 1-Wire read froze another thread')

    def _manager_run(self, rounds, load=0):
        devs = _slaves()
        cfg = {f'$1wire-{n + 1}': {'device_path': d} for n, d in enumerate(devs)}
        starts, durations = [], []
        real_read = ow.get_1wire_temperature

        def read(dev):
            t0 = time.monotonic()
            if dev == devs[0]:
                starts.append(t0)
            try:
                return real_read(dev)
            finally:
                durations.append(time.monotonic() - t0)
        src = sensors.OneWireSource(get_cfg=lambda: cfg, get_interval=lambda: 5, read_temp=read,
                                    is_device=lambda: True, set_old=lambda *a: None)
        store = sensors.SensorStore()
        mgr = sensors.SensorManager([src], store=store, history=mock.MagicMock(), history_path=None)
        with Heart() as heart, Load(load, 5 * rounds + 6):
            mgr.start()
            try:
                end = time.monotonic() + 5 * rounds + 3
                while time.monotonic() < end and len(starts) < rounds + 1:
                    time.sleep(0.2)
            finally:
                mgr.stop()
        gaps = [b - a for a, b in zip(starts, starts[1:])]
        dev = max((abs(g - 5.0) for g in gaps), default=None)
        say(f'manager load {load}: {len(starts)} rounds, gaps {[round(g, 2) for g in gaps]} s (interval 5 s, max '
            f'deviation {None if dev is None else round(dev, 2)} s), reads {round(max(durations, default=0) * 1000)} '
            f'ms max, heartbeat max late {round(heart.max_late * 1000)} ms; store {store.snapshot()}')
        self.assertGreaterEqual(len(starts), rounds, 'the sensor thread did not read its rounds')
        self.assertLess(heart.max_late, FREEZE_MAX_S, 'the sensor thread froze another thread')
        self.assertLess(dev, INTERVAL_TOL_S + max(durations, default=0), 'the interval drifted')

    def test_manager_interval_no_load(self):
        self._manager_run(3)

    def test_manager_interval_under_load(self):
        self._manager_run(3, load=max(1, (os.cpu_count() or 2)))


def _fake_bus(base, devices):
    """ a fake w1 bus master folder: w1_master_slaves lists every device; a device of {name: text} gets a folder
        with 'temperature' (None: listed only, no folder - the sensor gone) """
    os.makedirs(base, exist_ok=True)
    with open(os.path.join(base, 'w1_master_slaves'), 'w') as fh:
        fh.write(''.join(f'{d}\n' for d in devices))
    with open(os.path.join(base, 'w1_master_max_slave_count'), 'w') as fh:
        fh.write('10\n')
    for dev, text in devices.items():
        if text is None:
            continue
        os.makedirs(os.path.join(base, dev), exist_ok=True)
        with open(os.path.join(base, dev, 'temperature'), 'w') as fh:
            fh.write(text)


GOOD, HOT, GONE, CRC = '28-0000000000a1', '28-0000000000b2', '28-0000000000c3', '28-0000000000d4'
BAD_KIND = {HOT: '85 degC power-on', GONE: 'listed, gone', CRC: 'EIO as with a CRC fault'}


class TestSimulated(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='gc1w_')
        self.addCleanup(lambda: __import__('shutil').rmtree(self.dir, ignore_errors=True))
        self.bus = os.path.join(self.dir, 'w1_bus_master1')
        _fake_bus(self.bus, {GOOD: '21500\n', HOT: '85000\n', GONE: None, CRC: '0\n'})
        real_get = ow.get_str_fm_file

        def get(name):          # the read level: a CRC fault of a DS18B20 makes the kernel answer EIO
            if CRC in str(name) and name.endswith('temperature'):
                time.sleep(SLOW_READ_S)
                raise OSError(5, 'Input/output error')
            return real_get(name)
        for p in (mock.patch.object(ow, 'ONE_WIRE_PATH', self.bus), mock.patch.object(ow, 'get_str_fm_file', get),
                  mock.patch.object(ow, 'is_linux', return_value=True)):
            p.start()
            self.addCleanup(p.stop)

    def _faults(self, devices):
        clear = getattr(ow, 'clear_1wire_state', None)      # R83 fix: the 85 degC count per sensor
        if callable(clear):
            clear()
        """ (problems, seconds) of one sensor manager round and one onewire.sensors read over these devices """
        with open(os.path.join(self.bus, 'w1_master_slaves'), 'w') as fh:     # the bus lists only these
            fh.write(''.join(f'{d}\n' for d in devices))
        cfg = {f'$1wire-{n + 1}': {'device_path': d} for n, d in enumerate(devices)}
        names = {d: f'1wire-{n + 1}' for n, d in enumerate(devices)}
        store = sensors.SensorStore()
        src = sensors.OneWireSource(get_cfg=lambda: cfg, get_interval=lambda: 5, set_old=lambda *a: None)
        mgr = sensors.SensorManager([src], store=store, history=mock.MagicMock(), history_path=None)
        with Heart() as heart:
            t0 = time.monotonic()
            mgr.poll(force=True)
            took = time.monotonic() - t0
        shown = {n: (r['value'], r['status'], r.get('reason', '')) for n, r in store.snapshot().items()}
        from core import onewire_ui_port as op
        answer = op.read_result()
        say(f'faults {sorted(devices)}: sensor manager {took:.2f} s, heartbeat max late {round(heart.max_late * 1000)}'
            f' ms, store {shown}; onewire.sensors {answer}')
        problems = []
        if shown.get(names[GOOD], ())[:2] != (21.5, sensors.OK):
            problems.append(f'sensor manager: good sensor {shown.get(names[GOOD])} instead of (21.5, ok)')
        for bad in (HOT, GONE, CRC):        # GCV-24/25 (+ C): no value and a state that is not 'ok'
            if bad not in names:
                continue
            got = shown.get(names[bad])
            if got is None or got[0] is not None or got[1] == sensors.OK:
                problems.append(f'sensor manager: {bad} ({BAD_KIND[bad]}) shows {got} - wanted no value, an error state')
        readings, notes = answer.get('readings', {}), answer.get('notes')
        if readings.get(GOOD) != '21.5':
            problems.append(f'onewire.sensors: good sensor {readings.get(GOOD)!r} (error {answer.get("error")!r})')
        for bad in (HOT, GONE, CRC):
            if bad not in names:
                continue
            if readings.get(bad) is not None:
                problems.append(f'onewire.sensors: {bad} ({BAD_KIND[bad]}) shows {readings.get(bad)!r} as a reading')
            if not (notes or {}).get(bad):
                problems.append(f'onewire.sensors: no note for {bad} ({BAD_KIND[bad]}): notes {notes!r}')
        self.assertLess(heart.max_late, FREEZE_MAX_S)
        return problems

    def test_faulty_85_and_gone(self):
        self.assertEqual([], self._faults((GOOD, HOT, GONE)), 'faulty 1-Wire sensors (85 degC, gone)')

    def test_faulty_crc(self):
        self.assertEqual([], self._faults((GOOD, CRC)), 'faulty 1-Wire sensor (I/O error as with a CRC fault)')

    def test_short_interval_no_overlap_no_double(self):
        devs = [f'28-00000000{n:04x}' for n in range(8)]          # 8 x 0.75 s > the 5 s floor of the interval
        cfg = {f'$1wire-{n + 1}': {'device_path': d} for n, d in enumerate(devs)}
        running, calls, lock = [0], [], threading.Lock()
        peak = [0]

        def read(dev):
            with lock:
                running[0] += 1
                peak[0] = max(peak[0], running[0])
                calls.append((time.monotonic(), dev))
            time.sleep(SLOW_READ_S)
            with lock:
                running[0] -= 1
            return 20.0, 68.0
        src = sensors.OneWireSource(get_cfg=lambda: cfg, get_interval=lambda: 1, read_temp=read,
                                    is_device=lambda: True, set_old=lambda *a: None)
        mgr = sensors.SensorManager([src], store=sensors.SensorStore(), history=mock.MagicMock(), history_path=None)
        with Heart() as heart:
            mgr.start()
            time.sleep(14)
            mgr.stop(timeout=10)
        rounds, cur = [], []
        for _t, dev in calls:
            if dev == devs[0] and cur:
                rounds.append(cur)
                cur = []
            cur.append(dev)
        rounds.append(cur)
        doubled = [r for r in rounds if len(r) != len(set(r))]
        say(f'short interval: {len(calls)} reads in {len(rounds)} rounds, at once at most {peak[0]}, doubled in a '
            f'round {len(doubled)}, heartbeat max late {round(heart.max_late * 1000)} ms, interval floor '
            f'{src.interval} s')
        self.assertEqual(1, peak[0], 'reads overlapped')
        self.assertEqual([], doubled, 'a sensor read twice in a round')
        self.assertLess(heart.max_late, FREEZE_MAX_S)

    def test_query_from_many_clients_never_queues(self):
        from core import onewire_ui_port as op
        op._last.clear()
        reads = [0]

        def slow_bus():
            reads[0] += 1
            time.sleep(4 * SLOW_READ_S)
            return {GOOD: '21.5'}, 10
        answers, waits = [], []

        def ask():
            t0 = time.monotonic()
            answers.append(op.cached_read(slow_bus))
            waits.append(time.monotonic() - t0)
        first = threading.Thread(target=ask)
        first.start()
        time.sleep(0.2)
        others = [threading.Thread(target=ask) for _ in range(12)]
        for t in others:
            t.start()
        for t in others + [first]:
            t.join(10)
        busy = sum(1 for a in answers if str(a.get('error', '')).startswith('busy'))
        say(f'onewire.sensors x13 at once: bus reads {reads[0]}, busy answers {busy}, waits of the others max '
            f'{round(max(sorted(waits)[:-1]) * 1000)} ms, first {round(max(waits), 2)} s')
        op._last.clear()
        self.assertEqual(1, reads[0], 'the bus was read more than once')
        self.assertLess(max(sorted(waits)[:-1]), 0.2, 'a caller waited for the running read')


if __name__ == '__main__':
    unittest.main()
