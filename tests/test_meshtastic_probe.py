""" tools/meshtastic_probe.py: read-only device test against the fake node; isolation from the rest of PoPT. """
import importlib.util
import io
import os
import subprocess
import sys
import tempfile
import unittest

from meshtastic_stream_fake import FakeMeshtasticNode, MY_NUM, PEER_NUM

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROBE = os.path.join(ROOT, 'tools', 'meshtastic_probe.py')


def load_probe():
    spec = importlib.util.spec_from_file_location('meshtastic_probe_under_test', PROBE)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestProbe(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.probe = load_probe()

    def run_probe(self, fake, *argv):
        lines = []
        args = self.probe.parse_args(['--tcp', '192.0.2.10', '--timeout', '2'] + list(argv))
        code = self.probe.probe(args, transport_factory=fake.transport, out=lines.append)
        return code, '\n'.join(lines)

    def test_summary_without_foreign_data(self):
        fake = FakeMeshtasticNode()
        fake.inject(b'\xf5\x11secret-frame', 256)
        code, text = self.run_probe(fake, '--listen', '0.4', '--heartbeat', '0.1')
        self.assertEqual(code, 0)
        self.assertIn('Start-up:     ok', text)
        self.assertIn('received (not shown', text)
        self.assertIn('Node infos:   3', text)
        self.assertIn('want_config 1', text)
        self.assertIn('disconnect 1', text)
        self.assertIn('nothing on air', text)
        for secret in (f'{MY_NUM:08x}', f'{PEER_NUM:08x}', 'MD1ABC', 'secret'):
            self.assertNotIn(secret, text)
        self.assertNotIn('packet', fake.received)
        self.assertIn('heartbeat', fake.received)

    def test_show_id(self):
        code, text = self.run_probe(FakeMeshtasticNode(), '--listen', '0', '--show-id')
        self.assertIn(f'!{MY_NUM:08x}', text)

    def test_no_answer_fails(self):
        fake = FakeMeshtasticNode()
        fake.silent = True
        code, text = self.run_probe(fake, '--listen', '0', '--timeout', '0.3')
        self.assertEqual(code, 1)
        self.assertIn('FAILED', text)

    def test_lost_connection_fails(self):
        fake = FakeMeshtasticNode()
        args = self.probe.parse_args(['--tcp', '192.0.2.10', '--listen', '5', '--timeout', '2'])
        lines = []
        import threading
        threading.Timer(0.3, fake.reboot).start()
        code = self.probe.probe(args, transport_factory=fake.transport, out=lines.append)
        self.assertEqual(code, 1)
        self.assertIn('NO (lost)', '\n'.join(lines))

    def test_guard_refuses_packets(self):
        fake = FakeMeshtasticNode()
        guard = self.probe.SendGuard(fake.transport())
        mt = self.probe.mt
        guard.write(mt.frame(mt.to_want_config(1)))
        with self.assertRaises(RuntimeError):
            guard.write(mt.frame(mt.to_packet(b'x', 256, '^all', 0, 3, False, 1)))
        with self.assertRaises(RuntimeError):
            guard.write(b'raw bytes')
        self.assertNotIn('packet', fake.received)

    def test_usage(self):
        self.assertEqual(self.probe.main([]), 2)
        self.assertEqual(self.probe.main(['--tcp', 'x', '--serial', 'y']), 2)


class TestIsolation(unittest.TestCase):
    def test_loads_no_popt_config_and_writes_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            code = ('import importlib.util, sys\n'
                    f'spec = importlib.util.spec_from_file_location("probe", {PROBE!r})\n'
                    'module = importlib.util.module_from_spec(spec); spec.loader.exec_module(module)\n'
                    'bad = [m for m in sys.modules if m.startswith(("cfg.popt_config", "cfg.constant", '
                    '"ax25.ax25_ports.ax25Port", "tkinter", "meshtastic"))]\n'
                    'print("BAD", bad)\n')
            result = subprocess.run([sys.executable, '-I', '-c', code], cwd=tmp, capture_output=True, text=True,
                                    timeout=60)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertIn('BAD []', result.stdout)
            self.assertEqual(os.listdir(tmp), [])


if __name__ == '__main__':
    unittest.main()
