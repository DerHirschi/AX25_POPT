"""PRIO 119 (user 28.12.): (a) the hold reason in words - in the BBS log (before only '..., held)') and in the
tooltip of the message center's way line, with the way to the release and to the switch or rule; (b) the BBS event
log of the core (bbs/bbs_events.py): forward, errors, blocks, hold, release, discard, restore, reject, passive
forward, import - kept in memory with a running number, filtered by kind, partner, severity and seq. The GUI view
comes with PRIO 120 (sketch). No Tk, invented calls MD<n>xxx."""
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import test_bbs_passive_fwd as pft
from bbs import bbs_events as ev
from bbs import bbs_hold as bh
from bbs.bbs_main import BBS
from bbs.bbs_status import BBSStatus
from fnc.str_fnc import get_strTab
from gui.bbs_gui.bbs_MSGcenter_gui.hold_view import reason_help
from gui.msgcenter.center_win import hold_help


class TestReasonInWords(unittest.TestCase):
    def test_log_text(self):
        self.assertIn('private mail heard in the passive forward', bh.reason_log('passive_pn'))
        self.assertIn('passive_fwd_hold_p', bh.reason_log('passive_pn'))
        self.assertIn('reject rule 3 with action H', bh.reason_log('rule:3'))
        self.assertIn('without CRC16', bh.reason_log('no_crc'))
        self.assertIn('reason unknown', bh.reason_log(''))
        for code in ('rule:3', 'passive_pn', 'no_crc', '', 'kaputt'):
            with self.subTest(code):
                self.assertIn('release by the sysop', bh.reason_log(code))
                self.assertTrue(bh.reason_words(code).startswith('held: '))

    def test_gui_text_all_languages(self):
        for lang in range(11):
            get = lambda key: get_strTab(key, lang)        # noqa: E731
            with self.subTest(lang=lang):
                text = reason_help(get, 'passive_pn')
                self.assertIn(get('bbs_pf_hold'), text)                 # the switch by its label
                self.assertIn(get('passive_fwd_settings'), text)        # and its tab
                self.assertIn(get('mc_a_release'), text)                # the menu item of the release
                self.assertIn('3', reason_help(get, 'rule', '3'))
                self.assertIn(get('reject_settings'), reason_help(get, 'rule', '3'))
                self.assertNotIn('{}', reason_help(get, 'no_crc') + reason_help(get, 'old'))
        self.assertEqual(reason_help(lambda k: k, ''), '')

    def test_way_line_tooltip_only_for_held_mails(self):
        get = lambda key: get_strTab(key, 0)               # noqa: E731
        self.assertIn(get('bbs_pf_hold'), hold_help('hold', {'reason': 'passive_pn'}, {}, get))
        self.assertIn(get('bbs_hold_l_old').rstrip('.'), hold_help('hold', {}, {}, get))
        self.assertEqual(hold_help('bbs_pn', {'reason': 'passive_pn'}, {}, get), '')


class TestEventLog(unittest.TestCase):
    def test_add_and_query(self):
        log = ev.EventLog(size=5, clock=lambda: 100.0)
        for n in range(7):
            log.add('hold' if n % 2 else 'fwd_end', 'md2aaa' if n < 4 else 'MD3BBB', f'e{n}', bid=f'{n}_MD2AAA')
        res = log.query()
        self.assertEqual([e['seq'] for e in res['events']], [3, 4, 5, 6, 7])     # ring: the newest 5
        self.assertEqual((res['last_seq'], res['more']), (7, False))
        self.assertEqual({e['kind'] for e in res['events']}, {'fwd', 'hold'})      # fwd_end -> fwd
        self.assertEqual([e['seq'] for e in log.query(kinds=['hold'])['events']], [4, 6])
        self.assertEqual([e['seq'] for e in log.query(partner='md2aaa')['events']], [3, 4])
        self.assertEqual([e['seq'] for e in log.query(since_seq=5)['events']], [6, 7])
        part = log.query(limit=2)
        self.assertEqual(([e['seq'] for e in part['events']], part['more']), ([6, 7], True))
        self.assertEqual(log.query(kinds='hold,fwd')['events'][0]['seq'], 3)
        back = log.query(before_seq=6, limit=2)
        self.assertEqual(([e['seq'] for e in back['events']], back['more']), ([4, 5], True))

    def test_clean_values(self):
        log = ev.EventLog()
        log.add('nonsense', 'MD2AAA\x1b[31m-123456789', 'a\r\nb' + 'x' * 500, bid=b'12_\x00MD2AAA', severity='?')
        [e] = log.query()['events']
        self.assertEqual((e['kind'], e['severity']), ('error', 'info'))
        self.assertTrue(e['text'].startswith('a??b') and len(e['text']) == ev.TEXT_MAX)
        self.assertLessEqual(len(e['partner']), ev.PARTNER_MAX)
        self.assertTrue(all(ch.isprintable() for ch in e['partner'] + e['bid'] + e['text']))

    def test_wrong_arguments(self):
        log = ev.EventLog()
        for kw in ({'kinds': ['nope']}, {'kinds': 5}, {'partner': 'X' * 13}, {'severity': 'loud'},
                   {'since_seq': -1}, {'since_seq': True}, {'limit': 0}, {'limit': ev.QUERY_MAX + 1},
                   {'before_seq': -1}, {'before_seq': False}):
            with self.subTest(kw):
                with self.assertRaises(ValueError):
                    log.query(**kw)

    def test_overview_events_go_in_too(self):
        st = BBSStatus()
        st.note_error('MD2AAA', 'connect timeout')
        st.block('MD2AAA')
        kinds = [e['kind'] for e in st.log.query()['events']]
        self.assertEqual(kinds, ['error', 'block'])


