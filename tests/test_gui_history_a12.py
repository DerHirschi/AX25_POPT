import cli  # noqa: F401  (import order: avoids circular imports)
""" A12 / PRIO 169 part a (SKIZZE_P169 v2.6, CORE>GUI-65): the main window's stream reader
(gui/guiMain/ui_streams_tk.StreamReader) asks qso.history_index once at its first QSO read, waits for it, reads the
channels of ended connections from 0 (the newest first) and hands their first read out whole, with one SYS line
after each ended connection ('— history until HH:MM (call) —') and one before when the ring dropped older entries;
history_progress() is the status bar's 'n/m'. Without the query (a core before A12) or with a refusal (the
network: admin only) everything stays as before. Real LocalClient and collector (tests/round_world) with stand-in
answers in place of the core's (its part is DEV-Core's, picked together). Calls MD<n>xxx. """
import time
import unittest
from types import SimpleNamespace
from unittest import mock

from core.ui_port.queries import QueryRefused
from gui.guiMain import ui_streams_tk as us
from round_world import RoundWorld

PAGE = 2
LAST = time.mktime((2026, 12, 30, 14, 5, 0, 0, 0, -1))


def _e(ch, uid, n, gen=1):
    return {'dir': 'RX', 'uid': uid, 'gen': gen, 'time': LAST - 100 + n, 'raw': f'{ch:02x}{n:02x}'}


class _Streams:
    def __init__(self):
        self.rings = {}
        self.asked = []
        self.index = []
        self.index_asked = 0
        self.refuse = False

    def qso(self, core, ch_id, since):
        self.asked.append((ch_id, since))
        ring = self.rings.get(ch_id, [])
        rest = [(n, e) for n, e in enumerate(ring, 1) if n > since]
        page = rest[:PAGE]
        seq = page[-1][0] if page else since
        return {'entries': [e for _n, e in page], 'seq': seq, 'more': len(rest) > PAGE}

    def history(self, core):
        self.index_asked += 1
        if self.refuse:
            raise QueryRefused("query 'qso.history_index' needs role admin")
        return list(self.index)


class _Base(unittest.TestCase):
    with_index = True

    def setUp(self):
        self.st = _Streams()
        answers = {'qso': (self.st.qso, {'ch_id': int, 'since': (int, 0)}),
                   'monitor': (lambda core, since: {'entries': [], 'seq': since, 'more': False}, {'since': (int, 0)}),
                   'channels': lambda core: {}}
        if self.with_index:
            answers[us.HIST] = self.st.history
        self.world = RoundWorld(self, answers)
        self.gui = self.world.main
        self.gui.channel_index = 0
        self.reader = us.StreamReader(self.gui)
        self.col = self.gui.ui_collector
        patch = mock.patch.object(us, 'busy_channels', lambda owner: frozenset())
        patch.start()
        self.addCleanup(patch.stop)
        patch = mock.patch.object(us.StreamReader, '_text', lambda self, key, *a: f'{key}|' + '|'.join(map(str, a)))
        patch.start()
        self.addCleanup(patch.stop)

    def ended(self, ch, uid, call, last=LAST, dropped=0, gen=1):
        self.st.index.append({'ch_id': ch, 'uid': uid, 'gen': gen, 'call': call, 'last': last, 'dropped': dropped})

    def rounds(self, n=10):
        out = {}
        for _ in range(n):
            self.world.settle()
            for ch, entries in self.reader.qso_entries().items():
                out.setdefault(ch, []).extend(entries)
        return out


def _texts(entries):
    return [e.get('text') if e['dir'] == 'SYS' else e['raw'] for e in entries]


