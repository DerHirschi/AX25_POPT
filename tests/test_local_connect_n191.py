"""
N191 (R71, user wish): from a GUI terminal of one own station straight to another station of the same PoPT
(terminal call -> node or BBS call), over the local interlink - no AXIP over localhost, no frame on air, no MH.
core/routing/local_link.connect_outgoing(dest=...) and the facade command chan.connect(local=True) plus the query
local_stations. Harness of tests/test_routing_local_link (invented calls MD<n>xxx).
"""
import cli  # noqa: F401  (import order)
import unittest

from ax25.ax25_netrom.local_link import LocalLinkSession
from core.routing import local_link
from core.ui_port import conn_port
from core.ui_port.jobs import JobFailed
from tests import test_routing_local_link as rl

TERM, BOX, NODE = 'MD3BBB', 'MD2BOX', 'MD1NOD'


class Base(unittest.TestCase):
    setUp = rl.TestLocalLink.setUp
    run_core = rl.TestLocalLink.run_core

    def local(self, own=TERM, dest=BOX, engine='eng', channel=4):
        eng = self.eng if engine == 'eng' else engine
        return local_link.connect_outgoing(eng, own, channel=channel, dest=dest, popt=self.popt)


class TestLocalConnect(Base):
    def test_terminal_to_box(self):
        with self.assertLogs('PoPT', 'INFO') as logs:
            uplink, err = self.local()
        self.assertEqual(err, '')
        self.assertIsInstance(uplink, LocalLinkSession)
        target = uplink._wire
        self.assertEqual((uplink.my_call_str, uplink.to_call_str), (TERM, BOX))
        self.assertEqual((target.my_call_str, target.to_call_str), (BOX, TERM))
        self.assertFalse(uplink.onward_detect)              # a plain connect, no connect script
        self.assertEqual(target.local_chain, (TERM, BOX))
        self.assertEqual(self.channels, [target, uplink])
        self.assertIn(f'Local connect {TERM} > {BOX}', ''.join(logs.output))
        self.run_core()
        self.assertEqual(target.cli.state, 0)               # the BBS CLI runs for the terminal call
        self.assertIn(b'CTEXT MD2BOX', bytes(uplink.rx_buf_rawData))
        uplink.send_data(b'L\r')
        self.run_core()
        self.assertEqual(target.cli.inp, b'L\r')
        self.assertEqual(self.popt.port_manager.mock_calls, [])     # no port, no frame

    def test_by_alias_and_to_the_node(self):
        uplink, err = self.local(dest='bbs')
        self.assertEqual((err, uplink.to_call_str), ('', BOX))
        uplink, err = self.local(own='MD3CCC', dest=NODE)
        self.assertEqual((err, uplink.to_call_str), ('', NODE))
        self.assertFalse(uplink.onward_detect)

    def test_without_node_and_without_engine(self):
        """ works without a configured node: the target is an own station """
        self.eng.node_call = ''
        uplink, err = self.local()
        self.assertEqual((err, uplink.to_call_str), ('', BOX))
        uplink, err = self.local(own='MD3CCC', engine=None)
        self.assertEqual((err, uplink.to_call_str), ('', BOX))

    def test_refused(self):
        cases = (('MD8XYZ', BOX, 'is no station'),         # caller no own station
                 (TERM, 'MD8XYZ', 'no station of this PoPT'),
                 (TERM, TERM, 'same station'),
                 (TERM, 'MD5OFF', 'switched off'),
                 (TERM, 'MD4NOC', 'no CLI'))
        for own, dest, why in cases:
            with self.subTest(own=own, dest=dest):
                with self.assertLogs('PoPT', 'INFO') as logs:
                    uplink, text = self.local(own=own, dest=dest)
                self.assertIsNone(uplink)
                self.assertTrue(text.startswith('***'), text)
                self.assertIn(why, ''.join(logs.output))
        self.assertEqual(self.cm.l4_sessions, {})

    def test_one_link_per_pair(self):
        first, _ = self.local()
        with self.assertLogs('PoPT', 'INFO') as logs:
            self.assertIsNone(self.local()[0])
        self.assertIn('busy', ''.join(logs.output))
        first.conn_disco()
        self.run_core()
        self.assertIsNotNone(self.local()[0])              # free again after the end

    def test_terminal_disconnects(self):
        uplink, _ = self.local()
        target = uplink._wire
        self.run_core()
        uplink.conn_disco()
        self.run_core()
        self.assertTrue(uplink.is_disco() and target.is_disco())

    def test_target_disconnects(self):
        uplink, _ = self.local()
        target = uplink._wire
        self.run_core()
        target.send_data(b'73\r')
        target.conn_disco()
        self.run_core()
        self.assertTrue(uplink.is_disco() and target.is_disco())
        self.assertIn(b'73', bytes(uplink.rx_buf_rawData))

    def test_bbs_forward_way_unchanged(self):
        """ without dest: the R48 forward into the node, onward_detect on """
        uplink, err = local_link.connect_outgoing(self.eng, BOX, channel=11)
        self.assertEqual((err, uplink.to_call_str), ('', NODE))
        self.assertTrue(uplink.onward_detect)


class TestFacade(Base):
    def setUp(self):
        Base.setUp(self)
        self.popt.get_routing_engine = lambda: self.eng

    def connect(self, **kw):
        args = dict(ch_id=4, dest_call=BOX, own_call=TERM, via=[], port_id=-1, axip_host='', axip_port=0, local=True)
        args.update(kw)
        return conn_port._chan_connect(self.popt, **args)

    def test_chan_connect_local(self):
        self.connect()
        self.assertEqual([(s.my_call_str, s.to_call_str) for s in self.channels], [(BOX, TERM), (TERM, BOX)])
        self.assertEqual(self.popt.connection_manager.l4_sessions.keys().__len__(), 2)

    def test_chan_connect_local_refused_with_text(self):
        with self.assertLogs('PoPT', 'INFO'):
            with self.assertRaises(JobFailed) as cm:
                self.connect(dest_call='MD5OFF')
        self.assertIn('Failure with', str(cm.exception))

    def test_chan_connect_local_no_path(self):
        for kw in (dict(via=['MD5DIG']), dict(axip_host='10.0.0.2', axip_port=10093), dict(port_id=0)):
            with self.subTest(kw=kw):
                with self.assertRaises(ValueError):
                    self.connect(**kw)
        self.assertEqual(self.channels, [])

    def test_same_rights_as_connect(self):
        from core.ui_port.commands import COMMANDS
        cmd = COMMANDS['chan.connect']
        self.assertEqual(cmd.role, 'operator')
        self.assertIn('local', cmd.args)

    def test_local_stations_query(self):
        rows = {r['call']: r for r in conn_port._local_stations(self.popt)}
        self.assertEqual(rows[BOX]['alias'], 'BBS')
        self.assertTrue(rows[BOX]['target'])
        self.assertFalse(rows['MD5OFF']['target'])
        self.assertFalse(rows['MD4NOC']['target'])
        self.assertTrue(rows['MD3AAA']['hidden'])
        self.assertEqual(rows[NODE]['alias'], 'POPTNO')


if __name__ == '__main__':
    unittest.main()
