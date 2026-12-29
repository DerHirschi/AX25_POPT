"""SECURITY>KOORDINATION-461 S1 (R71): aprs.settings_save from a network admin goes through the cfg.set check.

  * the endpoints (aprs_srv on/bind/port/allow/public, aprs_ais ais_host; cfg/schema LOCAL_FIELDS): a notice
    remote_endpoint and the step-up with gui.step_up on - as cfg.set (CORE-72 (b))
  * a secret the client sets (ais_pass, the server's secret): the step-up with the switch
  * the redact mark '***' a remote client got for a secret or an address: unchanged - the stored value stays; a mark
    without a stored value: refused, nothing written. Local clients unchanged
Nothing is sent (fake station, config in memory). Calls MD<n>xxx, addresses RFC 5737, port 10093+n.
"""
import cli  # noqa: F401  (test convention: import cli first)
import unittest
from unittest import mock

from aprs_ui_client import aprs_core
from core.ui_port import commands, net_admin, secret_gate
from core.ui_port.commands import COMMANDS, CommandRefused
from core.ui_port.jobs import JobFailed
from test_aprs_s2_settings import Station, cfg_patch, new_store
from test_ui_port_net_admin_r69 import Base

R = '***'
PASS = 'MDpass-1'
SECRET = 'MDsrv-secret'
HOST = ('aprs.example.org', 10094)


def stored():
    store = new_store()
    store['aprs_ais'].update(ais_pass=PASS, ais_host=HOST)
    store['aprs_srv'].update(secret=SECRET, allow=['192.0.2.0/24'])
    return store


def net(fnc):
    return commands._as_origin(fnc, 'net')()


class TestRedactMark(unittest.TestCase):
    """ part 2: '***' from afar never overwrites the passcode, the host or the server's secret """
    def setUp(self):
        import ax25aprs.aprs_ui_port  # noqa: F401  (registers aprs.*)
        self.store = stored()
        p = cfg_patch(self.store)
        p.start()
        self.addCleanup(p.stop)
        self.station = Station(self.store)
        self.core = aprs_core(self.station)
        self.cmd = COMMANDS['aprs.settings_save']

    def save(self, ais, areas=None):
        return self.cmd.fnc(self.core, ais=ais, areas=areas or {}, reinit=False)

    def test_net_mark_keeps_the_stored_values(self):
        srv = dict(self.store['aprs_srv'], secret=R, bind=R, allow=[R], port=10095)
        net(lambda: self.save({'ais_pass': R, 'ais_host': R, 'ais_call': 'MD9NEW'}, {'aprs_srv': srv}))
        ais = self.store['aprs_ais']
        self.assertEqual((ais['ais_pass'], ais['ais_host'], ais['ais_call']), (PASS, HOST, 'MD9NEW'))
        srv = self.store['aprs_srv']
        self.assertEqual((srv['secret'], srv['bind'], srv['allow'], srv['port']),
                         (SECRET, '127.0.0.1', ['192.0.2.0/24'], 10095))

    def test_net_real_value_is_taken(self):
        net(lambda: self.save({'ais_pass': 'MDpass-2'}, {'aprs_srv': dict(self.store['aprs_srv'], secret='MDs-2')}))
        self.assertEqual((self.store['aprs_ais']['ais_pass'], self.store['aprs_srv']['secret']), ('MDpass-2', 'MDs-2'))

    def test_local_unchanged(self):
        """ the local window has the real values: what it sends is written as it is """
        self.save({'ais_pass': R})
        self.assertEqual(self.store['aprs_ais']['ais_pass'], R)

    def test_net_mark_without_stored_value_refused_nothing_written(self):
        for ais, areas in (({'ais_new_pw': R}, {}),
                           ({'ais_call': 'MD9NEW'}, {'aprs_digi': {'digi_active': True, 'digi_pw': R}})):
            with self.subTest(ais=ais, areas=areas):
                with self.assertRaisesRegex(JobFailed, 'RedactedLeft'):
                    net(lambda: self.save(ais, areas))
                self.assertEqual(self.store['writes'], [])
                self.assertEqual(self.station.calls, [])             # not even the runtime state saved
                self.assertEqual(self.store['aprs_ais']['ais_call'], 'MD9OWN')


class TestRemoteAdmin(Base):
    """ part 1: the endpoints need the notice and the step-up, as cfg.set """
    def setUp(self):
        super().setUp()
        self.stored = {k: v for k, v in stored().items() if k != 'writes'}
        p = mock.patch.object(net_admin, '_stored', lambda area: self.stored.get(area, {}))
        p.start()
        self.addCleanup(p.stop)
        self.save = self.cmd('aprs.settings_save', args={'ais': dict, 'areas': (dict, {}), 'reinit': (bool, False)})

    def srv(self, **change):
        return dict(self.stored['aprs_srv'], **change)

    def test_endpoint_notice_and_step_up(self):
        for ais, areas, field in (({}, {'aprs_srv': self.srv(on=True, bind='0.0.0.0')}, 'aprs_srv.bind'),
                                  ({'ais_host': ('aprs.example.net', 10096)}, {}, 'aprs_ais.ais_host'),
                                  ({}, {'aprs_srv': self.srv(port=10097)}, 'aprs_srv.port')):
            with self.subTest(field=field):
                self.sec.notice.reset_mock()
                self.step_up(False)
                self.adm.call(self.save, ais=ais, areas=areas)
                self.run_jobs()
                (notice,) = self.notices('remote_endpoint')
                self.assertIn(field, notice.kwargs['text'])
                self.step_up(True)
                with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                    self.adm.call(self.save, ais=ais, areas=areas)
        self.assertEqual(len(self.ran), 3)

    def test_secret_step_up(self):
        self.step_up(True)
        for ais, areas in (({'ais_pass': 'MDpass-2'}, {}), ({}, {'aprs_srv': self.srv(secret='MDs-2')})):
            with self.subTest(ais=ais, areas=areas):
                with self.assertRaisesRegex(CommandRefused, secret_gate.STEP_UP_REQUIRED):
                    self.adm.call(self.save, ais=ais, areas=areas)
        self.assertEqual(self.ran, [])

    def test_unchanged_and_marks_need_nothing(self):
        self.step_up(True)
        self.adm.call(self.save, ais={'ais_pass': R, 'ais_host': R, 'ais_call': 'MD9NEW'},
                      areas={'aprs_srv': self.srv(secret=R, bind=R), 'aprs_digi': {'digi_active': False}})
        # digi_active stays as stored (False): switching the digi on asks the step-up since APRS>CORE-16 (R80,
        # tests/test_net_admin_aprs_digi_r80)
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(self.notices(), [])

    def test_local_needs_nothing(self):
        self.step_up(True)
        self.loc.call(self.save, ais={'ais_pass': 'MDpass-2'}, areas={'aprs_srv': self.srv(bind='0.0.0.0')})
        self.run_jobs()
        self.assertEqual(len(self.ran), 1)
        self.assertEqual(self.notices(), [])

    def test_in_the_tables(self):
        self.assertIn('aprs.settings_save', net_admin.ARG_RULES)
        self.assertIn('aprs.settings_save', net_admin.FACADE_ITEMS)
        entry = COMMANDS[self.save]
        self.assertEqual(net_admin.refusal(entry, 'net', 'admin'), net_admin.CORE_ONLY_TEXT)     # no args: refused
        self.assertEqual(net_admin.refusal(entry, 'net', 'admin', probe=True), '')


if __name__ == '__main__':
    unittest.main()