class TestHistory(_Base):
    def test_ended_channel_read_from_zero_with_its_line(self):
        self.st.rings[4] = [_e(4, 'u1', n) for n in (1, 2, 3)]
        self.ended(4, 'u1', 'MD2ABC')
        got = self.rounds()
        stamp = time.strftime('%H:%M', time.localtime(LAST))
        self.assertEqual(_texts(got[4]), ['0401', '0402', '0403', f'qso_hist_sep|{stamp}|MD2ABC'])
        self.assertEqual(got[4][-1]['time'], LAST)                  # the line keeps the time of the end
        self.assertEqual(got[4][-1]['uid'], 'u1')                   # of that connection (G2 clear rule)
        self.assertIn((4, 0), self.st.asked)
        self.assertEqual(self.world.waited, [])
        self.assertEqual(self.st.index_asked, 1)

    def test_first_reads_wait_for_the_index(self):
        self.st.rings[1] = [_e(1, 'u9', 1)]
        self.assertEqual(self.reader.qso_entries(), {})
        self.assertEqual(self.world.sent, [us.HIST])               # no QSO read before the index came
        self.assertEqual(self.reader.history_progress(), (0, 0))
        got = self.rounds()
        self.assertEqual(_texts(got[1]), ['0101'])                  # nothing ended: as before

    def test_line_after_the_ended_connection_before_the_new_one(self):
        self.st.rings[2] = [_e(2, 'old', 1), _e(2, 'old', 2), _e(2, 'new', 3, gen=2), _e(2, 'new', 4, gen=2)]
        self.ended(2, 'old', 'MD3ABC')
        got = self.rounds()
        self.assertEqual([t.split('|')[0] for t in _texts(got[2])], ['0201', '0202', 'qso_hist_sep', '0203', '0204'])

    def test_a_page_set_comes_out_whole(self):
        self.st.rings[3] = [_e(3, 'u1', n) for n in range(1, 8)]     # 4 pages of 2
        self.ended(3, 'u1', 'MD4ABC')
        handed = []
        for _ in range(10):
            self.world.settle()
            got = self.reader.qso_entries()
            if 3 in got:
                handed.append(len(got[3]))
        self.assertEqual(handed, [8])                               # 7 entries and the line, in one hand-out

    def test_live_entries_while_loading_come_once_in_order(self):
        """ KOORDINATION (user): no doubles at the border between fetching and live """
        self.st.rings[3] = [_e(3, 'old', n) for n in range(1, 6)]
        self.ended(3, 'old', 'MD4ABC')
        self.reader.qso_entries()
        self.world.settle()
        self.reader.qso_entries()                                   # the first page is on its way
        self.st.rings[3].append(_e(3, 'new', 6, gen=2))              # a new connection says something meanwhile
        self.col.qso_pending.add(3)                                 # its qso_new
        got = self.rounds()
        self.st.rings[3].append(_e(3, 'new', 7, gen=2))
        self.col.qso_pending.add(3)
        more = self.rounds()
        raws = [e['raw'] for e in got[3] + more.get(3, []) if e['dir'] != 'SYS']
        self.assertEqual(raws, ['0301', '0302', '0303', '0304', '0305', '0306', '0307'])
        texts = [e.get('text', '').split('|')[0] for e in got[3]]
        self.assertEqual(texts.count('qso_hist_sep'), 1)
        sep = texts.index('qso_hist_sep')
        self.assertEqual([e.get('raw') for e in got[3][sep - 1:sep + 2]], ['0305', None, '0306'])

    def test_dropped_line_before_the_first(self):
        self.st.rings[5] = [_e(5, 'u1', n) for n in (1, 2)]
        self.ended(5, 'u1', 'MD5ABC', dropped=312)
        got = self.rounds()
        self.assertEqual(_texts(got[5])[0], 'qso_hist_dropped|312')
        self.assertEqual(len(got[5]), 4)

    def test_newest_history_first(self):
        for ch, last in ((6, LAST - 300), (7, LAST), (8, LAST - 100), (9, LAST - 200)):
            self.st.rings[ch] = [_e(ch, f'u{ch}', 1)]
            self.ended(ch, f'u{ch}', f'MD{ch % 9 + 1}ABC', last=last)
        self.reader.qso_entries()
        self.world.settle()
        self.reader.qso_entries()                                   # the index came: the first START_PER_ROUND
        self.world.settle()
        self.assertEqual([ch for ch, _s in self.st.asked][:us.START_PER_ROUND], [7, 8, 9])

    def test_progress_counts_channels_then_goes(self):
        for ch in (2, 3, 4, 5):
            self.st.rings[ch] = [_e(ch, 'u', 1)]
            self.ended(ch, 'u', 'MD6ABC', last=LAST - ch)
        self.reader.qso_entries()
        self.world.settle()
        self.reader.qso_entries()
        self.assertEqual(self.reader.history_progress(), (0, 4))
        self.world.settle()
        self.reader.qso_entries()
        self.assertEqual(self.reader.history_progress(), (3, 4))    # START_PER_ROUND came
        self.rounds(4)
        self.assertIsNone(self.reader.history_progress())

    def test_resume_does_not_ask_again(self):
        self.ended(2, 'u1', 'MD7ABC')
        self.st.rings[2] = [_e(2, 'u1', 1)]
        self.rounds()
        self.col.streams_lost = True
        self.rounds()
        self.assertEqual(self.st.index_asked, 1)

    def test_refused_no_history_as_before(self):
        self.st.refuse = True                                       # an operator over the network
        self.ended(4, 'u1', 'MD2ABC')
        self.st.rings[4] = [_e(4, 'u1', 1)]
        self.st.rings[1] = [_e(1, 'u2', 1)]
        got = self.rounds()
        self.assertEqual(sorted(got), [1])                          # channel 1 as before, the ended one not asked
        self.assertIsNone(self.reader.history_progress())

    def test_bad_items_are_skipped(self):
        self.st.index = [{'uid': 'x'}, {'ch_id': 'zwei', 'uid': 'y'}, {'ch_id': 0, 'uid': 'z'},
                         {'ch_id': 3, 'uid': ''}, None]
        self.ended(4, 'u1', 'MD2ABC')
        self.st.rings[4] = [_e(4, 'u1', 1)]
        got = self.rounds()
        self.assertEqual(sorted(got), [1, 4] if 1 in got else [4])
        self.assertEqual(sorted(self.reader._hist), [4])


