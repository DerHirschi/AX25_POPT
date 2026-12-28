"""NETX T1 (doc/protokolle/bbs_netx.md 3.8, 3.9.4): WP out per partner off / on / auto. Invented calls (MD<n>xxx),
the data folder is a temporary one."""
import datetime
import json
import logging
import os
import shutil
import stat
import tempfile
import unittest
from unittest import mock

import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
from bbs import bbs_wp, bbs_wp_out as wo
from bbs.bbs_main import BBS

DAY = 86400
T0 = 1798416000.0
D = datetime.date(2026, 12, 27)


def row(call='MD5USR', **kw):
    out = dict(call=call, haddr='MD1OWN.#AB.DEU.EU', zip='12345', name='Hans', qth='Berlin', changed_date=D)
    out.update(kw)
    return out


class Lines(unittest.TestCase):
    def test_u_line_and_parser_reads_it_back(self):
        line = wo.wp_line(row())
        self.assertEqual(line, 'On 261227 MD5USR/U @ MD1OWN.#AB.DEU.EU zip 12345 Hans Berlin')
        what, parsed = bbs_wp.parse_line(line, D)
        self.assertEqual((what, parsed['kind'], parsed['name'], parsed['qth']), ('row', 'U', 'Hans', 'Berlin'))

    def test_fields_cut_and_7bit(self):
        line = wo.wp_line(row(name='Jürgen-Maximilian Zweitname', qth='Groß Köris an der Dahme und Spree', zip=''))
        self.assertEqual(line, 'On 261227 MD5USR/U @ MD1OWN.#AB.DEU.EU zip ? Juergen-Maxi '
                               'Gross Koeris an der Dahme und')       # QTH: 30 characters, then trimmed
        self.assertTrue(all(' ' <= ch <= '~' for ch in line))
        self.assertLessEqual(len(line), bbs_wp.LINE_MAX)

    def test_unknown_fields_are_question_marks(self):
        self.assertEqual(wo.wp_line(row(zip=None, name='', qth='???')),
                         'On 261227 MD5USR/U @ MD1OWN.#AB.DEU.EU zip ? ? ?')

    def test_bad_rows_left_out(self):
        for bad in (row(call='NO CALL'), row(haddr=''), row(haddr='MD1OWN;X'), row(changed_date=None),
                    row(call='MD5USR', zip='12;3')):
            with self.subTest(bad=bad):
                line = wo.wp_line(bad)
                self.assertTrue(line == '' or ' zip ? ' in line)

    def test_ssid_dropped_ts_date(self):
        self.assertTrue(wo.wp_line(row(call='md5usr-7', changed_date=T0)).startswith('On 261228 MD5USR/U'))

    def test_at_most_100(self):
        self.assertEqual(len(wo.WpOut.lines([row(f'MD5U{n:02d}') for n in range(10)] * 15)), wo.LINES_MAX)


class Due(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_wpo_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.out = wo.WpOut(self.dir, clock=lambda: T0)

    def test_off_and_missing_key(self):
        self.assertFalse(self.out.due('MD2BBS', {}, T0))                 # K1: an older partner sends nothing
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'off'}, T0))
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'bogus'}, T0))

    def test_on_daily_weekly(self):
        self.assertTrue(self.out.due('MD2BBS', {'wp_out': 'on'}, T0))
        self.out.sent('MD2BBS', 5, T0)
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'on'}, T0 + DAY - 1))
        self.assertTrue(self.out.due('MD2BBS', {'wp_out': 'on'}, T0 + DAY))
        weekly = {'wp_out': 'on', 'wp_out_interval': 'weekly'}
        self.assertFalse(self.out.due('MD2BBS', weekly, T0 + 6 * DAY))
        self.assertTrue(self.out.due('MD2BBS', weekly, T0 + 7 * DAY))

    def test_auto(self):
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'auto'}, T0))          # never heard WP from it
        self.out.note_rx('md2bbs-1', T0)
        self.assertTrue(self.out.due('MD2BBS', {'wp_out': 'auto'}, T0 + 10))
        self.out.sent('MD2BBS', 1, T0 + 10)
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'auto', 'wp_out_interval': 'daily'}, T0 + DAY))
        self.assertTrue(self.out.due('MD2BBS', {'wp_out': 'auto'}, T0 + DAY + 10))
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'auto'}, T0 + 31 * DAY))  # silent for 30 days

    def test_never_with_netx_udb(self):
        self.assertFalse(self.out.due('MD2BBS', {'wp_out': 'on'}, T0, netx_udb=True))

    def test_state_file(self):
        self.out.note_rx('MD2BBS', T0)
        self.out.sent('MD2BBS', 42, T0)
        path = os.path.join(self.dir, wo.FILE_NAME)
        self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        again = wo.WpOut(self.dir)
        self.assertEqual((again.cursor('MD2BBS'), again.get('MD2BBS')['rx']), (42, T0))
        with open(path, 'w', encoding='utf-8') as f:
            json.dump({'MD2BBS': {'cursor': 'x', 'last': True}, 'bad call': {}}, f)
        self.assertEqual(wo.WpOut(self.dir).get('MD2BBS'), {})


