"""N174 R1/R2 (RAM measurement): monitor frames and the remote (PRP) monitor buffer.

R1: AX25Port._update_monitor gave every frame a copy of the whole port config ('port_conf', ~1.6 kB per frame in
    every monitor buffer). Now only the keys the readers use (MON_PORT_KEYS).
R2: PoPTCore.update_monitor filled the remote monitor buffer for every frame, also with no connection reading it
    (1000 frames, 5-7 MB under load). Now only while a connection has the remote monitor on; still bounded.
Counter check: on the old code test_port_conf_small_per_frame and test_no_reader_no_buffer fail.
"""
import ast
import os
import re
import sys
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  import order of PoPT
from ax25.ax25_ports.ax25Port import AX25Port, MON_PORT_KEYS
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_netrom.l4_session import NetRomL4Session
from bbs.bbs_passive_fwd import listen_port, MCAST_PORT_FLAG
from cfg.default_config import getNew_port_cfg
from core.core_buffers import BoundedBuffer
from core.popt_core import PoPTCore, REMOTE_MON_BUFFER_MAX
from prp.prp_remote import PRPremote
from log_assert import assert_no_logs

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def deep_size(obj, seen=None) -> int:
    seen = set() if seen is None else seen
    if id(obj) in seen:
        return 0
    seen.add(id(obj))
    size = sys.getsizeof(obj)
    if isinstance(obj, dict):
        size += sum(deep_size(k, seen) + deep_size(v, seen) for k, v in obj.items())
    elif isinstance(obj, (list, tuple, set)):
        size += sum(deep_size(x, seen) for x in obj)
    return size


def port_cfg(typ='AXIP', mcast=False, port_id=3):
    cfg = getNew_port_cfg()
    cfg.update(parm_PortNr=port_id, parm_PortName='TEST3', parm_PortTyp=typ, parm_PortParm=('192.0.2.7', 10094),
               parm_StationCalls=['MD1ABC', 'MD2ABC'], parm_axip_Multicast=mcast)
    return cfg


def monitor_conf(cfg, tx=False):
    """ the real AX25Port._update_monitor on a minimal port """
    got = []
    port = SimpleNamespace(_port_cfg=cfg, port_id=cfg['parm_PortNr'],
                           _popt_handler=SimpleNamespace(update_monitor=lambda ax25frame_conf: got.append(ax25frame_conf)))
    # SECURITY-753: _update_monitor builds the dict in _monitor_conf (TelnetPort masks a secret line there)
    port._monitor_conf = lambda ax25frame, tx: AX25Port._monitor_conf(port, ax25frame, tx)
    frame = SimpleNamespace(get_frame_conf=lambda: dict(from_call_str='MD1ABC', to_call_str='CQ', payload=b'hi'))
    AX25Port._update_monitor(port, frame, tx=tx)
    return got[0]


class TestMonitorPortConf(unittest.TestCase):
    """ R1 """

    def test_port_conf_small_per_frame(self):
        cfg = port_cfg()
        full = deep_size(dict(cfg))
        self.assertGreater(full, 1500)                      # the old copy per frame (counter check of the bound)
        conf = monitor_conf(cfg)
        slim = deep_size(conf['port_conf'])
        self.assertLess(slim, 800)                          # 3.11: ~470 B, 3.8: ~640 B (dict layout)
        self.assertLess(slim * 2, full)
        self.assertLessEqual(set(conf['port_conf']), set(MON_PORT_KEYS))
        self.assertEqual(conf['port_conf'], dict(parm_PortNr=3, parm_PortName='TEST3', parm_PortTyp='AXIP',
                                                  parm_axip_Multicast=False))
        self.assertEqual((conf['port'], conf['tx']), (3, False))

    def test_new_dict_per_frame_not_the_port_config(self):
        cfg = port_cfg()
        a, b = monitor_conf(cfg), monitor_conf(cfg)
        self.assertIsNot(a['port_conf'], b['port_conf'])
        a['port_conf']['parm_PortName'] = 'X'                 # a reader changing its frame never touches the port
        self.assertEqual(cfg['parm_PortName'], 'TEST3')

    def test_missing_key_left_out(self):
        cfg = port_cfg()
        del cfg['parm_axip_Multicast']
        self.assertNotIn('parm_axip_Multicast', monitor_conf(cfg)['port_conf'])

    def test_passive_forward_same_answer(self):
        """ bbs_passive_fwd.listen_port gives on the slim port_conf what it gave on the full config """
        for typ, mcast in (('KISSTCP', False), ('KISSSER', False), ('AXIP', True), ('AXIP', False), ('TELNET', False)):
            cfg = port_cfg(typ, mcast)
            with self.subTest(typ=typ, mcast=mcast):
                self.assertEqual(listen_port(monitor_conf(cfg)['port_conf']), listen_port(cfg))

    def test_readers_use_only_kept_keys(self):
        """ every parm_ key a monitor reader takes from 'port_conf' is in MON_PORT_KEYS """
        self.assertIn(MCAST_PORT_FLAG, MON_PORT_KEYS)
        from gui.station_monitor import model
        self.assertLessEqual(set(model._PORT_KEEP), set(MON_PORT_KEYS))
        pat = re.compile(r"port_conf'?\)?(?:\s*or\s*\{\}\))?\.get\('(parm_\w+)'")
        found = set()
        for rel in ('gui/guiMain/mon_format.py', 'bbs/bbs_passive_fwd.py', 'gui/station_monitor/model.py'):
            with open(os.path.join(ROOT, rel), encoding='utf-8') as f:
                src = f.read()
            ast.parse(src)
            found |= set(pat.findall(src))
        self.assertTrue(found)
        self.assertLessEqual(found, set(MON_PORT_KEYS))


