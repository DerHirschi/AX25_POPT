"""
PRIO 157 (KOORDINATION>CORE-174/175, R79): port settings reach a running port without a restart where the keys
allow it (ax25/ax25_ports/port_reconfig.py, AX25Port.reconfigure); a restart only for device keys, then: the port
thread is joined, the old device is released before the new one opens (constants, no config keys); the sysop
note per port (log, port_cfg_applied effect/keys); TNC emulator server unregisters its security service.
Real drivers against fakes on 127.0.0.1 (ports 10093+n), calls MD<n>xxx.
"""
import copy
import logging
import threading
import time
import types
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_ports import ax25Port as port_mod
from ax25.ax25_ports import port_reconfig as R
from ax25.ax25_ports.ax25Port_AGWPE_TCP import AGWPE_TCP
from ax25.ax25_ports.ax25Port_AXIP import AXIP
from ax25.ax25_ports.ax25Port_KISS import KissTCP
from cfg.default_config import getNew_port_cfg
from core import port_manager as pm_mod
from core.port_manager import PortManager
from device_fakes import FakeAgwpe, FakeKissTnc, make_port, port_cfg
from tests.port_reconfigure_contract import ReconfigureContract


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class TestTable(unittest.TestCase):
    def test_every_default_key_has_one_class(self):
        """ the report table: every key of the default port config is named in exactly one set """
        sets = (R.LIVE_KEYS, R.NEW_CONN_KEYS, R.RESTART_KEYS, {R.STATION_CALLS})
        for key in getNew_port_cfg():
            with self.subTest(key):
                self.assertEqual(sum(key in s for s in sets), 1)
        self.assertFalse(R.LIVE_KEYS & R.NEW_CONN_KEYS)

    def test_unknown_key_restarts(self):
        self.assertEqual(R.key_class('parm_new_unclassified_key'), R.RESTART)
        self.assertEqual(R.classify({'a': 1}, {'a': 2}), {'a': R.RESTART})

    def test_classify_and_effect(self):
        old = dict(parm_T3=180, parm_PacLen=160, parm_digi_max_links=0, parm_PortParm=('127.0.0.1', 10093))
        self.assertEqual(R.effect_of(R.classify(old, dict(old))), R.NONE)
        self.assertEqual(R.effect_of(R.classify(old, dict(old, parm_digi_max_links=3))), R.LIVE)
        self.assertEqual(R.effect_of(R.classify(old, dict(old, parm_T3=200, parm_digi_max_links=3))), R.NEW_CONN)
        self.assertEqual(R.effect_of(R.classify(old, dict(old, parm_T3=200, parm_PortParm=('127.0.0.1', 10094)))),
                         R.RESTART)
        self.assertEqual(R.keys_by_class(R.classify(old, dict(old, parm_T3=200, parm_digi_max_links=3))),
                         {R.NEW_CONN: ['parm_T3'], R.LIVE: ['parm_digi_max_links']})

    def test_station_calls(self):
        """ coordination (1): a call that leaves the port while a running link uses it - only new connections """
        old = {R.STATION_CALLS: ['MD1ABC', 'MD1ABC-2']}
        new = {R.STATION_CALLS: ['MD1ABC']}
        self.assertEqual(R.classify(old, new), {R.STATION_CALLS: R.LIVE})
        self.assertEqual(R.classify(old, new, busy_calls={'MD1ABC-2', 'MD1ABC'}), {R.STATION_CALLS: R.NEW_CONN})
        self.assertEqual(R.classify(old, {R.STATION_CALLS: ['MD1ABC', 'MD1ABC-2', 'MD1NEW']}, busy_calls={'MD1ABC'}),
                         {R.STATION_CALLS: R.LIVE})              # a new call: live


class _Running:
    """ a real driver on a fake device """
    def busy(self, port, *calls):
        port.connections.update({f'uid{n}': types.SimpleNamespace(my_call_str=call) for n, call in enumerate(calls)})


