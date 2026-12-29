"""
PRIO 106 step 5: the facade of the remote GPIO window (prp/prp_gpio/ui_port.py, PRP_GPIO.md section 7): contract,
CORE_ONLY, open/tick/close, bad values, the layout cache file.
"""
import os
import shutil
import tempfile
import unittest
from unittest import mock

from core.ui_port import net_admin
from prp.prp_gpio import proto as P
from prp.prp_gpio import ui_port as up
from prp.prp_gpio.server import GpioService
from prp_gpio_fake import FakeAudit, FakeGpio, FakeRights
from test_prp_gpio_client import LoopHub, OP
from ui_port_area_check import AreaContract

PEER = 'MD2PI'


class Core:
    """ weak-referenceable stand-in for the core """


class FacadeTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.core = Core()
        self.gpio = FakeGpio()
        self.hub = LoopHub(GpioService(lambda: self.gpio, FakeRights({OP: {'gpio_read', 'gpio_set'}}), FakeAudit()))
        for target, new in (('prp.prp_ui.service.get_hub', lambda core: self.hub),
                            ('prp.prp_gpio.ui_port._LAYOUTS', {})):
            p = mock.patch(target, new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(up, 'CFG_data_path', self.dir)
        p.start()
        self.addCleanup(p.stop)

    def send(self, op, **kw):
        args = dict(peer=PEER, op=op, own='', port_id=-1, vias='', pin=-1, value=0, dur=0, ms=0, minutes=0)
        args.update(kw)
        return up.gpio_client_send(self.core, **args)

    def test_remote_system(self):
        """ R80 (PRP_GPIO.md, prp.md D.11): remote GPIO from the net only with gui.remote_system on """
        for name in ('prp.gpio_client', 'prp.gpio_client_send'):
            self.assertNotIn(name, net_admin.CORE_ONLY)
            self.assertIn(name, net_admin.REMOTE_SYSTEM)

    def test_neutral_until_open(self):
        self.assertEqual(up.gpio_client(self.core, PEER)['state'], 'none')
        with self.assertRaises(up.JobFailed):
            self.send('tick')

    def test_open_refresh_set_close(self):
        self.assertEqual(self.send('open', own=OP, port_id=1, vias='MD7A,MD7B'), {'ok': True})
        rows = up.gpio_client(self.core, PEER)
        self.assertEqual((rows['state'], rows['own'], rows['port_id'], rows['vias']), ('open', OP, 1, ['MD7A', 'MD7B']))
        self.assertEqual(self.send('refresh'), {'ok': True})
        self.hub.run(up._client(self.core, PEER))
        self.assertTrue(up.gpio_client(self.core, PEER)['layout'])
        self.assertEqual(self.send('set', pin=17, value=1, dur=60), {'ok': True})
        self.hub.run(up._client(self.core, PEER))
        self.assertEqual(self.gpio.writes[0][:3], (17, 1, 60))
        self.assertEqual(self.send('interval', minutes=15), {'ok': True})
        self.send('close')
        self.assertEqual(up.gpio_client(self.core, PEER)['state'], 'none')

    def test_discard(self):
        """ op discard: the collected entries of the peer go, nothing is sent (KOORDINATION R72, window button) """
        self.assertEqual(up.gpio_client(self.core, PEER)['wanted'], 0)              # neutral row too
        self.send('open', own=OP, port_id=0)
        self.send('refresh')                                                        # LIST out: SETs collected
        self.send('set', pin=17, value=1, dur=60)
        self.send('pulse', pin=22, ms=200)
        self.assertEqual(up.gpio_client(self.core, PEER)['wanted'], 2)
        self.assertEqual(self.send('discard'), {'ok': True, 'dropped': 2})
        self.assertEqual(up.gpio_client(self.core, PEER)['wanted'], 0)
        self.hub.run(up._client(self.core, PEER))
        self.assertEqual(self.gpio.writes, [])
        self.assertEqual(self.gpio.pulses, [])
        self.assertEqual(self.send('discard'), {'ok': True, 'dropped': 0})
        self.send('close')
        with self.assertRaises(up.JobFailed):                                       # no client open
            self.send('discard')

    def test_bad_values(self):
        for kw in ({'vias': 'A1,B2,C3'}, {'own': ''}, {'own': 'MD1 OPR'}, {'port_id': -1}):
            args = dict(own=OP, port_id=0)
            args.update(kw)
            with self.subTest(kw=kw), self.assertRaises(ValueError):
                self.send('open', **args)
        self.send('open', own=OP, port_id=0)
        for op, kw in (('set', {'pin': 28, 'value': 1}), ('set', {'pin': 17, 'value': 2}), ('pulse', {'pin': 17}),
                       ('interval', {'minutes': 1})):
            with self.subTest(op=op, kw=kw), self.assertRaises(ValueError):
                self.send(op, **kw)

    def test_no_hub(self):
        with mock.patch('prp.prp_ui.service.get_hub', lambda core: None):
            with self.assertRaises(up.JobFailed):
                self.send('open', own=OP, port_id=0)

    def test_layout_cache_file(self):
        self.send('open', own=OP, port_id=0)
        self.send('refresh')
        self.hub.run(up._client(self.core, PEER))
        self.assertTrue(os.path.exists(os.path.join(self.dir, up.LAYOUT_FILE)))
        up._LAYOUTS.clear()
        self.send('close')
        self.send('open', own=OP, port_id=0)
        self.hub.sent.clear()
        self.send('refresh')
        self.hub.run(up._client(self.core, PEER))
        self.assertEqual(self.hub.sent, [P.T_READ, P.T_SENS])          # layout read back from the file

    def test_broken_cache_file_ignored(self):
        with open(os.path.join(self.dir, up.LAYOUT_FILE), 'w') as f:
            f.write('{kaputt')
        with self.assertLogs(level='WARNING'):
            cache = up.LayoutFile(os.path.join(self.dir, up.LAYOUT_FILE))
        self.assertEqual(dict(cache), {})


class ContractTest(AreaContract, unittest.TestCase):
    MODULE = 'prp.prp_gpio.ui_port'
    AREA = 'prp'
    SAMPLE_ARGS = {'peer': PEER, 'op': 'tick', 'own': OP, 'port_id': 0, 'vias': '', 'pin': 17, 'value': 1,
                   'dur': 60, 'ms': 100, 'minutes': 5}


if __name__ == '__main__':
    unittest.main()
