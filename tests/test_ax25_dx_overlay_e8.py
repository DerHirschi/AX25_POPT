"""
PRIO 53 E8 (planung/AUTOMATION/SKIZZE_DXMODUS.md §10, DEV-Plan-Automation): DX mode PacLen/MaxFrame overlay in
AX25Conn. At the end of _set_packet_param (port, station and UserDB already applied) and in _eax_maxframe:
- the overlay only lowers: min(own value, overlay), at least 1 (never raises a smaller own value);
- only new links (X6): a running link keeps its values, a later overlay change does not reach it;
- pipes and the TNC2 emulator (app binding) are not capped (X11): their links get the values before the overlay;
- no DX mode / no core / a core that raises: the values as before.
The DX core (DEV-Core, core/dx_mode.py) is reached via popt_handler.get_dx_mode(); here a stand-in.
"""
import logging
import unittest
from types import MappingProxyType, SimpleNamespace

import cli  # noqa: F401  (import order: avoids circular imports)
from ax25.ax25_l3.ax25Connection import AX25Conn
from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint


def setUpModule():
    logging.disable(logging.CRITICAL)


def tearDownModule():
    logging.disable(logging.NOTSET)


class _Dx:
    def __init__(self, overlays=None, fail=False):
        self.overlays = dict(overlays or {})
        self.fail = fail
        self.asked = []

    def overlay(self, port_id):
        self.asked.append(port_id)
        if self.fail:
            raise RuntimeError('dx core broken (test)')
        return self.overlays.get(port_id)


def _conn(dx=None, port_id=4, port_cfg=None, stat_cfg=None, user=None, no_core=False):
    conn = AX25Conn.__new__(AX25Conn)
    conn.uid = 'MD1AAA:MD2BBB'
    conn.port_id = port_id
    conn._port_cfg = dict(port_cfg or {'parm_PacLen': 160, 'parm_MaxFrame': 3,
                                       'parm_eax_mode': 'accept', 'parm_eax_maxframe': 32})
    conn._stat_cfg = dict(stat_cfg or {})
    conn.user_db_ent = user
    conn.app_bind = None                            # conn.pipe reads it (no setter since R40 MUSS-3)
    conn._popt_handler = SimpleNamespace() if no_core else SimpleNamespace(get_dx_mode=lambda: dx)
    conn._set_packet_param()
    return conn


class TestOverlay(unittest.TestCase):
    def test_off_values_as_before(self):
        conn = _conn(dx=None)
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))
        self.assertEqual(conn._eax_maxframe(), 32)

    def test_without_core(self):
        conn = _conn(no_core=True)
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))

    def test_core_raises(self):
        conn = _conn(dx=_Dx(fail=True))
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))
        self.assertEqual(conn._eax_maxframe(), 32)

    def test_read_only_mapping_of_the_core(self):
        """ core/dx_mode.py hands out MappingProxyType, not dict """
        overlay = MappingProxyType({'paclen': 80, 'maxframe': 1, 'eax_maxframe': 4})
        conn = _conn(dx=_Dx({4: overlay}))
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame, conn._eax_maxframe()), (80, 1, 4))

    def test_caps_paclen_maxframe_eax(self):
        conn = _conn(dx=_Dx({4: {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 4}}))
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (80, 1))
        self.assertEqual(conn._eax_maxframe(), 4)

    def test_other_port_untouched(self):
        conn = _conn(dx=_Dx({5: {'paclen': 80, 'maxframe': 1}}), port_id=4)
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))

    def test_minimum_never_raises(self):
        """ an overlay above the own value does not raise it (station 60 / 1 stays) """
        conn = _conn(dx=_Dx({4: {'paclen': 120, 'maxframe': 2, 'eax_maxframe': 64}}),
                     stat_cfg={'stat_parm_PacLen': 60, 'stat_parm_MaxFrame': 1})
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (60, 1))
        self.assertEqual(conn._eax_maxframe(), 32)

    def test_after_userdb_values(self):
        """ the hook sits after station and UserDB: the UserDB value is capped, not replaced """
        user = SimpleNamespace(pac_len=200, max_pac=7)
        conn = _conn(dx=_Dx({4: {'paclen': 100, 'maxframe': 2}}), user=user)
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (100, 2))

    def test_partial_and_bad_values(self):
        conn = _conn(dx=_Dx({4: {'maxframe': 0, 'paclen': 'x'}}))
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))
        conn = _conn(dx=_Dx({4: {'maxframe': 2}}))
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 2))

    def test_running_link_keeps_values(self):
        """ X6: switched on after the link came up -> nothing changes for it (no new query) """
        dx = _Dx()
        conn = _conn(dx=dx)
        dx.overlays[4] = {'paclen': 40, 'maxframe': 1, 'eax_maxframe': 2}
        asked = len(dx.asked)
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))
        self.assertEqual(conn._eax_maxframe(), 32)
        self.assertEqual(len(dx.asked), asked)

    def test_eax_switch_uses_the_cap_of_this_link(self):
        conn = _conn(dx=_Dx({4: {'eax_maxframe': 5}}))
        conn.modulo = 8
        conn.tx_buf_unACK = {}
        conn.set_modulo(128)
        self.assertEqual(conn.parm_MaxFrame, 5)
        conn.set_modulo(8)
        self.assertEqual(conn.parm_MaxFrame, 3)


class TestNotCapped(unittest.TestCase):
    """ X11: pipes and the TNC2 emulator set their values on purpose """

    def test_app_binding_gets_the_values_before(self):
        conn = _conn(dx=_Dx({4: {'paclen': 80, 'maxframe': 1, 'eax_maxframe': 4}}))
        conn.ft_obj = None
        conn.ft_queue = []
        conn.l3_link = None
        self.assertTrue(conn.set_app_bind(object()))
        self.assertEqual((conn.parm_PacLen, conn.parm_MaxFrame), (160, 3))
        self.assertEqual(conn._eax_maxframe(), 32)

    def test_pipe_set_at_start_is_not_capped(self):
        """ the overlay query itself says no while a pipe is there (the pipe endpoint is the app binding) """
        conn = AX25Conn.__new__(AX25Conn)
        conn.app_bind = ConnPipeEndpoint.__new__(ConnPipeEndpoint)
        self.assertIs(conn.pipe, conn.app_bind)
        conn._popt_handler = SimpleNamespace(get_dx_mode=lambda: _Dx({4: {'paclen': 10}}))
        conn.port_id = 4
        self.assertIsNone(conn._dx_overlay())


if __name__ == '__main__':
    unittest.main()
