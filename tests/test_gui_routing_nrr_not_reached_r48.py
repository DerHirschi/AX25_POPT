import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""NETROM-108 (R48, NETROM>GUI-2-11): NRR status 'not_reached' (our own request came back over a loop, the
destination was never reached) has its own colour and text in the route trace tab, the hop where it turned is
marked."""
import os
import re
import time
import tkinter as tk
import unittest
from unittest import mock

from cfg.string_tab_routing import STR_TABLE_ROUTING as T
from gui.routing import tab_trace
from gui.routing.common import palette
from tests.display_ok import display_ok

KEYS = ('rt_nrr_not_reached', 'rt_nrr_not_reached_at', 'rt_nrr_not_reached_line', 'rt_nrr_turn', 'rt_nrr_missing_tip')
LANG = 'gui.routing.tab_trace.POPT_CFG.get_guiCFG_language'


def _result(status='not_reached', turn=True, seq=7):
    hops = [dict(call='MD1XYZ', echo=False, missing=False, reason=''),
            dict(call='MD2ABC', echo=False, missing=False, reason=''),
            dict(call='MD3ABC', echo=False, missing=False, reason=''),
            dict(call='MD1XYZ', echo=False, missing=False, reason='')]
    if turn:
        hops[2]['turn'] = True
    return dict(seq=seq, finished=time.time(), dest='MD9XYZ', via='MD2ABC', forced=True, status=status, rtt=0.42,
                requester='GUI', hops=hops,
                text='Route (DG): MD1XYZ MD2ABC MD3ABC MD1XYZ - MD9XYZ not reached, turned at MD3ABC (loop)')


class TestTexts(unittest.TestCase):
    def test_eleven_languages_with_placeholders(self):
        for key in KEYS:
            self.assertEqual(len(T[key]), 11, key)
            for text in T[key]:
                self.assertTrue(text.strip(), key)
                self.assertEqual(set(re.findall(r'{(\w+)}', text)), set(re.findall(r'{(\w+)}', T[key][0])), key)
        self.assertEqual(set(re.findall(r'{(\w+)}', T['rt_nrr_not_reached_at'][0])), {'dest', 'hop'})

    def test_model(self):
        self.assertEqual(tab_trace.status_tag('ok'), 'up')
        self.assertEqual(tab_trace.status_tag('not_reached'), 'wait')
        for status in ('no_route', 'loop', 'timeout'):
            self.assertEqual(tab_trace.status_tag(status), 'down')
        self.assertEqual(tab_trace.turn_hop(_result()['hops']), 'MD3ABC')
        self.assertEqual(tab_trace.turn_hop(_result(turn=False)['hops']), '')
        self.assertEqual(tab_trace.turn_hop(['MD1XYZ', 'MD2ABC*']), '')          # old string hops


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestTraceTab(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as e:
            self.skipTest(f'no display: {e}')
        self.root.geometry('1100x600')

    def tearDown(self):
        self.root.destroy()

    def tab(self, *results, lang=0):
        with mock.patch(LANG, return_value=lang):
            tab = tab_trace.TraceTab(self.root, mock.MagicMock())
            tab.pack(fill='both', expand=True)
            tab.update_snapshot(dict(nodes=[], nrr=list(results)))
            self.root.update()
            tab._draw_selected()
        return tab

    def texts(self, tab):
        c = tab._canvas
        return {c.itemcget(i, 'text'): c.itemcget(i, 'fill') for i in c.find_all() if c.type(i) == 'text'}

    def test_row_colour_and_status_text(self):
        tab = self.tab(_result(seq=1, status='ok'), _result(seq=2, status='loop'), _result(seq=7))
        tree = tab.results.tree
        self.assertEqual(tree.item('7', 'tags'), ('wait',))
        self.assertEqual(tree.item('7', 'values')[3], 'nicht erreicht')
        self.assertEqual(tree.item('1', 'tags'), ('up',))
        self.assertEqual(tree.item('2', 'tags'), ('down',))
        self.assertEqual(tree.item('2', 'values')[3], 'loop')

    def test_path_marks_turn_hop_and_own_line(self):
        for lang, line, turn in ((0, 'Schleife – Ziel MD9XYZ nicht erreicht (kehrt um bei MD3ABC)', '↺ kehrt um'),
                                 (1, 'Loop – destination MD9XYZ not reached (turns back at MD3ABC)', '↺ turns back')):
            tab = self.tab(_result(), lang=lang)
            wait = palette(tab)['wait']
            texts = self.texts(tab)
            self.assertEqual(texts.get(line), wait, texts)
            self.assertEqual(texts.get(turn), wait, texts)
            boxes = [i for i in tab._canvas.find_all() if tab._canvas.type(i) == 'rectangle']
            self.assertEqual([tab._canvas.itemcget(b, 'outline') for b in boxes].count(wait), 1)
            tab.destroy()

    def test_without_turn_hop(self):
        tab = self.tab(_result(turn=False))
        self.assertIn('Schleife – Ziel MD9XYZ nicht erreicht', self.texts(tab))

    def test_ok_has_no_loop_line(self):
        tab = self.tab(_result(status='ok', turn=False))
        self.assertFalse([t for t in self.texts(tab) if 'Schleife' in t])

    def test_missing_hop_has_a_tooltip(self):
        """ NETROM-109: '?' (hop missing=True, TTL gap) explains itself; other boxes have no tip """
        res = _result(status='ok', turn=False)
        res['hops'].insert(2, dict(call='?', echo=False, missing=True, reason=''))
        tab = self.tab(res)
        c = tab._canvas
        missing = c.find_withtag(tab_trace.MISSING_TAG)
        self.assertEqual(len(missing), 2)                               # box and '?'
        x1, y1, x2, y2 = c.bbox(missing[0])
        tags = tab.path_tip.tags_at((x1 + x2) // 2, (y1 + y2) // 2 + 8)  # inside the box, beside the text
        with mock.patch(LANG, return_value=0):
            self.assertIn('Node ohne NRR-Eintrag', tab.path_tip_text(tags))
        boxes = [i for i in c.find_all() if c.type(i) == 'rectangle' and i not in missing]
        x1, y1, x2, y2 = c.bbox(boxes[0])
        self.assertEqual(tab.path_tip_text(tab.path_tip.tags_at((x1 + x2) // 2, (y1 + y2) // 2)), '')
        self.assertEqual(tab.path_tip_text(()), '')

    def test_line_fits_the_canvas(self):
        """ the longest language at the canvas height (130 px): the extra line stays inside """
        for lang in range(11):
            tab = self.tab(_result(), lang=lang)
            c = tab._canvas
            for i in c.find_all():
                self.assertLessEqual(c.bbox(i)[3], int(c.cget('height')), (lang, c.type(i)))
            tab.destroy()


if __name__ == '__main__':
    unittest.main()
