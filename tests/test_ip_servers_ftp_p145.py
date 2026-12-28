"""
PRIO 145 (FILETRANSFER>CORE-4, doc/protokolle/ftp_ipoax25.md §2, SERVER_NETROM_IP.md §3/§4): the core's part of
FTP over the NET/ROM IP.
1. 'ftp' is a server name; the import rule as for the others (switch file AND local, port always local).
2. ip_servers.DataListener: a data port only while the owner listens, on its address; closes with it; refuses a
   taken port and more than DATA_PORTS_MAX; counted in listening_ports(); the router lets it through only then.
3. core tasker: _ftp_task makes the servers through start_service and never raises.
No TUN: a false kernel interface (ip_servers.set_provider), false open/close functions. Addresses 10.0.0.x, ports
from 10093.
"""
import cli  # noqa: F401
import unittest
from types import SimpleNamespace
from unittest import mock

from core.routing.ip import ip_servers
from core.routing.ip.ip_config import SERVER_NAMES, normalize_ip_cfg, server_name_ok

KERNEL_IP = '10.0.0.2'
MY_IP = '10.0.0.1'
CTL, D1, D2 = 10093, 10094, 10095


def ip_cfg(on=True, port=CTL, **over):
    cfg = dict(my_ip=MY_IP, my_bits=24, kernel=dict(enabled=True, dev='popt0', ip=KERNEL_IP, bits=32),
               servers={'ftp': {'on': on, 'port': port}}, allowed_nets=[])
    cfg.update(over)
    return cfg


class Opens:
    """ false open/close functions: what is bound now """
    def __init__(self, fail=None):
        self.bound, self.fail = set(), fail

    def open(self, addr, port):
        if self.fail is not None:
            raise self.fail
        self.bound.add((addr, port))
        return (addr, port)

    def close(self, handle):
        self.bound.discard(handle)


class TestName(unittest.TestCase):
    def test_ftp_is_a_server(self):
        self.assertIn('ftp', SERVER_NAMES)
        self.assertTrue(server_name_ok('ftp'))
        cfg = normalize_ip_cfg(dict(servers={'ftp': {'on': True, 'port': CTL}, 'ftpx': {'on': True, 'port': 1}}))
        self.assertEqual(cfg['servers']['ftp'], {'on': True, 'port': CTL, 'ax25': False})     # ax25: CORE-5
        self.assertNotIn('ftpx', cfg['servers'])

    def test_import_rule(self):
        """ cfg_transfer: a file never switches ftp on alone and never sets its port """
        from cfg import cfg_transfer
        fn = cfg_transfer._routing_import_rules
        old = {'ip': {'servers': {'ftp': {'on': False, 'port': CTL}}}}
        new = {'ip': {'servers': {'ftp': {'on': True, 'port': 21}}}}
        got = fn(old, new)
        got = got if isinstance(got, dict) else new
        self.assertEqual(got['ip']['servers']['ftp'], {'on': False, 'port': CTL, 'ax25': False})

    def test_window_row(self):
        from gui.routing import ip_servers_model as ism
        self.assertIn(('ftp', 'FTP'), ism.rows({}, None))


