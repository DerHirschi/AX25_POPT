"""
P120 (SKIZZE_PRIO120_BBS_FENSTER "Was der Kern dafür neu braucht"): the queries of the diagnose tabs -
bbs.hold_log (pages of pms_hold_log, reason in words), bbs.rx_errors / bbs.rx_error_read / bbs.rx_error_delete
(data/bbs/rx_error, only names of the list, never a path, the read under the wire limit) and bbs.fwdneg_log (the
step lines of both sides, a ring of 200). All admin, open to a network admin (KOORDINATION>BBS-588); read and
delete are audited with the file name only. Every point with its counter test.
Invented calls only.
"""
import cli  # noqa: F401  (import order)
import json
import os
import shutil
import tempfile
import threading
import unittest
from unittest import mock

from bbs import bbs_fwdneg as fn
from bbs import bbs_rx_error_store as rx
from bbs import bbs_ui_port as port
from core.ui_port import COMMANDS, QUERIES, LocalClient, NetSession, QueryRefused, CommandRefused
from core.ui_port.plain import thaw
from test_ui_port_s2_facade import fake_core

NAMES = ('bbs.hold_log', 'bbs.rx_errors', 'bbs.rx_error_read', 'bbs.rx_error_delete', 'bbs.fwdneg_log')


class FakeDb:
    def __init__(self, n):
        self.rows = [(1000.0 + i, f'{i}_MD2BBS', i, 'hold', 'rule:3' if i % 2 else 'passive_pn', 'MD1BBS', 'GUI')
                     for i in reversed(range(n))]
        self.asked = []

    def bbs_hold_log_list(self, limit=100):
        self.asked.append(limit)
        return self.rows[:min(limit, 1000)]


def _bbs(db=None):
    from bbs.bbs_main import BBS
    b = BBS.__new__(BBS)
    b._db = db
    return b


class HoldLog(unittest.TestCase):
    def test_pages_newest_first_with_words(self):
        b = _bbs(FakeDb(250))
        page = b.get_hold_log(0, 100)
        self.assertEqual((len(page['rows']), page['next']), (100, 100))
        first = page['rows'][0]
        self.assertEqual((first['bid'], first['reason_key'], first['reason_arg']), ('249_MD2BBS', 'rule', '3'))
        self.assertTrue(first['reason_text'].startswith('held: reject rule 3'))
        last = b.get_hold_log(200, 100)
        self.assertEqual((len(last['rows']), last['next']), (50, None))
        self.assertEqual(last['rows'][-1]['bid'], '0_MD2BBS')

    def test_counter_bounds(self):
        db = FakeDb(5)
        b = _bbs(db)
        self.assertEqual(len(b.get_hold_log(-3, 500)['rows']), 5)            # offset >= 0, limit <= 100
        self.assertLessEqual(max(db.asked), b.HOLD_LOG_MAX)
        b.get_hold_log(10 ** 6, 100)
        self.assertLessEqual(max(db.asked), b.HOLD_LOG_MAX)
        self.assertEqual(_bbs(None).get_hold_log(), {'rows': [], 'offset': 0, 'next': None})    # DB off