class TestFedByTheBBS(pft.Base):
    def box(self):
        b = object.__new__(BBS)
        b._logTag = 'T '
        return b

    def test_note_event_and_get_events(self):
        b = self.box()
        b.note_event('import', '', 'stored 3, failed 0, skipped 0')
        b.note_event('reject', 'MD2AAA', 'proposal refused by the reject table', '7_MD2AAA')
        self.assertEqual([e['kind'] for e in b.get_events()['events']], ['import', 'reject'])
        self.assertEqual(b.get_events(kinds=['reject'])['events'][0]['bid'], '7_MD2AAA')

    def test_note_event_never_raises(self):
        b = self.box()
        b._status = mock.Mock()
        b._status.log.add.side_effect = RuntimeError('x')
        with mock.patch('bbs.bbs_main.BBS_LOG'):
            b.note_event('hold', 'MD2AAA', 'x')

    def test_hold_actions(self):
        from db_fixtures import make_memory_db
        db = make_memory_db(all_states=True)
        b = self.box()
        b._db = db
        b.get_db = lambda: db
        held = [r[0] for r in db._send_query_bin("SELECT BID FROM pms_in_msg WHERE flag = 'H';", ())]
        self.assertTrue(held)
        b.get_hold().apply(held[:1], bh.ACT_RELEASE, 'MD1OWN', bh.VIAS[0])
        [e] = b.get_events()['events']
        self.assertEqual((e['kind'], e['bid']), ('release', held[0]))
        self.assertIn('by MD1OWN', e['text'])

    def test_passive_stored_and_held(self):
        fake = pft.FakeBBS()
        fake.events = []
        fake.note_event = lambda *a: fake.events.append(a)
        air = self.session([b'FB P MD5USR MD1OWN MD6USR 501_MD2AAA 300'], b'+',
                           [pft.mail_text(b'501_MD2AAA', b'x\r') + b'\x1a\r'])
        self.run_air(air, fake)
        kinds = [(a[0], a[1], a[3]) for a in fake.events]
        self.assertEqual(kinds, [('passive', pft.A, '501_MD2AAA'), ('hold', pft.A, '501_MD2AAA')])
        self.assertIn('without CRC16', fake.events[1][2])           # text forward: no CRC
        logged = ' '.join(str(c) for c in pft.pf.BBS_LOG.info.call_args_list)
        self.assertIn('501_MD2AAA held: heard in the passive forward without CRC16', logged)

    def test_forward_hold_and_reject(self):
        from bbs.bbs_constant import FWD_RESP_HLD
        from bbs.bbs_fwd_connection import BBSConnection
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = pft.A
        c._rx_msg_header = {}
        c._bbs = mock.Mock()
        c._bbs.check_reject_tab.side_effect = lambda m: {'1_MD2AAA': FWD_RESP_HLD, '2_MD2AAA': 'R'}.get(
            m.get('bid_mid'), '')
        c._bbs.is_bid_in_db.return_value = '+'
        c._bbs.insert_incoming_fwd_bid.return_value = True
        with mock.patch('bbs.bbs_fwd_connection.rule_reason', return_value='rule:2'), \
                mock.patch('bbs.bbs_fwd_connection.BBS_LOG') as log:
            answers, _t = c._parse_header([b'FB P MD5USR MD1OWN MD6USR 1_MD2AAA 300',
                                           b'FB P MD5USR MD1OWN MD6USR 2_MD2AAA 300'])
        self.assertEqual(answers, 'HR')
        calls = [cl.args for cl in c._bbs.note_event.call_args_list]
        self.assertEqual([(k, p, b) for k, p, _t, b in calls], [('hold', pft.A, '1_MD2AAA'),
                                                                ('reject', pft.A, '2_MD2AAA')])
        self.assertIn('reject rule 2 with action H', calls[0][2])
        self.assertIn('held: reject rule 2', ' '.join(str(c) for c in log.info.call_args_list))


