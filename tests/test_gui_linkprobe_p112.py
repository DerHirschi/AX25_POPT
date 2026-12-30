import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""PRIO 112 (doc/protokolle/linkprobe_lmin.md, DEV-GUI-2): the quiet link probe in the GUI.

* type L- at every GUI place: link dialog (also the local one), network filter (with the tip), status view,
  topology (measured like L+), the toggle of the local stations L -> L+ -> L- -> L; every type of the core has a
  choice in the dialog
* link list: the probe line in the detail box (state, RTT L2 and data, the other side's status, request sent), the
  error text "data not acknowledged" in the sysop's language; the button "Requests (n)" only while n > 0, asked
  over the window's ask_async on the tasker, opening the window with the requests in front
* window "Quiet link probe" over the real click path (Treeview selection, button.invoke()), the facade replaced at
  ui_access level: accept -> second step with the counter link (tick off by default, MESSTIME shown; routing.link_put
  typ L- only when ticked; over the network and with an existing link the tick stays off and the reason is shown),
  reject, block (asked first), unblock, known_add / known_del, status_set; the core's refusal in the status line
* texts in 11 languages, the help page in 11 languages, the window and the link list fit (also 10 % wider fonts)
* 3.5 "measure only after reception" (L+ / L-, core 8a241d98e): link dialog tick (off by default, the choice
  preset 'ui', 'any', time-out 10..1440 min) -> rx_gate / rx_timeout_min, only for L+ / L-; link list "last
  heard" and "waiting for reception", the error "nothing heard" in the sysop's language
Calls MD<n>xxx only. The window tests need a display."""
import os
import time
import tkinter as tk
import tkinter.font as tkfont
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.constant import LANG_IND
from cfg.popt_config import POPT_CFG
from fnc.str_fnc import get_strTab
from gui.routing import linkprobe_model as lm
from tests.display_ok import display_ok

EN = 1
LANG = (POPT_CFG, 'get_guiCFG_language')


def tr_en(key):
    return get_strTab(key, EN)


def probe_peer(**kw):
    peer = dict(call='MD2XYZ', port_id=1, typ='L-', soll_typ='L-', probe_state='ok', last_rtt=12, last_rtt_data=30,
                probe_info={'sw': 'PoPT/2.127.92', 'up': 17, 'ports': [2, 3], 'rx': 412, 'rej': 3,
                            't': time.time() - 300},
                probe_req_sent=0.0)
    peer.update(kw)
    return peer


# ---------------------------------------------------------------------------------------------- Tk-free
class TestModel(unittest.TestCase):

    def test_detail_line_of_an_l_minus_link(self):
        line = lm.detail_line(probe_peer(), tr_en)
        self.assertIn('data probe confirmed', line)
        self.assertIn('RTT L2 120 ms, data 300 ms', line)
        self.assertIn('sw=PoPT/2.127.92 up=17 h ports=2/3 rx=412 rej=3 (5 min ago)', line)
        self.assertTrue(line.endswith('Request sent: -'), line)

    def test_detail_line_states_and_request(self):
        for state, text in (('', 'not measured yet'), ('text', 'C text instead of the probe'),
                            ('requested', 'request sent'), ('noack', 'data not acknowledged'),
                            ('foreign', 'foreign station')):
            self.assertIn(text, lm.detail_line(probe_peer(probe_state=state), tr_en), state)
        line = lm.detail_line(probe_peer(probe_info={}, last_rtt_data=0, probe_req_sent=time.time() - 7200), tr_en)
        self.assertIn('data - ms', line)
        self.assertIn('Other side: -', line)
        self.assertIn('Request sent: 2 h ago', line)

    def test_no_line_for_other_types(self):
        for typ in ('L', 'L+', 'N+', 'N', 'N-', 'I', 'F'):
            self.assertEqual(lm.detail_line(probe_peer(typ=typ, soll_typ=typ), tr_en), '', typ)

    def test_error_text(self):
        self.assertEqual(lm.error_text('data not acknowledged', lambda k: get_strTab(k, 0)), 'Daten nicht bestätigt')
        self.assertEqual(lm.error_text('no answer', tr_en), 'no answer')
        self.assertEqual(lm.error_text(None, tr_en), '')

    def test_counter_link_goes_to_the_node_call(self):
        link = lm.counter_link({'call': 'MD2XYZ-15', 'port_id': 1, 'digis': ['MD3DIG'], 'mess': 180})
        self.assertEqual((link['call'], link['port_id'], link['digis'], link['typ']), ('MD2XYZ', 1, ['MD3DIG'], 'L-'))
        from core.routing.routing_ui_port import LINK_KEYS
        self.assertEqual(set(link) - set(LINK_KEYS), set())         # routing.link_put takes it as it is

    def test_existing_link(self):
        req = {'call': 'MD2XYZ-15', 'port_id': 1}
        self.assertIsNone(lm.existing_link([{'call': 'MD2XYZ', 'port_id': 2}, {'call': 'MD2XYZ-3', 'port_id': 1}],
                                           req))
        self.assertEqual(lm.existing_link([{'call': 'MD2XYZ', 'port_id': 1, 'typ': 'N+'}], req)['typ'], 'N+')

    def test_call_ok(self):
        for good in ('MD2XYZ', 'MD2XYZ-1', 'MD2XYZ-15', 'MD3A'):
            self.assertTrue(lm.call_ok(good), good)
        for bad in ('', 'md2xyz', 'MD2XYZ-0', 'MD2XYZ-16', 'MD2XYZ-01', ' MD2XYZ', 'MDXYZ', 'MD2XYZABC', 'MD2-XY-1'):
            self.assertFalse(lm.call_ok(bad), bad)

    def test_rows(self):
        self.assertEqual(lm.request_values({'call': 'MD2XYZ-15', 'port_id': 1, 'digis': [], 't': 0, 'mess': 0}),
                         ('MD2XYZ-15', 1, '-', '', '-'))
        self.assertEqual(lm.request_values({'call': 'MD2XYZ-15', 'port_id': 1, 'digis': ['MD3DIG'], 'mess': 180})[2:],
                         ('MD3DIG', '', '180 s'))
        self.assertEqual(lm.blocked_values({'call': 'MD4BAD'}), ('MD4BAD', ''))


class TestTypeLMinus(unittest.TestCase):

    def test_every_gui_place(self):
        from core.routing.config import LINK_TYPES, LOCAL_LINK_TYPES
        from gui.routing.link_dialog import TYPE_CHOICES
        from gui.routing.status_view import TYPE_SHORT
        from gui.routing.tab_network import TYPES
        from gui.routing.topology import link_measured
        self.assertEqual({t for t, _k in TYPE_CHOICES}, set(LINK_TYPES))     # every type of the core offered
        self.assertIn(('L-', 'rt_type_Lminus'), TYPE_CHOICES)
        self.assertIn('L-', LOCAL_LINK_TYPES)                               # the local dialog offers it too
        self.assertIn('L-', TYPES)
        self.assertEqual(TYPE_SHORT['L-'], 'L-')
        self.assertTrue(link_measured({'typ': 'L-', 'last_rtt': 5}))
        self.assertFalse(link_measured({'typ': 'L-', 'last_rtt': 0}))
        self.assertTrue(link_measured({'typ': 'L+', 'last_rtt': 5}))
        self.assertFalse(link_measured({'typ': 'L', 'last_rtt': 5}))

    def test_local_toggle_cycles_through_l_minus(self):
        from gui.routing.tab_config import LOCAL_TYP_NEXT
        typ, seen = 'L', []
        for _ in range(3):
            typ = LOCAL_TYP_NEXT[typ]
            seen.append(typ)
        self.assertEqual(seen, ['L+', 'L-', 'L'])
        for lang in range(len(LANG_IND)):
            self.assertIn('L-', get_strTab('rt_btn_type_toggle', lang), lang)
            self.assertIn('L/L+/L-', get_strTab('rt_cfg_ext_local', lang), lang)

    def test_texts_in_eleven_languages(self):
        from cfg.string_tab_linkprobe import STR_TABLE_LINKPROBE
        for key, texts in STR_TABLE_LINKPROBE.items():
            self.assertEqual(len(texts), len(LANG_IND), key)
            for lang, text in enumerate(texts):
                self.assertTrue(text.strip(), (key, lang))
                self.assertEqual(get_strTab(key, lang, warning=False), text, (key, lang))
                if key == 'rt_type_Lminus':
                    self.assertTrue(text.startswith('L- – '), lang)
            fields = {f for f in ('{n}', '{max}', '{call}', '{port}', '{days}', '{node}', '{typ}', '{state}', '{age}',
                                  '{mess}', '{his}', '{digis}', '{rtt}', '{data}', '{info}', '{req}', '{}')
                      if f in texts[1]}
            for lang, text in enumerate(texts):
                for field in fields:
                    self.assertIn(field, text, (key, lang, field))
        self.assertIn('leise Messung mit Datenprobe', get_strTab('rt_type_Lminus', 0))
        self.assertIn('L- = leise Messung mit Datenprobe', get_strTab('lp_tip_types', 0))

    def test_help_page_in_eleven_languages(self):
        from cli.cli_help.help_store import HELP_STORE
        from gui.routing.linkprobe_win import HELP_TOPIC, _help_text
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'data', 'help')
        langs = sorted(d for d in os.listdir(root) if os.path.isdir(os.path.join(root, d)))
        self.assertEqual(len(langs), 11)
        for lang in langs:
            path = os.path.join(root, lang, 'topics', HELP_TOPIC + '.txt')
            with open(path, encoding='utf-8') as fh:
                lines = fh.read().splitlines()
            self.assertTrue(all(len(line) <= 79 for line in lines), lang)
            self.assertTrue(lines[1].startswith('@short '), lang)
            body = '\n'.join(lines)
            for word in ('L-', 'L+', 'MESSTIME', 'SSID', '24', '90', '(UI)'):
                self.assertIn(word, body, (lang, word))
        for lang in range(len(LANG_IND)):
            self.assertIsNotNone(HELP_STORE.get_topic(HELP_TOPIC, lang), lang)
            self.assertIn('L-', _help_text(lang), lang)


# ---------------------------------------------------------------------------------------------- Tk
def _tk():
    if not display_ok():
        raise unittest.SkipTest('needs a display (xvfb-run)')
    try:
        root = tk.Tk()
    except tk.TclError as ex:
        raise unittest.SkipTest(f'no display: {ex}')
    root.withdraw()
    return root


def snap(*peers):
    return {'parts': frozenset({'status', 'peers', 'nodes', 'auto', 'locks', 'stability'}),
            'status': {'enabled': True, 'node_call': 'MD1NOD', 'alias': 'NOD'},
            'peers': list(peers), 'circuits': [], 'nodes': [], 'auto': {'refused': []}}


def full_peer(**kw):
    from core.routing.config import getNew_link_cfg, link_type_id
    from core.routing.routing_db import Peer
    p = Peer(dict(getNew_link_cfg(), call='MD2XYZ', port_id=1, typ=link_type_id('L-'), enabled=True))
    for key, value in kw.items():
        setattr(p, key, value)
    return p.snapshot()


class TestLinkList(unittest.TestCase):

    def setUp(self):
        self.root = _tk()
        self.addCleanup(self.root.destroy)
        from gui.routing.tab_links import LinksTab
        self.asked = []
        self.opened = []
        window = mock.MagicMock(link_addresses=lambda: {})
        window.ask_async = lambda name, done, **a: self.asked.append((name, done)) or len(self.asked)
        window.open_linkprobe = lambda **kw: self.opened.append(kw)
        p = mock.patch.object(*LANG, return_value=EN)
        p.start()
        self.addCleanup(p.stop)
        self.tab = LinksTab(self.root, window)
        self.tab.pack()

    def detail(self) -> str:
        return self.tab._detail.text.get('1.0', 'end')

    def test_probe_line_and_noack_text(self):
        peer = full_peer(probe_state='noack', last_rtt=12, last_rtt_data=0, last_error='data not acknowledged',
                         probe_info={'sw': 'PoPT/2.127.92', 'up': 3, 't': time.time() - 30})
        self.tab.update_snapshot(snap(peer))
        self.tab.select_item('MD2XYZ|1')
        self.tab._show_detail()
        text = self.detail()
        self.assertIn('Quiet probe: data not acknowledged  RTT L2 120 ms, data - ms', text)
        self.assertIn('sw=PoPT/2.127.92 up=3 h', text)
        info = self.tab.table.tree.item('MD2XYZ|1', 'values')[-1]
        self.assertEqual(str(info), 'data not acknowledged')
        with mock.patch.object(*LANG, return_value=0):
            self.tab.update_snapshot(snap(peer))
            self.assertEqual(str(self.tab.table.tree.item('MD2XYZ|1', 'values')[-1]), 'Daten nicht bestätigt')

    def test_no_probe_line_for_l_plus(self):
        from core.routing.config import link_type_id
        from core.routing.routing_db import Peer
        from core.routing.config import getNew_link_cfg
        peer = Peer(dict(getNew_link_cfg(), call='MD2XYZ', port_id=1, typ=link_type_id('L+'), enabled=True)).snapshot()
        self.tab.update_snapshot(snap(peer))
        self.tab.select_item('MD2XYZ|1')
        self.tab._show_detail()
        self.assertNotIn('Quiet probe', self.detail())

    def test_requests_button_only_with_requests(self):
        self.assertEqual(self.tab._req_btn.winfo_manager(), '')
        self.tab.tasker()
        self.assertEqual([n for n, _d in self.asked], ['linkprobe.requests'])
        self.tab.tasker()                               # one on its way: not asked twice
        self.assertEqual(len(self.asked), 1)
        self.asked[0][1](True, '', [{'call': 'MD2XYZ-15'}, {'call': 'MD3ABC-15'}])
        self.assertEqual(self.tab._req_btn.winfo_manager(), 'pack')
        self.assertEqual(self.tab._req_btn.cget('text'), 'Requests (2)')
        self.tab._req_btn.invoke()                      # the click
        self.assertEqual(self.opened, [{'requests': True}])
        self.tab._req_next = 0.0
        self.tab.tasker()
        self.asked[-1][1](True, '', [])
        self.assertEqual(self.tab._req_btn.winfo_manager(), '')

    def test_no_answer_keeps_the_count_and_asks_again(self):
        self.tab.tasker()
        self.asked[0][1](True, '', [{'call': 'MD2XYZ-15'}])
        self.tab._req_next = 0.0
        self.tab.tasker()
        self.asked[-1][1](False, 'timeout', None)       # unknown: the button stays, asked again after the wait
        self.assertEqual(self.tab._req_btn.winfo_manager(), 'pack')
        self.assertTrue(self.tab._req_again.pending)


class Facade:
    """ core_query_async / core_call_result_try of linkprobe_win, answering at once like the core would """

    def __init__(self):
        self.requests = [{'call': 'MD2XYZ-15', 'port_id': 1, 'digis': ['MD3DIG'], 't': time.time() - 60,
                          'mess': 300}]
        self.known = [{'call': 'MD4KNO-14', 'port_id': 2, 'since': time.time() - 86400, 'by': 'local'}]
        self.blocked = [{'call': 'MD5BAD', 'until': time.time() + 86400 * 80}]
        self.settings = {'status_on': True, 'known_max': 100, 'requests_max': 20, 'requests_per_hour': 5,
                         'request_days': 7, 'block_days': 90}
        self.peers = []
        self.calls = []
        self.refuse = {}            # command name -> error text
        self.read_ok = True

    def query(self, _owner, name, done, **args):
        if not self.read_ok:
            done(False, 'timeout', None)
            return 1
        value = {'linkprobe.requests': self.requests, 'linkprobe.known': self.known,
                 'linkprobe.blocked': self.blocked, 'linkprobe.settings': self.settings,
                 'ports': {'1': {'name': 'AXIP'}, '2': {'name': 'KISS'}},
                 'routing.snapshot': {'parts': ['peers'], 'peers': self.peers}}[name]
        done(True, '', value)
        return 1

    def command(self, _owner, name, done, **args):
        self.calls.append((name, args))
        if name in self.refuse:
            done(False, self.refuse[name], None)
            return 7, ''
        result = True
        if name == 'linkprobe.request_accept':
            req = next(r for r in self.requests if (r['call'], r['port_id']) == (args['call'], args['port_id']))
            self.requests.remove(req)
            result = dict(req)
        elif name in ('linkprobe.request_reject', 'linkprobe.request_block'):
            self.requests = [r for r in self.requests if r['call'] != args['call']]
        done(True, '', result)
        return 7, ''


class TestWindow(unittest.TestCase):

    def setUp(self):
        self.root = _tk()
        self.addCleanup(self.root.destroy)
        self.facade = Facade()
        self.remote = False
        for name, new in (('core_query_async', self.facade.query), ('core_call_result_try', self.facade.command),
                          ('remote', lambda _o: self.remote)):
            p = mock.patch(f'gui.routing.linkprobe_win.{name}', new)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(*LANG, return_value=EN)
        p.start()
        self.addCleanup(p.stop)
        self.manager = SimpleNamespace(linkprobe_win=None)
        self.gui = SimpleNamespace(main_win=self.root, toplevel_manager=self.manager)

    def open(self):
        from gui.routing.linkprobe_win import LinkProbeWin
        win = LinkProbeWin(self.gui)
        self.addCleanup(lambda: win.destroy_win() if win.winfo_exists() else None)
        win.update_idletasks()
        return win

    @staticmethod
    def pick(tree, index=0):
        iid = tree.get_children()[index]
        tree.selection_set(iid)
        tree.event_generate('<<TreeviewSelect>>')
        tree.update()

    def state(self, win):
        return win._state.cget('text')

    def test_lists_tabs_and_limits(self):
        win = self.open()
        self.assertIs(self.manager.linkprobe_win, win)
        self.assertEqual(tuple(map(str, win._req_tree.item(win._req_tree.get_children()[0], 'values')[:3])),
                         ('MD2XYZ-15', '1', 'MD3DIG'))
        self.assertEqual(win._book.tab(win._req_page, 'text'), 'Requests (1)')
        self.assertEqual(win._book.tab(win._known_page, 'text'), 'Known measurers (1/100)')
        self.assertEqual(win._book.tab(win._blocked_page, 'text'), 'Blocked (1)')
        self.assertIn('At most 20 open requests, 5 per hour, valid 7 days; block 90 days.', win._limits.cget('text'))
        self.assertEqual(list(win._port_box.cget('values')), ['1 AXIP', '2 KISS'])
        self.assertTrue(win._accept_btn.instate(['disabled']))          # nothing chosen yet
        win.destroy_win()
        self.assertIsNone(self.manager.linkprobe_win)

    def test_accept_then_counter_link_ticked(self):
        win = self.open()
        self.pick(win._req_tree)
        win._accept_btn.invoke()
        self.assertEqual(self.facade.calls[0], ('linkprobe.request_accept', {'call': 'MD2XYZ-15', 'port_id': 1}))
        self.assertEqual(win._counter.winfo_manager(), 'pack')
        text = win._counter_lbl.cget('text')
        self.assertIn('link L- to MD2XYZ, port 1 via MD3DIG, MESSTIME 180 s (other side 300 s)', text)
        self.assertFalse(win._counter_var.get())                        # default off
        self.assertFalse(win._counter_chk.instate(['disabled']))         # local, no link there yet
        win._counter_chk.invoke()
        self.assertTrue(win._counter_var.get())
        win._counter_btn.invoke()
        name, args = self.facade.calls[-1]
        self.assertEqual(name, 'routing.link_put')
        self.assertIsNone(args['orig'])
        self.assertEqual((args['link']['call'], args['link']['typ'], args['link']['port_id'], args['link']['digis']),
                         ('MD2XYZ', 'L-', 1, ['MD3DIG']))
        self.assertEqual(self.state(win), 'Counter measurement to MD2XYZ added.')
        self.assertEqual(win._counter.winfo_manager(), '')
        self.assertEqual(win._req_tree.get_children(), ())              # read again after the command

    def test_accept_without_tick_adds_no_link(self):
        win = self.open()
        self.pick(win._req_tree)
        win._accept_btn.invoke()
        win._counter_btn.invoke()
        self.assertNotIn('routing.link_put', [n for n, _a in self.facade.calls])
        self.assertEqual(self.state(win), 'No counter measurement.')

    def test_counter_link_over_the_network_refused_with_reason(self):
        self.remote = True
        win = self.open()
        self.pick(win._req_tree)
        win._accept_btn.invoke()
        self.assertTrue(win._counter_chk.instate(['disabled']))
        self.assertIn('routing.link_put adds links locally only', win._counter_note.cget('text'))
        win._counter_var.set(True)                          # even a forced tick does nothing
        win._counter_btn.invoke()
        self.assertNotIn('routing.link_put', [n for n, _a in self.facade.calls])

    def test_counter_link_exists_already(self):
        self.facade.peers = [{'call': 'MD2XYZ', 'port_id': 1, 'soll_typ': 'N+', 'typ': 'N+'}]
        win = self.open()
        self.pick(win._req_tree)
        win._accept_btn.invoke()
        self.assertTrue(win._counter_chk.instate(['disabled']))
        self.assertEqual(win._counter_note.cget('text'), 'A link to MD2XYZ on port 1 exists already (type N+).')

    def test_reject_and_block(self):
        win = self.open()
        self.pick(win._req_tree)
        win._reject_btn.invoke()
        self.assertEqual(self.facade.calls[-1], ('linkprobe.request_reject', {'call': 'MD2XYZ-15', 'port_id': 1}))
        self.assertIn('rejected', self.state(win))
        self.facade.requests = [{'call': 'MD3ABC-15', 'port_id': 2, 'digis': [], 't': 0, 'mess': 0}]
        win.read()
        self.pick(win._req_tree)
        with mock.patch('gui.routing.linkprobe_win.messagebox.askyesno', return_value=False) as ask:
            win._block_btn.invoke()
        self.assertIn('90 days', ask.call_args[0][1])
        self.assertNotIn('linkprobe.request_block', [n for n, _a in self.facade.calls])
        with mock.patch('gui.routing.linkprobe_win.messagebox.askyesno', return_value=True):
            win._block_btn.invoke()
        self.assertEqual(self.facade.calls[-1], ('linkprobe.request_block', {'call': 'MD3ABC-15', 'port_id': 2}))
        self.assertEqual(self.state(win), 'MD3ABC-15: blocked.')

    def test_unblock(self):
        win = self.open()
        self.pick(win._blocked_tree)
        win._unblock_btn.invoke()
        self.assertEqual(self.facade.calls[-1], ('linkprobe.unblock', {'call': 'MD5BAD'}))

    def test_known_add_and_del(self):
        win = self.open()
        win._call_var.set('md6tnn-3')
        win._port_box.set('2 KISS')
        win._add_btn.invoke()
        self.assertEqual(self.facade.calls[-1], ('linkprobe.known_add', {'call': 'MD6TNN-3', 'port_id': 2}))
        self.assertEqual(self.state(win), 'MD6TNN-3: added as measurer.')
        n = len(self.facade.calls)
        win._call_var.set('MD6TNN-16')
        win._add_btn.invoke()
        self.assertEqual(len(self.facade.calls), n)              # checked before it is sent
        self.assertEqual(self.state(win), 'Callsign: CALL or CALL-n (n 1..15).')
        self.pick(win._known_tree)
        with mock.patch('gui.routing.linkprobe_win.messagebox.askyesno', return_value=True):
            win._del_btn.invoke()
        self.assertEqual(self.facade.calls[-1], ('linkprobe.known_del', {'call': 'MD4KNO-14', 'port_id': 2}))

    def test_status_switch_and_refusal(self):
        win = self.open()
        self.assertTrue(win._status_var.get())
        win._status_chk.invoke()
        self.assertEqual(self.facade.calls[-1], ('linkprobe.status_set', {'on': False}))
        self.assertEqual(self.state(win), 'Status to known measurers: off.')
        self.facade.settings['status_on'] = False
        self.facade.refuse['linkprobe.status_set'] = 'QueryRefused: role admin'
        win.read()
        win._status_chk.invoke()
        self.assertFalse(win._status_var.get())                  # the core kept off
        self.assertEqual(self.state(win), 'Not done: QueryRefused: role admin')

    def test_refused_accept_shows_the_reason(self):
        self.facade.refuse['linkprobe.request_accept'] = 'at most 100 known measurers'
        win = self.open()
        self.pick(win._req_tree)
        win._accept_btn.invoke()
        self.assertEqual(self.state(win), 'Not done: at most 100 known measurers')
        self.assertEqual(win._counter.winfo_manager(), '')

    def test_read_without_answer_asks_again(self):
        self.facade.read_ok = False
        with mock.patch('gui.routing.linkprobe_win.after_again') as again:
            win = self.open()
        self.assertTrue(again.called)
        self.assertIn('No answer from the core', self.state(win))
        self.facade.read_ok = True
        win.read()
        self.assertEqual(self.state(win), '')
        self.assertEqual(len(win._req_tree.get_children()), 1)


class TestRxGateModel(unittest.TestCase):

    def test_rx_line(self):
        self.assertEqual(lm.rx_line(probe_peer(rx_gate=''), tr_en), '')
        line = lm.rx_line(probe_peer(rx_gate='ui', rx_timeout_min=60, heard_t=time.time() - 300, rx_waiting=False),
                          tr_en)
        self.assertEqual(line, 'Measure only after reception (beacons only (UI), time-out 60 min): last heard '
                               '5 min ago')
        line = lm.rx_line(probe_peer(typ='L+', soll_typ='L+', rx_gate='any', rx_timeout_min=120, heard_t=0,
                                     rx_waiting=True), tr_en)
        self.assertEqual(line, 'Measure only after reception (every frame, time-out 120 min): last heard never yet'
                               '  waiting for reception')

    def test_nothing_heard(self):
        self.assertEqual(lm.error_text('nothing heard', lambda k: get_strTab(k, 0)), 'nichts gehört')
        self.assertEqual(lm.error_text('nothing heard', tr_en), 'nothing heard')
        self.assertFalse(lm.rx_waiting({'rx_gate': '', 'rx_waiting': True}))
        self.assertTrue(lm.rx_waiting({'rx_gate': 'ui', 'rx_waiting': True}))


class TestRxGateLinkList(TestLinkList):
    test_probe_line_and_noack_text = None
    test_no_probe_line_for_l_plus = None
    test_requests_button_only_with_requests = None
    test_no_answer_keeps_the_count_and_asks_again = None

    def test_waiting_and_last_heard(self):
        peer = full_peer(rx_gate='ui', rx_timeout_min=30)
        peer = dict(peer, rx_waiting=True, heard_t=time.time() - 120)
        self.tab.update_snapshot(snap(peer))
        info = str(self.tab.table.tree.item('MD2XYZ|1', 'values')[-1])
        self.assertTrue(info.startswith('waiting for reception'), info)
        self.tab.select_item('MD2XYZ|1')
        self.tab._show_detail()
        self.assertIn('Measure only after reception (beacons only (UI), time-out 30 min): last heard 2 min ago  '
                      'waiting for reception', self.detail())

    def test_nothing_heard_is_the_error(self):
        peer = dict(full_peer(rx_gate='any', last_error='nothing heard'), rx_waiting=True)
        with mock.patch.object(*LANG, return_value=0):
            self.tab.update_snapshot(snap(peer))
        self.assertEqual(str(self.tab.table.tree.item('MD2XYZ|1', 'values')[-1]), 'nichts gehört')


class TestRxGateDialog(unittest.TestCase):
    PORTS = {1: ('AXIP', 'AXIP'), 2: ('KISS', 'KISS')}

    def setUp(self):
        self.root = _tk()
        self.addCleanup(self.root.destroy)
        p = mock.patch.object(*LANG, return_value=EN)
        p.start()
        self.addCleanup(p.stop)
        self.saved = []

    def dialog(self, link=None, local_only=True):
        from core.routing.config import getNew_link_cfg
        from gui.routing import link_dialog
        link = dict(dict(getNew_link_cfg(), call='MD2XYZ', port_id=2, typ='L-'), **(link or {}))
        with mock.patch.object(link_dialog.LinkDialog, 'grab_set'):
            dlg = link_dialog.LinkDialog(self.root, self.PORTS, link, lambda _o, new: self.saved.append(new), [],
                                         local_only=local_only, new=True)
        self.addCleanup(lambda: dlg.destroy())
        dlg.update_idletasks()
        return dlg

    def choose_type(self, dlg, code):
        codes = [c for c, _k in dlg._choices]
        dlg._typ.current(codes.index(code))
        dlg._typ.event_generate('<<ComboboxSelected>>')
        dlg.update()

    def test_default_off_preset_ui(self):
        dlg = self.dialog()
        self.assertFalse(dlg._rx_on.get())
        self.assertEqual(dlg._rx_mode.get(), 'beacons only (UI)')
        self.assertTrue(dlg._rx_mode.instate(['disabled']))
        self.assertTrue(dlg._rx_timeout_box.instate(['disabled']))
        self.assertEqual(dlg._rx_timeout.get(), '60')
        dlg._save()
        self.assertEqual((self.saved[0]['rx_gate'], self.saved[0]['rx_timeout_min']), ('', 60))

    def test_tick_ui_then_any_with_time_out(self):
        dlg = self.dialog()
        dlg._rx_cb.invoke()                     # the click
        self.assertFalse(dlg._rx_mode.instate(['disabled']))
        dlg._save()
        self.assertEqual(self.saved[-1]['rx_gate'], 'ui')
        dlg = self.dialog()
        dlg._rx_cb.invoke()
        dlg._rx_mode.current(1)
        dlg._rx_timeout.set('120')
        dlg._save()
        link = self.saved[-1]
        self.assertEqual((link['typ'], link['rx_gate'], link['rx_timeout_min']), ('L-', 'any', 120))
        from core.routing.routing_ui_port import LINK_KEYS
        self.assertEqual(set(link) - set(LINK_KEYS), set())         # routing.link_put takes it as it is

    def test_stored_value_shown(self):
        dlg = self.dialog({'rx_gate': 'any', 'rx_timeout_min': 240})
        self.assertTrue(dlg._rx_on.get())
        self.assertEqual(dlg._rx_mode.get(), 'every frame')
        self.assertEqual(dlg._rx_timeout.get(), '240')

    def test_only_for_l_plus_and_l_minus(self):
        dlg = self.dialog()
        dlg._rx_cb.invoke()
        self.choose_type(dlg, 'L')
        self.assertTrue(dlg._rx_cb.instate(['disabled']))
        self.assertTrue(dlg._rx_mode.instate(['disabled']))
        dlg._save()
        self.assertEqual(self.saved[-1]['rx_gate'], '')
        dlg = self.dialog({'typ': 'N'}, local_only=False)
        self.assertTrue(dlg._rx_cb.instate(['disabled']))
        dlg = self.dialog()
        self.choose_type(dlg, 'L+')
        self.assertFalse(dlg._rx_cb.instate(['disabled']))

    def test_time_out_out_of_range_refused(self):
        dlg = self.dialog()
        dlg._rx_cb.invoke()
        for bad in ('5', '1441', 'x', ''):
            dlg._rx_timeout.set(bad)
            with mock.patch('gui.routing.link_dialog.messagebox.showerror') as err:
                dlg._save()
            self.assertIn('10 to 1440 minutes', err.call_args[0][1], bad)
        self.assertEqual(self.saved, [])

    def test_texts(self):
        for key in ('lp_rx_gate', 'lp_rx_ui', 'lp_rx_any', 'lp_rx_timeout', 'lp_rx_waiting', 'lp_rx_never',
                    'lp_err_nothing_heard', 'lp_rx_line', 'lp_rx_err_timeout'):
            for lang in range(len(LANG_IND)):
                self.assertNotEqual(get_strTab(key, lang, warning=False), key, (key, lang))


@unittest.skipUnless(display_ok(), 'needs a display (xvfb-run)')
class TestFits(unittest.TestCase):

    @classmethod
    def setUpClass(cls):
        try:
            cls.root = tk.Tk()
        except tk.TclError:
            raise unittest.SkipTest('Tk not available')
        cls.root.withdraw()

    @classmethod
    def tearDownClass(cls):
        cls.root.destroy()

    def misfits(self):
        from gui.gui_classes import guiCL_fit
        from gui.routing.linkprobe_win import LinkProbeWin, SIZE
        from gui.routing.tab_links import LinksTab
        from tkinter import ttk
        rows = []
        facade = Facade()
        gui = SimpleNamespace(main_win=self.root, toplevel_manager=SimpleNamespace(linkprobe_win=None))
        for lang in range(len(LANG_IND)):
            with mock.patch.object(*LANG, return_value=lang), \
                    mock.patch('gui.routing.linkprobe_win.core_query_async', facade.query), \
                    mock.patch('gui.routing.linkprobe_win.remote', lambda _o: True):
                win = LinkProbeWin(gui)
                win.geometry(f'{SIZE[0]}x{SIZE[1]}+0+0')
                win._offer_counter(dict(facade.requests[0]))        # the second step shown (with the note)
                for _ in range(3):
                    win.update()
                for path in guiCL_fit.each_tab(win):
                    rows += [(lang, 'window', path, r) for r in guiCL_fit.overflow(win)]
                win.destroy_win()
                # the link list at 1280x720 with the button "Requests (n)" shown
                top = tk.Toplevel(self.root)
                top.geometry('1280x720+0+0')
                book = ttk.Notebook(top)
                book.pack(fill=tk.BOTH, expand=True, padx=4, pady=4)
                tab = LinksTab(book, mock.MagicMock(link_addresses=lambda: {}))
                book.add(tab, text='Links')
                tab.show_requests(20)
                for _ in range(3):
                    top.update()
                rows += [(lang, 'links', r) for r in guiCL_fit.overflow(top)]
                top.destroy()
        return rows

    def test_fits(self):
        rows = self.misfits()
        self.assertEqual(rows, [], '\n'.join(map(str, rows[:12])))

    def test_fits_with_ten_percent_wider_fonts(self):
        from gui.gui_classes import guiCL_fit
        sizes = {n: tkfont.nametofont(n).cget('size') for n in guiCL_fit.NAMED_FONTS}
        try:
            guiCL_fit.scale_fonts(self.root, 1.1)
            rows = self.misfits()
            self.assertEqual(rows, [], '\n'.join(map(str, rows[:12])))
        finally:
            for name, size in sizes.items():
                tkfont.nametofont(name).configure(size=size)


if __name__ == '__main__':
    unittest.main()
