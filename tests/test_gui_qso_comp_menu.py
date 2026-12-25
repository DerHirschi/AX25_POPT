"""
R64 PRIO 92: QSO window right-click menu - compression of the connection (conn.comp_state / conn.comp_set) and the
greyed User-DB sync entry (gui/guiMain/qso_comp_menu.py). The states come from the real facade over a LocalClient.
"""
import threading
import unittest
from types import SimpleNamespace
from unittest import mock

from ax25.ax25_comp.conn_comp import ConnComp
from core.ui_port import LocalClient
from fnc.str_fnc import get_strTab
from gui.gui_classes.row_menu_model import object_lines
from gui.guiMain import qso_comp_menu as qm
from cfg.string_tab_qsomenu import STR_TABLE_QSOMENU
from test_ui_port_s2_facade import fake_core, tasker_round

SID = b'[PoPT-1.0-C$]'


def tr(key):
    return get_strTab(key, 0)


def _lines(state, switch=None):
    return object_lines(qm.comp_entries(state, tr, switch or (lambda on: None)), lambda x: x)


class TestEntries(unittest.TestCase):

    def test_no_connection_greyed(self):
        self.assertEqual(_lines(None), [('action', tr('qcomp_no_conn'), False, None)])

    def test_peer_offers_enable(self):
        calls = []
        (kind, label, enabled, cb), = _lines({'state': 'off', 'on': False, 'peer_can': True}, calls.append)
        self.assertEqual((label, enabled), ('Komprimierung aktivieren', True))
        cb()
        self.assertEqual(calls, [True])

    def test_peer_without_comp_greyed_with_reason(self):
        (kind, label, enabled, cb), = _lines({'state': 'off', 'on': False, 'peer_can': False})
        self.assertFalse(enabled)
        self.assertIn('COMP', label)

    def test_on_switches_off(self):
        calls = []
        (kind, label, enabled, cb), = _lines({'state': 'on', 'on': True, 'peer_can': True}, calls.append)
        self.assertEqual((label, enabled), ('Komprimierung aus', True))
        cb()
        self.assertEqual(calls, [False])

    def test_busy_greyed(self):
        for st in qm.BUSY_STATES:
            (kind, label, enabled, cb), = _lines({'state': st, 'on': False, 'peer_can': True})
            self.assertFalse(enabled, st)

    def test_err_like_off(self):
        (kind, label, enabled, cb), = _lines({'state': 'err', 'on': False, 'peer_can': False, 'error': 'x'})
        self.assertEqual((label, enabled), (tr('qcomp_no_peer'), False))

    def test_uds_greyed(self):
        (kind, label, enabled, cb), = object_lines(qm.uds_entries(tr), lambda x: x)
        self.assertFalse(enabled)
        self.assertIn('UDS1', label)

    def test_texts_all_languages(self):
        for key, row in STR_TABLE_QSOMENU.items():
            self.assertEqual(len(row), 11, key)
            self.assertTrue(all(row), key)
            self.assertEqual(len({t.count('{}') for t in row}), 1, key)


class TestOverFacade(unittest.TestCase):
    """ the real conn.comp_state answers drive the entries; the switch goes as conn.comp_set """

    def _state(self, conn):
        core = fake_core({1: conn})
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()
        client = LocalClient(core, role='operator')
        self.addCleanup(client.close)
        tasker_round(core)
        return client.query('conn.comp_state', ch_id=1)

    def test_offered_and_not(self):
        comp = ConnComp(family_default='sp')
        comp.peer_offers(SID)
        self.assertTrue(_lines(self._state(SimpleNamespace(comp=comp, user_db_ent=None)))[0][2])
        plain = ConnComp(family_default='sp')
        self.assertFalse(_lines(self._state(SimpleNamespace(comp=plain, user_db_ent=None)))[0][2])

    def test_menu_queries_and_switches(self):
        root = SimpleNamespace(sysMsg_to_qso=mock.Mock())
        st = {'state': 'off', 'on': False, 'peer_can': True}
        with mock.patch.object(qm, 'core_query_then', side_effect=lambda o, n, done, **a: done(True, '', st)) as q, \
                mock.patch.object(qm, 'core_call_result',
                                  side_effect=lambda o, n, done, **a: done(False, 'has not offered', None) or 7) as c:
            ents = qm.QsoCompMenu(root, tr).entries(3)
            self.assertEqual(q.call_args.args[1], 'conn.comp_state')
            self.assertEqual(q.call_args.kwargs, {'ch_id': 3})
            ents[0][2]()
        self.assertEqual(c.call_args.args[1], 'conn.comp_set')
        self.assertEqual(c.call_args.kwargs, {'ch_id': 3, 'on': True, 'family': None})
        root.sysMsg_to_qso.assert_called_once_with('Komprimierung abgelehnt: has not offered', 3)

    def test_no_channel_no_query(self):
        with mock.patch.object(qm, 'core_query_then') as q:
            ents = qm.QsoCompMenu(SimpleNamespace(), tr).entries(0)
        q.assert_not_called()
        self.assertIsNone(ents[0][2])


class TestQsoMenuHook(unittest.TestCase):
    """ the entries are in the QSO menu of the main window, between User-DB and Clear QSO """

    def test_in_qso_menu(self):
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        utils = mock.MagicMock()
        utils._getTabStr = tr
        utils._root_cl = SimpleNamespace(channel_index=0)
        utils._menubar_check_entries = lambda: []
        utils._qso_comp_entries = lambda: GuiUtilities._qso_comp_entries(utils)
        labels = [e[1] for e in GuiUtilities._qso_menu_entries(utils) if e[0] != 'sep']
        i = labels.index(tr('qcomp_no_conn'))
        self.assertEqual(labels[i - 1:i + 3],
                         [tr('user_db'), tr('qcomp_no_conn'), tr('qmenu_uds_sync'), tr('clean_just_qso_win')])


if __name__ == '__main__':
    unittest.main()
