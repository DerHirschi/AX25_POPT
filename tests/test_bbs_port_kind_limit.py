"""R43 (TESTBBS>BBS-55, CONFIG>BBS-15): the factory send limit of a BBS forward port follows its kind (cfg.port_kind).
A radio port keeps 1 kB per 3 min and one connection; an IP link (AXIP, Telnet, TNC emulators) has no send limit
and 2 connections. Only ports without a saved fwd_port_cfg entry get them; saved entries stay as they are."""
import cli  # noqa: F401  (import order)
import unittest
from unittest.mock import MagicMock, patch

from bbs import bbs_cfg_check as chk
from bbs.bbs_main import BBS
from cfg.default_config import getNew_BBS_Port_cfg
from gui.bbs_gui.bbs_settings import ports_model

RADIO = dict(block_time=3, send_limit=1, conn_limit=1)
IP = dict(block_time=3, send_limit=0, conn_limit=2)
PORTS = {0: dict(parm_PortTyp='KISSSER'), 1: dict(parm_PortTyp='AXIP'), 2: dict(parm_PortTyp='KISSTCP'),
         3: dict(parm_PortTyp='AXIP', parm_port_kind='radio'), 4: dict(parm_PortTyp='KISSTCP', parm_port_kind='ip')}


class Factory(unittest.TestCase):
    def test_no_argument_is_radio(self):
        self.assertEqual(getNew_BBS_Port_cfg(), getNew_BBS_Port_cfg('radio'))
        self.assertEqual(getNew_BBS_Port_cfg(), RADIO)

    def test_ip(self):
        self.assertEqual(getNew_BBS_Port_cfg('ip'), IP)

    def test_unknown_kind_is_radio(self):
        self.assertEqual(getNew_BBS_Port_cfg('auto'), RADIO)


class BbsFallback(unittest.TestCase):
    def setUp(self):
        self.bbs = object.__new__(BBS)
        self.bbs._fwd_port_cfg = {}
        popt = MagicMock()
        popt.get_port_CFG_fm_id.side_effect = lambda pid: dict(PORTS.get(pid, {}))
        p = patch('bbs.bbs_main.POPT_CFG', popt)
        p.start()
        self.addCleanup(p.stop)

    def test_kind_without_entry(self):
        self.assertEqual(self.bbs._port_cfg(0), RADIO)
        self.assertEqual(self.bbs._port_cfg(1), IP)
        self.assertEqual(self.bbs._port_cfg(2), RADIO)       # KISS-TCP (Direwolf) goes on the air
        self.assertEqual(self.bbs._port_cfg(3), RADIO)       # 'is radio' switch wins
        self.assertEqual(self.bbs._port_cfg(4), IP)
        self.assertEqual(self.bbs._port_cfg(9), IP)          # unknown port: cfg.port_kind's safe side

    def test_saved_entry_stays(self):
        saved = dict(block_time=5, send_limit=1, conn_limit=1)
        self.bbs._fwd_port_cfg = {1: saved}
        self.assertIs(self.bbs._port_cfg(1), saved)

    def test_block_limit(self):
        self.bbs._fwd_ports = {0: dict(block_byte_c=50_000), 1: dict(block_byte_c=50_000)}
        self.assertTrue(self.bbs._is_block_limit(0))
        self.assertFalse(self.bbs._is_block_limit(1))


class PortsTab(unittest.TestCase):
    TYPES = {0: 'KISSSER', 1: 'AXIP'}

    def test_form_shows_kind_values(self):
        form = ports_model.form_from_cfg({}, self.TYPES)
        self.assertEqual(form[0]['send_limit'], '1')
        self.assertEqual((form[1]['send_limit'], form[1]['conn_limit']), ('0', '2'))

    def test_port_kinds_switch(self):
        form = ports_model.form_from_cfg({}, self.TYPES, {0: 'radio', 1: 'radio'})
        self.assertEqual(form[1]['send_limit'], '1')

    def test_saved_entry_shown(self):
        form = ports_model.form_from_cfg({'fwd_port_cfg': {1: dict(RADIO)}}, self.TYPES)
        self.assertEqual(form[1]['send_limit'], '1')

    def test_port_kinds_of_popt_cfg(self):
        popt = MagicMock()
        popt.get_port_CFGs.return_value = dict(PORTS)
        self.assertEqual(chk.port_kinds(popt), {0: 'radio', 1: 'ip', 2: 'radio', 3: 'radio', 4: 'ip'})


if __name__ == '__main__':
    unittest.main()
