"""PRIO 92: window "User DB sync" (gui/UserDB/guiUserDBsync.py) and its Tk-free model (userdb_sync_model.py).
The model against a fake port with frozen answers (as the facade gives copies) and against the real facade of two
stations wired back to back (tests/uds1_hub_link); the window under xvfb with the fake port: table without a scroll
bar, paging, choosing, key shown once and never kept, polling only while a fetch runs, fits 1280x720 / 1536x810.
Calls and values invented (MD<n>xxx), keys made up here, no user data."""
import cli  # noqa: F401  (import order: avoids circular imports)
import os
import time
import tkinter as tk
import unittest
from types import MappingProxyType, SimpleNamespace
from unittest import mock

from gui.UserDB import userdb_sync_model as model_mod
from gui.UserDB.userdb_sync_model import SyncModel, PAGE, PartnerListModel, LIST_PAGE

KEY = 'c0ffee00' * 8


def tr(key):
    from fnc.str_fnc import get_strTab
    return get_strTab(key, 0)


def frozen(value):
    if isinstance(value, dict):
        return MappingProxyType({k: frozen(v) for k, v in value.items()})
    if isinstance(value, list):
        return tuple(frozen(v) for v in value)
    return value


def partner_row(call, key_set=False, key_expected=False, enabled=True, cap='W', reviews=0, last_fetch=0):
    return {'call': call, 'cap': cap, 'enabled': enabled, 'key_set': key_set, 'key_expected': key_expected,
            'cursor': 0, 'state': 'idle', 'link': False, 'error': '', 'last_fetch': last_fetch, 'last_offer': 0,
            'reviews': reviews}


class FakePort:
    """ udbsync.* as the facade answers it, frozen; commands answer when answer() is called """

    def __init__(self, rows=0, actions=('new',), state='idle', key_set=False, partner='MD2BBB', n_partners=0):
        self.link = {'partner': partner, 'enabled': True, 'cap': 'W', 'key_set': key_set, 'key_expected': False,
                     'link': True, 'state': state, 'error': '', 'cursor': 0}
        self.items = [[f'MD{i % 9 + 1}A{i:03d}'[:9], 'name', f'N{i}', '', 'U', '', actions[i % len(actions)], False]
                      for i in range(rows)]
        self.reviews = [{'id': 7, 'partner': 'MD2BBB', 'kind': 'fetch', 'n': rows, 'summary': {'new': rows},
                         'skipped': 0, 'ts': 0}] if rows else []
        self.partners = [partner_row(f'MD{i % 9 + 1}P{chr(65 + i)}', key_set=i % 3 == 0, key_expected=i % 3 != 2)
                         for i in range(n_partners)]
        self.keys_broken = False
        self.calls = []
        self.queries = []
        self.waiting = []
        self.next_job = 1

    def query(self, name, **args):
        self.queries.append((name, args))
        if name == 'udbsync.link':
            return frozen(self.link if args['call'] == 'MD2BBB' else dict(self.link, partner=''))
        if name == 'udbsync.reviews':
            return frozen([r for r in self.reviews if r['partner'] == args.get('partner')])
        if name == 'udbsync.partners':
            return frozen(self.partners)
        if name == 'udbsync.status':
            return frozen({'keys_load_failed': self.keys_broken})
        if name == 'udbsync.axip_publish':                      # PRIO 122 S2
            return frozen({'own': ['MD1AAA'], 'published': {}})
        if name == 'udbsync.review':
            if not any(r['id'] == args['id'] for r in self.reviews):
                return frozen({'items': [], 'total': 0, 'more': False, 'gone': True})
            off = args['offset']
            page = self.items[off:off + 200]
            return frozen({'items': page, 'total': len(self.items), 'more': off + len(page) < len(self.items),
                           'gone': False})
        raise AssertionError(name)

    def call(self, name, done, **args):
        self.calls.append((name, args))
        job = self.next_job
        self.next_job += 1
        self.waiting.append((job, name, args, done))
        return job

    def answer(self, ok=True, error='', result=None):
        job, name, args, done = self.waiting.pop(0)
        if ok and name in ('udbsync.apply', 'udbsync.discard'):
            self.reviews = []
        done(ok, error, result)


