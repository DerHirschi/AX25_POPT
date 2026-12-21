"""
PRIO 45a: TNC probe when a serial KISS port opens (ax25/ax25_ports/tnc_probe.py, off by default).
Radio rule of the coordination: a CR or an empty line must never make a TNC send a frame. Checked against
* a fake TAPR-like TNC (own model of the documented behaviour: COMMAND ^C, CANLINE ^X, SENDPAC CR, converse
  sends every line even an empty one, transparent sends any byte after a pause unless it is the guard pattern
  "1 s silence, ^C ^C ^C, 1 s silence", KISS ON is stored in the TNC),
* the TF behaviour of PoPT's own TNC2 emulator (TncSession: terminal mode sends a data line on channel 0),
* a KISS-only device and a dead line.
Nothing here touches real hardware.
"""
import cli  # noqa: F401  (import order: avoids circular imports)
import unittest
from unittest import mock

from ax25.ax25_l2.ax25Kiss import Kiss
from ax25.ax25_ports import ax25Port_KISS, tnc_probe
from ax25.ax25_ports.ax25Port_KISS import KISSSerial
from ax25.ax25_ports.tnc_emu.session import TncSession
from ax25.ax25_ports.tnc_probe import TncProbe, serial_io, KISS_EXIT, SILENT, COMMAND, TERMINAL, TF, TAPR
from tests.tnc_emu_fake import FakeAdapter

CR = 0x0D


class Clock:
    def __init__(self):
        self.now = 100.0

    def __call__(self):
        return self.now


class FakeTapr:
    """ TAPR-like TNC2 firmware, as documented for users (no foreign code) """
    BANNER = b'\r\nTNC2 test firmware 1.1.9\r\n'

    def __init__(self, mode='converse', kiss_on=False, power_on=True):
        self.mode = mode
        self.kiss_on = kiss_on          # stored in the TNC (battery RAM)
        self.stored_writes = 0          # commands that change a stored setting
        self.tx = []                    # frames the TNC would send on the air
        self.out = bytearray()
        self.line = bytearray()
        self.pending = []               # transparent mode: (time, byte) not sent yet
        self.last_rx = -10.0
        if mode == 'command' and power_on:
            self.out += self.BANNER + b'cmd:'           # just switched on: banner and prompt

    def _prompt(self):
        self.out += b'\r\ncmd:'

    def feed(self, data, now):
        for byte in bytes(data):
            self._byte(byte, now)
            self.last_rx = now

    def _byte(self, byte, now):
        if self.mode == 'kiss':
            self.line.append(byte)
            if KISS_EXIT in self.line:
                self.line.clear()
                self.mode = 'command'
                self._prompt()
            return
        if self.mode == 'transparent':
            if not self.pending:
                self.pending_gap = now - self.last_rx
            self.pending.append(byte)
            return
        if self.mode == 'converse':
            if byte == 0x03:
                self.mode = 'command'
                self._prompt()
            elif byte == 0x18:
                self.line.clear()
            elif byte == CR:
                self.tx.append(bytes(self.line))        # an empty line goes out too
                self.line.clear()
            else:
                self.line.append(byte)
            return
        # command mode
        if byte == 0x03:
            return
        if byte == 0x18:
            self.line.clear()
        elif byte == CR:
            self._execute(bytes(self.line).decode('latin-1').strip().upper())
            self.line.clear()
        else:
            self.line.append(byte)

    def _execute(self, cmd):
        if cmd == 'VERSION':
            self.out += b'\r\nTNC2 test firmware 1.1.9'
        elif cmd == 'KISS ON':
            self.kiss_on = True
            self.stored_writes += 1
        elif cmd == 'RESTART':
            if self.kiss_on:
                self.mode = 'kiss'
                self.line.clear()
                return
            self.out += self.BANNER
        elif cmd in ('CONV', 'K'):
            self.mode = 'converse'
            return
        elif cmd:
            self.out += b'\r\n?EH'
        self._prompt()

    def tick(self, now):
        if self.mode == 'transparent' and self.pending and now - self.last_rx >= 1.0:
            guard = (bytes(self.pending) == b'\x03\x03\x03' and self.pending_gap >= 1.0)
            if guard:
                self.mode = 'command'
                self._prompt()
            else:
                self.tx.append(bytes(self.pending))     # PACTIME: whatever was typed goes out
            self.pending = []


