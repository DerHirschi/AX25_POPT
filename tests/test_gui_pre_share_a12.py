import cli  # noqa: F401  (import order: avoids circular imports)
""" A12 / PRIO 169 part b (SKIZZE_P169 v2.3/v2.6, CORE>GUI-65/66): the pre-write text of a channel is shared through
the core (gui/guiMain/pre_share.PreShare). Written 2 s after the last key, at once at a channel switch (only if
typed) and after a send (the sent part moved); a change of another GUI is taken at once, or a hint line while the
field has the focus; its own change does not come back as foreign; channel 0 is not shared; a core without pre.get:
the old way; a refusal closes the channel; the local GUI hands its old own copy over once when the core has none.
A stand-in core (pre.get / pre.set as CORE>GUI-66) in place of the core's part (DEV-Core, picked together).
Tk-free; the field's Tk side (frames/guiMain_PreTxtFrame) on a real Tk text. Calls MD<n>xxx. """
import unittest
from types import SimpleNamespace
from unittest import mock

from gui.guiMain import pre_share as ps

ROOM = 300               # a narrow input pane (1280 x 720, wide side frame)


class _Core:
    """ pre.get / pre.set as DEV-Core builds them (CORE>GUI-66), answers held until deliver() """

    def __init__(self):
        self.texts = {}             # ch -> {text, sent, rev, by}
        self.rev = 0
        self.sets, self.gets = [], []
        self.held = []
        self.refuse = {}            # ch -> text of the refusal

    def get(self, owner, name, done, **args):
        ch = args['ch_id']
        self.gets.append(ch)
        if ch in self.refuse:
            self.held.append(lambda: done(False, self.refuse[ch], None))
        else:
            got = dict(self.texts.get(ch, {'text': '', 'sent': 0, 'rev': 0, 'by': ''}))
            self.held.append(lambda: done(True, '', got))
        return 1

    def set(self, owner, name, done, **args):
        ch = args['ch_id']
        self.sets.append((ch, args['text'], args['sent'], args['base_rev']))
        if ch in self.refuse:
            self.held.append(lambda: done(False, self.refuse[ch], None))
            return 7
        self.rev += 1
        over = self.texts.get(ch, {}).get('rev', 0) != args['base_rev']
        self.texts[ch] = {'text': args['text'], 'sent': args['sent'], 'rev': self.rev, 'by': 'local'}
        rev = self.rev
        self.held.append(lambda: done(True, '', {'rev': rev, 'overwrote': over}))
        return 7

    def other_gui_writes(self, ch, text, sent):
        self.rev += 1
        self.texts[ch] = {'text': text, 'sent': sent, 'rev': self.rev, 'by': 'net-2'}
        return self.rev

    def deliver(self):
        held, self.held = self.held, []
        for fnc in held:
            fnc()


class _Gui:
    def __init__(self):
        self.channel_index = 1
        self.fields = {}            # ch -> (text, sent)
        self.applied = []
        self.hint_calls = []
        self.notes = []
        self.focus = False
        self.local = []

    def pre_text(self, ch):
        return self.fields.get(ch, ('', 0))

    def pre_apply(self, ch, text, sent):
        self.applied.append((ch, text, sent))
        self.fields[ch] = (text, sent)

    def pre_hint(self, ch, by):
        self.hint_calls.append((ch, by))

    def pre_note(self, ch, length):
        self.notes.append((ch, length))

    def pre_focused(self, ch):
        return self.focus and ch == self.channel_index

    def pre_local_channels(self):
        return list(self.local)