class TestModel(unittest.TestCase):
    def test_paging_and_greyed_rows(self):
        port = FakePort(rows=250, actions=('new', 'lose', 'replace', 'same'))
        m = SyncModel(port, 'md2bbb', tr)
        m.refresh()
        self.assertEqual((m.review_id, m.total, len(m.rows)), (7, 250, PAGE))
        self.assertEqual(m.selected, {i for i in range(250) if i % 4 in (0, 2)})     # only what changes something
        self.assertEqual([r[2] for r in m.rows[:4]], [True, False, True, False])
        m.toggle(1)                                           # greyed: not chosen
        self.assertNotIn(1, m.selected)
        m.toggle(0)
        self.assertNotIn(0, m.selected)
        for _ in range(16):
            m.next_page()
        self.assertEqual(m.offset, 240)
        self.assertEqual(len(m.rows), 10)                     # cut from the facade's second page (200 ...)
        self.assertFalse(m.can_next())
        self.assertEqual(m.page_text(), tr('sync_win_page').format(241, 250, 250))
        m.select_page(False)
        self.assertFalse({240, 242} & m.selected)
        m.prev_page()
        self.assertEqual(m.offset, 225)

    def test_apply_sends_selection_and_reloads(self):
        port = FakePort(rows=3)
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        m.toggle(1)
        m.apply()
        self.assertEqual(port.calls[-1], ('udbsync.apply', {'id': 7, 'selected': [0, 2]}))
        self.assertFalse(m.actions()['apply'])                # one at a time
        port.answer(result=frozen({'changed': 2}))
        self.assertEqual(m.message, tr('sync_win_applied').format(2))
        self.assertEqual((m.review_id, m.rows), (0, []))

    def test_applied_but_cursor_unsaved_shown(self):
        """ SECURITY>KOORDINATION-356 SOLL 3: applied, the cursor not saved - said in the window, not 'failed' """
        port = FakePort(rows=3)
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        m.apply()
        port.answer(result=frozen({'changed': 3, 'warning': 'uds_cursor_unsaved'}))
        self.assertIn(tr('sync_win_applied').format(3), m.message)
        self.assertIn(tr('uds_cursor_unsaved'), m.message)
        self.assertFalse(m.message_ok)
        port.reviews = [dict(id=8, partner='MD2BBB', kind='fetch', n=3, summary={}, skipped=0, ts=0)]
        m.refresh()
        m.apply()
        port.answer(result=frozen({'changed': 1, 'warning': ''}))
        self.assertEqual((m.message, m.message_ok), (tr('sync_win_applied').format(1), True))

    def test_peer_full_time_shown(self):
        """ R66 H1: NAK rate with the partner's time - "other side: full fetch from HH:MM" """
        import time as _t
        port = FakePort()
        port.link.update(error='nak:rate', peer_full=int(_t.time()) + 900)
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        at = _t.strftime('%H:%M', _t.localtime(port.link['peer_full']))
        self.assertIn(tr('sync_win_peer_full').format(at), m.header())
        self.assertNotIn(tr('sync_win_err_rate'), m.header())
        port.link.update(peer_full=0)
        m.refresh()
        self.assertIn(tr('sync_win_err_rate'), m.header())

    def test_peer_full_time_stays_after_delta(self):
        """ U2 (SPEC_CODE_ABGLEICH_R66): a delta went through, the partner's brake still holds - still shown """
        import time as _t
        port = FakePort()
        port.link.update(error='', peer_full=int(_t.time()) + 900)
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        at = _t.strftime('%H:%M', _t.localtime(port.link['peer_full']))
        self.assertIn(tr('sync_win_peer_full').format(at), m.header())
        port.link.update(error='timeout')                   # another error: both shown
        m.refresh()
        self.assertIn(tr('sync_win_peer_full').format(at), m.header())
        self.assertIn(m.error_text('timeout'), m.header())
        port.link.update(error='', peer_full=0)
        m.refresh()
        self.assertNotIn(tr('sync_win_peer_full').split('{')[0].strip(), m.header())

    def test_offer_sent_but_unsaved_shown(self):
        """ R65 hunt H2: the offer went out, its mark not saved - a warning, not 'failed' """
        port = FakePort()
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        m.offer()
        port.answer(result=frozen({'warning': 'uds_offer_unsaved'}))
        self.assertIn(tr('sync_win_offer_sent'), m.message)
        self.assertIn(tr('uds_offer_unsaved'), m.message)
        self.assertFalse(m.message_ok)
        m.offer()
        port.answer(result=frozen({}))
        self.assertEqual((m.message, m.message_ok), (tr('sync_win_offer_sent'), True))

    def test_next_full_and_timeout_in_status(self):
        """ Nachtest 123: the brake says when the next full fetch goes; a fetch that ends with an error does not
            stay on a green 'request sent' """
        port = FakePort(state='idle')
        port.link['next_full'] = int(time.time()) + 1800
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        self.assertIn(tr('sync_win_next_full').format(time.strftime('%H:%M', time.localtime(port.link['next_full']))),
                      m.header())
        port.link['next_full'] = 0
        m.fetch()
        port.link['state'] = 'requested'
        port.answer()
        self.assertEqual((m.message, m.message_ok), (tr('sync_win_fetch_sent'), True))
        port.link.update(state='idle', error='timeout')
        m.refresh()
        self.assertEqual((m.message, m.message_ok), (tr('sync_win_err_timeout'), False))
        m.refresh()
        self.assertNotIn(tr('sync_win_next_full').split('{')[0], m.header())

    def test_unsigned_nak_marked(self):
        port = FakePort()
        port.link['error'] = 'nak:not-partner:unsigned'
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        self.assertIn(f"{tr('sync_win_err_not_partner')} {tr('sync_win_unsigned')}", m.header())

    def test_jumps_to_newest_review(self):
        """ interop B1: a new preview of the partner is shown at once, also when an older one is still open """
        port = FakePort(rows=2)
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        self.assertEqual(m.review_id, 7)
        port.reviews.append({'id': 9, 'partner': 'MD2BBB', 'kind': 'fetch', 'n': 2, 'summary': {'new': 2},
                             'skipped': 0, 'ts': 0})
        m.refresh()
        self.assertEqual(m.review_id, 9)

    def test_link_error_texts(self):
        m = SyncModel(FakePort(), 'MD2BBB', tr)
        m.refresh()
        for code, key in (('timeout', 'sync_win_err_timeout'), ('signature', 'sync_win_err_signature'),
                          ('nak:not-partner', 'sync_win_err_not_partner'), ('nak:replay', 'sync_win_err_replay')):
            m.link['error'] = code
            self.assertIn(tr(key), m.header(), code)
        m.link['error'] = 'nak:range'
        self.assertIn(tr('sync_win_error').format('nak:range'), m.header())

    def test_error_key_text_and_refusal(self):
        port = FakePort()
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        m.fetch(full=True)
        self.assertEqual(port.calls[-1], ('udbsync.fetch', {'call': 'MD2BBB', 'full': True}))
        port.answer(ok=False, error='uds_rate')
        self.assertEqual((m.message, m.message_ok), (tr('uds_rate'), False))
        m.offer()
        port.answer(ok=False, error='GUI: refused something')
        self.assertEqual(m.message, tr('sync_win_failed'))
        port.call = lambda *a, **k: 0
        m.offer()
        self.assertEqual(m.message, tr('sync_win_not_sent'))

    def test_no_partner_only_register(self):
        port = FakePort(partner='')
        m = SyncModel(port, 'MD9ZZZ', tr)
        m.refresh()
        self.assertEqual([k for k, v in m.actions().items() if v], ['register'])     # E4
        self.assertIn('MD9ZZZ', m.header())
        m.register()
        self.assertEqual(port.calls[-1], ('udbsync.partner_set', {'call': 'MD9ZZZ'}))
        port.link['partner'] = 'MD9ZZZ'

    def test_key_new_given_once_never_kept(self):
        port = FakePort(key_set=True)
        m = SyncModel(port, 'MD2BBB', tr)
        m.refresh()
        self.assertTrue(m.needs_key_confirm())
        got = []
        m.key_new(got.append)
        port.answer(result=frozen({'key': KEY}))
        self.assertEqual(got, [KEY])
        self.assertNotIn(KEY, repr(vars(m)))

    def test_poll_only_while_fetch_runs_and_capped(self):
        now = [1000.0]
        port = FakePort()
        m = SyncModel(port, 'MD2BBB', tr, clock=lambda: now[0])
        m.refresh()
        self.assertFalse(m.should_poll())                     # idle: no polling
        m.fetch()
        self.assertTrue(m.should_poll())                      # the command is still open
        port.link['state'] = 'requested'                      # the hub has sent the REQ when the job answers
        port.answer()
        self.assertTrue(m.should_poll())
        now[0] += model_mod.POLL_MAX_S
        self.assertFalse(m.should_poll())                     # at most 130 s
        now[0] = 1000.0
        port.link['state'] = 'idle'
        m.refresh()
        self.assertFalse(m.should_poll())                     # done: stops at once


