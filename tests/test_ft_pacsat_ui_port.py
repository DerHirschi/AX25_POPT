""" ax25/ax25_ft/pacsat/pb_ui_port.py: the PACSAT area of the S2 facade (stage 4, all local only) """
import os
import tempfile
import unittest
from unittest import mock

import ax25.ax25_ft.pacsat.pb_ui_port as ui  # noqa: F401  (registers pacsat.*)
from ax25.ax25_ft.pacsat import pb_rx, pb_tx
from core.ui_port import COMMANDS, QUERIES
from core.ui_port.jobs import JobFailed
from ui_port_area_check import AreaContract

try:
    from tests import pacsat_ref as ref
except ImportError:
    import pacsat_ref as ref

CFG = {'pb_rx_enabled': True, 'pb_rx_ports': [0], 'pb_req_enabled': True, 'pb_req_ports': [0],
       'pb_tx_enabled': True, 'pb_tx_ports': [0], 'pb_tx_max_size_kb': 4}


class TestPacsatUiPortContract(AreaContract, unittest.TestCase):
    MODULE = 'ax25.ax25_ft.pacsat.pb_ui_port'
    AREA = 'pacsat'
    SAMPLE_ARGS = {'entry_id': 'p0_MD2ABC_00000007', 'call': 'MD2ABC', 'name': 'x.txt', 'path': 'x.txt'}

    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='popt_pbui_c_')
        self.addCleanup(tmp.cleanup)
        for patch in (mock.patch.object(pb_tx, 'ROOT', tmp.name), mock.patch.object(pb_rx, '_RX', None),
                      mock.patch.object(pb_rx, '_SRV', None),
                      mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=dict(CFG))):
            patch.start()
            self.addCleanup(patch.stop)


class _Link:
    rng = None

    def __init__(self):
        self.sent = []

    def send(self, dest, pid, info, port, digis=()):
        self.sent.append((dest, pid, info, port))
        return True

    def quiet(self, port):
        return 100.0

    def connected(self, port):
        return False

    def paclen_of(self, port):
        return 256

    def baud(self, port):
        return 1200

    def maxframe(self, port):
        return 2