class Task(unittest.TestCase):
    """ BBS._wp_out_task: the user DB rows -> one PN WP@own to WP@partner into that partner's queue only """

    def setUp(self):
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.dir = tempfile.mkdtemp(prefix='popt_wpo_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.udb = mock.Mock()
        self.udb.wp_rows.side_effect = lambda cursor, limit: ([row()], cursor + 1)
        b = object.__new__(BBS)
        b._logTag = 't '
        b._pms_cfg = {'user': 'MD1OWN'}
        b._own_bbs_address = 'MD1OWN.#AB.DEU.EU'
        b._fwd_cfg = {'MD2BBS': {'wp_out': 'on', 'regio': '#CD.DEU.EU'}, 'MD3BBS': {'regio': '#EF.DEU.EU'},
                      'MD4BBS': {'wp_out': 'auto', 'regio': '#GH.DEU.EU'}}
        b.get_userDB = lambda: self.udb
        b._wp_out = wo.WpOut(self.dir, persist=False)
        b.new_msg = mock.Mock(return_value=7)
        b.add_local_msg_to_fwd_by_id = mock.Mock(return_value=True)
        self.box = b

    def test_only_due_partners_one_mail_each(self):
        self.assertEqual(self.box._wp_out_task(T0), 1)
        msg = self.box.new_msg.call_args[0][0]
        self.assertEqual((msg['message_type'], msg['sender'], msg['receiver'], msg['recipient_bbs'], msg['subject']),
                         ('P', 'WP', 'WP', 'MD2BBS.#CD.DEU.EU', 'WP Update'))
        self.assertEqual(msg['msg'], b'On 261227 MD5USR/U @ MD1OWN.#AB.DEU.EU zip 12345 Hans Berlin\r')
        self.box.add_local_msg_to_fwd_by_id.assert_called_once_with(7, fwd_bbs_call='MD2BBS')
        self.assertEqual(self.box._wp_out.cursor('MD2BBS'), 1)
        self.assertEqual(self.box._wp_out_task(T0 + 60), 0)                 # once an hour
        self.assertEqual(self.box._wp_out_task(T0 + 3600), 0)               # one a day
        self.assertEqual(self.box._wp_out_task(T0 + DAY), 1)
        self.assertEqual(self.udb.wp_rows.call_args[0], (1, wo.LINES_MAX))

    def test_auto_after_a_wp_pn_of_the_partner(self):
        self.box._wp_in = mock.Mock()
        self.box._read_wp_pn({'sender': 'WP', 'partner': 'MD4BBS', 'msg': b''})
        self.box._wp_out._data['MD4BBS']['rx'] = T0
        self.assertEqual(self.box._wp_out_task(T0), 2)

    def test_no_lines_no_mail_cursor_moves(self):
        self.udb.wp_rows.side_effect = lambda cursor, limit: ([row(call='BAD CALL')], 9)
        self.assertEqual(self.box._wp_out_task(T0), 0)
        self.box.new_msg.assert_not_called()
        self.assertEqual(self.box._wp_out.cursor('MD2BBS'), 9)

    def test_not_queued_cursor_stays(self):
        self.box.add_local_msg_to_fwd_by_id.return_value = False
        self.assertEqual(self.box._wp_out_task(T0), 0)
        self.assertEqual(self.box._wp_out.cursor('MD2BBS'), 0)

    def test_without_user_db_function_nothing(self):
        self.udb = object()
        self.assertEqual(self.box._wp_out_task(T0), 0)
        self.box.new_msg.assert_not_called()

    def test_netx_udb_partner_none(self):
        self.box._netx_udb_on = lambda call: True
        self.assertEqual(self.box._wp_out_task(T0), 0)

    def test_no_partner_address(self):
        self.box._fwd_cfg = {'MD2BBS': {'wp_out': 'on', 'regio': ''}}
        self.assertEqual(self.box._wp_out_task(T0), 0)
        self.box.new_msg.assert_not_called()


if __name__ == '__main__':
    unittest.main()
