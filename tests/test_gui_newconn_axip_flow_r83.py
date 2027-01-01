import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""R83 user bug part 2 (KOORDINATION): "I connected the station in this session and typed IP/port, still nothing is
filled in - the IP seems not even to be stored". The whole way of a typed AXIP address with the real pieces behind
the facade: a fresh UserDB (UserDB.UserDBmain.UserDB), the real handler of userdb.set_axip (core/ui_port/conn_port)
and the real lookup MHList.get_AXIP_fm_DB_MH (UserDB first, then the MH list). chan.connect makes the UserDB entry
as ax25Connection does (get_entry add_new); a station that answers leaves an MH entry with its address, a silent
one none. Then the dialog is opened again: typed target + port, favourite, 'Recent'.

The fault: set_axip went out before chan.connect and only writes an existing entry, so a new station that did not
answer lost the typed address. Now the dialog sends it once the core took the connect (job_done ok). Counter check
on R83 before the fix: test_new_station_silent red. Calls MD<n>xxx, addresses 10.0.0.x, ports from 10093."""
import unittest
from types import SimpleNamespace
from unittest import mock

from gui import new_conn_model as m
from tests.test_gui_newconn_r75_142 import _Dialog, entry

ADDR = ('10.0.0.7', 10097)
FILLED = [(ADDR[0], str(ADDR[1]))] * 3


class _Flow(_Dialog):
    answers = True              # the station answers: an MH entry with its address
    refuse_connect = False

    def setUp(self):
        super().setUp()
        from UserDB.UserDBmain import UserDB
        from ax25.ax25_util.ax25MHList import MHList
        from core.ui_port import conn_port
        self.db = UserDB()
        self.mh = SimpleNamespace(_MH_db={2: {}})
        for target in ('UserDB.UserDBmain.USER_DB', 'ax25.ax25_util.ax25MHList.USER_DB'):
            patch = mock.patch(target, self.db)
            patch.start()
            self.addCleanup(patch.stop)
        core = SimpleNamespace(get_MH=SimpleNamespace(get_AXIP_fm_DB_MH=lambda c, *a: MHList.get_AXIP_fm_DB_MH(
            self.mh, c)))
        self.ui.queries['mh_axip'] = lambda call: conn_port._mh_axip(core, call)
        self.stored = []
        call0 = self.ui.call

        def call(name, /, **args):
            job = call0(name, **args)
            if name == 'userdb.set_axip':
                try:
                    conn_port._userdb_set_axip(core, args['call'], args['host'], args['port'])
                    self.stored.append(('ok', args['call'], args['host']))
                except Exception as ex:      # noqa: BLE001  the job fails as in the core
                    self.stored.append((type(ex).__name__, args['call'], args['host']))
            elif name == 'chan.connect' and not self.refuse_connect:
                self.db.get_entry(args['dest_call'], add_new=True)          # ax25Connection.__init__
                if self.answers:
                    self.mh._MH_db[2][args['dest_call']] = SimpleNamespace(axip_add=ADDR)
            return job
        self.ui.call = call

    operator = False            # the remote operator (R74 G4): never stores an address

    def connect_typed(self, dest, host=ADDR[0]):
        win = self.open()
        if self.operator:
            win._operator = True
        win._call_txt_inp_var.set(dest)
        win._set_port_index(2)
        win._axip_ip_var.set(host)
        win._axip_port_var.set(str(ADDR[1]))
        win._process_new_conn_win()
        jobs = [j for j, n in self.ui.open_jobs if n == 'chan.connect']
        self.assertEqual(len(jobs), 1)
        self.ui.finish(ok=not self.refuse_connect, error='Busy' if self.refuse_connect else '', job_id=jobs[0])
        if win._ui_sub is not None:
            win._ui_sub.drain()
        try:
            win.destroy_win()
        except Exception:       # noqa: BLE001  already closed by the accepted connect
            pass

    @staticmethod
    def fields(win):
        return win._axip_ip_var.get(), win._axip_port_var.get()

    def reopened(self, dest):
        """ [typed target + port, favourite, recent] of a dialog opened again """
        self.root.connect_favs = [entry(dest, port=2)]
        self.root.connect_history.setdefault(dest, m.stamp(entry(dest, port=2), 100.0))
        out = []
        win = self.open()
        win._call_txt_inp_var.set(dest)
        win._set_port_index(2)
        out.append(self.fields(win))
        win.destroy_win()
        win = self.open()
        win._fav_tree.selection_set(win._fav_tree.get_children()[0])
        win._on_fav_pick()
        out.append(self.fields(win))
        win.destroy_win()
        win = self.open()
        iid = next(i for i in win._hist_tree.get_children() if win._hist_tree.item(i, 'values')[0] == dest)
        win._hist_tree.selection_set(iid)
        win._on_hist_pick()
        out.append(self.fields(win))
        win.destroy_win()
        return out


class TestNewStationSilent(_Flow):
    answers = False

    def test_new_station_silent(self):
        """ the user's case: new station, no answer, dialog again -> the typed address is there """
        self.connect_typed('MD7NEW')
        self.assertEqual(self.stored, [('ok', 'MD7NEW', ADDR[0])])
        self.assertEqual(self.db.get_AXIP('MD7NEW'), ADDR)
        self.assertEqual(self.reopened('MD7NEW'), FILLED)

    def test_masked_host_never_stored(self):
        """ a masked value (remote GUI) is never written back as an address """
        for host in ('***', '***#a1b2'):
            with self.subTest(host=host), mock.patch('gui.guiNewConnWin.get_ip_by_hostname', return_value=ADDR[0]):
                self.connect_typed('MD7NEW', host=host)      # resolved (as a host name would be): it connects
        self.assertFalse(self.ui.calls_named('userdb.set_axip'))
        self.assertEqual(self.db.get_AXIP('MD7NEW'), ('', 0))