class RxErrors(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp() + '/'
        self.addCleanup(shutil.rmtree, self.dir, True)
        p = mock.patch.object(rx, 'RX_ERROR_DIR', self.dir)
        p.start()
        self.addCleanup(p.stop)

    def save(self, raw=b'R:261231/2300Z @:MD2BBS\rHello\r', bid='12_MD2BBS'):
        return os.path.basename(rx.save_rx_error(raw, bid, 'MD2BBS', 'DB full', path=self.dir))

    def test_list_read_delete(self):
        name = self.save()
        row, = rx.list_rx_errors(self.dir)
        self.assertEqual((row['name'], row['partner'], row['bid'], row['reason']), (name, 'MD2BBS', '12_MD2BBS',
                                                                                  'DB full'))
        self.assertNotIn('text', row)
        got = rx.read_rx_error(name, self.dir)
        self.assertIn('Hello', got['text'])
        self.assertFalse(got['cut'])
        self.assertTrue(rx.delete_rx_error(name, self.dir))
        self.assertEqual(rx.list_rx_errors(self.dir), [])

    def test_counter_only_names_of_the_list(self):
        name = self.save()
        outside = os.path.join(os.path.dirname(self.dir.rstrip('/')), 'secret.mail')
        for bad in ('../' + name, self.dir + name, 'x.mail', '', name + '/..', 'a/' + name, '..'):
            with self.subTest(bad=bad):
                self.assertIsNone(rx.read_rx_error(bad, self.dir))
                self.assertFalse(rx.delete_rx_error(bad, self.dir))
        link = '20270101-000000_MD2BBS_LINK.mail'
        os.symlink(outside, os.path.join(self.dir, link))
        self.assertIsNone(rx.read_rx_error(link, self.dir))
        self.assertEqual([r['name'] for r in rx.list_rx_errors(self.dir)], [name])

    def test_read_cut_under_the_wire_limit(self):
        name = self.save(raw=bytes(range(128, 256)) * 2000)           # 256 000 bytes, every one an escape
        core = fake_core()
        self.addCleanup(core.ui_jobs.stop, 2.0)
        core.ui_tasker_thread = threading.current_thread()          # the query runs here, as in test_bbs_ui_port
        core.get_bbs = lambda: object()
        got = thaw(LocalClient(core).query('bbs.rx_error_read', name=name))
        self.assertTrue(got['cut'])
        self.assertLessEqual(len(json.dumps(got['text'])), port.RX_READ_BYTES)
        with self.assertRaises(Exception):
            LocalClient(core).query('bbs.rx_error_read', name='../x.mail')


    def test_read_and_delete_audited_by_name_only(self):
        name = self.save(raw=b'R:261231/2300Z @:MD2BBS\rSECRETTEXT\r')
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            port._rx_error_read(None, name)
            sec.audit.assert_called_once_with('bbs', 'bbs_rx_error_read', name=name)
            self.assertTrue(port._rx_error_delete(None, name))
            sec.audit.assert_called_with('bbs', 'bbs_rx_error_delete', name=name)
        self.assertNotIn('SECRETTEXT', repr(sec.audit.call_args_list))

    def test_counter_no_audit_without_a_file_and_a_broken_audit_reads(self):
        sec = mock.Mock()
        with mock.patch('core.security.get_security', return_value=sec):
            with self.assertRaises(ValueError):
                port._rx_error_read(None, 'x.mail')
            self.assertFalse(port._rx_error_delete(None, 'x.mail'))
        sec.audit.assert_not_called()
        name = self.save()
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')), \
                self.assertLogs('PoPT', 'WARNING'):
            self.assertIn('Hello', port._rx_error_read(None, name)['text'])


class FwdnegLog(unittest.TestCase):
    def test_steps_of_a_run_and_the_ring(self):
        b = _bbs()
        neg = fn.NegB.__new__(fn.NegB)
        neg.peer, neg.log_lines = 'MD2BBS', []
        b.fwdneg_begin(neg, 'B')
        neg._log('offer read')
        neg._log('bad\x07line')
        got = b.get_fwdneg_log()
        self.assertEqual([(s['call'], s['side'], s['text']) for s in got['steps']],
                         [('MD2BBS', 'B', 'offer read'), ('MD2BBS', 'B', 'bad?line')])
        self.assertEqual(b.get_fwdneg_log(since_seq=got['last_seq'])['steps'], [])
        for i in range(250):
            neg._log(f'step {i}')
        steps = b.get_fwdneg_log()['steps']
        self.assertEqual((len(steps), steps[-1]['text']), (b.FWDNEG_STEPS, 'step 249'))
        self.assertEqual(neg.log_lines[-1], 'step 249')                  # the BBS log still gets every line

    def test_counter_a_failing_view_never_stops_the_run(self):
        neg = fn.NegB.__new__(fn.NegB)
        neg.log_lines = []
        neg.on_log = mock.Mock(side_effect=RuntimeError('x'))
        neg._log('a')
        neg._log('b')
        self.assertEqual(neg.log_lines, ['a', 'b'])
        self.assertIsNone(neg.on_log)


class Registered(unittest.TestCase):
    def test_admin_open_to_a_network_admin(self):
        for name in NAMES:
            entry = QUERIES.get(name) or COMMANDS.get(name)
            self.assertIsNotNone(entry, name)
            self.assertEqual((entry.role, entry.local_only), ('admin', False), name)
        self.assertIn('bbs.rx_error_delete', COMMANDS)

    def test_counter_not_for_a_network_operator(self):
        core = fake_core()
        net = NetSession(core, 'operator')
        for name in NAMES:
            with self.subTest(name), self.assertRaises(QueryRefused if name in QUERIES else CommandRefused):
                net.query(name) if name in QUERIES else net.call(name, name='x.mail')


if __name__ == '__main__':
    unittest.main()