NOTE_CALLS = ('note_error', 'note_fwd_error', 'note_event', 'event', '_event', '_on_event', 'add')


def _uses(node, names) -> bool:
    """ a name of `names` in node, other than inside type(...) """
    import ast
    safe = {id(n.args[0]) for n in ast.walk(node) if isinstance(n, ast.Call)
            and getattr(n.func, 'id', '') == 'type' and n.args}
    return any(isinstance(n, ast.Name) and n.id in names and id(n) not in safe for n in ast.walk(node))


def _tainted(handler) -> set:
    """ the handler name and every name assigned from it in the block (reason = str(ex); SECURITY>BBS-89 KANN 2) """
    import ast
    names = {handler.name}
    for _ in range(3):                      # a chain a = str(ex); b = a[:40] needs more than one pass
        for node in ast.walk(handler):
            targets = []
            if isinstance(node, ast.Assign):
                targets = node.targets
            elif isinstance(node, (ast.AnnAssign, ast.AugAssign)) and node.value is not None:
                targets = [node.target]
            if targets and _uses(node.value, names):
                names |= {n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)}
    return names


def _exception_texts(tree) -> list:
    """ (line, call) of every note_* call inside an except block that passes the exception itself on: its name
        (or a name made from it) in an argument, other than as type(ex) (SECURITY>BBS-88: a socket error text can
        name an address) """
    import ast
    found = []
    for handler in ast.walk(tree):
        if not isinstance(handler, ast.ExceptHandler) or not handler.name:
            continue
        names = _tainted(handler)
        for call in ast.walk(handler):
            if not isinstance(call, ast.Call):
                continue
            func = call.func
            name = func.attr if isinstance(func, ast.Attribute) else getattr(func, 'id', '')
            if name not in NOTE_CALLS:
                continue
            if any(_uses(arg, names) for arg in list(call.args) + [k.value for k in call.keywords]):
                found.append((call.lineno, name))
    return found


class NoExceptionTextInEvents(unittest.TestCase):
    """ SECURITY>BBS-88: the event texts go to a remote admin unmasked - never the text of an exception """
    def test_no_note_call_passes_an_exception(self):
        import ast
        import glob
        import os
        root = os.path.join(os.path.dirname(os.path.abspath(__file__)), '..', 'bbs')
        hits = {}
        paths = sorted(glob.glob(os.path.join(root, '**', '*.py'), recursive=True))     # KANN 1: bbs/mail_server ...
        self.assertTrue(any(os.sep + 'mail_server' + os.sep in p for p in paths))
        for path in paths:
            with open(path, encoding='utf-8') as fh:
                found = _exception_texts(ast.parse(fh.read()))
            if found:
                hits[os.path.relpath(path, root)] = found
        self.assertEqual(hits, {}, 'mask the text first (mask_ips / mask_host) or pass type(ex).__name__ only')

    def test_the_check_finds_one(self):
        import ast
        code = ("try:\n    pass\nexcept OSError as ex:\n    bbs.note_error('MD2AAA', f'socket: {ex}')\n"
                "    bbs.note_error('MD2AAA', f'parser error: {type(ex).__name__}')\n")
        self.assertEqual(_exception_texts(ast.parse(code)), [(4, 'note_error')])

    def test_the_check_follows_a_variable(self):
        """ SECURITY>BBS-89 KANN 2: reason = str(ex); note_error(p, reason) - also through a chain """
        import ast
        code = ("try:\n    pass\nexcept OSError as ex:\n    reason = str(ex)\n    short = reason[:40]\n"
                "    kind = type(ex).__name__\n    bbs.note_error('MD2AAA', short)\n"
                "    bbs.note_error('MD2AAA', kind)\n")
        self.assertEqual(_exception_texts(ast.parse(code)), [(7, 'note_error')])


def full_box(n=ev.EVENTS_LOG_MAX, text='Ä' * ev.TEXT_MAX):
    """ a BBS with n events of the longest form (umlauts: 2 bytes each in UTF-8, 6 as JSON escapes) """
    b = object.__new__(BBS)
    b._logTag = 'T '
    for i in range(n):
        b.note_event(ev.KINDS[i % len(ev.KINDS)], f'MD{i % 10}BBS-{i % 16}', text, f'{i:06d}_MD{i % 10}BB',
                     'warn' if i % 3 else 'info')
    return b


