"""Wartestelle #8 (R68, DEV-GUI/berichte/WARTESTELLEN_R67.md): opening the BBS settings waited 6-7 rounds of the core
(userdb.bbs_pw_set, bbs.partner_states, cfg.get, bbs.import_state, bbs.mailsrv_state, bbs.mailsrv_cfg,
bbs.passive_stats; ~1.3 s at 200 ms). Now the short queries of request / query_then go over query_async, the
partner states and the password probe are kept on the main window (pattern of gui/settings/core_link: a settings
window opened again waits for none of them), the passive tab's counters come over query_async. Without
query_async everything is asked at once as before. No Tk window, fake client. Calls invented (MD<n>xxx)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import UserDB.userdb_ui_port  # noqa: F401  (registers userdb.*)
import bbs.bbs_ui_port_mailsrv  # noqa: F401  (registers bbs.mailsrv_*)
import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.*)
import core.ui_port.cfg_port  # noqa: F401  (registers cfg.get)
from gui.bbs_gui.bbs_settings import bbs_link as bl
from gui.guiMain import ui_access

VALUES = {'bbs.partner_states': {'MD2BBS': {'state': 'idle'}}, 'userdb.bbs_pw_set': {},
          'bbs.mailsrv_cfg': {'pop3': {}}, 'bbs.mailsrv_state': {'pop3': 'off'}, 'bbs.import_state': {},
          'cfg.get': {'version': 1, 'value': {}}, 'bbs.passive_stats': {'rx_pn': 2, 'drop_gap': 1}}
OPEN_SHORT = (('request', 'bbs.mailsrv_cfg', {}), ('request', 'bbs.mailsrv_state', {}),
              ('query_then', 'cfg.get', {'area': 'pms_footer'}), ('query_then', 'bbs.import_state', {}))


class Client:
    origin = 'local'

    def __init__(self, with_async=True):
        self.queries, self.due, self.tickets, self.asked = [], [], 0, []
        if not with_async:
            self.query_async = None

    def query(self, name, /, **args):
        self.queries.append(name)
        return VALUES.get(name)

    def query_async(self, name, args=None, done=None, owner=None):
        self.tickets += 1
        self.asked.append(name)
        self.due.append((done, VALUES.get(name)))
        return self.tickets

    def poll(self):
        due, self.due = self.due, []
        for done, value in due:
            done(True, '', value)

    def cancel(self, ticket):
        pass


class Rounds(unittest.TestCase):
    def setUp(self):
        for name, fnc in (('client_of', lambda owner: getattr(owner, 'ui_client', None)),
                          ('_collector_of', lambda owner: getattr(owner, 'ui_collector', None)),
                          ('core_query', lambda owner, name, **args: owner.ui_client.query(name, **args))):
            p = mock.patch.object(ui_access, name, fnc)
            p.start()
            self.addCleanup(p.stop)

    def root(self, client):
        return SimpleNamespace(ui_client=client, ui_collector=SimpleNamespace(poll_client=None))

    def open_window(self, root):
        """ what the window asks while it opens """
        link = bl.BbsLink(root)
        reqs = [getattr(link, how)(name, **args) for how, name, args in OPEN_SHORT]
        link.partner_states()
        link.pw_check()
        return link, reqs

    def test_short_queries_do_not_wait(self):
        client = Client()
        link, reqs = self.open_window(self.root(client))
        waited = [n for n in client.queries if n not in ('bbs.partner_states', 'userdb.bbs_pw_set')]
        self.assertEqual(waited, [])
        self.assertTrue(all(r.poll() is None for r in reqs))
        client.poll()
        self.assertEqual([r.poll()[0] for r in reqs], ['ok'] * len(reqs))
        self.assertEqual(reqs[0].poll()[1], {'pop3': {}})

    def test_window_opened_again_waits_for_nothing(self):
        client = Client()
        root = self.root(client)
        link, _ = self.open_window(root)
        client.poll()
        link.close()
        first = len(client.queries)
        self.assertLessEqual(first, 2)              # first open: partner states + password probe at most
        link2, _ = self.open_window(root)
        self.assertEqual(len(client.queries), first)
        self.assertEqual(link2.partner_states(), {'MD2BBS': {'state': 'idle'}})

    def test_new_client_starts_empty(self):
        root = self.root(Client())
        self.open_window(root)
        root.ui_client = Client()
        self.open_window(root)
        self.assertIn('bbs.partner_states', root.ui_client.asked)     # asked again (PRIO 98: primed, async)

    def test_without_query_async_as_before(self):
        client = Client(with_async=False)
        _link, reqs = self.open_window(self.root(client))
        self.assertEqual([r.poll()[0] for r in reqs], ['ok'] * len(reqs))
        self.assertIn('bbs.mailsrv_cfg', client.queries)

    def test_failed_async_answer_is_an_error(self):
        client = Client()
        link = bl.BbsLink(self.root(client))
        req = link.request('bbs.mailsrv_cfg')
        done, _value = client.due.pop()
        done(False, 'timeout', None)
        self.assertEqual(req.poll(), ('err', 'timeout'))

    def test_passive_tab_counters_without_waiting(self):
        from gui.bbs_gui.bbs_settings import guiBBS_Passive_Settings as tab
        client = Client()
        tab_obj = SimpleNamespace(_root_win=self.root(client), _stats_label=mock.Mock(),
                                  _getTabStr=lambda k: '{} {}')
        tab_obj.show_stats = lambda stats: tab.BBSPassiveFwdSettings.show_stats(tab_obj, stats)
        tab_obj.passive_stats = lambda: tab.BBSPassiveFwdSettings.passive_stats(tab_obj)
        tab.BBSPassiveFwdSettings.load_stats(tab_obj)
        self.assertEqual(client.queries, [])
        client.poll()
        tab_obj._stats_label.configure.assert_called_with(text='2 1')


if __name__ == '__main__':
    unittest.main()