class TestWithoutTheQuery(_Base):
    with_index = False                                              # a core before A12: 'unknown query'

    def test_as_before(self):
        self.st.rings[1] = [_e(1, 'u1', 1), _e(1, 'u1', 2)]
        got = self.rounds()
        self.assertEqual(_texts(got[1]), ['0101', '0102'])
        self.assertIsNone(self.reader.history_progress())
        self.assertEqual(self.world.waited, [])


class TestSync(unittest.TestCase):
    """ no collector (stand-ins, the old client): the index and the reads at once """

    def test_sync_reads_with_the_line(self):
        st = _Streams()
        st.rings[2] = [_e(2, 'u1', 1)]
        st.index = [{'ch_id': 2, 'uid': 'u1', 'gen': 1, 'call': 'MD8ABC', 'last': LAST, 'dropped': 0}]

        def why(_gui, name, **args):
            if name == us.HIST:
                return st.history(None), ''
            return st.qso(None, args['ch_id'], args['since']), ''
        gui = SimpleNamespace(channel_index=0)
        reader = us.StreamReader(gui)
        with mock.patch.object(us, 'core_query_why', why), \
                mock.patch.object(us, 'busy_channels', lambda owner: frozenset()), \
                mock.patch.object(us.StreamReader, '_text', lambda self, key, *a: key):
            got = reader.qso_entries()
        self.assertEqual(_texts(got[2]), ['0201', 'qso_hist_sep'])


class TestWithHistory(unittest.TestCase):
    def text(self, key, *args):
        return f'{key}|' + '|'.join(map(str, args))

    def test_two_ended_on_one_channel_each_its_line(self):
        entries = [_e(1, 'a', 1), _e(1, 'a', 2), _e(1, 'b', 3, gen=2), _e(1, 'c', 4, gen=3)]
        ended = [{'uid': 'a', 'gen': 1, 'call': 'MD1AAA', 'last': LAST - 50, 'dropped': 0},
                 {'uid': 'b', 'gen': 2, 'call': 'MD1BBB', 'last': LAST, 'dropped': 0}]
        got = us.with_history(entries, ended, self.text)
        self.assertEqual([e.get('text', e.get('raw')).split('|')[:1] + e.get('text', '|').split('|')[2:]
                          for e in got],
                         [['0101'], ['0102'], ['qso_hist_sep', 'MD1AAA'], ['0103'], ['qso_hist_sep', 'MD1BBB'],
                          ['0104']])

    def test_other_gen_of_the_same_uid_is_not_it(self):
        entries = [_e(1, 'a', 1, gen=1), _e(1, 'a', 2, gen=2)]
        got = us.with_history(entries, [{'uid': 'a', 'gen': 1, 'call': 'MD1AAA', 'last': LAST, 'dropped': 0}],
                              self.text)
        self.assertEqual([e['dir'] for e in got], ['RX', 'SYS', 'RX'])

    def test_nothing_left_of_it_no_line(self):
        entries = [_e(1, 'b', 1)]
        got = us.with_history(entries, [{'uid': 'a', 'gen': 1, 'call': 'MD1AAA', 'last': LAST, 'dropped': 0}],
                              self.text)
        self.assertEqual(got, entries)
        self.assertEqual(us.with_history([], [{'uid': 'a', 'gen': 1, 'call': '', 'last': 0, 'dropped': 5}],
                                         self.text), [])


