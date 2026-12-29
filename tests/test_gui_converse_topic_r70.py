import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
""" Converse window, channel topics (Nutzer 27.12., KOORDINATION>GUI-2-84): Netz > Converse shows the topic text
of a channel - a column "Topic" in the channel table (cut to TOPIC_SHORT, the whole text as the cell's tooltip)
and the whole text wrapped on the channel page; "set by / at" stays (own column, own figure). The text comes
from DEV-Core in win_state (channels[].topic, R70 91c5050b8) - the window tests read the real one; a core
without it shows '-' as before, an operator sees no text of a secret or private channel (redact). Text of other hosts: control characters and
line breaks become spaces, at most TOPIC_MAX characters. Fit: 1280x720 and 1536x810, also 10 % wider fonts,
every GUI language, a topic of TOPIC_MAX characters. Callsigns invented (MD<n>xxx). """
import os
import unittest

from converse import converse_ui_port as CP
from gui.converse_win import model
from log_assert import assert_no_logs
from tests import test_converse_window_b as wb
from tests.display_ok import display_ok

LONG = ('Rundspruch heute 20:00 auf 438.775 MHz, danach QSO-Runde; Logbuch bitte an MD2BBB senden. ' * 8)


def tr(key):
    return wb.tr(key)


def channel(**kw):
    row = {'number': 5, 'flags': '', 'members': 2, 'topic_set': True, 'topic_by': 'MD1AAA',
           'topic_time': 1766800000.0, 'topic': 'QSO-Runde'}
    row.update(kw)
    return row


def data(*channels):
    return {'snapshot': {'channels': list(channels)}, 'status': {}}


class TestTopicModel(unittest.TestCase):
    def test_column_with_text_and_set_by_stays(self):
        rows = model.channel_rows(data(channel()))
        self.assertEqual(rows[0][:4], ('5', '-', '2', 'QSO-Runde'))
        self.assertTrue(rows[0][4].startswith('MD1AAA '))
        self.assertEqual(model.channel_topic(data(channel()), 5), 'QSO-Runde')
        detail = dict(model.channel_detail(data(channel()), 5, tr))
        self.assertTrue(detail[tr('cw_col_topic_by')].startswith('MD1AAA '))

    def test_long_topic_cut_in_the_table_whole_on_the_page(self):
        rows = model.channel_rows(data(channel(topic=LONG)))
        self.assertEqual(len(rows[0][3]), model.TOPIC_SHORT)
        self.assertTrue(rows[0][3].endswith('…'))
        whole = model.channel_topic(data(channel(topic=LONG)), 5)
        self.assertEqual(len(whole), model.TOPIC_MAX)               # LONG is longer: at most TOPIC_MAX
        self.assertTrue(LONG.startswith(whole.rstrip()))

    def test_text_of_other_hosts_is_one_printable_line(self):
        text = model.channel_topic(data(channel(topic='Treff\r\nheute\t20 Uhr\x07\x1b[31m rot')), 5)
        self.assertEqual(text, 'Treff heute 20 Uhr [31m rot')
        self.assertTrue(text.isprintable())

    def test_counter_check_core_without_topic_as_before(self):
        row = channel()
        del row['topic']                                            # a core before DEV-Core's change
        rows = model.channel_rows(data(row))
        self.assertEqual(rows[0][3], '-')
        self.assertTrue(rows[0][4].startswith('MD1AAA '))           # set by / at as before
        self.assertEqual(model.channel_topic(data(row), 5), '')
        unset = model.channel_rows(data(channel(topic_set=False, topic='', topic_by='')))
        self.assertEqual(unset[0][3:], ('-', '-'))
        self.assertEqual(model.channel_topic(None, 5), '')
        self.assertEqual(model.channel_topic(data(channel()), 9), '')
        self.assertEqual(model.channel_topic(data(channel(topic=None)), 5), '')


class TestTopicWindow(wb.TestWindowB):
    # only the tests of this class, not those of TestWindowB again
    test_navigation_and_channel_actions = None
    test_rights_and_protection = None
    test_trace_hides_user_texts_and_saves_hidden = None

    def topic(self, text):
        with self.A.lc.engine._lock:
            self.A.lc.engine._channels[5].set_topic(text, 'MD1AAA', 1766800000.0)

    def chan_row(self, win):
        tree = win._chans.tree
        return next(i for i in tree.get_children() if tree.item(i, 'values')[0] == '5')

    def test_table_tooltip_and_channel_page(self):
        self.connect()
        self.users()
        self.topic(LONG)
        with assert_no_logs(self, 'PoPT', 'WARNING'):
            win = self.open()
            win._refresh()
            self.tk_root.update()
        row = self.chan_row(win)
        values = win._chans.tree.item(row, 'values')
        self.assertEqual(len(values[3]), model.TOPIC_SHORT)
        self.assertTrue(str(values[4]).startswith('MD1AAA '))
        self.assertEqual(win._chan_topic_tip(row, 'cw_col_topic'), model.channel_topic(win._data, 5))
        self.assertEqual(win._chan_topic_tip(row, 'cw_col_flags'), '')
        win._goto('chan:5')
        self.tk_root.update()
        self.assertEqual(win._chan_topic.cget('text'), f"{tr('cw_col_topic')}: {model.channel_topic(win._data, 5)}")
        self.assertTrue(LONG.startswith(model.channel_topic(win._data, 5)[:100]))     # the core's own text

    def test_real_win_state_carries_the_topic_operator_not_of_a_secret_channel(self):
        self.connect()
        self.users()
        self.topic('QSO-Runde')
        pic = CP.collect(self.A.lc)
        self.assertEqual(model.channel_topic(pic, 5), 'QSO-Runde')
        with self.A.lc.engine._lock:
            self.A.lc.engine._channels[5].flags = set(self.A.lc.engine._channels[5].flags) | {'s'}
        seen = CP.redact(CP.collect(self.A.lc))                      # operator: a secret channel
        row = model.channel_rows(seen)
        five = next(r for r in row if r[0] == '5')
        self.assertEqual(five[3], '-')
        self.assertTrue(five[4].startswith('MD1AAA '))              # set by / at stays
        self.assertEqual(model.channel_topic(seen, 5), '')

    def test_counter_check_short_topic_no_tip_no_topic_no_line(self):
        self.connect()
        self.users()
        self.topic('QSO-Runde')
        win = self.open()
        win._refresh()
        self.tk_root.update()
        row = self.chan_row(win)
        self.assertEqual(win._chans.tree.item(row, 'values')[3], 'QSO-Runde')
        self.assertEqual(win._chan_topic_tip(row, 'cw_col_topic'), '')     # not cut: the cell shows it
        self.topic('')
        win._refresh()
        win._goto('chan:5')
        self.tk_root.update()
        self.assertEqual(win._chan_topic.cget('text'), '')


class TestTopicFit(wb.TestFitB):
    """ the fit rule of TestFitB with a topic of TOPIC_MAX characters, at 1280x720 and 1536x810 """
    SIZES = ((1280, 720), (1536, 810))
    test_fits_the_minimum_size = None
    test_protection_fits_much_wider_fonts = None

    def setUp(self):
        if not display_ok():
            raise unittest.SkipTest('no display (use xvfb-run)')
        super().setUp()
        with self.A.lc.engine._lock:
            self.A.lc.engine._channels[5].set_topic(LONG[:model.TOPIC_MAX], 'MD1AAA', 1766800000.0)


if __name__ == '__main__':
    unittest.main()