class TestPartnerList(unittest.TestCase):
    """ L1-L5: the partner list model (Tk-free) against frozen facade answers """

    def test_paging_key_states_dates(self):
        port = FakePort(n_partners=14)
        m = PartnerListModel(port, tr)
        m.refresh()
        page = m.page()
        self.assertEqual(len(page), LIST_PAGE)
        cells = dict(page)
        self.assertEqual(cells['MD1PA'][3], tr('sync_win_keystate_set'))
        self.assertEqual(cells['MD2PB'][3], tr('sync_win_keystate_missing'))
        self.assertEqual(cells['MD3PC'][3], tr('sync_win_keystate_none'))
        self.assertNotEqual(tr('sync_win_keystate_missing'), tr('sync_win_keystate_none'))   # by text, not colour
        self.assertEqual(cells['MD1PA'][6], tr('sync_win_never'))
        self.assertFalse(m.can_prev())
        m.next_page()
        self.assertEqual(len(m.page()), 2)
        self.assertEqual(m.page_text(), tr('sync_win_page').format(13, 14, 14))

    def test_actions_need_a_row_commands(self):
        port = FakePort(n_partners=3)
        m = PartnerListModel(port, tr)
        m.refresh()
        acts = m.actions()
        self.assertEqual({k for k, v in acts.items() if v}, {'new'})
        m.choose('MD1PA')
        self.assertTrue(m.actions()['remove'])
        m.toggle()
        self.assertEqual(port.calls[-1], ('udbsync.partner_set', {'call': 'MD1PA', 'cap': 'W', 'enabled': False}))
        self.assertFalse(m.actions()['toggle'])                 # waits for the answer
        port.answer()
        m.set_cap('M')                                          # not offered: never sent
        self.assertEqual(len(port.calls), 1)
        m.set_cap('C')
        port.answer()
        m.key_clear()
        port.answer()
        m.remove()
        port.answer(ok=False, error='uds_not_partner')
        self.assertEqual([c[0] for c in port.calls[1:]],
                         ['udbsync.partner_set', 'udbsync.key_clear', 'udbsync.partner_remove'])
        self.assertEqual(m.message, tr('uds_not_partner'))
        m.register(' md5new ')
        self.assertEqual(port.calls[-1], ('udbsync.partner_set', {'call': 'MD5NEW'}))
        port.answer(ok=False, error='uds_err_own')
        self.assertEqual(m.message, tr('uds_err_own'))

    def test_mail_direct_switch(self):
        """ PRIO 122 S4: on/off sent with the kept cap and state; the row shows the flag """
        port = FakePort(n_partners=3)
        port.partners[0]['apply_mail_direct'] = True
        m = PartnerListModel(port, tr)
        m.refresh()
        self.assertFalse(m.actions()['mail_direct'])
        m.choose('MD1PA')
        self.assertTrue(m.mail_direct())
        m.set_mail_direct(False)
        self.assertEqual(port.calls[-1], ('udbsync.partner_set', {'call': 'MD1PA', 'cap': 'W', 'enabled': True,
                                                                  'mail_direct': 0}))
        self.assertFalse(m.actions()['mail_direct'])            # waits for the answer
        port.answer()
        m.choose('MD2PB')
        self.assertFalse(m.mail_direct())

    def test_key_clear_only_with_a_key_or_expected(self):
        port = FakePort(n_partners=3)
        m = PartnerListModel(port, tr)
        m.refresh()
        m.choose('MD3PC')                                       # none: nothing to clear
        self.assertFalse(m.actions()['key_clear'])
        m.choose('MD2PB')
        self.assertTrue(m.actions()['key_clear'])