class TestColours(unittest.TestCase):
    """ KOORDINATION (user, screenshot 2.127.101): a fetched entry of an ended connection is drawn in the colours
    of the live one - its own call (tag TX-/RX-<call>) and encoding from the entry or the history index, not NOCALL
    and UTF-8 because the snapshots forgot the connection """

    def test_index_gives_the_station_to_its_entries(self):
        entries = [_e(1, 'a', 1), dict(_e(1, 'a', 2), my_call='MD9XYZ-2'), _e(1, 'b', 3, gen=2)]
        ended = [{'uid': 'a', 'gen': 1, 'call': 'MD1AAA', 'last': LAST, 'dropped': 0, 'my_call': 'MD5OWN-1',
                  'enc': 'CP437'}]
        first = entries[0]
        got = us.with_history(list(entries), ended, lambda key, *a: key)
        self.assertEqual((got[0]['my_call'], got[0]['enc']), ('MD5OWN-1', 'CP437'))
        self.assertEqual(got[1]['my_call'], 'MD9XYZ-2')                  # the entry's own field wins
        self.assertNotIn('my_call', got[3])                               # another connection: untouched
        self.assertNotIn('my_call', first)                                # the core's dicts are not changed

    def test_index_fields_are_read(self):
        reader = us.StreamReader(SimpleNamespace(channel_index=0))
        reader._history_came(True, '', [{'ch_id': 2, 'uid': 'a', 'gen': 1, 'call': 'MD1AAA', 'last': LAST,
                                         'dropped': 0, 'my_call': 'MD5OWN', 'enc': ''}])
        self.assertEqual((reader._hist[2][0]['my_call'], reader._hist[2][0]['enc']), ('MD5OWN', ''))

    def test_window_takes_the_station_of_the_entry(self):
        from gui.guiMain.frames.guiMain_QsoFrame import ConnView, QsoFrame
        views = {}
        spooled = []
        fake = SimpleNamespace(_new_conn_clears=lambda ch, uid: None,
                               conn_view=lambda ch, uid: views.setdefault(uid, ConnView(ch, uid)),
                               _spool_one=lambda view, ch, data, stamp: spooled.append(
                                   (view.my_call_str, view.my_call,
                                    getattr(view.user_db_ent, 'Encoding', None), data[0])))
        QsoFrame.spool_entries(fake, 4, [dict(_e(4, 'a', 1), my_call='MD5OWN-1', enc='CP437'),
                                         {'dir': 'TX', 'uid': 'b', 'raw': '41'}])
        self.assertEqual(spooled, [('MD5OWN-1', 'MD5OWN', 'CP437', 'RX'), ('', '', None, 'TX')])

    def test_utf8_empty_encoding(self):
        from gui.guiMain.frames.guiMain_QsoFrame import ConnView
        view = ConnView(1, 'a')
        view.fill_entry({'enc': 'CP437'})
        view.fill_entry({'enc': ''})
        self.assertIsNone(view.user_db_ent)
        view.fill_entry({'my_call': 5, 'enc': None})                      # not text: left as it was
        self.assertEqual(view.my_call_str, '')