class TestDataListener(unittest.TestCase):
    def setUp(self):
        self.cfg = ip_cfg()
        ip_servers.set_provider(lambda: (self.cfg, dict(exists=True, operstate='unknown')))
        self.addCleanup(ip_servers.set_provider, None)
        self.addCleanup(ip_servers._reset_for_tests)
        self.ctl, self.data = Opens(), Opens()
        self.owner = ip_servers.SecondListener('ftp', self.ctl.open, self.ctl.close)

    def dl(self, port, opens=None):
        opens = opens or self.data
        return ip_servers.DataListener('ftp', port, opens.open, opens.close)

    def test_only_while_the_owner_listens(self):
        d = self.dl(D1)
        self.assertEqual(d.start(), ip_servers.OFF)                 # owner not started
        self.assertEqual(d.reason, 'owner_off')
        self.assertEqual(self.owner.start(), ip_servers.LISTENING)
        self.assertEqual(d.start(), ip_servers.LISTENING)
        self.assertEqual(self.data.bound, {(KERNEL_IP, D1)})        # on the owner's address only
        self.assertEqual(ip_servers.listening_ports(), frozenset({CTL, D1}))
        self.assertEqual(ip_servers.data_ports_listening(), frozenset({D1}))
        self.owner.stop()                                           # closes with the owner, at once
        self.assertEqual((d.state, self.data.bound), (ip_servers.OFF, set()))
        self.assertEqual(ip_servers.listening_ports(), frozenset())

    def test_made_in_the_owners_open_fn(self):
        """ the FTP server makes its data ports while its control port opens (before LISTENING): they open with
        the owner at once, not a tick later """
        ip_servers._reset_for_tests()
        made = []

        def open_ctl(addr, port):
            made.append(self.dl(D1))
            made[-1].start()
            return self.ctl.open(addr, port)
        owner = ip_servers.SecondListener('ftp', open_ctl, self.ctl.close)
        self.assertEqual(owner.start(), ip_servers.LISTENING)
        self.assertEqual(made[0].state, ip_servers.LISTENING)
        self.assertEqual(ip_servers.data_ports_listening(), frozenset({D1}))

    def test_switch_off_closes_on_the_next_tick(self):
        self.owner.start()
        d = self.dl(D1)
        d.start()
        self.cfg['servers']['ftp']['on'] = False
        ip_servers.tick_all()
        self.assertEqual((self.owner.state, d.state, self.data.bound), (ip_servers.OFF, ip_servers.OFF, set()))
        self.cfg['servers']['ftp']['on'] = True
        ip_servers.tick_all()                                       # owner first, then its data port
        self.assertEqual((self.owner.state, d.state), (ip_servers.LISTENING, ip_servers.LISTENING))

    def test_taken_ports_and_too_many(self):
        self.owner.start()
        with mock.patch.object(ip_servers, 'log_throttled') as log:
            self.assertEqual(self.dl(CTL).start(), ip_servers.ERROR)            # the owner's own port
            other = ip_servers.SecondListener('pop3', Opens().open)
            self.cfg['servers']['pop3'] = {'on': True, 'port': 10099}
            other.start()
            taken = self.dl(10099)
            self.assertEqual((taken.start(), taken.reason), (ip_servers.ERROR, 'port_taken'))
            ports = [self.dl(10100 + n) for n in range(ip_servers.DATA_PORTS_MAX + 1)]
            states = [p.start() for p in ports]
            self.assertEqual(states.count(ip_servers.LISTENING), ip_servers.DATA_PORTS_MAX)
            self.assertEqual(ports[-1].reason, 'too_many')
            for bad in (0, 22, 1023, 70000, True, 'x'):
                d = ip_servers.DataListener('ftp', bad, self.data.open)
                self.assertEqual((d.start(), d.reason), (ip_servers.ERROR, 'no_port'))
        self.assertTrue(log.called)

    def test_bind_error_waits_and_retries(self):
        self.owner.start()
        bad = Opens(fail=OSError(99, 'Cannot assign requested address'))
        d = self.dl(D1, bad)
        with mock.patch.object(ip_servers, 'log_throttled'):
            self.assertEqual((d.start(), d.reason), (ip_servers.WAITING, 'bind'))
        bad.fail = None
        d.tick(now=d._next_try + 1)
        self.assertEqual(d.state, ip_servers.LISTENING)

    def test_stop_forget_and_snapshot(self):
        self.owner.start()
        d = self.dl(D2)
        d.start()
        snap = ip_servers.state()['data']
        self.assertEqual([(s['owner'], s['port'], s['state']) for s in snap], [('ftp', D2, ip_servers.LISTENING)])
        d.stop(forget=True)
        self.assertEqual(ip_servers.state()['data'], [])
        self.assertEqual(self.data.bound, set())

    def test_a_new_one_replaces_the_old(self):
        self.owner.start()
        first = self.dl(D1)
        first.start()
        second = self.dl(D1)
        self.assertEqual(first.state, ip_servers.OFF)
        self.assertEqual(second.start(), ip_servers.LISTENING)
        self.assertEqual(len(ip_servers.state()['data']), 1)


class TestRouter(unittest.TestCase):
    def test_data_ports_pass_only_while_listening(self):
        from core.routing.ip.ip_service import IpService
        from core.routing.routing_db import RoutingDB
        engine = mock.MagicMock()
        engine.params = {'autoipr': 1}
        engine.db = RoutingDB()
        engine.enabled = False
        svc = IpService(engine)
        svc.load_config({'ip': ip_cfg()})
        with mock.patch.object(ip_servers, 'listening_ports', lambda: frozenset({CTL, D1})), \
                mock.patch.object(ip_servers, 'data_ports_listening', lambda owners=None: frozenset({D1})):
            self.assertEqual(svc.kernel_server_ports(), frozenset({CTL, D1}))
        with mock.patch.object(ip_servers, 'listening_ports', lambda: frozenset()), \
                mock.patch.object(ip_servers, 'data_ports_listening', lambda owners=None: frozenset()):
            self.assertEqual(svc.kernel_server_ports(), frozenset())


class TestTasker(unittest.TestCase):
    def test_ftp_task(self):
        from core.core_tasker import PoPTCoreTasker
        task = PoPTCoreTasker._ftp_task
        me = SimpleNamespace(_popt_handler=object())
        fake = SimpleNamespace(start_service=mock.Mock())
        with mock.patch.dict('sys.modules', {'ax25.ax25_ft.ftp.ftp_server': fake}):
            task(me)
        fake.start_service.assert_called_once_with(me._popt_handler)
        with mock.patch.dict('sys.modules', {'ax25.ax25_ft.ftp.ftp_server': None}):
            task(me)                                                # not there: nothing, no error


if __name__ == '__main__':
    unittest.main()