class FacadePortOver:
    """ the model's port over a real LocalClient (jobs run here) """

    def __init__(self, test):
        self.t = test

    def query(self, name, **args):
        return self.t.admin.query(name, **args)

    def call(self, name, done, **args):
        job = self.t.admin.call(name, **args)
        self.t.core.ui_jobs.run_fast()
        self.t.core.ui_jobs.run_slow() if hasattr(self.t.core.ui_jobs, 'run_slow') else None
        end = time.monotonic() + 5
        while time.monotonic() < end:
            self.t.core.ui_events.drain_owned()
            hit = [f for k, f in self.t.rec.got if k == 'job_done' and f.get('id') == job]
            if hit:
                done(bool(hit[-1]['ok']), str(hit[-1].get('error') or ''), hit[-1].get('result'))
                return job
            time.sleep(0.01)
        raise AssertionError(f'{name}: no job_done')


class TestModelOverFacade(unittest.TestCase):
    """ the model with the real udbsync.* facade of station a, b as its partner """

    def setUp(self):
        from test_userdb_sync_ui_port import TestFacade
        self.base = TestFacade('test_status_and_review_offset')     # its setUp only: two stations, facade
        self.base.setUp()
        self.addCleanup(self.base.doCleanups)
        self.addCleanup(self.base.tearDown)

    def test_fetch_preview_apply(self):
        from test_userdb_sync_s3 import wire
        b = self.base
        b.run_cmd('udbsync.partner_set', call='MD2BBB')
        b.b.partners.set_partner('MD1AAA')
        for i in range(20):
            b.b.db.update(f'MD3C{chr(65 + i)}A', {'name': f'N{i}'}, 'U', ts=int(b.clock()) - 100, create=True)
        wire(b.a, b.b)
        m = SyncModel(FacadePortOver(b), 'MD2BBB', tr)
        m.refresh()
        self.assertTrue(m.actions()['fetch'], m.link)
        m.fetch(full=True)
        self.assertEqual(m.total, 20, m.message)
        self.assertEqual(len(m.rows), PAGE)
        m.toggle(0)
        m.apply()
        self.assertEqual(m.message, tr('sync_win_applied').format(19))
        self.assertEqual(m.reviews, [])