class TestStartsEmpty(unittest.TestCase):
    """ KOORDINATION (user decision, A12): the GUI starts empty and takes the QSO from the core, local or remote;
    its own copy (gui_channel_vars output_win) is emptied once when the index came and not kept any more """

    def test_index_empties_once_refusal_keeps(self):
        calls = []
        gui = SimpleNamespace(channel_index=0, qso_from_core=lambda: calls.append(1))
        reader = us.StreamReader(gui)
        reader._history_came(False, "unknown query 'qso.history_index'", None)
        self.assertEqual((calls, reader.from_core), ([], False))         # a core before A12: as before
        reader = us.StreamReader(gui)
        reader._history_came(True, '', [])
        self.assertEqual((calls, reader.from_core), ([1], True))          # also with nothing ended

    def test_window_empties_every_channel(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        cleared = []
        fake = SimpleNamespace(_gui_root=SimpleNamespace(channel_vars={0: 'mon', 1: 'a', 7: 'b'}),
                               clear_channel_qso=cleared.append)
        QsoFrame.qso_from_core(fake)
        self.assertEqual(cleared, [1, 7])

    def test_saved_without_own_copy(self):
        import inspect
        from gui.guiMain import guiMain_ChVars
        src = inspect.getsource(guiMain_ChVars.ChannelVars.save_Channel_Vars) \
            if hasattr(guiMain_ChVars, 'ChannelVars') else inspect.getsource(guiMain_ChVars)
        self.assertIn("'from_core', False)", src)
        self.assertIn("ch_vars[ch_id]['output_win'], ch_vars[ch_id]['output_win_tags'] = '', {}", src)


class TestSysLineTime(unittest.TestCase):
    """ a SYS line fetched later shows the time the core gave it, not the time it was loaded """

    def test_background_channel_gets_the_entry_time(self):
        from gui.guiMain.frames.guiMain_QsoFrame import QsoFrame
        import fnc.date_fmt as date_fmt
        ch_var = SimpleNamespace(output_win='', new_tags=[], new_data_tr=False, rx_beep_tr=False)
        gui_root = SimpleNamespace(channel_index=0, get_ch_var=lambda ch_index=None: ch_var,
                                   ch_status_update=lambda: None)
        fake = SimpleNamespace(_gui_root=gui_root)
        QsoFrame.sysMsg_to_qso_task(fake, ('*** Disconnected', 3, LAST))
        self.assertIn(f'<{date_fmt.de_str(LAST)}>', ch_var.output_win)
        ch_var.output_win = ''
        QsoFrame.sysMsg_to_qso_task(fake, ('*** Connected', 3))              # live, the old two-tuple: now
        self.assertNotIn(f'<{date_fmt.de_str(LAST)}>', ch_var.output_win)
        self.assertIn('*** Connected', ch_var.output_win)


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_the_fields(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        for key, n in (('qso_hist_sep', 2), ('qso_hist_dropped', 1), ('qso_hist_load', 2),
                       ('qso_hist_load_tip', 2)):
            row = STR_TABLE_GUI_R83[key]
            self.assertEqual(len(row), 11, key)
            for text in row:
                self.assertEqual(text.count('{}'), n, (key, text))



class TestStatusBar(unittest.TestCase):
    """ 'History n/m' in the lower status bar while the reader loads, gone after; the bar stays inside its room
    (R65 F3: the tail goes to a second line), in every language and the fit themes """

    def setUp(self):
        import tkinter as tk
        try:
            self.root = tk.Tk()
        except tk.TclError:
            self.skipTest('Tk not available')
        self.addCleanup(self.root.destroy)

    def bar(self, room, theme, progress):
        from tkinter import ttk
        from gui.guiMain.frames import guiMain_ConnStatusFrame as M
        from tests.test_gui_main_status_bars import _Gui
        style = ttk.Style(self.root)
        __import__('fit_themes').ready(style)
        style.theme_use(theme)
        holder = ttk.Frame(self.root, width=room, height=60)
        holder.pack_propagate(False)
        holder.pack(anchor='w')
        gui = _Gui(self.root)
        gui.ui_streams = SimpleNamespace(history_progress=lambda: progress[0])
        bar = M.ConnStatusBar(gui, holder)
        bar.pack(fill='x')
        with mock.patch.object(M, 'core_query', return_value=None):
            bar.update_station_info()
        bar._stat_info_timer_var.set('00:00:00')
        self.root.update()
        bar.apply_size()
        self.root.update()
        return bar

    def test_shown_while_loading_then_gone_every_language(self):
        from cfg.string_tab_gui_r83 import STR_TABLE_GUI_R83
        from gui.gui_classes import guiCL_fit
        from tkinter import ttk
        progress = [(3, 12)]
        worst = None
        themes = __import__('fit_themes').ready(ttk.Style(self.root))     # all 6 (fit rule), awthemes included
        for theme in themes:
            for lang in range(11):
                tr = (lambda key, lang=lang: STR_TABLE_GUI_R83[key][lang])
                for room in (280, 536):
                    bar = self.bar(room, theme, progress)
                    progress[0] = (3, 12)
                    bar.update_history(tr)
                    self.root.update()
                    self.assertTrue(bar.hist_label.winfo_ismapped(), (theme, lang, room))
                    self.assertIn('3/12', bar.hist_label.cget('text') or bar._hist_var.get())
                    rest = bar.winfo_rootx() + bar.winfo_width() - (bar._tail.winfo_rootx() + bar._tail.winfo_width())
                    self.assertGreaterEqual(rest, -guiCL_fit.TOLERANCE, (theme, lang, room))
                    worst = rest if worst is None else min(worst, rest)
                    self.assertIn('12', bar._hist_full)
                    progress[0] = None
                    bar.update_history(tr)
                    self.root.update()
                    self.assertFalse(bar.hist_label.winfo_ismapped(), (theme, lang, room))
                    bar.master.destroy()
        print(f'FIT-REST status bar history label (A12): tightest rest {worst} px')

    def test_wired_into_the_one_second_update(self):
        import inspect
        from gui.guiMain.frames import guiMain_ConnStatusFrame as M
        self.assertIn('self.update_history(', inspect.getsource(M.ConnStatusBar.update_next))


if __name__ == '__main__':
    unittest.main()