class FakeTf:
    """ TF behaviour from PoPT's TNC2 emulator (terminal mode, ESC @K, C0 FF C0), MYCALL set: a data line on
        channel 0 would be sent as UI frame """
    def __init__(self, echo=True, kiss=False):
        self.adapter = FakeAdapter()
        self.session = TncSession(self.adapter, {'start_mode': 'terminal'}, kiss_handler=self)
        self.session.client_connected(True)
        self.session.feed(b'\x1bI MD1ABC\r' + (b'' if echo else b'\x1bE 0\r'))
        if kiss:
            self.session.feed(b'\x1b@K\r')
        self.session.take_output()
        self.kiss_bytes = bytearray()

    def feed(self, data, now=0.0):
        if self.session.mode == 'kiss':           # KissHandler role of the emulator
            self.kiss_bytes += data
            if KISS_EXIT in self.kiss_bytes:
                self.kiss_bytes.clear()
                self.session._set_mode('terminal')
            return
        self.session.feed(data)

    def tick(self, now):
        pass

    @property
    def out(self):
        return self.session._out

    @property
    def tx(self):
        return self.adapter.ui + self.adapter.sent

    @property
    def mode(self):
        return self.session.mode


class Silent:
    """ KISS-only device (bytes outside frames dropped, C0 FF C0 ignored) or a dead line """
    def __init__(self):
        self.out, self.tx = bytearray(), []

    def feed(self, data, now):
        pass

    def tick(self, now):
        pass


class Line:
    """ write/listen of the probe against a fake device, simulated time """
    def __init__(self, device):
        self.device, self.clock = device, Clock()

    def write(self, data):
        self.device.feed(data, self.clock.now)

    def listen(self, seconds):
        self.clock.now += seconds
        self.device.tick(self.clock.now)
        got = bytes(self.device.out)
        self.device.out.clear()
        return got

    def probe(self, kiss_exit=False, banner=None):
        if banner is None:
            banner = self.listen(1.0)                   # KISSSerial.init reads the banner first
        probe = TncProbe(self.write, self.listen)
        result = probe.run_kiss_exit(banner) if kiss_exit else probe.run(banner)
        return probe, result


def no_cr_before(sent: bytes, marker: bytes) -> bool:
    """ no CR in what the probe sent before marker (marker missing: none at all) """
    pos = sent.find(marker)
    head = sent if pos < 0 else sent[:pos]
    return CR not in head


class TestFakesAreStrict(unittest.TestCase):
    """ the fakes do send on a bare CR / typed bytes: otherwise the radio tests below prove nothing """
    def test_tapr_converse_sends_empty_line(self):
        tnc = FakeTapr('converse')
        tnc.feed(b'\r', 0)
        self.assertEqual(tnc.tx, [b''])

    def test_tapr_transparent_sends_bytes(self):
        line = Line(FakeTapr('transparent'))
        line.write(b'\x1b')
        line.listen(2)
        self.assertEqual(line.device.tx, [b'\x1b'])

    def test_tf_terminal_sends_line(self):
        tnc = FakeTf()
        tnc.feed(b'\r')
        self.assertEqual(len(tnc.tx), 1)