class FacadeEvents(unittest.TestCase):
    """ PRIO 119 (b): bbs.events - admin, local_only (a remote admin may, N172), pages under the wire limit """
    def setUp(self):
        from types import SimpleNamespace
        import bbs.bbs_ui_port  # noqa: F401  (registers the facade)
        from core.ui_port.queries import QUERIES
        self.ask = lambda core, **kw: QUERIES['bbs.events'].fnc(core, **kw)
        self.box = full_box()
        self.core = SimpleNamespace(get_bbs=lambda: self.box)

    def test_registered_as_admin_local(self):
        from core.ui_port.queries import QUERIES
        entry = QUERIES['bbs.events']
        self.assertEqual((entry.role, entry.local_only), ('admin', True))

    def test_pages_back_give_every_event_once_under_the_limit(self):
        from bbs import bbs_ui_port as bp
        from core.ui_port import wire
        seen, before = [], 0
        for _ in range(20):
            page = self.ask(self.core, limit=ev.QUERY_MAX, before_seq=before)
            size = len(wire.dumps({'ok': True, 'value': page}).encode('utf-8'))
            self.assertLessEqual(size, 192 * 1024)
            self.assertLessEqual(len(wire.dumps(page)), bp.EVENTS_PAGE_BYTES)
            seen = [e['seq'] for e in page['events']] + seen
            if not page['more']:
                break
            self.assertTrue(page['events'])
            before = page['first_seq']
        self.assertEqual(seen, list(range(1, ev.EVENTS_LOG_MAX + 1)))
        first = self.ask(self.core, limit=ev.QUERY_MAX)
        self.assertTrue(first['more'] and len(first['events']) < ev.QUERY_MAX)   # the byte limit ended it

    def test_polling_and_filters(self):
        last = self.ask(self.core, limit=1)['last_seq']
        self.assertEqual(self.ask(self.core, since_seq=last)['events'], [])
        self.box.note_event('reject', 'MD2AAA', 'proposal refused by the reject table', '7_MD2AAA')
        new = self.ask(self.core, since_seq=last)
        self.assertEqual(([e['kind'] for e in new['events']], new['more']), (['reject'], False))
        # a partner with a 'hold' warning in full_box (taken from its pattern: a new kind changes which one)
        i = next(i for i in range(ev.EVENTS_LOG_MAX) if ev.KINDS[i % len(ev.KINDS)] == 'hold' and i % 3)
        partner = f'MD{i % 10}BBS-{i % 16}'
        got = self.ask(self.core, kinds=['hold'], partner=partner.lower(), severity='warn', limit=ev.QUERY_MAX)
        self.assertTrue(got['events'])
        self.assertTrue(all(e['kind'] == 'hold' and e['partner'] == partner and e['severity'] == 'warn'
                            for e in got['events']))

    def test_wrong_arguments_and_off(self):
        from types import SimpleNamespace
        from core.ui_port.jobs import JobFailed
        for kw in ({'kinds': ['nope']}, {'limit': 0}, {'limit': ev.QUERY_MAX + 1}, {'since_seq': -1},
                   {'before_seq': -1}, {'severity': 'loud'}, {'partner': 'X' * 13}):
            with self.subTest(kw):
                with self.assertRaises(ValueError):
                    self.ask(self.core, **kw)
        with self.assertRaises(JobFailed):
            self.ask(SimpleNamespace(get_bbs=lambda: None))


class EventsOverTheLine(unittest.TestCase):
    """ a remote admin over the real GuiListener (loopback, harness of test_gui_listener_loopback_r66) """
    def setUp(self):
        from test_gui_listener_loopback_r66 import Env
        from test_gui_net_api_r66 import PW
        import bbs.bbs_ui_port  # noqa: F401
        self.env = Env('run')
        self.env.setUp()
        self.addCleanup(self.env.doCleanups)
        self.env.acc.users['MD4ADM'] = ['admin', PW, 'h-admin', False]
        self.pw = PW
        box = full_box()
        box.get_status_snapshot = lambda: {'bbs_call': 'MD1OWN', 'fwd_on': True, 'partners': [], 'events': []}
        self.env.core.get_bbs = lambda: box

    def test_full_log_in_pages(self):
        import time
        from core.ui_port.net.client import NetClient
        from test_gui_listener_loopback_r66 import LOCAL
        c = NetClient(LOCAL, self.env.port, tls=False)
        self.addCleanup(c.close)
        got = []
        c.login_async('MD4ADM', self.pw, lambda ok, error, info: got.append(ok))
        end = time.monotonic() + 5
        while time.monotonic() < end and not (got and c.state == 'connected'):
            c.poll()
            time.sleep(0.01)
        self.assertTrue(got and got[0], got)
        seqs, before = [], 0
        while True:
            page = c.query('bbs.events', limit=ev.QUERY_MAX, before_seq=before)
            seqs = [e['seq'] for e in page['events']] + seqs
            if not page['more']:
                break
            before = page['first_seq']
        self.assertEqual(seqs, list(range(1, ev.EVENTS_LOG_MAX + 1)))
        self.assertEqual(c.state, 'connected')


if __name__ == '__main__':
    unittest.main()
