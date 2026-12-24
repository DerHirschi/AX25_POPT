"""Bug hunt R48 (DEV-Testwache), forward over the own node / no outgoing connect / forward check in turns.
H48-BBS-2: a partner with an SSID (MD6BOX-8) and fwd_via_node: the default script 'C MD6BOX-8' has the step target
  MD6BOX (base call); at its end AutoConnTask compares the conf's dest_call (with SSID) with the base call of the
  link and writes 'Conn-Script Dest-Call != BBS Dest-Call' (3 lines PoPT log, 3 lines BBS log) on EVERY forward.
H48-BBS-3: 'Start forward now' for all partners (start_man_autoFwd, the preselection of the dialog) also calls a
  partner with noConnect ('never call it yourself'). With BBS-75 a such a partner may have no AXIP address; the
  connection manager then takes it from the MH/user DB and calls it anyway.
H48-BBS-4: the forward check in turns drops a mail whose routing fails (the DB marked it checked already) with a
  throttled log line WITHOUT its MSGID: the sysop cannot tell which mails were never routed.
Invented calls (MD<n>xxx)."""
import cli  # noqa: F401  (import order)
import logging
import unittest
from unittest import mock

from bbs import bbs_main
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from tests.log_assert import assert_no_logs
from tests import test_bbs_fwd_via_node as vn


class TestSsidPartnerOverTheNode(vn.TestAutoConnTask):
    """ reuses Base/TestAutoConnTask (local link pair, node CLI) of the R48 tests """

    def test_ssid_partner_no_dest_call_warning(self):
        task = self.task(dest_call='MD6BOX-8')
        uplink = task._connection
        self.run_core()
        self.assertEqual(uplink._wire.cli.inp, b'C MD6BOX-8 3\r')     # partner port (KOORDINATION>BBS-84)
        self.link_partner(uplink, 'MD6BOX-8')
        self.answer(uplink, b'*** connected to MD6BOX-8\r')
        self.assertEqual(uplink.to_call_str, 'MD6BOX-8')
        with assert_no_logs(self, 'PoPT', 'WARNING'), assert_no_logs(self, 'BBS', 'WARNING'):
            task.crone()                    # script step done -> forward init
            task.crone()
        self.bbs.init_tx_fwd.assert_called_once_with(uplink)

    # the inherited tests run here too: no need to run them twice
    test_forward_over_the_node = test_partner_never_answers = test_no_node = test_l2_way_unchanged = None
    test_default_script = None


class TestStartAllSkipsNoConnect(unittest.TestCase):
    def test_no_connect_partner_not_called(self):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._pms_cfg = dict(getNew_BBS_cfg(), user='MD1BBS')
        b._fwd_cfg = {'MD2BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0),
                      'MD4BBS': dict(getNew_BBS_FWD_cfg(), dest_call='MD4BBS', port_id=3, noConnect=True,
                                     axip_add=('', 0))}
        b._port_handler = mock.Mock()
        b._new_man_FWD_wait_t = 0
        b.start_man_autoFwd()
        called = [c.args[0]['dest_call'] for c in b._port_handler.start_SchedTask_man.call_args_list]
        self.assertIn('MD2BBS', called)
        self.assertNotIn('MD4BBS', called)          # 'Nie selbst verbinden'


class _Collect(logging.Handler):
    def __init__(self):
        logging.Handler.__init__(self, logging.ERROR)
        self.lines = []

    def emit(self, record):
        self.lines.append(record.getMessage())


class TestFailedMailNamed(unittest.TestCase):
    def test_every_dropped_mail_logged_with_its_msgid(self):
        b = object.__new__(BBS)
        b._logTag = 'T: '
        b._db = mock.Mock()
        b._db.bbs_get_msg_fwd_check.side_effect = [[('MD7MID01',), ('MD7MID02',), ('MD7MID03',)], []]
        b._tasker_q_prio, b._tasker_q = [], []

        def one(raw, _tag):
            if raw[0] != 'MD7MID02':
                raise ValueError('db gone')
        b._fwd_check_one = one
        coll = _Collect()
        loggers = [logging.getLogger('PoPT'), logging.getLogger('BBS')]
        old = [(lg.level, lg.disabled) for lg in loggers]
        for lg in loggers:
            lg.addHandler(coll)
            lg.disabled = False
            lg.setLevel(logging.DEBUG)
        try:
            with mock.patch.object(bbs_main.time, 'monotonic', return_value=1000.0):
                b._in_msg_fwd_check_task()
        finally:
            for lg, (lvl, dis) in zip(loggers, old):
                lg.removeHandler(coll)
                lg.setLevel(lvl)
                lg.disabled = dis
        text = '\n'.join(coll.lines)
        self.assertIn('MD7MID01', text)
        self.assertIn('MD7MID03', text)


if __name__ == '__main__':
    unittest.main()
