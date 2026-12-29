"""
PRIO 117 (user bug, 2.127.92 local): in the input window Enter only moved the cursor one line down - the text was
neither marked sent nor sent, the log said nothing. After a channel switch away and back it worked again.
Cause: before chan.send the window asked channel_detail and sent only with its answer; a local query waits at
most queries.JOB_WAIT_S (0.5 s) for the core round, and a busy core round (or a channel without link) gave None -
snd_text then did nothing, without a word, while the Text class binding had put the new line in already.
Now: the snapshot's state row stands in when the core did not answer in time (the core refuses chan.send itself if
the link is gone, the text then goes back to unsent); without any link one line in the channel's QSO says so and
the text stays unsent in the field - the next Enter sends it. The text is never lost: the buffer of a channel
keeps its text over any number of loads and switches (before: every load without a switch cut one character).
Every Enter not turned into a send job leaves a log line with its reason (KOORDINATION: seen the next time).
Real Tk (xvfb) for the input field; the core client a stand-in that answers channel_detail too late.
"""
import os
import tkinter as tk
import unittest
from unittest import mock

from core.ui_port.client import UiClient
from core.ui_port.queries import QueryTimeout
from gui.guiMain import chan_refusal as cr
from gui.guiMain.frames import guiMain_PreTxtFrame as pt
from tests.display_ok import display_ok


class _LateCore(UiClient):
    """ a local client whose core round is busy: channel_detail answers after JOB_WAIT_S (QueryTimeout) """
    origin = 'local'
    role = 'admin'

    def __init__(self, detail=None):
        self.detail = detail
        self.asked = []

    def query(self, name, /, **args):
        self.asked.append((name, args))
        if self.detail is None:
            raise QueryTimeout(f'{name}: no answer from the core within 0.5 s')
        return dict(self.detail)


class _ChVars:
    def __init__(self):
        self.input_win = ''
        self.input_win_tags = {}
        self.input_win_index = '1.0'
        self.input_win_cursor_index = tk.INSERT


class _Root:
    def __init__(self, master, client, ch=3):
        self.ui_client = client
        self.channel_index = ch
        self.lines = []
        self.vars = {}
        self.stat_info_encoding_var = tk.StringVar(master, value='CP437')

    def get_ch_var(self, ch_index=0):
        return self.vars.setdefault(int(ch_index or self.channel_index), _ChVars())

    def sysMsg_to_qso(self, text, ch_id):
        self.lines.append((ch_id, text))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class _Tk(unittest.TestCase):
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
        self.client = _LateCore()
        self.root = _Root(self.tk, self.client)
        self.frame = pt.PreTxtFrame.__new__(pt.PreTxtFrame)
        self.frame._gui_root = self.root
        self.frame._inp_txt = self.txt
        self.sent = []
        patcher = mock.patch.object(pt, 'chan_call', side_effect=self._chan_call)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.state_row = None
        for name in ('channel_state', 'channel_snap'):
            p = mock.patch.object(pt, name, side_effect=lambda owner, ch_id: self.state_row)
            p.start()
            self.addCleanup(p.stop)

    def _chan_call(self, owner, name, undo=None, **args):
        self.sent.append(dict(args, name=name))
        return 7

    def type_enter(self, text):
        """ as the user: the text, then Enter - the Text class binding puts the new line in, then snd_text """
        self.txt.insert(tk.INSERT, text)
        self.txt.insert(tk.INSERT, '\n')
        self.frame.snd_text()
        self.tk.update()

    def sent_marked(self):
        return [str(i) for i in self.txt.tag_ranges('send')]