class TestPacsatUiPort(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='popt_pbui_')
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        self.now = [1798070400.0]
        self.cfg = dict(CFG)
        self.link = _Link()
        rx_cfg = pb_rx.effective_cfg(self.cfg)
        rx_cfg['pb_rx_ports'] = ['0']
        rx_cfg['pb_req_ports'] = ['0']
        self.rx = pb_rx.PacsatReceiver(self.root, cfg_fn=lambda: rx_cfg, now_fn=lambda: self.now[0],
                                       history_fn=lambda *a: None, free_fn=lambda: False,
                                       own_calls_fn=lambda: ['MD1XYZ'], link=self.link)
        tx_cfg = pb_tx.effective_cfg(self.cfg)
        tx_cfg['pb_tx_ports'] = ['0']
        self.srv = pb_tx.PacsatServer(self.root, cfg_fn=lambda: tx_cfg, now_fn=lambda: self.now[0], link=self.link,
                                      own_calls=lambda: ['MD1XYZ'])
        for patch in (mock.patch.object(pb_tx, 'ROOT', self.root), mock.patch.object(pb_rx, '_RX', self.rx),
                      mock.patch.object(pb_rx, '_SRV', self.srv),
                      mock.patch('ax25.ax25_ft.ft_rx_guard.load_ft_cfg', return_value=self.cfg)):
            patch.start()
            self.addCleanup(patch.stop)

    def call(self, cmd, **args):
        return COMMANDS[cmd].fnc(None, **args)

    def feed(self, file_id=7, skip=(1000,), src='MD2ABC'):
        data = ref.build_file(bytes(range(256)) * 8, [(0x26, b'x.bin')], file_number=file_id)
        for off in range(0, len(data), 100):
            if off not in skip:
                self.rx.on_frame('0', src, 'QST-1', 0xBB, 'UI', ref.encode_broadcast(file_id, 0, off,
                                                                                     data[off:off + 100]))
        return data

    def state(self):
        return QUERIES['pacsat.state'].fnc(None)

    def test_all_local_only_and_roles(self):
        for name in ('pacsat.forget', 'pacsat.delete_received', 'pacsat.request_now', 'pacsat.out_add',
                     'pacsat.out_remove'):
            self.assertTrue(COMMANDS[name].local_only, name)
            self.assertEqual(COMMANDS[name].role, 'admin', name)
        self.assertTrue(QUERIES['pacsat.state'].local_only)

    def test_state_keys_received_and_servers(self):
        self.feed()
        self.feed(file_id=8, skip=())
        st = self.state()
        self.assertTrue(st['running'])
        self.assertEqual(st['switches']['rx_ports'], [0])
        self.assertEqual([(k['file_id'], k['state'], k['name'], k['holes']) for k in st['keys']],
                         [(7, 'active', 'x.bin', 1)])
        self.assertEqual([(r['call'], r['name'], r['size']) for r in st['received']], [('MD2ABC', 'x.bin', 2048)])
        self.assertEqual([(s['call'], s['port']) for s in st['servers']], [('MD2ABC', '0')])

    def test_state_without_worker(self):
        with mock.patch.object(pb_rx, '_RX', None), mock.patch.object(pb_rx, '_SRV', None):
            st = self.state()
        self.assertFalse(st['running'])
        self.assertEqual((st['keys'], st['rotation']), ([], []))
        # the folders for 'open folder' of the GUI tab (N182) and the size limit of 'add file'
        self.assertEqual(st['paths']['out_dir'], os.path.abspath(os.path.join(self.root, 'out')))
        self.assertTrue(st['paths']['in_dir'].endswith(os.path.join('ft_pacsat', 'in')))
        self.assertEqual(st['max_size_kb'], 4)
        with mock.patch.object(pb_rx, '_RX', None):
            with self.assertRaises(JobFailed):
                self.call('pacsat.forget', entry_id='p0_MD2ABC_00000007')

    def test_heard_directory(self):
        data = ref.build_file(b'k' * 500, [(0x26, b'keps.txt')], file_number=9)
        from ax25.ax25_ft.pacsat import pb_frame, pfh
        header = data[:pfh.pfh_fields(data)['body_offset'] - 3]
        self.rx.on_frame('0', 'MD3TNN', 'QST-1', 0xBD, 'UI', pb_frame.build_dir(9, 1000, header, newest=True))
        servers = {s['call']: s for s in self.state()['servers']}
        self.assertEqual(servers['MD3TNN']['files'], [dict(file_id=9, name='keps.txt', size=500)])
        self.assertEqual(self.rx.counters['dir'], 1)

    def test_forget(self):
        self.feed()
        key = self.state()['keys'][0]['key']
        self.call('pacsat.forget', entry_id=key)
        self.assertEqual(self.state()['keys'], [])
        with self.assertRaises(JobFailed) as cm:
            self.call('pacsat.forget', entry_id=key)
        self.assertEqual(str(cm.exception), 'pb_no_key')

    def test_delete_received_only_from_the_index(self):
        self.feed(skip=())
        row = self.state()['received'][0]
        path = os.path.join(self.root, 'in', row['call'], row['name'])
        self.assertTrue(os.path.isfile(path))
        for call, name in (('MD2ABC', '../x.bin'), ('..', 'x.bin'), ('MD9ABC', 'x.bin')):
            with self.assertRaises(JobFailed):
                self.call('pacsat.delete_received', call=call, name=name)
        self.call('pacsat.delete_received', call='MD2ABC', name='x.bin')
        self.assertFalse(os.path.exists(path))
        self.assertFalse(os.path.exists(path + '.pfh.json'))
        self.assertEqual(self.state()['received'], [])

    def test_request_now_and_its_limits(self):
        self.feed()
        key = self.state()['keys'][0]['key']
        self.call('pacsat.request_now', entry_id=key)
        self.now[0] += 1
        self.rx.housekeeping()
        self.assertEqual(len(self.link.sent), 1, 'no idle wait, no random delay')
        with self.assertRaises(JobFailed) as cm:
            self.call('pacsat.request_now', entry_id=key)
        self.assertEqual(str(cm.exception), 'pb_req_gap')
        self.cfg['pb_req_enabled'] = False
        self.rx._cfg_fn = lambda: pb_rx.effective_cfg(self.cfg)
        with self.assertRaises(JobFailed) as cm:
            self.call('pacsat.request_now', entry_id=key)
        self.assertEqual(str(cm.exception), 'pb_req_off')

    def test_out_add_command(self):
        src = os.path.join(self.root, 'cmd.txt')
        with open(src, 'wb') as fh:
            fh.write(b'hello')
        name = self.call('pacsat.out_add', path=src)
        self.assertIn(name, {r['name'] for r in self.state()['out']})
        with self.assertRaises(JobFailed) as cm:
            self.call('pacsat.out_add', path=os.path.join(self.root, 'missing.txt'))
        self.assertEqual(str(cm.exception), 'pb_out_missing')
        for bad in ('', 'x' * 5000, 'a\x00b'):
            with self.assertRaises(ValueError):
                self.call('pacsat.out_add', path=bad)

    def test_out_add_remove(self):
        src = os.path.join(self.root, 'my file.txt')
        with open(src, 'wb') as fh:
            fh.write(b'hello')
        name = pb_tx.out_add(src, 4096)
        self.assertEqual(pb_tx.out_add(src, 4096), os.path.splitext(name)[0] + '_1.txt')
        self.assertEqual({r['name'] for r in self.state()['out']}, {name, os.path.splitext(name)[0] + '_1.txt'})
        self.call('pacsat.out_remove', name=name)
        for bad in ('../my file.txt', '.', 'missing.txt'):
            with self.assertRaises(JobFailed):
                self.call('pacsat.out_remove', name=bad)
        big = os.path.join(self.root, 'big.bin')
        with open(big, 'wb') as fh:
            fh.write(b'b' * 5000)
        with self.assertRaises(ValueError) as cm:
            pb_tx.out_add(big, 4096)
        self.assertEqual(str(cm.exception), 'pb_out_too_large')

    def test_out_add_refuses_links(self):
        target = os.path.join(self.root, 'secret.txt')
        with open(target, 'wb') as fh:
            fh.write(b'secret')
        link = os.path.join(self.root, 'link.txt')
        try:
            os.symlink(target, link)
        except (OSError, NotImplementedError):
            self.skipTest('no symlinks')
        with self.assertRaises(ValueError) as cm:
            pb_tx.out_add(link, 4096)
        self.assertEqual(str(cm.exception), 'pb_out_link')

    def test_rotation_and_air_in_state(self):
        with open(self._mk_out('a.txt'), 'wb') as fh:
            fh.write(b'a' * 1000)
        for _ in range(30):
            self.now[0] += 1
            self.srv.housekeeping()
        st = self.state()
        self.assertEqual([(r['name'], r['size']) for r in st['rotation']], [('a.txt', 1000)])
        self.assertGreater(st['air']['0']['used_pct'], 0)
        self.assertEqual(st['air']['0']['cap_pct'], 20.0)

    def _mk_out(self, name):
        os.makedirs(pb_tx.out_dir(self.root), exist_ok=True)
        return os.path.join(pb_tx.out_dir(self.root), name)


if __name__ == '__main__':
    unittest.main()