class TestKissTcpLive(_Running, ReconfigureContract, unittest.TestCase):
    def setUp(self):
        self.tnc = FakeKissTnc(150)
        self.addCleanup(self.tnc.close)

    def make_port(self):
        port = make_port(KissTCP, port_cfg(0, 'KISSTCP', self.tnc.address, parm_dev_reconnect=False,
                                           parm_T3=180, parm_digi_max_links=0, parm_TXD=400,
                                           parm_StationCalls=['MD1ABC', 'MD1ABC-2']))
        self.addCleanup(port.close_device)
        return port

    def live_change(self, cfg):
        cfg.update(parm_T3=200, parm_digi_max_links=2, parm_kiss_TXD=40)
        return cfg

    def restart_change(self, cfg):
        cfg['parm_PortParm'] = ('127.0.0.1', self.tnc.address[1] + 1)
        return cfg

    def test_values_follow(self):
        port = self.make_port()
        before = port._parm_digi_TXD
        new = dict(port._port_cfg, parm_TXD=800, parm_digi_max_links=2, parm_kiss_TXD=40)
        self.assertEqual(port.reconfigure(new), 'live')
        self.assertEqual(port._port_cfg['parm_digi_max_links'], 2)
        self.assertEqual(port._parm_digi_TXD, 2 * before)                 # cached digi wait refreshed
        self.assertTrue(port._kiss_params_due)                            # TNC parameters go out
        self.assertEqual(R.effect_of(port.last_reconfig), R.LIVE)

    def test_new_conn_keys_leave_running_links(self):
        port = self.make_port()
        link = types.SimpleNamespace(my_call_str='MD1ABC-2', parm_T3=180)
        port.connections['uid'] = link
        self.assertEqual(port.reconfigure(dict(port._port_cfg, parm_T3=300)), 'live')
        self.assertEqual(link.parm_T3, 180)                               # nothing changed under the link
        self.assertEqual(R.effect_of(port.last_reconfig), R.NEW_CONN)

    def test_station_call_of_a_running_link(self):
        port = self.make_port()
        self.busy(port, 'MD1ABC-2')
        self.assertEqual(port.reconfigure(dict(port._port_cfg, parm_StationCalls=['MD1ABC'])), 'live')
        self.assertEqual(port.last_reconfig, {R.STATION_CALLS: R.NEW_CONN})

    def test_device_key_changes_nothing(self):
        port = self.make_port()
        before = copy.deepcopy(port._port_cfg)
        new = dict(before, parm_T3=200, parm_kiss_init_cmd=[])
        self.assertEqual(port.reconfigure(new), 'reopen')
        self.assertEqual(port._port_cfg, before)
        self.assertEqual(port.last_reconfig['parm_kiss_init_cmd'], R.RESTART)


class TestAgwpeLive(_Running, ReconfigureContract, unittest.TestCase):
    def setUp(self):
        self.agw = FakeAgwpe(160)
        self.addCleanup(self.agw.close)

    def make_port(self):
        port = make_port(AGWPE_TCP, port_cfg(0, 'AGWPE-TCP', self.agw.address, parm_dev_reconnect=False,
                                             parm_N2=20, parm_kiss_is_on=False))
        self.addCleanup(port.close_device)
        return port

    def live_change(self, cfg):
        cfg.update(parm_N2=10, parm_tcp_connect_timeout=5)     # before: every change restarted an AGWPE port
        return cfg

    def restart_change(self, cfg):
        cfg['parm_agw_port'] = 1
        return cfg

    def test_kiss_keys_restart_here(self):
        """ the TNC parameters are live only on a KISS port """
        port = self.make_port()
        self.assertEqual(port.reconfigure(dict(port._port_cfg, parm_kiss_TXD=99)), 'reopen')


class TestAxipLive(_Running, ReconfigureContract, unittest.TestCase):
    def make_port(self):
        port = make_port(AXIP, port_cfg(0, 'AXIP', ('127.0.0.1', 0), parm_axip_watch=False, parm_T2=2888))
        self.addCleanup(port.close_device)
        return port

    def live_change(self, cfg):
        cfg.update(parm_T2=1500, parm_axip_i_dupe_s=5, parm_axip_watch=True)
        return cfg

    def restart_change(self, cfg):
        cfg['parm_axip_Multicast'] = True
        return cfg


# ------------------------------------------------------------------ port manager: note and restart path
class _Port:
    def __init__(self, cfg):
        self._port_cfg = dict(cfg)
        self.portname = 'P1'
        self.connections = {}

    reconfigure = port_mod.AX25Port.reconfigure
    busy_calls = port_mod.AX25Port.busy_calls
    _own_calls_refresh = port_mod.AX25Port._own_calls_refresh
    RECONFIGURE_EXTRA_LIVE = frozenset()
    last_reconfig = None
    port_id = 1
    _logTag = 'P1 '