class TestNewStationAnswers(_Flow):
    def test_new_station_answers(self):
        self.connect_typed('MD7NEW')
        self.assertEqual(self.stored, [('ok', 'MD7NEW', ADDR[0])])
        self.assertEqual(self.reopened('MD7NEW'), FILLED)


class TestKnownStationSilent(_Flow):
    answers = False

    def test_known_station_silent(self):
        self.db.get_entry('MD8OLD', add_new=True)
        self.connect_typed('MD8OLD')
        self.assertEqual(self.stored, [('ok', 'MD8OLD', ADDR[0])])
        self.assertEqual(self.reopened('MD8OLD'), FILLED)


class TestConnectRefused(_Flow):
    refuse_connect = True

    def test_nothing_stored_when_the_core_refuses(self):
        """ no connection, no entry: the address is not stored (and no entry made for it) """
        self.connect_typed('MD7NEW')
        self.assertFalse(self.ui.calls_named('userdb.set_axip'))
        self.assertIsNone(self.db.get_entry('MD7NEW', add_new=False))


class TestOperatorNeverStores(_Flow):
    """ R74 G4 (test_gui_operator_qso_r74): a remote operator connects with a typed address, but never writes it
    to the core's UserDB - the behaviour the source check of the dialog held before """
    answers = False
    operator = True

    def test_operator_never_stores(self):
        self.connect_typed('MD7NEW')
        self.assertFalse(self.ui.calls_named('userdb.set_axip'))
        self.assertEqual(self.db.get_AXIP('MD7NEW'), ('', 0))
        self.assertEqual(len([n for n, _a, _j in self.ui.calls if n == 'chan.connect']), 1)     # it connects


class TestOrder(_Flow):
    answers = False

    def test_set_axip_after_the_connect(self):
        self.connect_typed('MD7NEW')
        names = [n for n, _a, _j in self.ui.calls if n in ('chan.connect', 'userdb.set_axip')]
        self.assertEqual(names, ['chan.connect', 'userdb.set_axip'])
        self.assertEqual(self.ui.calls_named('userdb.set_axip'), [{'call': 'MD7NEW', 'host': ADDR[0],
                                                                    'port': ADDR[1]}])


if __name__ == '__main__':
    unittest.main()
