"""
R74 (KOORDINATION, PRIO 108 d; DEV-GUI/berichte/GUI_SICHT_PRIO108.md G1-G6): the main window for the remote GUI's
operator. The core (R73: chan.mine, qso with uid, send limit with retry_s) decides; the GUI only offers what it
may and says why not:
  G1 chan.mine asked without waiting on each channels version (fail closed before the first answer, NETMAP-LEER
     backoff after an ask without answer); locally and for an admin nothing is asked
  G2 a refused QSO channel is closed: one line, not asked again until chan.mine answers differently; a new
     connection (uid) on a channel starts its window empty
  G3 a refused send keeps the text unsent in the input field; the line names the wait (retry_s)
  G4 the connect dialog: only the account call (with its SSID), its ports, no local connect, grey without
     remote_system
  G5 T2, MaxFrame, PacLen grey; a channel not the own: every box grey
  G6 "disconnect all own" with its own question; the help fern_gui and the local-only text say it
Against the real NetClient over loopback as operator (and admin) plus stand-ins. Calls MD<n>xxx, port 0.
"""
import os
import unittest
from types import SimpleNamespace
from unittest import mock

import cli  # noqa: F401  # Must be imported before UserDB/cfg to avoid circular imports.
from core.ui_port.net.client import NetClient
from gui.guiMain import chan_mine as cmn
from gui.guiMain import chan_refusal as cr
from gui.guiMain import ui_access
from gui.guiMain import ui_streams_tk as ust
from test_gui_listener_loopback_r66 import CALL, LOCAL, Env
from test_gui_net_api_r66 import PW
from test_gui_net_client_r71 import ADMIN, wait_for

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LANGS = ('de', 'en', 'nl', 'fr', 'cz', 'pl', 'pt', 'it', 'ru', 'ua', 'esp')


class Main:
    """ the main window as ui_access finds it: ui_client, a session with the login call, sysMsg_to_qso """

    def __init__(self, client, call=CALL, remote_system=None):
        self.ui_client = client
        self.core_boot = SimpleNamespace(session=SimpleNamespace(profile={'call': call}, remote_system=remote_system))
        self.channel_index = 1
        self.said = []
        self.qso_frame = SimpleNamespace(cleared=[])
        self.qso_frame.clear_channel_qso = self.qso_frame.cleared.append

    def sysMsg_to_qso(self, text, ch_id):
        self.said.append((ch_id, text))


def stand_in_client(origin='net', role='operator'):
    """ a UiClient for the logic tests: query_async kept, answered by the test """
    from core.ui_port.client import UiClient

    class C(UiClient):
        def __init__(self):
            self.origin, self.role, self.remote_system = origin, role, False
            self.asked, self.versions, self.queries = [], {'channels': 1}, []

        def query_async(self, name, args=None, done=None, owner=None, reveal=False):
            self.asked.append((name, done))
            return len(self.asked)

        def snapshot_version(self, name):
            return self.versions.get(name, 0)

        def snapshot_versions(self, names):
            return {n: self.versions.get(n, 0) for n in names}

        def query(self, name, /, **args):
            self.queries.append((name, args))
            return None
    return C()


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