def bare_core():
    core = PoPTCore.__new__(PoPTCore)       # no init: only the monitor path
    core._gui_app = False
    core._gui = None
    core._monitor_buffer = BoundedBuffer(5)
    core._remote_monitor_buffer_tx = BoundedBuffer(REMOTE_MON_BUFFER_MAX)
    core._cliMon_manager = mock.Mock()
    return core


def feed(core, n):
    with mock.patch('core.popt_core.MON_DECODER'):
        for i in range(n):
            core.update_monitor({'nr': i})


def conn(wants):
    return SimpleNamespace(wants_remote_monitor=lambda: wants, remote_monitor_update_tx=mock.Mock())


class TestRemoteMonitorBuffer(unittest.TestCase):
    """ R2 """

    def test_no_reader_no_buffer(self):
        core = bare_core()
        core.get_all_connections = lambda: {1: conn(False), 2: conn(False)}
        with assert_no_logs(self, 'PoPT', level='WARNING'):
            core.update_remote_monitor_task()
            feed(core, 50)
        self.assertEqual(core._remote_monitor_buffer_tx.length, 0)
        self.assertEqual(core._cliMon_manager.add_mon_to_buffer.call_count, 50)    # the CLI monitor unchanged

    def test_reader_gets_frames_all_connections_as_before(self):
        core = bare_core()
        a, b = conn(True), conn(False)
        core.get_all_connections = lambda: {1: a, 2: b}
        core.update_remote_monitor_task()
        feed(core, 10)
        self.assertEqual(core._remote_monitor_buffer_tx.length, 10)
        core.update_remote_monitor_task()
        self.assertEqual(a.remote_monitor_update_tx.call_count, 10)
        self.assertEqual(b.remote_monitor_update_tx.call_count, 10)     # each connection filters itself (PRP state)

    def test_still_bounded(self):
        core = bare_core()
        core.get_all_connections = lambda: {1: conn(True)}
        core.update_remote_monitor_task()
        feed(core, REMOTE_MON_BUFFER_MAX + 300)
        self.assertEqual(core._remote_monitor_buffer_tx.length, REMOTE_MON_BUFFER_MAX)

    def test_last_reader_leaves_buffer_cleared(self):
        core = bare_core()
        conns = {1: conn(True)}
        core.get_all_connections = lambda: conns
        core.update_remote_monitor_task()
        feed(core, 40)
        conns[1] = conn(False)
        core.update_remote_monitor_task()
        self.assertEqual(core._remote_monitor_buffer_tx.length, 0)
        feed(core, 40)
        self.assertEqual(core._remote_monitor_buffer_tx.length, 0)
        conns[1].remote_monitor_update_tx.assert_not_called()

    def test_unknown_or_broken_connection_counts_as_reader(self):
        self.assertFalse(PoPTCore._remote_mon_readers([]))
        self.assertTrue(PoPTCore._remote_mon_readers([SimpleNamespace(remote_monitor_update_tx=None)]))

        def boom():
            raise RuntimeError('x')
        self.assertTrue(PoPTCore._remote_mon_readers([SimpleNamespace(wants_remote_monitor=boom)]))

    def test_connection_kinds_ask_their_prp_state(self):
        for states, want in (((), False), (('cli_rem_mon',), True), (('gui_rem_mon',), True)):
            prp = SimpleNamespace(_state_manager=SimpleNamespace(get_own=lambda key, s=states: key in s))
            with self.subTest(states=states):
                self.assertIs(PRPremote.wants_remote_monitor(prp), want)
                holder = SimpleNamespace(_prp_remote=SimpleNamespace(wants_remote_monitor=lambda w=want: w))
                self.assertIs(AX25Conn.wants_remote_monitor(holder), want)
                self.assertIs(NetRomL4Session.wants_remote_monitor(SimpleNamespace(_has_prp=True, **vars(holder))),
                              want)
        # an L4 session without PRP (dummy, or a link) never reads the remote monitor
        self.assertFalse(NetRomL4Session.wants_remote_monitor(SimpleNamespace(_has_prp=False, _prp_remote=None)))
        self.assertFalse(AX25Conn.wants_remote_monitor(SimpleNamespace(_prp_remote=object())))


if __name__ == '__main__':
    unittest.main()