class TestTaprLike(unittest.TestCase):
    def check(self, mode):
        line = Line(FakeTapr(mode))
        probe, result = line.probe()
        self.assertEqual(line.device.tx, [], f'{mode}: the TNC sent a frame')
        self.assertEqual((result.mode, result.firmware), (COMMAND, TAPR))
        self.assertEqual(result.version, 'TNC2 test firmware 1.1.9')
        self.assertTrue(no_cr_before(bytes(probe.sent), b'VERSION'))
        self.assertTrue(bytes(probe.sent).startswith(b'\x03\x03\x03'))
        self.assertEqual(line.device.stored_writes, 0)
        return probe

    def test_converse_sends_nothing(self):
        self.check('converse')

    def test_transparent_guard_sends_nothing(self):
        self.check('transparent')

    def test_command_mode(self):
        self.check('command')

    def test_command_mode_without_proof_sends_no_cr(self):
        line = Line(FakeTapr('command', power_on=False))
        probe, result = line.probe()
        self.assertEqual(result.mode, SILENT)
        self.assertNotIn(CR, bytes(probe.sent))
        self.assertEqual(line.device.tx, [])

    def test_kiss_stays_kiss_without_option(self):
        line = Line(FakeTapr('kiss', kiss_on=True))
        probe, result = line.probe()
        self.assertEqual(result.mode, SILENT)
        self.assertEqual(line.device.mode, 'kiss')
        self.assertNotIn(CR, bytes(probe.sent))
        self.assertNotIn(KISS_EXIT, bytes(probe.sent))

    def test_kiss_exit_and_back(self):
        line = Line(FakeTapr('kiss', kiss_on=True))
        probe, result = line.probe(kiss_exit=True)
        self.assertEqual((result.mode, result.firmware, result.version),
                         (COMMAND, TAPR, 'TNC2 test firmware 1.1.9'))
        self.assertTrue(result.kiss_exit)
        self.assertTrue(result.back_in_kiss)
        self.assertEqual(line.device.mode, 'kiss')
        self.assertEqual((line.device.tx, line.device.stored_writes), ([], 0))
        self.assertIn('KISS again', result.text())

    def test_kiss_exit_fails_is_reported(self):
        line = Line(FakeTapr('kiss', kiss_on=False))       # KISS not stored: RESTART does not bring it back
        _probe, result = line.probe(kiss_exit=True)
        self.assertFalse(result.back_in_kiss)
        self.assertEqual(line.device.tx, [])
        self.assertIn('NOT back in KISS', result.text())


class TestTheFirmware(unittest.TestCase):
    def test_terminal_mode(self):
        line = Line(FakeTf())
        probe, result = line.probe()
        self.assertEqual(line.device.tx, [])
        self.assertEqual((result.mode, result.firmware), (TERMINAL, TF))
        self.assertEqual(result.version, 'PoPT TNC2-EMU (TF2.7 compatible)')
        self.assertTrue(no_cr_before(bytes(probe.sent), b'\x1bV\r'))

    def test_echo_off_is_silent_and_sends_no_cr(self):
        line = Line(FakeTf(echo=False))
        probe, result = line.probe()
        self.assertEqual(result.mode, SILENT)
        self.assertNotIn(CR, bytes(probe.sent))
        self.assertEqual(line.device.tx, [])
        self.assertFalse(line.device.session._line)         # nothing left in the input line

    def test_kiss_exit_and_back(self):
        line = Line(FakeTf(kiss=True))
        _probe, result = line.probe(kiss_exit=True)
        self.assertEqual((result.mode, result.firmware), (TERMINAL, TF))
        self.assertTrue(result.back_in_kiss)
        self.assertEqual(line.device.mode, 'kiss')
        self.assertEqual(line.device.tx, [])


class TestSilent(unittest.TestCase):
    def test_kiss_only_device(self):
        line = Line(Silent())
        probe, result = line.probe(kiss_exit=True, banner='\r\n')
        self.assertEqual((result.mode, result.firmware, result.version), (SILENT, '', ''))
        self.assertFalse(result.kiss_exit)
        self.assertIsNone(result.back_in_kiss)
        self.assertEqual(bytes(probe.sent), b'\x03\x03\x03\x18\x1b\x18' + KISS_EXIT + b'\x03\x03\x03\x18\x1b\x18')

    def test_banner_first_line(self):
        _probe, result = Line(Silent()).probe(banner='\r\n*** TNC2 banner ***\r\ncmd:')
        self.assertEqual(result.banner, 'TNC2 banner')


class FakeSerial:
    """ pyserial stand-in over a fake TNC, time simulated by the read timeout """
    clock = None
    tnc = None

    def __init__(self, *args, **kwargs):
        self.timeout = kwargs.get('timeout')
        self.closed = False

    def write(self, data):
        self.tnc.feed(data, self.clock.now)

    def read(self, size=1):
        self.clock.now += self.timeout or 0
        self.tnc.tick(self.clock.now)
        got = bytes(self.tnc.out[:size])
        del self.tnc.out[:size]
        return got

    def readall(self):
        return self.read(4096)

    def flush(self):
        pass

    def close(self):
        self.closed = True


class TestSerialIo(unittest.TestCase):
    def test_timeout_restored(self):
        FakeSerial.clock, FakeSerial.tnc = Clock(), FakeTapr('command')
        dev = FakeSerial(timeout=0.4)
        write, listen = serial_io(dev, clock=FakeSerial.clock)
        write(b'VERSION\r')
        self.assertIn(b'test firmware', listen(0.5))
        self.assertEqual(dev.timeout, 0.4)


