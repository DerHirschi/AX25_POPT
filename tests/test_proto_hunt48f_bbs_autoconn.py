"""Testwache hunt R48 final, forward task (schedule/tasks/AutoConnTask.py) after fwd_via_node:
H48F-BBS-3: a partner with its own connect script (help fwdnode case 4: 'C MD3NBR', then 'C MD2XYZ', Via empty)
           whose 'over the own node' switch is turned off again: the editor keeps script and empty Via, the check
           lets it pass, and the forward task dies in its constructor (via_calls[0], IndexError) at every try.
H48F-BBS-4: the connect script timeout of a partner entered with SSID (dest_call 'MD6BOX-8', key 'MD6BOX') is read
           with POPT_CFG.get_BBS_FWD_cfg(dest_call) - no entry under that key, so its t_o_dead_conn ('Totzeit',
           help case 4: 'Ohne Antwort bricht sie nach der Totzeit ab') never counts, always 5 min.
Invented calls (MD<n>xxx), RFC 5737 addresses, ports 10093+n."""
import cli  # noqa: F401  (import order)
import unittest
from unittest import mock

from bbs import bbs_cfg_check as chk
from cfg.popt_config import POPT_CFG
from schedule.tasks import AutoConnTask as act
from tests import test_bbs_fwd_via_node as vn

SCRIPT = [{'cmd': 'C MD3NBR', 'dest_call': 'MD3NBR', 'wait': 0},
          {'cmd': 'C MD6BOX', 'dest_call': 'MD6BOX', 'wait': 0}]


class _TaskBase(vn.Base):
    setUp = vn.TestAutoConnTask.setUp
    task = vn.TestAutoConnTask.task


class TestScriptWithoutVia(_TaskBase):
    def test_via_node_off_script_stays_no_crash(self):
        # RED: IndexError from AutoConnTask.__init__ (conf['via_calls'][0] with via_calls == [])
        self.ph.connection_manager.new_outgoing_connection.return_value = (False, 'x')
        try:
            with self.assertLogs('PoPT', 'ERROR'):
                task = self.task(via_node=False, via_calls=[], conn_script=list(SCRIPT))
        except (IndexError, TypeError) as ex:
            self.fail(f'forward task crashed in its constructor: {ex!r}')
        self.assertTrue(task.e)

    def test_none_via_no_crash(self):
        self.ph.connection_manager.new_outgoing_connection.return_value = (False, 'x')
        try:
            with self.assertLogs('PoPT', 'ERROR'):
                task = self.task(via_node=False, via_calls=None, conn_script=list(SCRIPT))
        except (IndexError, TypeError) as ex:
            self.fail(f'forward task crashed in its constructor: {ex!r}')
        self.assertTrue(task.e)

    def test_counter_check_script_with_via(self):
        self.ph.connection_manager.new_outgoing_connection.return_value = (False, 'x')
        with self.assertLogs('PoPT', 'ERROR'):
            self.task(via_node=False, via_calls=['MD3NBR'], conn_script=list(SCRIPT), axip_add=('192.0.2.7', 10093))
        kw = self.ph.connection_manager.new_outgoing_connection.call_args.kwargs
        self.assertEqual((kw['dest_call'], kw['via_calls']), ('MD3NBR', []))

    def test_check_refuses_the_script_without_via(self):
        # DEV-BBS fix: the editor does not save this entry any more (bbs_err_script_no_via)
        cfg = dict(dest_call='MD6BOX', port_id=0, axip_add=('', 0), via_calls=[], conn_script=list(SCRIPT),
                   fwd_via_node=False)
        errors, _w = chk.check_partner('MD6BOX', cfg, {0: 'KISSSER'})
        self.assertEqual(errors, [('via_calls', 'bbs_err_script_no_via', '')])
        for ok in (dict(cfg, via_calls=['MD3NBR']), dict(cfg, fwd_via_node=True), dict(cfg, conn_script=[])):
            self.assertEqual(chk.check_partner('MD6BOX', ok, {0: 'KISSSER'})[0], [], ok)


class TestDeadTimeWithSsid(_TaskBase):
    def _with_partner(self, minutes):
        # KOORDINATION>BBS-84: the script step waits t_o_script now (before t_o_dead_conn); the lookup by base call
        # with an SSID in dest_call is what this test is about
        bbs_main = {'fwd_bbs_cfg': {'MD6BOX': {'dest_call': 'MD6BOX-8', 'port_id': 3, 't_o_script': minutes,
                                               't_o_dead_conn': 30}}}
        return mock.patch.dict(POPT_CFG._config, {'bbs_main': bbs_main})

    def test_partner_with_ssid_gets_its_dead_time(self):
        # RED: 300 s (default 5 min) instead of the partner's 2 min
        with self._with_partner(2):
            task = self.task(dest_call='MD6BOX-8')
        self.assertEqual(task._conn_script_to_param, 120)

    def test_counter_check_without_ssid(self):
        with self._with_partner(2):
            task = self.task(dest_call='MD6BOX')
        self.assertEqual(task._conn_script_to_param, 120)


if __name__ == '__main__':
    unittest.main()