class TestEnterWhileTheCoreIsBusy(_Tk):
    def test_sent_with_the_snapshot_row(self):
        """ the bug: channel_detail late - before, nothing sent and nothing marked """
        self.state_row = {'encoding': ''}
        self.type_enter('MD2ABC de MD3DEF')
        self.assertEqual(self.client.asked, [('channel_detail', {'ch_id': 3})])
        self.assertEqual(len(self.sent), 1)
        self.assertEqual(self.sent[0]['text'], 'MD2ABC de MD3DEF\n')
        self.assertEqual(self.sent[0]['ch_id'], 3)
        self.assertEqual(self.sent[0]['encoding'], 'CP437')     # no UserDB encoding: the window's choice
        self.assertTrue(self.sent_marked())
        self.assertEqual(self.root.lines, [])

    def test_userdb_encoding_left_to_the_core(self):
        self.state_row = {'encoding': 'UTF-8'}
        self.type_enter('hello')
        self.assertEqual(self.sent[0]['encoding'], '')

    def test_detail_answer_as_before(self):
        self.client.detail = {'userdb': None, 'encoding': ''}
        self.type_enter('hello')
        self.assertEqual(self.sent[0]['text'], 'hello\n')
        self.assertEqual(self.sent[0]['encoding'], 'CP437')


class TestEnterWithoutLink(_Tk):
    def test_one_line_and_the_text_stays(self):
        self.type_enter('first line')
        self.assertEqual(self.sent, [])
        self.assertEqual(self.txt.get('1.0', 'end-1c'), 'first line\n')
        self.assertEqual(self.sent_marked(), [])                # not marked sent
        self.assertEqual(len(self.root.lines), 1)
        ch, line = self.root.lines[0]
        self.assertEqual(ch, 3)
        self.assertTrue(line.startswith('*** '))
        self.assertIn('3', line)
        self.assertIn('0.5 s', line)                            # the core's reason

        self.type_enter('second')                               # a key repeat: the same line not again
        self.assertEqual(len(self.root.lines), 1)

        self.state_row = {'encoding': ''}                       # the link is there now: both lines go out
        self.type_enter('third')
        self.assertEqual(self.sent[-1]['text'], 'first line\nsecond\nthird\n')

    def test_no_link_and_no_reason(self):
        self.root.channel_index = 7         # a channel of its own: the log line is throttled per channel
        with mock.patch.object(pt, 'core_query_why', return_value=(None, '')), \
                self.assertLogs('PoPT', 'WARNING') as logs:
            self.type_enter('x')
        self.assertTrue(any('Enter on channel 7 not sent: no connection on the channel' in r for r in logs.output))
        self.assertEqual(self.sent, [])
        from fnc.str_fnc import get_strTab
        self.assertEqual(self.root.lines,
                         [(7, '*** ' + get_strTab('pre_not_sent_no_link', 1).format(ch=7))])


class TestTextNeverLost(_Tk):
    def load(self):
        pt.PreTxtFrame.update_qso_Vars(self.frame)

    def save(self):
        """ as guiMain._ch_btn_clk keeps the channel it leaves """
        ch_vars = self.root.get_ch_var(self.root.channel_index)
        ch_vars.input_win = self.txt.get('1.0', tk.END)
        ch_vars.input_win_cursor_index = self.txt.index(tk.INSERT)

    def test_loads_without_switch_keep_every_character(self):
        self.root.get_ch_var(3).input_win = 'MD2ABC unsent text\n'
        for _ in range(4):                                      # clear QSO, start, monitor mode ...
            self.load()
        self.assertEqual(self.txt.get('1.0', 'end-1c'), 'MD2ABC unsent text')

    def test_switch_away_and_back(self):
        self.txt.insert('1.0', 'text on channel 3\nnot sent yet')
        for _ in range(3):
            self.save()
            self.root.channel_index = 4
            self.load()
            self.assertEqual(self.txt.get('1.0', 'end-1c'), '')
            self.save()
            self.root.channel_index = 3
            self.load()
        self.load()
        self.assertEqual(self.txt.get('1.0', 'end-1c'), 'text on channel 3\nnot sent yet')


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_fields(self):
        from cfg.string_tab_remote import STR_TABLE_REMOTE
        for key, fields in (('pre_not_sent_no_link', ('{ch}',)), ('pre_not_sent_why', ('{ch}', '{why}'))):
            texts = STR_TABLE_REMOTE[key]
            self.assertEqual(len(texts), 11)
            for text in texts:
                for field in fields:
                    self.assertIn(field, text)
                text.format(ch=1, why='x')


if __name__ == '__main__':
    unittest.main()