class TestNote(unittest.TestCase):
    BASE = dict(parm_PortNr=1, parm_PortTyp='AXIP', parm_PortName='P1', parm_T3=180, parm_digi_max_links=0,
                parm_PortParm=('127.0.0.1', 10093), parm_TXD=400)

    def apply(self, port, new):
        pm = types.SimpleNamespace(ax25_ports={1: port}, _apply_display_keys=PortManager._apply_display_keys)
        with mock.patch.object(pm_mod.POPT_CFG, 'get_port_CFG_fm_id', return_value=dict(new)), \
                self.assertLogs(pm_mod.logger, 'INFO') as cap:
            logging.disable(logging.NOTSET)
            try:
                res = PortManager.apply_port_cfg(pm, 1)
            finally:
                logging.disable(logging.CRITICAL)
        return res, PortManager.apply_report(pm, 1), '\n'.join(cap.output)

    def test_effects(self):
        res, rep, log = self.apply(_Port(self.BASE), dict(self.BASE, parm_digi_max_links=2))
        self.assertEqual((res, rep['effect']), ('live', 'live'))
        self.assertIn('taken over live', log)
        res, rep, log = self.apply(_Port(self.BASE), dict(self.BASE, parm_T3=300))
        self.assertEqual((res, rep), ('live', {'effect': 'new_conn', 'keys': {'new_conn': ['parm_T3']}}))
        self.assertIn('only for new connections', log)
        res, rep, log = self.apply(_Port(self.BASE), dict(self.BASE, parm_T3=300, parm_PortParm=('127.0.0.1', 1)))
        self.assertEqual((res, rep['effect']), ('reinit', 'restart'))
        self.assertEqual(rep['keys'], {'new_conn': ['parm_T3'], 'restart': ['parm_PortParm']})
        self.assertIn('needs a restart', log)

    def test_event_fields(self):
        from core.ui_port import port_cfg_port as P
        events = []
        pm = mock.Mock(ax25_ports={1: _Port(self.BASE)})
        pm.apply_port_cfg.return_value = 'live'
        pm.apply_report.return_value = {'effect': 'new_conn', 'keys': {'new_conn': ['parm_T3']}}
        core = types.SimpleNamespace(port_manager=pm, ui_snapshots=None,
                                     ui_events=types.SimpleNamespace(publish=lambda k, **f: events.append((k, f))))
        with mock.patch.object(P, '_saved', return_value={}):
            ret = P._port_apply_cfg(core, 1, True)
        self.assertEqual(ret['effect'], 'new_conn')
        self.assertEqual(events[0][1]['effect'], 'new_conn')
        self.assertEqual(events[0][1]['keys'], {'new_conn': ['parm_T3']})
        from core.ui_port.events import KINDS
        self.assertEqual(KINDS['port_cfg_applied'], ('port_id', 'result', 'connections', 'effect', 'keys'))


class _Dev:
    def __init__(self):
        self.closed = False

    def fileno(self):
        return -1 if self.closed else 7


class TestRestartPath(unittest.TestCase):
    def test_join_waits_for_the_thread(self):
        stop = threading.Event()
        th = threading.Thread(target=stop.wait, args=(0.3,))
        th.start()
        port = types.SimpleNamespace(_loop_thread=th)
        self.assertTrue(PortManager._join_port_thread(1, port, timeout=2.0))
        self.assertFalse(th.is_alive())

    def test_join_gives_up(self):
        stop = threading.Event()
        th = threading.Thread(target=stop.wait, args=(5,), daemon=True)
        th.start()
        self.addCleanup(stop.set)
        t0 = time.monotonic()
        self.assertFalse(PortManager._join_port_thread(1, types.SimpleNamespace(_loop_thread=th), timeout=0.2))
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertTrue(PortManager._join_port_thread(1, types.SimpleNamespace(_loop_thread=None)))

    def test_wait_device_free(self):
        dev = _Dev()
        port = types.SimpleNamespace(device=dev)
        threading.Timer(0.2, lambda: setattr(dev, 'closed', True)).start()
        t0 = time.monotonic()
        self.assertTrue(PortManager._wait_device_free(1, port, timeout=2.0))
        took = time.monotonic() - t0
        self.assertGreaterEqual(took, 0.2)
        self.assertLess(took, 1.0)
        t0 = time.monotonic()
        self.assertTrue(PortManager._wait_device_free(1, types.SimpleNamespace(device=None)))
        self.assertGreaterEqual(time.monotonic() - t0, pm_mod.REINIT_MIN_PAUSE - 0.01)   # short pause only
        self.assertFalse(PortManager._wait_device_free(1, types.SimpleNamespace(device=_Dev()), timeout=0.2))

    def test_constants_no_config_keys(self):
        self.assertLessEqual(pm_mod.PORT_JOIN_TIMEOUT, pm_mod.PORT_CLOSE_TIMEOUT)
        self.assertLess(pm_mod.REINIT_MIN_PAUSE, 1.0)               # before: a fixed second
        for key in getNew_port_cfg():
            self.assertNotIn('join', key)


class TestTncEmuUnregister(unittest.TestCase):
    def test_close_unregisters_the_service(self):
        from ax25.ax25_ports import ax25Port_TNC_EMU as emu
        sec = mock.Mock()
        port = emu.TNC_EMU_TCP_SRV.__new__(emu.TNC_EMU_TCP_SRV)
        port.port_id, port.device_is_running, port._loop_is_running = 4, True, True
        sock, client = mock.Mock(), mock.Mock()
        port.device, port._tnc_emu_connection = sock, client
        with mock.patch.object(emu, 'get_security', return_value=sec):
            port.close_device()
            port.close_device()                                       # twice: no second unregister / close error
        sec.unregister_service.assert_called_once_with(emu.SEC_SERVICE, port_id=4)
        self.assertEqual((sock.close.call_count, client.close.call_count), (2, 2))
        self.assertFalse(port.device_is_running)


if __name__ == '__main__':
    unittest.main()