class _Base(unittest.TestCase):
    remote = False
    offered = True

    def setUp(self):
        self.core = _Core()
        self.gui = _Gui()
        self.t = [100.0]
        for name, value in (('core_query_async', self.core.get), ('core_call_result', self.core.set),
                            ('has_query', lambda name: self.offered), ('remote', lambda owner: self.remote)):
            patch = mock.patch.object(ps, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.share = ps.PreShare(self.gui, now=lambda: self.t[0])

    def later(self, s):
        self.t[0] += s
        self.share.tick()
        self.core.deliver()


class TestWrite(_Base):
    def test_two_seconds_after_the_last_key_not_per_key(self):
        self.share.tick()                                           # the first tick reads channel 1
        self.core.deliver()
        self.gui.fields[1] = ('MD2ABC de MD3ABC', 0)
        for _ in range(5):
            self.share.typed(1)
            self.later(0.5)
        self.assertEqual(self.core.sets, [])                        # keys went on: nothing written yet
        self.later(2.0)
        self.assertEqual(self.core.sets, [(1, 'MD2ABC de MD3ABC', 0, 0)])
        self.later(5)
        self.assertEqual(len(self.core.sets), 1)

    def test_switch_writes_only_when_typed(self):
        self.share.flush(1)
        self.assertEqual(self.core.sets, [])
        self.gui.fields[1] = ('abc', 0)
        self.share.typed(1)
        self.share.flush(1)
        self.assertEqual(self.core.sets, [(1, 'abc', 0, 0)])

    def test_after_a_send_at_once_with_the_sent_part(self):
        self.gui.fields[1] = ('hello\n', 6)
        self.share.flush(1, force=True)
        self.assertEqual(self.core.sets, [(1, 'hello\n', 6, 0)])

    def test_base_rev_is_the_rev_shown(self):
        self.core.texts[2] = {'text': 'x', 'sent': 0, 'rev': 5, 'by': 'net-2'}
        self.share.show(2)
        self.core.deliver()
        self.gui.fields[2] = ('xy', 0)
        self.share.flush(2, force=True)
        self.assertEqual(self.core.sets[-1][3], 5)

    def test_typed_while_writing_is_written_after(self):
        self.gui.fields[1] = ('a', 0)
        self.share.flush(1, force=True)
        self.gui.fields[1] = ('ab', 0)
        self.share.typed(1)
        self.share.flush(1)                                         # on its way: not twice at once
        self.assertEqual(len(self.core.sets), 1)
        self.core.deliver()
        self.later(2.1)
        self.assertEqual(self.core.sets[-1][1], 'ab')

    def test_no_connection_tried_again(self):
        with mock.patch.object(ps, 'core_call_result', lambda *a, **kw: 0):
            self.gui.fields[1] = ('a', 0)
            self.share.flush(1, force=True)
        self.later(2.1)
        self.assertEqual(self.core.sets, [(1, 'a', 0, 0)])


class TestOthers(_Base):
    def test_foreign_change_taken_without_focus(self):
        rev = self.core.other_gui_writes(3, 'MD4ABC: 73\n', 11)
        self.share.changed(3, rev, 'net-2')
        self.core.deliver()
        self.assertEqual(self.gui.applied, [(3, 'MD4ABC: 73\n', 11)])

    def test_foreign_change_with_focus_a_hint_then_take(self):
        self.gui.focus = True
        rev = self.core.other_gui_writes(1, 'neu', 0)
        self.share.changed(1, rev, 'net-2')
        self.core.deliver()
        self.assertEqual(self.gui.applied, [])
        self.assertEqual(self.gui.hint_calls[-1], (1, 'net-2'))
        self.share.take(1)
        self.core.deliver()
        self.assertEqual(self.gui.applied, [(1, 'neu', 0)])
        self.assertEqual(self.gui.hint_calls[-1], (1, None))

    def test_typing_on_overwrites_and_the_hint_goes(self):
        self.gui.focus = True
        rev = self.core.other_gui_writes(1, 'neu', 0)
        self.share.changed(1, rev, 'net-2')
        self.gui.fields[1] = ('meins', 0)
        self.share.typed(1)
        self.later(2.1)
        self.assertEqual(self.core.texts[1]['text'], 'meins')
        self.assertEqual(self.gui.hint_calls[-1], (1, None))
        self.assertNotIn(1, self.share.hints)

    def test_own_change_is_not_foreign(self):
        self.gui.fields[1] = ('a', 0)
        self.share.flush(1, force=True)
        self.core.deliver()
        self.share.changed(1, self.core.rev, 'local')               # the event of its own pre.set
        self.core.deliver()
        self.assertEqual(self.gui.applied, [])
        self.assertEqual(self.core.gets, [])

    def test_sent_out_of_range_is_the_whole_text(self):
        self.core.texts[2] = {'text': 'abc', 'sent': 99, 'rev': 4, 'by': 'net-2'}
        self.share.show(2)
        self.core.deliver()
        self.assertEqual(self.gui.applied, [(2, 'abc', 3)])
        self.assertEqual(ps._sent(True, 'abc'), 3)
        self.assertEqual(ps._sent(-1, 'abc'), 3)
        self.assertEqual(ps._sent(1, 'abc'), 1)


class TestRules(_Base):
    def test_channel_zero_not_shared(self):
        self.share.typed(0)
        self.share.flush(0, force=True)
        self.share.show(0)
        self.share.changed(0, 3, 'net-2')
        self.assertEqual((self.core.sets, self.core.gets), ([], []))

    def test_refusal_closes_the_channel(self):
        self.core.refuse[4] = 'channel not readable'
        self.share.show(4)
        self.core.deliver()
        self.assertIn(4, self.share.closed)
        self.share.typed(4)
        self.share.flush(4, force=True)
        self.assertEqual(self.core.sets, [])

    def test_a_timeout_does_not_close(self):
        self.core.refuse[4] = 'query timeout'
        self.share.show(4)
        self.core.deliver()
        self.assertNotIn(4, self.share.closed)

    def test_first_tick_reads_shown_and_old_texts(self):
        self.gui.channel_index = 2
        self.gui.local = [5, 2]
        self.share.tick()
        self.assertEqual(self.core.gets, [2, 5])
        self.share.tick()
        self.assertEqual(self.core.gets, [2, 5])

    def test_old_own_copy_handed_over_once(self):
        self.gui.fields[5] = ('alter Text von MD5ABC', 4)
        self.share.show(5)
        self.core.deliver()                                         # rev 0, empty: the core has none
        self.assertEqual(self.core.sets, [(5, 'alter Text von MD5ABC', 4, 0)])
        self.assertEqual(self.gui.applied, [])                      # the field stays as it was
        self.assertFalse(self.share.keep_local())

    def test_core_text_wins_over_the_old_copy(self):
        self.core.texts[5] = {'text': 'vom Kern', 'sent': 0, 'rev': 2, 'by': 'net-2'}
        self.gui.fields[5] = ('alt', 0)
        self.share.show(5)
        self.core.deliver()
        self.assertEqual(self.core.sets, [])
        self.assertEqual(self.gui.applied, [(5, 'vom Kern', 0)])


class TestTooLong(_Base):
    """ KOORDINATION GUI-605: never more than the core takes (characters); too long: said, not cut, kept here """

    def test_not_sent_said_and_kept_then_shared_again(self):
        long_text = 'x' * (ps.MAX_CHARS + 1)
        self.gui.fields[1] = (long_text, 0)
        self.share.flush(1, force=True)
        self.assertEqual(self.core.sets, [])
        self.assertEqual(self.gui.notes, [(1, ps.MAX_CHARS + 1)])
        self.assertTrue(self.share.keep_local(1))
        self.assertFalse(self.share.keep_local(2))
        self.share.typed(1)
        self.later(2.1)
        self.assertEqual(self.gui.notes, [(1, ps.MAX_CHARS + 1)])      # said once per length
        self.gui.fields[1] = ('x' * ps.MAX_CHARS, 0)                    # exactly the limit fits
        self.share.typed(1)
        self.later(2.1)
        self.assertEqual(self.core.sets, [(1, 'x' * ps.MAX_CHARS, 0, 0)])
        self.assertEqual(self.gui.notes[-1], (1, None))
        self.assertFalse(self.share.keep_local(1))

    def test_too_long_is_not_overwritten_by_the_core(self):
        self.gui.fields[3] = ('y' * (ps.MAX_CHARS + 5), 0)
        self.share.flush(3, force=True)
        self.core.texts[3] = {'text': 'kurz', 'sent': 0, 'rev': 9, 'by': 'net-2'}
        self.share.show(3)
        self.core.deliver()
        self.assertEqual(self.gui.applied, [])

    def test_old_copy_too_long_stays_local(self):
        self.gui.fields[5] = ('z' * (ps.MAX_CHARS * 2), 0)
        self.share.show(5)
        self.core.deliver()
        self.assertEqual(self.core.sets, [])
        self.assertTrue(self.share.keep_local(5))
        self.assertEqual(self.gui.notes, [(5, ps.MAX_CHARS * 2)])

    def test_control_character_not_sent_said_then_shared_again(self):
        self.gui.fields[2] = ('MD2ABC \x1b[31mrot', 0)
        self.share.flush(2, force=True)
        self.assertEqual(self.core.sets, [])
        self.assertEqual(self.gui.notes, [(2, ps.BAD_CHAR)])
        self.assertTrue(self.share.keep_local(2))
        self.gui.fields[2] = ('MD2ABC\trot\nzwei', 0)               # newline and tab are fine
        self.share.flush(2, force=True)
        self.assertEqual(self.core.sets, [(2, 'MD2ABC\trot\nzwei', 0, 0)])
        self.assertEqual(self.gui.notes[-1], (2, None))
        self.assertTrue(ps.has_bad_char('a\x7fb'))
        self.assertFalse(ps.has_bad_char('^Z\n'))                    # GUI-307 shows Ctrl-Z as two characters

    def test_channel_zero_and_refused_keep_local(self):
        self.core.refuse[4] = 'channel not readable'
        self.share.show(4)
        self.core.deliver()
        self.assertTrue(self.share.keep_local(4))
        self.assertTrue(self.share.keep_local(0))


class TestRemote(_Base):
    remote = True

    def test_remote_does_not_hand_over_its_copy(self):
        self.gui.fields[5] = ('fern alt', 0)
        self.share.show(5)
        self.core.deliver()
        self.assertEqual(self.core.sets, [])
        self.assertEqual(self.gui.applied, [(5, '', 0)])             # the core is the one state


class TestThrottled(_Base):
    """ CORE>GUI (A12 review): pre.set from the net is limited to 60 a minute per account - the refusal is quiet
    and the text goes again with the next throttled write """
    remote = True

    def test_again_without_a_note(self):
        with mock.patch.object(ps, 'log_throttled') as warned:
            self.share._written(3, False, "pre.set: too many changes, the next one in a moment", None)
        warned.assert_not_called()
        self.assertIn(3, self.share._dirty)             # written again at the next tick
        self.assertNotIn(3, self.share.closed)
        self.assertEqual(self.gui.notes if hasattr(self.gui, 'notes') else [], [])


class TestOldCore(_Base):
    offered = False

    def test_old_way(self):
        self.gui.fields[1] = ('a', 0)
        self.share.tick()
        self.share.typed(1)
        self.share.flush(1, force=True)
        self.later(3)
        self.assertEqual((self.core.sets, self.core.gets), ([], []))
        self.assertTrue(self.share.keep_local())

    def test_unknown_at_the_core_falls_back(self):
        self.offered = True
        share = ps.PreShare(self.gui)
        with mock.patch.object(ps, 'has_query', lambda name: True):
            share._refused(1, "unknown query 'pre.get'")
        self.assertFalse(share.on())


class TestNoAsyncWay(_Base):
    def test_no_async_way_asks_at_the_next_tick_never_blocking(self):
        """ PRIO 167 (A12 head red): without an async way (ticket 0) the first tick does not ask blocking for
            every channel - the channels are asked at the next tick """
        asked = []
        with mock.patch.object(ps, 'core_query_async', lambda *a, **kw: asked.append(kw.get('ch_id')) or 0):
            self.share.tick()
            first = list(asked)
            self.share.tick()
        self.assertTrue(first)
        self.assertEqual(sorted(asked[len(first):]), sorted(first))
        self.assertFalse(hasattr(ps, 'core_query_why'))


class TestOffsets(unittest.TestCase):
    def test_round_trip(self):
        text = 'ab\ncde\n\nf'
        for n in range(len(text) + 1):
            self.assertEqual(ps.index_to_offset(text, ps.offset_to_index(text, n)), n)
        self.assertEqual(ps.index_to_offset(text, '2.1'), 4)
        self.assertEqual(ps.index_to_offset(text, '9.0'), len(text))
        self.assertEqual(ps.index_to_offset(text, '1.99'), 2)
        self.assertEqual(ps.index_to_offset(text, 'insert'), len(text))
        self.assertEqual(ps.offset_to_index(text, 999), '4.1')


class TestField(unittest.TestCase):
    """ the Tk side: the text into the field with the sent part marked, Enter goes on after it; the hint line """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)
        from gui.guiMain.frames.guiMain_PreTxtFrame import PreTxtFrame
        from gui.guiMain.guiMain_ChVars import ChVars
        self.vars = {1: ChVars(), 2: ChVars()}
        self.taken = []
        gui = SimpleNamespace(channel_index=1, text_size=10, get_ch_var=lambda ch_index=0: self.vars[ch_index],
                              pre_share=SimpleNamespace(hints={}, take=self.taken.append))
        self.gui = gui
        holder = tk.Frame(self.root, width=ROOM, height=200)
        holder.pack_propagate(False)
        holder.pack(anchor='w')
        self.frame = PreTxtFrame(gui, holder)
        self.root.update()

    def test_apply_shown_channel_marks_sent(self):
        self.frame.pre_apply(1, 'MD2ABC\nmehr', 7)
        txt = self.frame.get_inp_txt()
        self.assertEqual(txt.get('1.0', 'end-1c'), 'MD2ABC\nmehr')
        self.assertEqual([str(i) for i in txt.tag_ranges('send')], ['1.0', '2.0'])
        self.assertEqual(self.vars[1].input_win_index, '2.0')
        self.assertEqual(self.frame.pre_text(1), ('MD2ABC\nmehr', 7))

    def test_apply_other_channel_only_its_vars(self):
        self.frame.pre_apply(2, 'abc', 0)
        self.assertEqual(self.frame.get_inp_txt().get('1.0', 'end-1c'), '')
        self.assertEqual(self.vars[2].input_win, 'abc\n')
        self.assertEqual(self.frame.pre_text(2), ('abc', 0))

    def test_hint_line_and_button(self):
        self.frame.pre_hint(1, 'net-2')
        self.root.update()
        self.assertTrue(self.frame._hint_f.winfo_ismapped())
        self.assertIn('net-2', self.frame._hint_var.get())
        self.frame._hint_btn.invoke()
        self.assertEqual(self.taken, [1])
        self.frame.pre_hint(1, None)
        self.root.update()
        self.assertFalse(self.frame._hint_f.winfo_ismapped())
        self.frame.pre_hint(2, 'net-2')                         # not the channel shown: no line
        self.root.update()
        self.assertFalse(self.frame._hint_f.winfo_ismapped())

    def test_note_line_too_long(self):
        self.frame.pre_note(1, 1234)
        self.root.update()
        self.assertTrue(self.frame._note_lbl.winfo_ismapped())
        self.assertIn('1234', self.frame._note_var.get())
        self.frame.pre_note(1, None)
        self.root.update()
        self.assertFalse(self.frame._note_lbl.winfo_ismapped())

    def test_note_line_control_character(self):
        self.frame.pre_note(1, ps.BAD_CHAR)
        self.root.update()
        self.assertTrue(self.frame._note_lbl.winfo_ismapped())
        self.assertNotIn('-1', self.frame._note_var.get())

    def test_note_fits_every_language(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        import fnc.str_fnc as sf
        for lang in range(11):
            for length in (12345, ps.BAD_CHAR):
                with mock.patch.object(sf, 'get_strTab', lambda key, _l, **kw: STR_TABLE_GUI_R83[key][lang]):
                    self.frame.pre_note(1, length)
                self.root.update()
                self.root.update()
                lbl = self.frame._note_lbl
                self.assertLessEqual(lbl.winfo_rootx() + lbl.winfo_width(), self.frame.winfo_rootx() + ROOM, lang)
                self.assertGreaterEqual(lbl.winfo_height(), lbl.winfo_reqheight() - 1, lang)    # wrapped, all shown
                self.frame.pre_note(1, None)

    def test_hint_fits_every_language(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        from tkinter import ttk
        import fnc.str_fnc as sf
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)
        worst = None
        for theme in ('default', 'clam', 'alt', 'classic', 'awdark', 'awlight'):
            if theme not in style.theme_names():
                continue
            style.theme_use(theme)
            for lang in range(11):
                with mock.patch.object(sf, 'get_strTab', lambda key, _l, **kw: STR_TABLE_GUI_R83[key][lang]):
                    self.frame.pre_hint(1, 'net-12')
                self.root.update()
                self.root.update()                              # the label's wrap follows its first width
                btn, frame, lbl = self.frame._hint_btn, self.frame, self.frame._hint_lbl
                rest = frame.winfo_rootx() + frame.winfo_width() - (btn.winfo_rootx() + btn.winfo_width())
                worst = rest if worst is None else min(worst, rest)
                self.assertGreaterEqual(rest, 0, (theme, lang))                 # the button in view
                self.assertLessEqual(lbl.winfo_rootx() + lbl.winfo_reqwidth(), btn.winfo_rootx() + 2,
                                     (theme, lang))                             # the text wrapped left of it
                self.assertGreaterEqual(lbl.winfo_height(), lbl.winfo_reqheight() - 1, (theme, lang))
                self.frame.pre_hint(1, None)
        print(f'FIT-REST pre-write hint line (A12 b): tightest rest {worst} px at {ROOM} px')


class TestWiring(unittest.TestCase):
    def test_hooks(self):
        import inspect
        from gui.guiMain import guiMain, guiMain_Tasker, guiMain_Utilities, ui_events_tk, guiMain_ChVars
        from gui.guiMain.frames import guiMain_PreTxtFrame
        src = inspect.getsource(guiMain.PoPT_GUI_Main) if hasattr(guiMain, 'PoPT_GUI_Main') else \
            inspect.getsource(guiMain)
        for hook in ('def pre_text', 'def pre_apply', 'def pre_hint', 'def pre_note', 'def pre_focused',
                     'def pre_local_channels',
                     'def pre_changed', 'share.show(self.channel_index)', 'share.flush(int(self.channel_index'):
            self.assertIn(hook, src)
        self.assertIn('share.tick', inspect.getsource(guiMain_Tasker.GuiTasker._tasker_1_sec))
        self.assertIn('share.typed(', inspect.getsource(guiMain_Utilities))
        self.assertIn("'pre_changed'", inspect.getsource(ui_events_tk.TkUiCollector._ev_pre_changed))
        self.assertIn('keep_local(ch_id)', inspect.getsource(guiMain_ChVars))
        self.assertIn('share.flush(ch_id, force=True)', inspect.getsource(guiMain_PreTxtFrame.PreTxtFrame.snd_text))


if __name__ == '__main__':
    unittest.main()