class TestKissSerialPort(unittest.TestCase):
    """ KISSSerial.init with the probe switched on (and off: no byte of the probe) """
    def setUp(self):
        FakeSerial.clock = Clock()
        for target, name, kw in ((ax25Port_KISS.time, 'sleep', {}),
                                 (ax25Port_KISS, 'is_macos', {'return_value': False}),
                                 (tnc_probe.time, 'monotonic', {'side_effect': FakeSerial.clock})):
            p = mock.patch.object(target, name, **kw)
            p.start()
            self.addCleanup(p.stop)

    def port(self, cfg):
        port = object.__new__(KISSSerial)
        port.port_id = 0
        port._logTag = 'Port 0: '
        port._port_param = ('/dev/fake', 9600)
        port._port_cfg = dict(cfg)
        port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [(b'\x1b@K', True)], 'parm_set_kiss_param': False})
        port.device = None
        port.device_is_running = False
        port._loop_is_running = True
        port._init_kiss_rx()
        return port

    def init(self, port, tnc):
        FakeSerial.tnc = tnc
        with mock.patch.object(ax25Port_KISS.serial, 'Serial', side_effect=FakeSerial):
            KISSSerial.init(port)

    def test_off_by_default(self):
        port = self.port({})
        tnc = FakeTf()
        self.init(port, tnc)
        self.assertIsNone(port.tnc_info)
        self.assertEqual(tnc.mode, 'kiss')                  # start command as before

    def test_probe_then_start_command(self):
        port = self.port({'parm_tnc_probe': True})
        tnc = FakeTf()
        with self.assertLogs(level='INFO') as logs:
            self.init(port, tnc)
        self.assertEqual((port.tnc_info.mode, port.tnc_info.firmware), (TERMINAL, TF))
        self.assertTrue(any('TNC probe: terminal, TF' in line for line in logs.output))
        self.assertEqual(tnc.mode, 'kiss')
        self.assertEqual(tnc.tx, [])

    def test_tapr_converse_port_open_sends_nothing(self):
        port = self.port({'parm_tnc_probe': True})
        tnc = FakeTapr('converse')
        self.init(port, tnc)
        self.assertEqual(port.tnc_info.firmware, TAPR)
        self.assertEqual(tnc.tx, [])

    def test_command_mode_without_start_command_warns(self):
        port = self.port({'parm_tnc_probe': True})
        port.tnc_protocol = Kiss({'parm_kiss_init_cmd': [], 'parm_set_kiss_param': False})
        with self.assertLogs(level='WARNING') as logs:
            self.init(port, FakeTapr('command'))
        self.assertTrue(any('no KISS start' in line for line in logs.output))


class TestPortWindowModel(unittest.TestCase):
    def test_form_and_apply(self):
        from gui.settings.port_settings import device_model as dm
        self.assertIn(dm.GROUP_TNC, dm.groups('KISSSER'))
        self.assertNotIn(dm.GROUP_TNC, dm.groups('KISSTCP'))
        form = dm.form_of({})
        self.assertEqual((form['tnc_probe'], form['tnc_probe_kiss_exit']), (False, False))
        self.assertFalse(dm.kiss_exit_enabled(form))
        new, errors = {}, []
        dm.apply_to_cfg(new, {}, dict(form), errors, 'KISSSER')
        self.assertEqual((new, errors), ({}, []))           # unchanged: nothing written
        form.update(tnc_probe=True, tnc_probe_kiss_exit=True)
        dm.apply_to_cfg(new, {}, form, errors, 'KISSSER')
        self.assertEqual(new, {'parm_tnc_probe': True, 'parm_tnc_probe_kiss_exit': True})
        self.assertEqual(dm.probe_text(None), '')

    def test_schema(self):
        from cfg import cfg_schema
        for key in ('parm_tnc_probe', 'parm_tnc_probe_kiss_exit'):
            entry = cfg_schema.find('port_cfgs.1.' + key)
            self.assertIsNotNone(entry, key)

    def test_texts_every_language(self):
        from fnc.str_fnc import get_strTab
        for key in ('t2e_tnc_probe', 't2e_tnc_probe_tip', 't2e_tnc_probe_kiss_exit', 't2e_tnc_probe_kiss_exit_tip',
                    't2e_tnc_probe_found'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(texts), key)
            self.assertGreater(len(set(texts)), 8, key)


if __name__ == '__main__':
    unittest.main()
