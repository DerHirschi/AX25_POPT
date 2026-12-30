import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83 user bug (KOORDINATION): "New connection" no longer filled in the AXIP IP/port of a known station picked from
the favourites or 'Recent'. Since PRIO 142 (R75) _fill_from set the port before the target: the port's AXIP lookup
(mh_axip, UserDB then MH) asked for the call that was in the target field before (mostly none) and filled nothing;
a station without a known address kept the address of the station picked before. Now the target first, then the
port, and a new pick starts with empty AXIP fields.

The history and the favourites hold no AXIP address (cfg/schema/new_conn.ENTRY_KEYS): a remote GUI session can
neither mask nor lose one there. A masked answer ('***', a remote client) is never written back to the UserDB.
Fake facade (tests/fake_ui_client), calls MD<n>xxx, addresses 10.0.0.x, ports from 10093."""
import unittest
from unittest import mock

from cfg.schema import new_conn as schema
from gui import new_conn_model as m
from tests.test_gui_newconn_r75_142 import _Dialog, entry

KNOWN = {'MD4ABC': ['10.0.0.4', 10094], 'MD5XYZ': ['10.0.0.5', 10095]}


class _Axip(_Dialog):
    def setUp(self):
        super().setUp()
        self.asked = []

        def mh_axip(call):
            self.asked.append(call)
            return list(KNOWN.get(call, ['', 0]))
        self.ui.queries['mh_axip'] = mh_axip

    @staticmethod
    def fields(win):
        return win._axip_ip_var.get(), win._axip_port_var.get()

    def pick_hist(self, win, dest):
        iid = next(i for i in win._hist_tree.get_children() if win._hist_tree.item(i, 'values')[0] == dest)
        win._hist_tree.selection_set(iid)
        win._on_hist_pick()


class TestPrefill(_Axip):
    def test_recent_pick_fills_the_known_address(self):
        self.root.connect_history.update({'MD4ABC': m.stamp(entry('MD4ABC', port=2), 100.0)})
        win = self.open()
        self.pick_hist(win, 'MD4ABC')
        self.assertEqual((win._call_txt_inp_var.get(), win._port_index), ('MD4ABC', 2))
        self.assertEqual(self.fields(win), ('10.0.0.4', '10094'))
        self.assertEqual(self.asked[-1], 'MD4ABC')              # asked for the picked station, not the one before

    def test_favourite_pick_fills_the_known_address(self):
        self.root.connect_favs = [entry('MD5XYZ', port=2)]
        win = self.open()
        win._fav_tree.selection_set(win._fav_tree.get_children()[0])
        win._on_fav_pick()
        self.assertEqual(self.fields(win), ('10.0.0.5', '10095'))

    def test_unknown_station_never_keeps_the_address_before(self):
        self.root.connect_history.update({'MD4ABC': m.stamp(entry('MD4ABC', port=2), 200.0),
                                          'MD6NEW': m.stamp(entry('MD6NEW', port=2), 100.0)})
        win = self.open()
        self.pick_hist(win, 'MD4ABC')
        self.pick_hist(win, 'MD6NEW')
        self.assertEqual(self.fields(win), ('', ''))
        self.pick_hist(win, 'MD4ABC')
        self.assertEqual(self.fields(win), ('10.0.0.4', '10094'))

    def test_typed_target_and_port_still_fill(self):
        win = self.open()
        win._call_txt_inp_var.set('MD4ABC')
        win._set_port_index(2)
        self.assertEqual(self.fields(win), ('10.0.0.4', '10094'))
        win.preset_ent('MD5XYZ', 2)                             # the network picture's connect dialog
        self.assertEqual(self.fields(win), ('10.0.0.5', '10095'))

    def test_a_port_change_keeps_a_typed_address(self):
        win = self.open()
        win._call_txt_inp_var.set('MD6NEW')
        win._set_port_index(2)
        win._axip_ip_var.set('10.0.0.66')
        win._axip_port_var.set('10096')
        win._set_port_index(2)                                  # nothing known: the hand typed one stays
        self.assertEqual(self.fields(win), ('10.0.0.66', '10096'))


class TestNoAddressInTheLists(unittest.TestCase):
    def test_entries_carry_no_axip_address(self):
        """ a remote GUI session writes the lists over newconn.*: there is no address in them to mask or lose """
        self.assertFalse([k for k in schema.ENTRY_KEYS if 'axip' in k or 'host' in k or k in ('ip', 'port')])
        ent = schema.tidy_entry(dict(entry('MD4ABC', port=2), axip_host='10.0.0.4', axip_port=10094))
        self.assertNotIn('axip_host', ent)


class TestMaskedNeverWrittenBack(_Axip):
    def test_masked_answer_connects_nothing_and_writes_nothing(self):
        """ a remote client gets '***' for an address it may not see: the dialog never stores it """
        self.ui.queries['mh_axip'] = lambda call: ['***', 10094]
        self.root.connect_history.update({'MD4ABC': m.stamp(entry('MD4ABC', port=2), 100.0)})
        win = self.open()
        with mock.patch('gui.guiNewConnWin.get_ip_by_hostname', return_value=''):
            self.pick_hist(win, 'MD4ABC')
            self.assertEqual(self.fields(win), ('***', '10094'))
            win._process_new_conn_win()
        self.assertEqual(self.ui.calls_named('userdb.set_axip'), [])
        self.assertEqual(self.ui.calls_named('chan.connect'), [])
        self.assertIn('AXIP', self.qso[-1][0])

    def test_typed_address_is_stored(self):
        """ counter check: an address typed by hand still goes to the UserDB (locally) """
        win = self.open()
        win._call_txt_inp_var.set('MD6NEW')
        win._set_port_index(2)
        win._axip_ip_var.set('10.0.0.66')
        win._axip_port_var.set('10096')
        win._process_new_conn_win()
        self.ui.finish(ok=True)                         # the core took the connect: now it is stored (part 2)
        win._ui_sub.drain()
        stored = self.ui.calls_named('userdb.set_axip')
        self.assertEqual([(a['call'], a['host'], a['port']) for a in stored], [('MD6NEW', '10.0.0.66', 10096)])


if __name__ == '__main__':
    unittest.main()
