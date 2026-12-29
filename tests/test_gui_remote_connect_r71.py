"""R71 remote GUI over the network, GUI side (doc/protokolle/fern_gui.md, client interface GUI>WEB-11 / WEB>GUI-9):
the connect model (profiles without password, TLS except on loopback, pinned fingerprints, error and state texts), the
session following client_state, the connect dialog and the status line entry against a fake client. Values invented
(calls MD<n>xxx, addresses 192.0.2.x, ports 10093+n, no real password). Tk part needs a display."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import json
import os
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch

from cfg.string_tab_remote import STR_TABLE_REMOTE
from gui.remote_connect import connect_dialog as cd
from gui.remote_connect import connect_model as cm
from gui.remote_connect.remote_link import RemoteLink
from gui.remote_connect.session import RemoteSession

PW = 'Zx9-test-only-q7'
FP = 'ab' * 32
FP2 = 'cd' * 32


def tr(key):
    return STR_TABLE_REMOTE[key][1]


class FakeClient:
    """ the NetClient interface (GUI>WEB-11): done comes only in poll() """

    def __init__(self, host='', port=0, tls=True, pin=None, answer=(True, '', None)):
        self.args = (host, port, tls, pin)
        self.answer = answer
        self.logins, self.relogins, self.pending = [], [], []
        self.subs, self.closed, self.polls = [], 0, 0
        self.role = 'viewer'

    def login_async(self, call, password, done):
        self.logins.append((call, password))
        self.pending.append(done)
        return 1

    def relogin_async(self, password, done):
        self.relogins.append(password)
        self.pending.append(done)
        return 2

    def poll(self):
        self.polls += 1
        n = 0
        while self.pending:
            self.pending.pop(0)(*self.answer)
            n += 1
        return n

    def subscribe(self, handler, kinds=None, name=None):
        self.subs.append((handler, kinds))
        return len(self.subs)

    def unsubscribe(self, sub):
        self.subs[sub - 1] = None

    def close(self):
        self.closed += 1

    def emit(self, **fields):
        for sub in self.subs:
            if sub:
                sub[0]('client_state', fields)


class TestCheck(unittest.TestCase):
    def prof(self, **kw):
        return dict({'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'}, **kw)

    def test_good_profile(self):
        self.assertEqual(cm.check(self.prof()), [])

    def test_without_tls_a_warning_not_a_refusal(self):
        # N199 / GUI-2-129 (user 29.12.): a public address without TLS is no error of the profile any more - the
        # dialog warns before the connect (tests/test_gui_remote_connect_plain_warn_n199.py)
        self.assertEqual(cm.check(self.prof(tls=False)), [])
        self.assertTrue(cm.plain_may_warn(self.prof(tls=False)))
        self.assertFalse(cm.plain_may_warn(self.prof()))
        for host in ('127.0.0.1', 'localhost', '::1'):
            self.assertEqual(cm.check(self.prof(host=host, tls=False)), [], host)
            self.assertFalse(cm.plain_may_warn(self.prof(host=host, tls=False)), host)

    def test_bad_fields(self):
        self.assertEqual([f for f, _ in cm.check(self.prof(host=''))], ['host'])
        self.assertEqual([f for f, _ in cm.check(self.prof(host='a b'))], ['host'])
        for port in (0, 65536, 'x', None, True):
            self.assertEqual([f for f, _ in cm.check(self.prof(port=port))], ['port'], port)
        self.assertEqual(cm.check(self.prof(port='10094')), [])
        for call in ('', 'MD2ABC-99', 'MD2 ABC'):
            self.assertEqual([f for f, _ in cm.check(self.prof(call=call))], ['call'], call)

    def test_key_of(self):
        self.assertEqual(cm.key_of(' Host.Example ', '10094'), 'host.example:10094')
        self.assertEqual(cm.key_of('::1', 10094), '[::1]:10094')
        self.assertEqual(cm.key_of('[::1]', 10094), '[::1]:10094')

    def test_clean_drops_a_password(self):
        out = cm.clean(dict(self.prof(), password=PW, call='md2abc'))
        self.assertEqual(out, {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'})


class TestTexts(unittest.TestCase):
    def test_fingerprint(self):
        colons = ':'.join(FP[i:i + 2].upper() for i in range(0, 64, 2))
        self.assertEqual(cm.norm_fingerprint(colons), FP)
        self.assertEqual(cm.norm_fingerprint(' ' + FP.upper() + '\n'), FP)
        for bad in ('', 'ab' * 31, 'zz' * 32, None, 'ab' * 33):
            self.assertEqual(cm.norm_fingerprint(bad), '', bad)
        lines = cm.show_fingerprint(FP).split('\n')
        self.assertEqual((len(lines), lines[0].count(':'), lines[0][:5]), (2, 15, 'AB:AB'))

    def test_error_kind(self):
        for cls, kind in (('AuthFailed', 'auth'), ('ProtocolMismatch', 'proto'), ('Unavailable', 'unavailable'),
                          ('Refused', 'refused'), ('NoConnection', 'no_conn'), ('CertUnknown', 'cert_unknown'),
                          ('CertChanged', 'cert_changed')):
            self.assertEqual(cm.error_kind(f'{cls}: some text'), kind)
            self.assertEqual(cm.error_kind(cls), kind)
            self.assertIn(cm.error_key(cls), STR_TABLE_REMOTE)
        for other in ('ProtoMismatch', '', None, 'Boom: AuthFailed'):
            self.assertEqual(cm.error_kind(other), 'other', other)

    def test_why_and_password(self):
        for why in ('connection_closed', 'password_changed', 'account_changed', 'remote_off', 'idle', 'max'):
            self.assertIn(cm.why_key(why), STR_TABLE_REMOTE)
            self.assertNotEqual(cm.why_key(why), 'rcon_why_other')
        self.assertEqual(cm.why_key('new_reason'), 'rcon_why_other')
        self.assertEqual([s for s in cm.STATES if cm.asks_password(s)], ['lost'])
        self.assertEqual([s for s in cm.STATES if cm.read_only(s)], ['connecting', 'resuming', 'lost', 'closed'])     # TB-FG-2: resuming

    def test_status_text(self):
        short, full = cm.status_text(tr, 'connected', 'MD2ABC', 'admin', True, '192.0.2.5:10094')
        self.assertEqual(short, '⇄ MD2ABC admin')
        self.assertIn('192.0.2.5:10094', full)
        self.assertIn('System access: on', full)
        self.assertTrue(cm.status_text(tr, 'events_lost', 'MD2ABC', 'admin')[0].endswith('⟳'))
        self.assertEqual(cm.status_text(tr, 'lost', 'MD2ABC', 'admin')[0], '⚠ disconnected - read only')
        self.assertEqual(cm.status_text(tr, 'nonsense', 'MD2ABC')[0], '⚠ logged out')
        long = cm.status_text(tr, 'connected', 'MD2ABC-15', 'operator-with-a-long-name')[0]
        self.assertEqual((len(long), long[-1]), (cm.SHORT_MAX, '…'))

    def test_texts_complete(self):
        keys = set(STR_TABLE_REMOTE)
        for kind in set(cm.ERROR_KINDS.values()) | {'other', 'host', 'port', 'call'}:
            self.assertIn(f'rcon_err_{kind}', keys)
        for key in ('title', 'warn', 'remember', 'go', 'checking', 'cancelled'):      # N199 / GUI-2-129: the warning
            self.assertIn(f'rcon_plain_{key}', keys)
        for state in cm.STATES:
            self.assertIn(f'rcon_st_{state}', keys)
        for row in STR_TABLE_REMOTE.values():
            self.assertEqual(len(row), 11)


class TestStore(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.path = os.path.join(self.dir.name, 'sub', cm.FILE_NAME)

    def tearDown(self):
        self.dir.cleanup()

    def test_round_trip_without_password(self):
        store = cm.ProfileStore(self.path)
        key = store.put({'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'md2abc', 'password': PW})
        self.assertTrue(store.set_pin(key, FP.upper()))
        self.assertFalse(store.set_pin(key, 'nope'))
        store.save()
        with open(self.path, encoding='utf-8') as f:
            raw = f.read()
        self.assertNotIn(PW, raw)
        self.assertNotIn('password', raw)
        again = cm.ProfileStore(self.path)
        self.assertTrue(again.load())
        self.assertEqual(again.last_profile(), {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'})
        self.assertEqual(again.pin_of(key), FP)
        again.drop_pin(key)
        self.assertEqual(again.pin_of(key), '')

    @unittest.skipIf(os.name == 'nt', 'POSIX file modes')
    def test_file_only_for_the_user(self):
        # SECURITY-448 KANN 2: only who may write on this computer changes a pin - 0600, also over an older file
        os.makedirs(os.path.dirname(self.path))
        with open(self.path, 'w', encoding='utf-8') as f:
            f.write('{}')
        os.chmod(self.path, 0o644)
        store = cm.ProfileStore(self.path)
        store.set_pin('192.0.2.5:10094', FP)
        store.save()
        self.assertEqual(os.stat(self.path).st_mode & 0o777, 0o600)

    def test_broken_file(self):
        os.makedirs(os.path.dirname(self.path))
        for content in ('{nope', '[1]', ''):
            with open(self.path, 'w', encoding='utf-8') as f:
                f.write(content)
            store = cm.ProfileStore(self.path)
            self.assertFalse(store.load(), content)
            self.assertEqual(store.last_profile()['host'], '127.0.0.1')
        self.assertFalse(cm.ProfileStore(self.path + '.missing').load())

    def test_bad_entries_dropped(self):
        os.makedirs(os.path.dirname(self.path))
        data = {'profiles': {'a:1': {'host': 'a', 'port': 'x'}, 'b:10094': {'host': 'b', 'port': 10094}, 'c': 3},
                'pins': {'b:10094': 'short', 'x:1': FP}, 'last': 'a:1'}
        with open(self.path, 'w', encoding='utf-8') as f:
            json.dump(data, f)
        store = cm.ProfileStore(self.path)
        self.assertTrue(store.load())
        self.assertEqual((list(store.profiles), store.pins, store.last), (['b:10094'], {'x:1': FP}, ''))

    def test_save_failure_leaves_no_temp_file(self):
        store = cm.ProfileStore(self.path)
        store.put({'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'})
        with patch('gui.remote_connect.connect_model.json.dump', side_effect=OSError('full')):
            with self.assertRaises(OSError):
                store.save()
        self.assertEqual(os.listdir(os.path.dirname(self.path)), [])


class TestSession(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.seen = []
        self.session = RemoteSession(self.client, {'host': '192.0.2.5', 'port': 10094, 'tls': True,
                                                   'call': 'MD2ABC'}, {'role': 'admin', 'remote_system': False},
                                     on_change=lambda s: self.seen.append((s.state, s.why))).start()

    def test_follows_client_state(self):
        self.assertEqual(self.client.subs[0][1], ['client_state'])
        self.assertEqual((self.session.role, self.session.server), ('admin', '192.0.2.5:10094'))
        self.client.emit(state='events_lost')
        self.assertFalse(self.session.read_only)
        self.assertFalse(self.session.asks_password)
        self.client.emit(state='connected', remote_system=True)
        self.assertTrue(self.session.remote_system)
        self.client.emit(state='lost', why='password_changed')
        self.assertTrue(self.session.read_only and self.session.asks_password)
        self.assertEqual(self.seen, [('connected', ''), ('events_lost', ''), ('connected', ''),
                                     ('lost', 'password_changed')])

    def test_other_version_in_the_tooltip(self):
        self.assertNotIn('Other PoPT', self.session.status(tr)[1])
        other = RemoteSession(self.client, self.session.profile, {'warn': 'minor', 'popt_ver': '2.130.1'})
        self.assertIn('Other PoPT version at the station: 2.130.1', other.status(tr)[1])

    def test_client_refusing_the_subscription(self):
        # S3.4b point 6: over gui_classes.ui_subscribe - a refusing client starts the session without the event
        client = FakeClient()

        def refuse(*_a, **_k):
            raise RuntimeError('closed')
        client.subscribe = refuse
        with self.assertLogs('PoPT', level='WARNING') as logs:
            session = RemoteSession(client, self.session.profile, {'role': 'viewer'}).start()
        self.assertIn('remote_session', '\n'.join(logs.output))
        self.assertEqual((session.state, session._sub), ('connected', None))
        session.close()
        self.assertEqual(client.closed, 1)

    def test_ignores_garbage(self):
        self.client.emit(state='bogus')
        self.client.subs[0][0]('other_kind', {'state': 'lost'})
        self.client.subs[0][0]('client_state', 'lost')
        self.assertEqual(self.session.state, 'connected')

    def test_logged_in_again_and_close(self):
        self.client.emit(state='lost', why='idle')
        self.session.logged_in_again({'role': 'operator', 'remote_system': None})
        self.assertEqual((self.session.state, self.session.why, self.session.role), ('connected', '', 'operator'))
        self.session.close()
        self.assertEqual((self.session.state, self.client.closed, self.client.subs), ('closed', 1, [None]))

    def test_display_error_does_not_stop(self):
        self.session.on_change = lambda s: 1 / 0
        with self.assertLogs('PoPT', level='ERROR'):
            self.client.emit(state='lost', why='max')
        self.assertEqual(self.session.state, 'lost')


@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestDialog(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.root.withdraw()
        self.addCleanup(self._end)
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.store = cm.ProfileStore(os.path.join(self.dir.name, cm.FILE_NAME))
        self.made, self.connected, self.cancelled = [], [], []
        self.answer = (True, '', {'role': 'admin', 'remote_system': True})

    def _end(self):
        cd._OPEN = None
        self.root.destroy()

    def factory(self, host, port, tls, pin, **kw):
        client = FakeClient(host, port, tls, pin, self.answer)
        client.kw = kw
        self.made.append(client)
        return client

    def dialog(self, **kw):
        kw.setdefault('factory', self.factory)
        kw.setdefault('on_connected', lambda *a: self.connected.append(a))
        kw.setdefault('on_cancel', lambda: self.cancelled.append(1))
        return cd.open_dialog(self.root, tr, self.store, **kw)

    def fill(self, dlg, host='192.0.2.5', port='10094', tls=True, call='md2abc', pw=PW):
        dlg._host.set(host)
        dlg._port.set(port)
        dlg._tls.set(tls)
        dlg._call.set(call)
        dlg._pw.delete(0, tk.END)
        dlg._pw.insert(0, pw)

    def test_connect_stores_profile_without_password(self):
        dlg = self.dialog()
        self.fill(dlg)
        dlg.send()
        self.assertEqual(self.made[0].args, ('192.0.2.5', 10094, True, None))
        self.assertEqual(self.made[0].logins, [('MD2ABC', PW)])
        self.assertEqual(dlg._pw.get(), '')                      # out of the widget at once
        self.assertEqual(self.connected, [])                     # done only comes in poll()
        self.root.update()
        dlg._poll()
        self.assertEqual(len(self.connected), 1)
        client, info, prof = self.connected[0]
        self.assertIs(client, self.made[0])
        self.assertEqual((info['role'], prof['call']), ('admin', 'MD2ABC'))
        self.assertEqual(self.made[0].closed, 0)
        self.assertEqual(self.cancelled, [])
        with open(self.store.path, encoding='utf-8') as f:
            raw = f.read()
        self.assertNotIn(PW, raw)
        self.assertIn('192.0.2.5:10094', raw)
        self.assertIsNone(cd._OPEN)

    def test_check_before_any_client(self):
        dlg = self.dialog()
        self.fill(dlg, call='')
        dlg.send()
        self.assertEqual((self.made, dlg._state.cget('text')), ([], tr('rcon_err_call')))
        self.assertEqual(dlg._pw.get(), PW)                      # nothing sent: the user may correct the field
        self.fill(dlg, pw='')
        dlg.send()
        self.assertEqual(self.made, [])

    def test_refused_shows_error_and_keeps_waiting_off(self):
        self.answer = (False, 'AuthFailed: wrong', {})
        dlg = self.dialog()
        self.fill(dlg)
        dlg.send()
        dlg._poll()
        self.assertEqual(dlg._state.cget('text'), tr('rcon_err_auth'))
        self.assertFalse(dlg._waiting)
        self.assertEqual(self.connected, [])
        dlg.destroy()
        self.assertEqual((self.made[0].closed, self.cancelled), (1, [1]))

    def test_unknown_certificate_taken_then_pinned(self):
        self.answer = (False, 'CertUnknown', {'fingerprint': FP})
        dlg = self.dialog()
        self.fill(dlg)
        with patch('gui.remote_connect.connect_dialog.messagebox.askyesno', return_value=True) as ask:
            dlg.send()
            dlg._poll()
        self.assertIn(cm.show_fingerprint(FP), ask.call_args[0][1])
        self.assertEqual(self.store.pin_of('192.0.2.5:10094'), FP)
        self.assertEqual((self.made[0].closed, dlg._state.cget('text')), (1, tr('rcon_cert_taken')))
        self.answer = (True, '', {'role': 'operator'})
        self.fill(dlg)
        dlg.send()
        self.assertEqual(self.made[1].args[3], FP)               # the next client gets the pin

    def test_changed_certificate_not_taken_silently(self):
        self.store.set_pin('192.0.2.5:10094', FP)
        self.answer = (False, 'CertChanged', {'fingerprint': FP2})
        dlg = self.dialog()
        self.fill(dlg)
        with patch('gui.remote_connect.connect_dialog.messagebox.askyesno', return_value=False) as ask:
            dlg.send()
            dlg._poll()
        text = ask.call_args[0][1]
        self.assertIn(cm.show_fingerprint(FP), text)
        self.assertIn(cm.show_fingerprint(FP2), text)
        self.assertEqual(ask.call_args[1].get('icon'), 'warning')
        self.assertEqual(self.store.pin_of('192.0.2.5:10094'), FP)
        self.assertEqual(dlg._state.cget('text'), tr('rcon_err_cert_changed'))

    def test_client_that_cannot_start(self):
        def broken(*_a):
            raise OSError('no socket')
        dlg = self.dialog(factory=broken)
        self.fill(dlg)
        with self.assertLogs('PoPT', level='WARNING') as logs:
            dlg.send()
        self.assertNotIn(PW, '\n'.join(logs.output))
        self.assertEqual(dlg._state.cget('text'), tr('rcon_err_other'))

    def test_again_only_asks_the_password(self):
        client = FakeClient(answer=(True, '', {'role': 'admin'}))
        prof = {'host': '192.0.2.6', 'port': 10095, 'tls': True, 'call': 'MD3ABC'}
        dlg = self.dialog(client=client, why='password_changed', profile=prof)
        self.assertEqual((dlg._host.get(), dlg._call.get()), ('192.0.2.6', 'MD3ABC'))
        self.assertEqual(str(dlg.nametowidget(dlg.winfo_children()[0]).grid_slaves(row=1, column=1)[0]
                             .cget('state')), 'disabled')
        dlg._pw.insert(0, PW)
        dlg.send()
        dlg._poll()
        self.assertEqual((client.relogins, client.logins, self.made), ([PW], [], []))
        self.assertEqual(len(self.connected), 1)

    def test_again_never_takes_a_certificate(self):
        # SECURITY-448 SOLL 1: after a lost login another certificate is refused only, the pin stays
        self.store.set_pin('192.0.2.6:10095', FP)
        prof = {'host': '192.0.2.6', 'port': 10095, 'tls': True, 'call': 'MD3ABC'}
        for error in ('CertChanged', 'CertUnknown'):
            client = FakeClient(answer=(False, error, {'fingerprint': FP2}))
            dlg = self.dialog(client=client, why='connection_closed', profile=prof)
            with patch('gui.remote_connect.connect_dialog.messagebox.askyesno', return_value=True) as ask:
                dlg._pw.insert(0, PW)
                dlg.send()
                dlg._poll()
            ask.assert_not_called()
            self.assertEqual(self.store.pin_of('192.0.2.6:10095'), FP, error)
            self.assertEqual(dlg._state.cget('text'), tr('rcon_err_cert_again'))
            self.assertEqual(client.closed, 0)
            dlg.destroy()
        self.assertFalse(os.path.exists(self.store.path))       # nothing written

    def test_log_line_without_the_address(self):
        # SECURITY-448 KANN 1: the class of the error is enough
        self.answer = (False, 'AuthFailed: wrong', {})
        dlg = self.dialog()
        self.fill(dlg)
        dlg.send()
        with self.assertLogs('PoPT', level='INFO') as logs:
            dlg._poll()
        text = '\n'.join(logs.output)
        self.assertIn('auth', text)
        self.assertNotIn('192.0.2.5', text)
        self.assertNotIn('10094', text)
        self.assertNotIn(PW, text)

    def test_again_cancelled_keeps_the_client(self):
        client = FakeClient()
        dlg = self.dialog(client=client, why='idle', profile={'host': '192.0.2.6', 'port': 10095, 'tls': True,
                                                              'call': 'MD3ABC'})
        dlg.destroy()
        self.assertEqual((client.closed, self.cancelled), (0, [1]))

    def test_one_dialog_at_a_time(self):
        first = self.dialog()
        self.assertIs(self.dialog(), first)
        first.destroy()
        self.assertIsNot(self.dialog(), first)


class FakeBar:
    def __init__(self):
        self.shown = []

    def show_remote(self, short, full='', alarm=False, on_click=None):
        self.shown.append((short, alarm))
        self.click = on_click


class FakeWin:
    def __init__(self):
        self.titles = ['PoPT']

    def title(self, text=None):
        if text is None:
            return self.titles[-1]
        self.titles.append(text)


class TestLink(unittest.TestCase):
    def setUp(self):
        self.client = FakeClient()
        self.bar, self.win = FakeBar(), FakeWin()
        self.session = RemoteSession(self.client, {'host': '192.0.2.5', 'port': 10094, 'tls': True, 'call': 'MD2ABC'},
                                     {'role': 'operator'})
        self.link = RemoteLink(self.win, self.bar, tr, store=None).attach(self.session)

    def test_lost_marks_and_click_asks_password(self):
        self.assertEqual(self.bar.shown[-1], ('⇄ MD2ABC operator', False))
        self.assertEqual(self.win.titles[-1], 'PoPT – MD2ABC (operator) @ 192.0.2.5:10094')
        self.client.emit(state='lost', why='remote_off')
        self.assertEqual(self.bar.shown[-1], ('⚠ disconnected - read only', True))
        self.assertEqual(self.win.titles[-1], 'PoPT – MD2ABC (operator) @ 192.0.2.5:10094 – disconnected - read only')
        with patch('gui.remote_connect.remote_link.connect_dialog.open_dialog') as opened:
            self.bar.click()
        kw = opened.call_args[1]
        self.assertIs(kw['client'], self.client)
        self.assertEqual(kw['why'], 'remote_off')
        kw['on_connected'](self.client, {'role': 'admin'}, None)
        self.assertEqual(self.bar.shown[-1], ('⇄ MD2ABC admin', False))
        self.assertEqual(self.win.titles[-1], 'PoPT – MD2ABC (admin) @ 192.0.2.5:10094')

    def test_click_while_connected_opens_a_second_window(self):
        # R72 hunt: without on_new the dialog here logged in and the window closed that login again unseen
        with patch('gui.remote_connect.remote_link.connect_dialog.open_dialog') as opened, \
                patch('gui.remote_connect.remote_launch.launch', return_value=True) as launch:
            self.assertTrue(self.bar.click())
        opened.assert_not_called()
        launch.assert_called_once_with()
        self.assertEqual(self.client.closed, 0)                   # this window keeps its session

    def test_second_window_that_cannot_start_says_so(self):
        with patch('gui.remote_connect.remote_launch.launch', return_value=False), \
                patch('tkinter.messagebox.showerror') as shown:
            self.assertFalse(self.bar.click())
        self.assertEqual(shown.call_args[0][1], tr('rcon_launch_failed'))

    def test_click_with_on_new_swaps_in_this_window(self):
        swapped = []
        link = RemoteLink(self.win, self.bar, tr, store=None, on_new=lambda *a: swapped.append(a))
        link.attach(self.session)
        with patch('gui.remote_connect.remote_link.connect_dialog.open_dialog') as opened:
            self.bar.click()
        other = FakeClient()
        opened.call_args[1]['on_connected'](other, {'role': 'viewer'}, {})
        self.assertEqual((len(swapped), other.closed), (1, 0))

    def test_no_click_while_connecting(self):
        self.client.emit(state='connecting')
        with patch('gui.remote_connect.remote_link.connect_dialog.open_dialog') as opened:
            self.assertIsNone(self.bar.click())
        opened.assert_not_called()



@unittest.skipUnless(os.environ.get('DISPLAY'), 'needs a display (xvfb-run)')
class TestStatusBarEntry(unittest.TestCase):
    """ ConnStatusBar.show_remote: a short entry at the front of the tail, packed only over the network """

    def setUp(self):
        from gui.guiMain.frames import guiMain_ConnStatusFrame as M
        from tests.test_gui_main_status_bars import _Gui
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no Tk: {ex}')
        self.addCleanup(self.root.destroy)
        self.bar = M.ConnStatusBar(_Gui(self.root), self.root)
        self.bar.pack(fill='x')
        self.root.update()

    def test_hidden_until_shown_then_first_and_clickable(self):
        self.assertFalse(self.bar._remote_f.winfo_manager())
        clicks = []
        self.bar.show_remote('⇄ MD2ABC admin', 'tip', on_click=lambda: clicks.append(1))
        self.root.update()
        self.assertIs(self.bar._tail.pack_slaves()[0], self.bar._remote_f)
        self.assertEqual(self.bar.remote_label.cget('text'), '⇄ MD2ABC admin')
        normal_bg = self.bar.remote_label.cget('bg')
        self.bar.remote_label.event_generate('<Button-1>')
        self.assertEqual(clicks, [1])
        self.bar.show_remote('⚠ disconnected - read only', 'tip', alarm=True)
        self.assertEqual(self.bar.remote_label.cget('bg'), 'firebrick')
        self.assertNotEqual(normal_bg, 'firebrick')
        self.assertEqual(self.bar._tail.pack_slaves().count(self.bar._remote_f), 1)
        self.bar.show_remote('')
        self.assertFalse(self.bar._remote_f.winfo_manager())
        self.bar.remote_label.event_generate('<Button-1>')     # no handler left: nothing happens
        self.assertEqual(clicks, [1])



class TestRemoteBoot(unittest.TestCase):
    """ the stand-in of CoreBoot: the window polls the client, its end logs out only (the station runs on) """

    def setUp(self):
        from gui.remote_connect.remote_boot import RemoteBoot
        self.client = FakeClient()
        self.session = RemoteSession(self.client, {'host': '192.0.2.5', 'port': 10094, 'tls': True,
                                                   'call': 'MD2ABC'}, {'role': 'admin'})
        self.boot = RemoteBoot(self.session)

    def test_same_methods_as_core_boot(self):
        from gui.guiMain.core_boot import CoreBoot
        names = {n for n in vars(CoreBoot) if not n.startswith('_')}
        self.assertEqual(names - set(dir(self.boot)), set())
        self.assertFalse(self.boot.closes_station)
        self.assertTrue(getattr(CoreBoot, 'closes_station', True))

    def test_rounds_poll_the_client_until_logged_out(self):
        self.assertIs(self.boot.make_client(), self.client)
        self.assertIs(self.boot.ui_events(), self.client)     # R74 (bug 2.127.91): the collector reads it
        self.assertIsNone(self.boot.shutdown_coordinator())
        self.assertTrue(self.boot.core_round())
        self.assertEqual(self.client.polls, 1)
        self.assertEqual(self.boot.last_rounds(lambda: False, rounds=3), 3)
        self.assertFalse(self.boot.ended())
        self.boot.close_core().join(1)
        self.assertTrue(self.boot.ended())
        self.assertEqual((self.client.closed, self.session.state), (1, 'closed'))
        self.assertFalse(self.boot.core_round())
        self.assertEqual(self.client.polls, 4)

    def test_broken_poll_does_not_stop_the_tasker(self):
        def broken():
            raise OSError('gone')
        self.client.poll = broken
        self.assertTrue(self.boot.core_round())

    def test_window_end_holds_no_station_ports(self):
        from unittest.mock import MagicMock
        from gui.guiMain.guiMain import PoPT_GUI_Main
        for boot, blocked in ((self.boot, False), (MagicMock(closes_station=True), True)):
            win = MagicMock(_quit=False, core_boot=boot)
            PoPT_GUI_Main._destroy_win(win)
            self.assertEqual(win._block_ports_for_closing.called, blocked, boot)
        self.assertEqual(self.client.closed, 1)                  # close_core = logout

    def test_window_takes_the_given_boot(self):
        from gui.guiMain import guiMain as G
        with patch.object(G.PoPT_GUI_Main, '_init_and_run') as run, patch.object(G, 'setup_logging'):
            win = G.PoPT_GUI_Main(None, core_boot=self.boot)
        run.assert_called_once()
        self.assertIs(win._core_boot_given, self.boot)
        with patch.object(G.PoPT_GUI_Main, '_init_and_run'), patch.object(G, 'setup_logging'):
            self.assertIsNone(G.PoPT_GUI_Main(None)._core_boot_given)

    def test_link_window_only_on_a_remote_boot(self):
        from types import SimpleNamespace
        from gui.guiMain.core_boot import CoreBoot
        from gui.remote_connect.remote_link import link_window
        bar, win = FakeBar(), FakeWin()
        self.assertIsNone(link_window(SimpleNamespace(core_boot=CoreBoot(None), ConnStatusBar=bar, main_win=win)))
        self.assertEqual(bar.shown, [])
        with patch('gui.remote_connect.connect_model.ProfileStore.load', return_value=False):
            link = link_window(SimpleNamespace(core_boot=self.boot, ConnStatusBar=bar, main_win=win))
        self.assertIs(link.session, self.session)
        self.assertEqual(bar.shown[-1][1], False)
        self.client.emit(state='lost', why='connection_closed')
        self.assertEqual(bar.shown[-1][1], True)


if __name__ == '__main__':
    unittest.main()