class FakeRoot:
    def __init__(self, tk_root):
        self.main_win = tk_root
        self.toplevel_manager = SimpleNamespace()
        self.style = None


class TestWindow(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.addCleanup(self.root.destroy)
        self.root.geometry('1280x720')
        self.fake = FakeRoot(self.root)

    def open(self, port, call='MD2BBB'):
        from gui.UserDB.guiUserDBsync import open_sync_window
        win = open_sync_window(self.fake, call, port=port)
        self.root.update()
        return win

    def test_table_paging_click_no_scrollbar(self):
        port = FakePort(rows=40, actions=('new', 'lose'))
        win = self.open(port)
        self.addCleanup(win.destroy_win)
        tree = win._tree
        self.assertEqual(len(tree.get_children()), PAGE)
        self.assertEqual(tree.item('1', 'tags'), ('grey',))
        self.assertEqual(tree.set('0', 'sel'), '☑')
        self.assertFalse([w for w in _all(win) if isinstance(w, (tk.Scrollbar, tk.ttk.Scrollbar))])
        x, y, _w, _h = tree.bbox('0')
        tree.event_generate('<Button-1>', x=x + 5, y=y + 3)
        self.root.update()
        self.assertEqual(tree.set('0', 'sel'), '☐')
        win._next.invoke()
        self.assertEqual(tree.get_children()[0], str(PAGE))
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True):
            win._btn['apply'].invoke()
        self.assertEqual(port.calls[-1][0], 'udbsync.apply')
        self.assertNotIn(0, port.calls[-1][1]['selected'])
        self.assertEqual(str(win._btn['apply'].cget('state')), 'disabled')   # waits for the answer
        port.answer(result=frozen({'changed': 1}))            # job_done later, outside a button: drawn again
        self.assertEqual(win._status.cget('text'), win._getTabStr('sync_win_applied').format(1))
        self.assertEqual(tree.get_children(), ())

    def test_reopen_brings_window_to_call(self):
        port = FakePort()
        win = self.open(port)
        self.addCleanup(win.destroy_win)
        again = self.open(port, call='MD9ZZZ')
        self.assertIs(again, win)
        self.assertIn('MD9ZZZ', win.title())
        self.assertEqual(str(win._btn['fetch'].cget('state')), 'disabled')
        self.assertTrue(win._btn['register'].winfo_ismapped())
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True):
            win._btn['register'].invoke()
        self.assertEqual(port.calls[-1], ('udbsync.partner_set', {'call': 'MD9ZZZ'}))
        win.set_call('MD2BBB')
        self.root.update()
        self.assertFalse(win._btn['register'].winfo_ismapped())

    def test_key_shown_once_asks_before_replace(self):
        port = FakePort(key_set=True)
        win = self.open(port)
        self.addCleanup(win.destroy_win)
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=False) as ask:
            win._btn['key_new'].invoke()
        ask.assert_called_once()
        self.assertFalse(port.calls)                          # not replaced
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True), \
                mock.patch('cfg.logger_config.logger') as log:
            win._btn['key_new'].invoke()
            port.answer(result=frozen({'key': KEY}))
            self.root.update()
        dlg = win._key_dialog
        self.assertIsNotNone(dlg)
        entry = [w for w in _all(dlg) if isinstance(w, tk.ttk.Entry)][0]
        self.assertEqual(entry.get(), KEY)
        self.assertNotIn(KEY, repr(log.mock_calls))
        win._close_key_dialog()
        self.assertIsNone(win._key_dialog)
        self.assertNotIn(KEY, repr(vars(win)) + repr(vars(win._model)))

    def test_key_entry_hidden(self):
        port = FakePort()
        win = self.open(port)
        self.addCleanup(win.destroy_win)
        win._btn['key_set'].invoke()
        self.root.update()
        entry = [w for w in _all(win._key_dialog) if isinstance(w, tk.ttk.Entry)][0]
        self.assertEqual(str(entry.cget('show')), '*')
        entry.insert(0, KEY)
        # R83 (TESTWACHE Win desktop): a generated key event goes to the window with the focus; on the Win VM desktop
        # the dialog of a withdrawn root is not activated, so the Return never reached the entry (a user's is there:
        # the dialog sets the focus into the entry). Give it the focus first, as the activation would
        entry.focus_force()
        self.root.update()
        self.assertEqual(entry.focus_get(), entry)
        entry.event_generate('<Return>')
        self.root.update()
        self.assertEqual(port.calls[-1], ('udbsync.key_set', {'call': 'MD2BBB', 'key': KEY}))
        self.assertIsNone(win._key_dialog)

    def test_poll_after_cancel_on_close(self):
        port = FakePort(state='requested')
        win = self.open(port)
        win._model._poll_until = time.monotonic() + 100
        win._plan_poll()
        self.assertIsNotNone(win._poll_job)
        job = win._poll_job
        win.destroy_win()
        self.assertNotIn(job, self.root.tk.call('after', 'info'))
        self.assertIsNone(getattr(self.fake.toplevel_manager, 'userdb_sync_win'))

    def test_list_without_call_navigation_no_tab_bar(self):
        port = FakePort(n_partners=14)
        port.partners[0]['reviews'] = 1
        port.reviews = [{'id': 7, 'partner': 'MD1PA', 'kind': 'fetch', 'n': 0, 'summary': {}, 'skipped': 0, 'ts': 0}]
        win = self.open(port, call=None)
        self.addCleanup(win.destroy_win)
        self.assertTrue(win._lv.winfo_ismapped())
        self.assertFalse(win._pv.winfo_ismapped())
        self.assertEqual(len(win._ltree.get_children()), LIST_PAGE)
        self.assertFalse([w for w in _all(win) if isinstance(w, (tk.Scrollbar, tk.ttk.Scrollbar, tk.ttk.Notebook))])
        self.assertEqual(str(win._lbtn['open'].cget('state')), 'disabled')
        win._ltree.selection_set('MD1PA')
        self.root.update()
        self.assertEqual(str(win._lbtn['open'].cget('state')), 'normal')
        win._lbtn['open'].invoke()
        self.root.update()
        self.assertTrue(win._pv.winfo_ismapped())
        self.assertIn('MD1PA', win.title())
        self.assertEqual(win._model.reviews[0]['id'], 7)        # its preview, without a link
        self.assertEqual(str(win._btn['fetch'].cget('state')), 'disabled')
        win._back.invoke()
        self.root.update()
        self.assertTrue(win._lv.winfo_ismapped())
        self.assertIsNone(win._model)

    def test_mail_direct_asked_before_on(self):
        port = FakePort(n_partners=3)
        win = self.open(port, call=None)
        self.addCleanup(win.destroy_win)
        win._ltree.selection_set('MD1PA')
        self.root.update()
        self.assertEqual(str(win._direct_box.cget('state')), 'normal')
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=False) as ask:
            win._direct_box.invoke()
        self.assertEqual(ask.call_args.kwargs['default'], 'no')
        self.assertFalse(port.calls)
        self.assertFalse(win._direct_var.get())
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True):
            win._direct_box.invoke()
        self.assertEqual(port.calls[-1][1].get('mail_direct'), 1)

    def test_list_questions_say_unsigned_default_no(self):
        port = FakePort(n_partners=3)
        win = self.open(port, call=None)
        self.addCleanup(win.destroy_win)
        win._ltree.selection_set('MD1PA')
        self.root.update()
        unsigned = win._getTabStr('sync_win_unsigned_q').format('MD1PA')
        for btn, text in (('key_clear', unsigned),
                          ('remove', win._getTabStr('sync_win_remove_q').format('MD1PA'))):
            with self.subTest(btn=btn), \
                    mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=False) as ask:
                win._lbtn[btn].invoke()
                self.assertIn(text, ask.call_args.args[1])
                self.assertEqual(ask.call_args.kwargs['default'], 'no')
                if btn == 'remove':                                   # B3: refused afterwards, not unsigned
                    self.assertNotIn(unsigned, ask.call_args.args[1])
        self.assertFalse(port.calls)
        win._new_var.set('md5new')
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True) as ask:
            win._lbtn['new'].invoke()
        self.assertIn(win._getTabStr('sync_win_unsigned_q').format('MD5NEW'), ask.call_args.args[1])
        self.assertIn(win._getTabStr('sync_win_register_q').format('MD5NEW'), ask.call_args.args[1])
        self.assertEqual(port.calls[-1], ('udbsync.partner_set', {'call': 'MD5NEW'}))
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True):
            win._lbtn['key_clear'].invoke()
        self.assertEqual(port.calls[-1][0], 'udbsync.partner_set')    # still waiting: buttons off
        port.answer()
        self.root.update()
        win._ltree.selection_set('MD1PA')
        self.root.update()
        with mock.patch('gui.UserDB.guiUserDBsync.messagebox.askyesno', return_value=True):
            win._lbtn['key_clear'].invoke()
        self.assertEqual(port.calls[-1], ('udbsync.key_clear', {'call': 'MD1PA'}))

    def test_list_keys_broken_note(self):
        port = FakePort(n_partners=1)
        port.keys_broken = True
        win = self.open(port, call=None)
        self.addCleanup(win.destroy_win)
        self.assertTrue(win._keys_note.winfo_ismapped())

    def test_fits_1280_and_1536(self):
        from gui.UserDB.guiUserDBsync import SIZE
        from fnc.str_fnc import get_strTab
        for lang in range(11):
            with self.subTest(lang=lang), \
                    mock.patch('gui.guiToplevelBase.POPT_CFG.get_guiCFG_language', return_value=lang):
                port = FakePort(rows=20, n_partners=14)
                port.keys_broken = True
                win = self.open(port)
                try:
                    win.update_idletasks()
                    self.assertLessEqual(win.winfo_reqwidth(), SIZE[0], get_strTab('sync_win_title', lang))
                    self.assertLessEqual(win.winfo_reqheight(), SIZE[1])
                    win.show_list()
                    win._ltree.selection_set(port.partners[0]['call'])
                    win.update_idletasks()
                    self.assertLessEqual(win.winfo_reqwidth(), SIZE[0], get_strTab('sync_win_list_title', lang))
                    self.assertLessEqual(win.winfo_reqheight(), SIZE[1], get_strTab('sync_win_list_title', lang))
                finally:
                    win.destroy_win()
        self.assertLessEqual(SIZE[0], 1280 - 100)
        self.assertLessEqual(SIZE[1], 720 - 110)


def _all(widget):
    out = [widget]
    for child in widget.winfo_children():
        out.extend(_all(child))
    return out


class TestStrings(unittest.TestCase):
    def test_every_key_in_11_languages(self):
        from cfg.string_tab_userdb import STR_TABLE_USERDB
        keys = [k for k in STR_TABLE_USERDB if k.startswith('sync_win_')]
        self.assertGreater(len(keys), 40)
        for key in keys:
            self.assertEqual(len(STR_TABLE_USERDB[key]), 11, key)
        src = ''.join(open(os.path.join(os.path.dirname(model_mod.__file__), n), encoding='utf-8').read()
                      for n in ('userdb_sync_model.py', 'guiUserDBsync.py'))
        import re
        for key in set(re.findall(r"'(sync_win_[a-z_]*[a-z])'", src)):
            self.assertIn(key, STR_TABLE_USERDB, key)

    def test_model_tk_free(self):
        src = open(model_mod.__file__, encoding='utf-8').read()
        self.assertNotIn('tkinter', src)


if __name__ == '__main__':
    unittest.main()
