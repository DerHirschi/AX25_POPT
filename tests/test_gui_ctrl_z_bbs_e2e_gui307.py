"""
KOORDINATION>GUI-307 (user bug R82): Ctrl-Z could not be sent from the input field - SP at the own PoPT BBS asks
'Enter text ... (End with /EX or Ctrl-Z)', and the field had no binding (Tk's Text class has <<Undo>> there, with
undo off: nothing). Now Ctrl-Z in the input field of a connected channel sends 0x1A at once, as a send of its own
with the line end of the channel; a rest of the line not sent yet goes first; the field and the QSO echo show '^Z'.
Without a link or on channel 0 it does nothing (and no undo: the field has none).

Three layers, each the real code:
1. the input field (PreTxtFrame, real Tk): what goes to chan.send
2. the core (core/ui_port/actions chan.send, also over the remote GUI wire): 0x1A arrives as the byte, not '^Z'
3. end to end over a real AX.25 link (tests/node_e2e_sim: real port, L2/L3, ConnectionManager, CLI) to a PoPT
   station with the BOX CLI and the real BBS.submit_prepared: SP, title, text, Ctrl-Z - the mail is stored and its
   text ends before the ^Z. Also: ^Z in the middle of a line, ^Z with and without CR, ^Z in the title.
Calls MD<n>xxx only.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import inspect
import tkinter as tk
import unittest
from types import SimpleNamespace
from unittest import mock
from unittest.mock import MagicMock

from gui.guiMain import chan_refusal as cr
from gui.guiMain.frames import guiMain_PreTxtFrame as pt
from tests.display_ok import display_ok

CTRL_Z = '\x1a'


class _ChVars:
    def __init__(self):
        self.input_win = ''
        self.input_win_tags = {}
        self.input_win_index = '1.0'
        self.input_win_cursor_index = tk.INSERT


class _Root:
    def __init__(self, master, ch=3):
        self.ui_client = None
        self.channel_index = ch
        self.lines = []
        self.vars = {}
        self.stat_info_encoding_var = tk.StringVar(master, value='CP437')

    def get_ch_var(self, ch_index=0):
        return self.vars.setdefault(int(ch_index or self.channel_index), _ChVars())

    def sysMsg_to_qso(self, text, ch_id):
        self.lines.append((ch_id, text))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Field(unittest.TestCase):
    """ the real input field with a stand-in core: chan.send collected, the link from the snapshot rows """
    def setUp(self):
        try:
            self.tk = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        self.addCleanup(self.tk.destroy)
        cr._LAST.clear()
        self.addCleanup(cr._LAST.clear)
        self.txt = tk.Text(self.tk)
        self.txt.pack()
        self.root = _Root(self.tk)
        self.frame = pt.PreTxtFrame.__new__(pt.PreTxtFrame)
        self.frame._gui_root = self.root
        self.frame._inp_txt = self.txt
        self.sent = []
        self.link = {'encoding': ''}
        for name, fnc in (('chan_call', self._chan_call),
                          ('channel_state', lambda owner, ch_id: self.link),
                          ('channel_snap', lambda owner, ch_id: self.link),
                          ('core_query_why', lambda owner, name, **kw: (self.link, '')),
                          ('net_operator', lambda owner: False)):
            p = mock.patch.object(pt, name, side_effect=fnc)
            p.start()
            self.addCleanup(p.stop)

    def _chan_call(self, owner, name, undo=None, **args):
        self.sent.append(args['text'])
        return 7

    def type_enter(self, text):
        self.txt.insert(tk.INSERT, text + '\n')     # the Text class binding puts the new line in, then snd_text
        self.frame.snd_text()

    def ctrl_z(self):
        return self.frame.send_ctrl_z()

    def field(self):
        return self.txt.get('1.0', 'end-1c')


class TestCtrlZField(_Field):
    def test_alone_on_a_new_line(self):
        self.type_enter('Zeile 1')
        self.assertEqual(self.ctrl_z(), 'break')
        self.assertEqual(self.sent, ['Zeile 1\n', CTRL_Z + '\n'])       # a send of its own, with the line end
        self.assertEqual(self.field(), 'Zeile 1\n^Z\n')
        last = self.txt.tag_ranges('send')[-2:]
        self.assertEqual(self.txt.get(*last), '^Z')                                 # marked sent as Enter does

    def test_rest_of_the_line_goes_first(self):
        self.txt.insert(tk.INSERT, 'letzte Zeile')
        self.txt.mark_set(tk.INSERT, '1.3')                 # the cursor inside the line: the whole line goes
        self.ctrl_z()
        self.assertEqual(self.sent, ['letzte Zeile\n', CTRL_Z + '\n'])
        self.assertEqual(self.field(), 'letzte Zeile\n^Z\n')

    def test_blank_rest_is_not_sent(self):
        self.type_enter('Zeile 1')
        self.txt.insert(tk.INSERT, '   ')
        self.ctrl_z()
        self.assertEqual(self.sent, ['Zeile 1\n', CTRL_Z + '\n'])

    def test_twice(self):
        self.ctrl_z()
        self.ctrl_z()
        self.assertEqual(self.sent, [CTRL_Z + '\n', CTRL_Z + '\n'])
        self.assertEqual(self.field(), '^Z\n^Z\n')

    def test_no_link_does_nothing(self):
        self.link = None
        self.txt.insert(tk.INSERT, 'Text')
        self.assertEqual(self.ctrl_z(), 'break')
        self.assertEqual((self.sent, self.field(), self.root.lines), ([], 'Text', []))

    def test_channel_0_does_nothing(self):
        self.root.channel_index = 0
        self.txt.insert(tk.INSERT, 'Text')
        self.assertEqual(self.ctrl_z(), 'break')
        self.assertEqual((self.sent, self.field()), ([], 'Text'))

    def test_counter_enter_sends_no_ctrl_z(self):
        self.type_enter('Zeile 1')
        self.assertEqual(self.sent, ['Zeile 1\n'])


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestBinding(unittest.TestCase):
    """ Ctrl-Z (Control, also on macOS - not Cmd-Z) reaches send_ctrl_z and stops the Text class binding """
    def test_bound_on_the_input_field(self):
        """ also on Windows without a desktop (KOORDINATION>GUI-307 3.) """
        from gui.guiMain.guiMain_Utilities import GuiUtilities
        src = inspect.getsource(GuiUtilities.set_keybinds)
        self.assertIn("('<Control-z>', '<Control-Z>')", src)
        self.assertIn('self._inp_txt.bind(seq, lambda event: self._root_cl.send_ctrl_z())', src)

    def test_key_calls_it_and_breaks(self):
        try:
            root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        self.addCleanup(root.destroy)
        txt = tk.Text(root, undo=True)          # even with undo on: the binding's 'break' keeps Tk's <<Undo>> out
        txt.pack()
        txt.insert('1.0', 'abc')
        txt.edit_separator()
        txt.insert('end', 'def')
        calls = []
        utils = SimpleNamespace(_inp_txt=txt, _root_cl=SimpleNamespace(
            send_ctrl_z=lambda: (calls.append(1), 'break')[1]))
        for seq in ('<Control-z>', '<Control-Z>'):
            txt.bind(seq, lambda event: utils._root_cl.send_ctrl_z())
        txt.focus_force()
        root.update()
        if root.focus_get() is not txt:      # Win service session (no desktop): no focus, keys never arrive
            self.skipTest('no keyboard focus (no desktop): test_bound_on_the_input_field checks the binding')
        txt.event_generate('<Control-z>')
        root.update()
        self.assertEqual(calls, [1])
        self.assertEqual(txt.get('1.0', 'end-1c'), 'abcdef')       # no undo ran


class TestQsoEcho(unittest.TestCase):
    def test_the_echo_shows_ctrl_z(self):
        from gui.guiMain.frames import guiMain_QsoFrame as qf
        self.assertIn("inp.replace('\\x1a', '^Z')", inspect.getsource(qf.QsoFrame._update_qso_tx))


class TestCore(unittest.TestCase):
    """ chan.send: '\\x1a\\n' leaves the core as the bytes 0x1A 0x0D in every encoding; over the remote GUI wire the
        text arrives as the control character, not as '^Z' """
    def send(self, text, encoding):
        from core.ui_port import actions
        conn = MagicMock()
        conn.user_db_ent = None
        with mock.patch.object(actions, 'net_live_conn', return_value=conn), \
                mock.patch.object(actions, 'check_writable'), \
                mock.patch.object(actions.net_chan, 'audit_send'):
            actions._chan_send(MagicMock(), None, 3, text, encoding, True)
        (data,), _kw = conn.send_data.call_args
        return data

    def test_bytes(self):
        for enc in ('UTF-8', 'CP437', 'latin-1', 'ASCII'):
            with self.subTest(enc=enc):
                self.assertEqual(self.send(CTRL_Z + '\n', enc), b'\x1a\r')

    def test_remote_wire(self):
        from core.ui_port import wire
        args = wire.loads(wire.dumps({'name': 'chan.send', 'args': {'ch_id': 3, 'text': CTRL_Z + '\n'}}))
        self.assertEqual(args['args']['text'], CTRL_Z + '\n')
        self.assertEqual(self.send(args['args']['text'], ''), b'\x1a\r')


def core_bytes(text: str) -> bytes:
    """ what the core makes of a chan.send text (layer 2) """
    return TestCore.send(None, text, 'UTF-8')


class TestEndToEnd(unittest.TestCase):
    """ A connects over AX.25 to the PoPT station of D, whose CLI is BOX; the BBS's submit_prepared is the real one,
        only its store (new_msg) and forward list are stand-ins """

    def setUp(self):
        try:
            from node_e2e_sim import NodeSim  # noqa: F401
        except ImportError as ex:                       # aprslib missing (some hosts): the CLI does not import
            raise unittest.SkipTest(f'node_e2e_sim: {ex}')

    def session(self, chunks):
        from bbs import bbs_submit as submit
        from bbs.bbs_main import BBS
        from node_e2e_sim import NodeSim, STATION
        with NodeSim(mode='node') as sim:
            sim.cfg['stat_cfgs'][STATION]['stat_parm_cli'] = 'BOX'
            bbs = MagicMock(name='bbs')
            bbs.get_pms_cfg.return_value = {'user': STATION, 'regio': 'TEST', 'local_theme': [], 'local_dist': []}
            bbs.get_new_pn_count_by_call.return_value = 0
            udb = MagicMock()
            udb.get_PRmail.return_value = ''
            bbs.check_address.side_effect = lambda typ, call, at='', *a, **k: submit.check_address(
                typ, call, at, STATION, udb, [], [])
            real = BBS.__new__(BBS)
            real._logTag = 'T: '
            real.new_msg = mock.Mock(return_value=42)
            real.add_cli_msg_to_fwd_by_id = mock.Mock(return_value=(f'42_{STATION}', []))
            bbs.submit_prepared.side_effect = lambda m, **kw: BBS.submit_prepared(real, m, **kw)
            sim.handler.get_bbs.return_value = bbs
            self.assertTrue(sim.run_until(sim.a_up, max_s=60))
            sim.run_for(5)
            # a new user: language, first name, QTH, locator, home BBS (no), home BBS (empty)
            for line in (b'1\r', b'Max\r', b'Ort\r', b'JO00AA\r', b'N\r', b'\r', b'SP MD4FAR\r') + tuple(chunks):
                sim.a.tx_raw += line
                sim.run_for(8)
            text = bytes(sim.a.rx_data)
            self.assertTrue(sim.a_up())
            return real.new_msg, text

    def stored(self, chunks):
        new_msg, text = self.session(chunks)
        self.assertEqual(new_msg.call_count, 1, text[-400:])
        msg = new_msg.call_args[0][0]
        self.assertNotIn(b'\x1a', msg['msg'])
        self.assertIn(b'MID: 42_', text)
        return msg

    def test_sp_title_text_ctrl_z_from_the_field(self):
        """ the field's two sends (layer 1) as the core sends them (layer 2) """
        msg = self.stored([b'Titel\r', core_bytes('Zeile 1\n'), core_bytes(CTRL_Z + '\n')])
        self.assertEqual(msg['subject'], 'Titel')
        self.assertTrue(msg['msg'].startswith(b'Zeile 1\r\r---'), msg['msg'][:40])  # the text, then the footer

    def test_ctrl_z_in_the_middle_of_a_line(self):
        msg = self.stored([b'Titel\r', b'Zeile 1\rabc\x1adef\r'])
        self.assertTrue(msg['msg'].startswith(b'Zeile 1\rabc'), msg['msg'][:40])
        self.assertNotIn(b'def', msg['msg'])

    def test_ctrl_z_without_cr(self):
        msg = self.stored([b'Titel\r', b'Zeile 1\r', b'\x1a'])
        self.assertTrue(msg['msg'].startswith(b'Zeile 1\r'), msg['msg'][:40])

    def test_counter_no_ctrl_z_no_mail(self):
        new_msg, text = self.session([b'Titel\r', b'Zeile 1\r'])
        new_msg.assert_not_called()
        self.assertIn(b'Ctrl-Z', text)                  # the prompt the user saw

    def test_ctrl_z_in_the_title(self):
        """ SECURITY>BBS-10: a ^Z never reaches the stored subject (the forward would end the mail early) """
        new_msg, _text = self.session([b'Ti\x1atel\r', b'Zeile 1\r', core_bytes(CTRL_Z + '\n')])
        for call in new_msg.call_args_list:
            self.assertNotIn('\x1a', call[0][0]['subject'])


if __name__ == '__main__':
    unittest.main()