# ------------------------------------------------------------------ the real NetClient
class TestRealNetClient(Env):
    def setUp(self):
        super().setUp()
        self.acc.users[ADMIN] = ['admin', PW, 'h4', False]
        cr._LAST.clear()

    def logged_in(self, call=CALL):
        c = NetClient(LOCAL, self.port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async(call, PW, lambda ok, error, info: got.append(ok))
        wait_for(self, c, lambda: got and c.state == 'connected')
        self.assertTrue(got[0])
        return c

    def test_operator_and_admin(self):
        op, adm = Main(self.logged_in()), Main(self.logged_in(ADMIN), call=ADMIN)
        self.assertEqual(op.ui_client.role, 'operator')
        self.assertTrue(cmn.net_operator(op))
        self.assertFalse(cmn.net_operator(adm))
        self.assertTrue(cmn.chan_free(adm, 5))          # admin: every channel, nothing asked
        self.assertIsNone(getattr(adm, 'chan_mine', None))
        self.assertEqual(cmn.net_account(op), CALL)

    def test_chan_mine_answer_closes_every_channel_without_a_connection(self):
        main = Main(self.logged_in())
        self.assertFalse(cmn.chan_free(main, 1))        # fail closed before the answer
        mine = main.chan_mine
        self.assertTrue(mine._ticket)
        wait_for(self, main.ui_client, lambda: not mine._ticket)
        self.assertEqual(mine.mine, frozenset())
        self.assertEqual(mine.version, 1)
        self.assertFalse(cmn.chan_free(main, 1))
        self.assertFalse(mine.refresh())                # same channels version: not asked again

    def test_qso_refused_channel_is_closed_and_not_asked_each_round(self):
        main = Main(self.logged_in())
        client = main.ui_client
        real = client.query
        asked = []

        def counting(name, /, **args):
            asked.append(name)
            return real(name, **args)
        client.query = counting
        real_marked = client.query_marked

        def counting_marked(name, /, **args):       # R76: the remote Tk thread asks with the mark (SECURITY>GUI-2-23)
            asked.append(name)
            return real_marked(name, **args)
        client.query_marked = counting_marked
        reader = ust.StreamReader(main)
        with mock.patch.object(ust, 'busy_channels', return_value=[1]):
            self.assertEqual(reader.qso_entries(), {})
            self.assertIn(1, reader.closed)
            self.assertIn('channel not readable', reader.refused)
            self.assertEqual(asked.count('qso'), 1)
            for _ in range(3):
                reader.qso_entries()
            self.assertEqual(asked.count('qso'), 1)     # closed: not asked again before chan.mine changes
        self.assertEqual(main.qso_frame.cleared, [1])
        self.assertEqual(len(main.said), 1)
        self.assertEqual(main.said[0][0], 1)
        from fnc.str_fnc import get_strTab
        self.assertIn(get_strTab('rcon_chan_not_readable', cr._lang()), main.said[0][1])

    def test_admin_reads_qso_as_before(self):
        main = Main(self.logged_in(ADMIN), call=ADMIN)
        reader = ust.StreamReader(main)
        reader.qso_entries()
        self.assertEqual(reader.closed, {})


# ------------------------------------------------------------------ G1 chan.mine (stand-ins)
class TestChanMine(unittest.TestCase):
    def setUp(self):
        self.client = stand_in_client()
        self.main = Main(self.client)
        self.clock = Clock()
        self.mine = cmn.ChanMine(self.main)
        self.mine._again._clock = self.clock

    def answer(self, ok, value=None, i=-1):
        self.client.asked[i][1](ok, '' if ok else 'timeout', value)

    def test_fail_closed_then_the_answer(self):
        self.assertFalse(self.mine.free(2))
        self.assertEqual(len(self.client.asked), 1)
        self.assertFalse(self.mine.free(2))
        self.assertEqual(len(self.client.asked), 1)     # one ask at a time
        self.answer(True, [2, 4])
        self.assertTrue(self.mine.free(2))
        self.assertTrue(self.mine.free(4))
        self.assertFalse(self.mine.free(3))
        self.assertEqual(self.mine.version, 1)

    def test_new_channels_version_asks_again(self):
        self.mine.refresh()
        self.answer(True, [2])
        self.assertFalse(self.mine.refresh())
        self.client.versions['channels'] = 2
        self.assertTrue(self.mine.refresh())
        self.answer(True, [])
        self.assertFalse(self.mine.free(2))
        self.assertEqual(self.mine.version, 2)

    def test_no_answer_keeps_the_last_and_backs_off(self):
        self.mine.refresh()
        self.answer(True, [2])
        self.client.versions['channels'] = 2
        self.mine.refresh()
        self.answer(False)
        self.assertTrue(self.mine.free(2))             # unknown is not "closed now": the last answer stays
        self.assertEqual(len(self.client.asked), 2)
        self.clock.t += 1.0
        self.assertFalse(self.mine.refresh())           # within the wait
        self.clock.t += 1.5
        self.assertTrue(self.mine.refresh())            # after the 2 s
        self.answer(True, [])
        self.assertFalse(self.mine.free(2))

    def test_not_sent_backs_off(self):
        with mock.patch.object(ui_access, 'core_query_async', return_value=0):
            self.assertFalse(self.mine.refresh())
            self.assertTrue(self.mine._again.pending)
            self.assertFalse(self.mine.refresh())
        self.assertEqual(self.mine._ticket, 0)

    def test_answer_at_once_does_not_hang(self):
        def at_once(owner, name, done, **args):
            done(False, 'busy', None)
            return 7
        with mock.patch.object(ui_access, 'core_query_async', side_effect=at_once):
            self.mine.refresh()
        self.assertEqual(self.mine._ticket, 0)          # the done came first: nothing stays open

    def test_bad_values_are_left_out(self):
        self.mine.refresh()
        self.answer(True, [1, True, '3', 5])
        self.assertEqual(self.mine.mine, frozenset({1, 5}))

    def test_local_asks_nothing(self):
        client = stand_in_client(origin='local')
        main = Main(client)
        self.assertTrue(cmn.chan_free(main, 9))
        self.assertEqual(client.asked, [])
        self.assertFalse(cmn.net_operator(main))


# ------------------------------------------------------------------ G2 the reader opens a closed channel again
class TestReaderReopens(unittest.TestCase):
    def test_closed_until_chan_mine_changes(self):
        client = stand_in_client()
        main = Main(client)
        reader = ust.StreamReader(main)
        answers = [(None, 'qso: channel not readable'), ({'entries': [{'dir': 'RX', 'text': 'x'}], 'seq': 3}, '')]
        with mock.patch.object(ust, 'core_query_why', side_effect=answers) as q, \
                mock.patch.object(ust, 'busy_channels', return_value=[2]):
            main.chan_mine = SimpleNamespace(version=0, refresh=lambda: None)
            reader._qso_started = True
            reader._hist_state = ust.H_DONE             # A12: a reader already running has its history index
            reader.qso_seq = {2: 0}
            self.assertEqual(reader.qso_entries(), {})
            self.assertEqual(reader.closed, {2: 0})
            reader.qso_entries()
            self.assertEqual(q.call_count, 1)
            main.chan_mine.version = 1                  # chan.mine answered differently
            got = reader.qso_entries()
        self.assertEqual(q.call_count, 2)
        self.assertEqual(list(got), [2])
        self.assertEqual(reader.closed, {})
        self.assertEqual(reader.qso_seq[2], 3)

    def test_a_timeout_is_asked_again_next_round(self):
        client = stand_in_client()
        main = Main(client)
        reader = ust.StreamReader(main)
        with mock.patch.object(ust, 'core_query_why', return_value=(None, 'QueryTimeout')) as q, \
                mock.patch.object(ust, 'busy_channels', return_value=[2]):
            main.chan_mine = SimpleNamespace(version=0, refresh=lambda: None)
            reader.qso_entries()
            reader.qso_entries()
        self.assertEqual(reader.closed, {})
        self.assertGreaterEqual(q.call_count, 2)
        self.assertEqual(main.said, [])

    def test_no_line_on_a_channel_without_link(self):
        main = Main(stand_in_client())
        reader = ust.StreamReader(main)
        with mock.patch.object(ust, 'core_query_why', return_value=(None, 'channel not readable')), \
                mock.patch.object(ust, 'busy_channels', return_value=[]):
            main.chan_mine = SimpleNamespace(version=0, refresh=lambda: None)
            reader.qso_entries()
        self.assertIn(1, reader.closed)
        self.assertEqual(main.said, [])


class TestNewConnectionClears(unittest.TestCase):
    def test_new_uid_clears_for_the_operator_only(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        for operator, cleared in ((True, [3]), (False, [])):
            got = []
            frame = SimpleNamespace(_conn_views={3: SimpleNamespace(uid='a')}, _gui_root=object(),
                                    clear_channel_qso=got.append)
            with mock.patch.object(cmn, 'net_operator', return_value=operator):
                QsoFrame._new_conn_clears(frame, 3, 'b')
                QsoFrame._new_conn_clears(frame, 3, 'a')
                QsoFrame._new_conn_clears(frame, 4, 'b')
            self.assertEqual(got, cleared)


# ------------------------------------------------------------------ G3 send limit
class TestSendLimit(unittest.TestCase):
    def test_retry_named(self):
        from core.ui_port.commands import SEND_LIMIT_DENIED
        from fnc.str_fnc import get_strTab
        text = cr.refusal_text('chan.send', f'chan.send: {SEND_LIMIT_DENIED} (retry_s=4)', 1)
        self.assertIn(get_strTab('rcon_chan_send_limit', 1), text)
        self.assertIn('4 s', text)
        never = cr.refusal_text('chan.send', f'chan.send: {SEND_LIMIT_DENIED} (retry_s=-1)', 1)
        self.assertIn(get_strTab('rcon_chan_send_too_long', 1), never)
        self.assertNotIn('retry_s', cr.refusal_text('chan.send', SEND_LIMIT_DENIED, 1))

    def test_refused_text_stays_unsent(self):
        from gui.guiMain.frames.guiMain_PreTxtFrame import PreTxtFrame
        ch_vars = SimpleNamespace(input_win_index='5.0')
        removed = []
        frame = SimpleNamespace(_gui_root=SimpleNamespace(channel_index=2, get_ch_var=lambda ch_index: ch_vars),
                                _inp_txt=SimpleNamespace(tag_remove=lambda *a: removed.append(a)))
        PreTxtFrame._unsent(frame, 2, '2.0', '4.0')
        self.assertEqual(ch_vars.input_win_index, '2.0')
        self.assertEqual(removed, [('send', '2.0', '4.0')])
        removed.clear()
        frame._gui_root.channel_index = 3               # another channel shown: only its index goes back
        PreTxtFrame._unsent(frame, 2, '1.0', '4.0')
        self.assertEqual((ch_vars.input_win_index, removed), ('1.0', []))

    def test_not_own_channel_sends_nothing(self):
        from gui.guiMain.frames import guiMain_PreTxtFrame as pt
        main = SimpleNamespace(channel_index=4)
        frame = SimpleNamespace(_gui_root=main)
        with mock.patch.object(pt, 'net_operator', return_value=True), \
                mock.patch.object(pt, 'channel_snap', return_value={'uid': 'x'}), \
                mock.patch.object(pt, 'chan_free', return_value=False), \
                mock.patch.object(pt, 'show_refusal') as said, \
                mock.patch.object(pt, 'chan_call') as call, \
                mock.patch.object(pt, 'core_query') as detail:
            pt.PreTxtFrame.snd_text(frame)
        call.assert_not_called()
        detail.assert_not_called()                      # channel_detail stays closed from the net
        said.assert_called_once_with(main, 'chan.send', 4, 'channel not readable')


# ------------------------------------------------------------------ G4 connect dialog
class TestConnectDialog(unittest.TestCase):
    def test_own_calls(self):
        main = Main(stand_in_client(), call='md2abc')
        self.assertEqual(cmn.own_calls(main, ['MD2ABC', 'MD2ABC-7', 'MD2ABCD', 'MD3XYZ-2', 'md2abc-1']),
                         ['MD2ABC', 'MD2ABC-7', 'md2abc-1'])
        self.assertEqual(cmn.own_calls(Main(stand_in_client(), call=''), ['MD2ABC']), [])

    def test_stat_calls_filtered_for_the_operator(self):
        from gui import guiNewConnWin as nw
        main = Main(stand_in_client(), call='MD2ABC')
        mirror = SimpleNamespace(get_stationCalls_fm_port=lambda port: ['MD2ABC-3', 'MD5OTH'])
        dlg = SimpleNamespace(_main=main, _ports=lambda: {1: {}}, _operator=True)
        dlg._calls_of = lambda port, ports: nw.NewConnWin._calls_of(dlg, port, ports)
        with mock.patch.object(nw, 'mirror_of', return_value=mirror):
            self.assertEqual(nw.NewConnWin._stat_calls(dlg, 1), ['MD2ABC-3'])
            dlg._operator = False
            self.assertEqual(nw.NewConnWin._stat_calls(dlg, 1), ['MD2ABC-3', 'MD5OTH'])
            self.assertEqual(nw.NewConnWin._stat_calls(dlg, 2), [])

    def test_remote_system(self):
        client = stand_in_client()
        self.assertFalse(cmn.remote_system_on(Main(client)))
        client.remote_system = True
        self.assertTrue(cmn.remote_system_on(Main(client)))
        self.assertFalse(cmn.remote_system_on(Main(client, remote_system=False)))   # the session's event wins
        self.assertTrue(cmn.remote_system_on(Main(stand_in_client(), remote_system=True)))

    def test_dialog_source(self):
        with open(os.path.join(ROOT, 'gui', 'guiNewConnWin.py'), encoding='utf-8') as f:
            src = f.read()
        self.assertIn("if self._operator and not remote_system_on(root_gui):", src)
        self.assertIn("self._local_btn = None              # G4", src)
        self.assertIn("port_list = [port for port in port_list if self._calls_of(port, ports)]", src)
        # the operator never stores a typed AXIP address: checked on the behaviour since R83 (83a6d0c35 moved the
        # store after the connect) - test_gui_newconn_axip_flow_r83.TestOperatorNeverStores


# ------------------------------------------------------------------ G5 side frame
class TestSideFrame(unittest.TestCase):
    def test_grey_for_a_channel_not_own(self):
        from gui.guiMain.frames import guiMain_TabbedSideFrame as ts
        grey = ts.grey_for_operator
        mine = SimpleNamespace(version=1, free=lambda ch: ch == 2)
        side = SimpleNamespace(_root_class=object(), _ch_is_disc=True)
        with mock.patch.object(ts, 'net_operator', return_value=True), \
                mock.patch.object(ts, 'chan_mine_of', return_value=mine):
            self.assertTrue(grey(side, 3))
            self.assertFalse(side._ch_is_disc)          # the grey branch runs once
            side._ch_is_disc = True
            self.assertTrue(grey(side, 3))
            self.assertTrue(side._ch_is_disc)           # same state: left alone
            self.assertFalse(grey(side, 2))
            self.assertTrue(side._ch_is_disc)           # own: the open branch runs once
        with mock.patch.object(ts, 'net_operator', return_value=False):
            self.assertFalse(grey(side, 3))

    def test_setters_grey_in_the_source(self):
        with open(os.path.join(ROOT, 'gui', 'guiMain', 'frames', 'guiMain_TabbedSideFrame.py'),
                  encoding='utf-8') as f:
            src = f.read()
        self.assertIn("for widget in (self._max_frame, self._pac_len, self._t2_auto, self._t2):", src)


# ------------------------------------------------------------------ G6 disconnect all own, texts, help
class TestDisconnectAllOwn(unittest.TestCase):
    def run_disco(self, operator):
        from gui.guiMain import guiMain as gm
        asked = []
        main = SimpleNamespace(main_win=None, _getTabStr=lambda key: key)
        with mock.patch.object(cmn, 'net_operator', return_value=operator), \
                mock.patch.object(gm.messagebox, 'askokcancel',
                                  side_effect=lambda **kw: asked.append(kw) or True), \
                mock.patch.object(gm, 'chan_call') as call:
            gm.PoPT_GUI_Main.disco_all(main)
        call.assert_called_once_with(main, 'chan.disconnect_all')
        return asked[0]

    def test_question(self):
        self.assertEqual(self.run_disco(True)['message'], 'disconnect_all_own_ask')
        self.assertEqual(self.run_disco(False)['message'], 'disconnect_all_ask')

    def test_side_frame_asks_the_same(self):
        from gui.guiMain.frames import guiMain_TabbedSideFrame as ts
        for operator, key in ((True, 'disconnect_all_own_ask'), (False, 'disconnect_all_ask')):
            asked = []
            side = SimpleNamespace(_root_class=SimpleNamespace(main_win=None), _getTabStr=lambda k: k)
            with mock.patch.object(cmn, 'net_operator', return_value=operator), \
                    mock.patch.object(ts.messagebox, 'askokcancel', side_effect=lambda **kw: asked.append(kw)), \
                    mock.patch.object(ts, 'chan_call') as call:
                ts.SideTabbedFrame._disco_all(side)
            self.assertEqual(asked[0]['message'], key)
            call.assert_not_called()                    # cancelled: nothing sent


class TestTexts(unittest.TestCase):
    def test_string_tables(self):
        from fnc.str_fnc import get_strTab
        for key in ('rcon_chan_send_wait', 'rcon_chan_send_too_long', 'disconnect_all_own',
                    'disconnect_all_own_ask', 'rcon_connect_remote_off', 'rcon_chan_local_only'):
            for lang in range(len(LANGS)):
                with self.subTest(key=key, lang=lang):
                    text = get_strTab(key, lang)
                    self.assertTrue(text.strip())
                    self.assertNotEqual(text, key)
        for lang in range(len(LANGS)):
            self.assertIn('{}', get_strTab('rcon_chan_send_wait', lang))
            self.assertIn('PacLen', get_strTab('rcon_chan_local_only', lang))

    def test_help_every_language(self):
        for lang in LANGS:
            with self.subTest(lang=lang):
                with open(os.path.join(ROOT, 'data', 'help', lang, 'topics', 'fern_gui.txt'), encoding='utf-8') as f:
                    text = f.read()
                flat = text.replace('\n', ' ')
                for word in ('MaxFrame', 'PacLen', 'RNR', ' 3 ', 'QSO'):
                    self.assertIn(word, flat)
                self.assertNotIn('only an admin works connections', text)
                body = [line for line in text.splitlines() if not line.startswith('#')]
                self.assertEqual([line for line in body if len(line) > 79], [])


if __name__ == '__main__':
    unittest.main()
