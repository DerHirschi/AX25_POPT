"""
DEV-Scheduler: TNN text beacons from the TNB import -> proposals for PoPT beacon tasks
(schedule/tnb_beacons.py, wired into core/routing/tnb_import.parse_tnb). The TNB lines are made up
(MD<n>XXX calls; TNN ports 0..3 mapped to PoPT port ids 1..4, port 5 without a mapping).
"""
import unittest

from cfg.constant import TASK_TYP_BEACON
from core.routing import tnb_import as T
from schedule import tnb_beacons as B

TNB = """\
; made-up node
BEACON 0 = MD9NOD Testknoten - Info mit I
BEACON 0 30 0 QST
BEACON 1 15 1 ID via md5dig MD6DIG*
BEACON 1 = Zweiter Port
BEACON 2 = nur Text, nie eingeschaltet
BEACON 3 = Port mit Statusbake
BEACON 3 60 3 STATUS
BEACON 4 20 0 QST
BEACON 5 = aus
BEACON 5 0 0 QST
"""


class TnbBeaconTest(unittest.TestCase):
    def setUp(self):
        self.res = T.parse_tnb(TNB, port_map={0: 1, 1: 2, 2: 3, 3: 4}, node_call='MD9NOD')
        self.props = {p['tnn_port']: p for p in self.res['beacons']}

    def test_text_beacon_switched_on(self):
        b = self.props[0]['beacon']
        self.assertEqual(b['task_typ'], TASK_TYP_BEACON)
        self.assertEqual((b['typ'], b['port_id'], b['own_call'], b['dest_call'], b['via_calls']),
                         ('Text', 1, 'MD9NOD', 'QST', []))
        self.assertEqual(b['text'], 'MD9NOD Testknoten - Info mit I')
        self.assertTrue(b['is_enabled'])
        sched = b['scheduler_cfg']
        self.assertEqual((sched['repeat_min'], sched['move'], sched['set_interval']), (30, 0, True))
        self.assertFalse(any(sched[k] for k in ('minutes', 'hours', 'week_days', 'month', 'month_day')))
        self.assertEqual(self.props[0]['lines'], [2, 3])

    def test_order_via_and_metric(self):
        """ switch line before the text; TNB dump 'via D1 D2*' (word dropped, '*' cut); metric 1: text as usual """
        p = self.props[1]
        self.assertEqual((p['beacon']['dest_call'], p['beacon']['via_calls'], p['beacon']['port_id']),
                         ('ID', ['MD5DIG', 'MD6DIG'], 2))
        self.assertTrue(p['beacon']['is_enabled'])
        self.assertEqual(p['beacon']['scheduler_cfg']['repeat_min'], 15)

    def test_switched_off_cases(self):
        self.assertFalse(self.props[2]['beacon']['is_enabled'])           # text without switch line
        self.assertEqual(self.props[2]['beacon']['scheduler_cfg']['repeat_min'], B.PROPOSAL_MIN)
        self.assertFalse(self.props[5]['beacon']['is_enabled'])           # 0 min = off
        self.assertNotIn(4, self.props)                                   # switch without a text: nothing to send
        self.assertTrue(all(p['notes'] for n, p in self.props.items() if n in (2, 5)))

    def test_status_port_sends_text_too(self):
        """ TNN sends the text beacon and the status beacon (metric 3): proposal on, to the line's
        destination, with a note when that is STATUS """
        p = self.props[3]
        self.assertEqual(self.res['routing']['beacon']['status_ports'], [4])
        self.assertTrue(p['beacon']['is_enabled'])
        self.assertEqual((p['beacon']['dest_call'], p['beacon']['scheduler_cfg']['repeat_min']), ('STATUS', 60))
        self.assertTrue(any('STATUS' in n for n in p['notes']))

    def test_text_rules(self):
        long_text = 'x' * 90
        res = T.parse_tnb(f'BEACON 0 = {long_text}\nBEACON 0 10 0 QST\nBEACON 1 = Text\nBEACON 1 = .weg\n'
                          'BEACON 1 10 0 QST\n', node_call='MD9NOD')
        self.assertEqual([(p['tnn_port'], len(p['beacon']['text'])) for p in res['beacons']], [(0, 79)])
        self.assertIn('79', res['rows'][0]['note'])

    def test_port_without_mapping_is_noted(self):
        self.assertEqual(self.props[5]['beacon']['port_id'], 5)
        self.assertTrue(any('ohne Zuordnung' in n for n in self.props[5]['notes']))

    def test_report_rows_and_hand_list(self):
        rows = [r for r in self.res['rows'] if r['text'].upper().startswith('BEACON')]
        self.assertEqual(len(rows), 10)
        self.assertTrue(all(r['status'] in (T.TAKEN, T.IGNORED) for r in rows))
        self.assertFalse([w for w, _ in T.manual_list(self.res) if 'Baken' in w])
        self.assertEqual(self.res['counts'].get(T.ERROR, 0), 0)

    def test_last_line_wins_and_text_removed(self):
        res = T.parse_tnb('BEACON 0 = alt\nBEACON 0 = neu\nBEACON 0 10 0 QST\nBEACON 1 = weg\nBEACON 1 =\n',
                          node_call='MD9NOD')
        self.assertEqual([(p['tnn_port'], p['beacon']['text']) for p in res['beacons']], [(0, 'neu')])

    def test_bad_line_is_an_error_row(self):
        res = T.parse_tnb('BEACON 0 x 0 QST\nBEACON\n', node_call='MD9NOD')
        self.assertEqual([r['status'] for r in res['rows']], [T.ERROR, T.IGNORED])      # BEACON alone: list
        self.assertEqual(res['beacons'], [])

    def test_no_node_call(self):
        res = T.parse_tnb('BEACON 0 = Text\nBEACON 0 10 0 QST\n')
        b = res['beacons'][0]
        self.assertEqual(b['beacon']['own_call'], 'NOCALL')
        self.assertTrue(any('Call' in n for n in b['notes']))

    def test_merge(self):
        existing = [dict(self.props[0]['beacon'])]
        new, added, skipped = B.merge_beacon_tasks(existing, self.res['beacons'])
        self.assertEqual(len(skipped), 1)
        self.assertEqual(len(added), len(self.res['beacons']) - 1)
        self.assertEqual(len(new), len(self.res['beacons']))
        new[0]['text'] = 'changed'
        self.assertEqual(existing[0]['text'], 'MD9NOD Testknoten - Info mit I')      # copies, input unchanged
        self.assertIsNot(added[0], self.res['beacons'][1]['beacon'])

    def test_proposals_run_in_the_scheduler(self):
        """ an accepted proposal is a valid beacon task for the scheduler (interval plan, no inf) """
        from schedule.popt_sched import PoPTSchedule
        for p in self.res['beacons']:
            self.assertNotEqual(PoPTSchedule(p['beacon']['scheduler_cfg'])._next_run, float('inf'))


class SendingChangesTest(unittest.TestCase):
    def test_sending_changes_lists_new_text_beacons(self):
        text = ('BEACON 0 = Hallo\nBEACON 0 20 0 QST via md5dig*\nBEACON 1 = Aus\nBEACON 1 0 0 QST\n'
                'BEACON 2 = Schon da\nBEACON 2 30 0 ID\nBEACON 3 = Weg\nBEACON 3 10 0 QST\n')
        res = T.parse_tnb(text, port_map={0: 1, 1: 2, 2: 3, 3: None}, node_call='MD9NOD')
        existing = [p['beacon'] for p in res['beacons'] if p['tnn_port'] == 2]
        found = T.sending_changes(None, res['routing'], res['beacons'], existing)
        self.assertEqual(found, [('beacon_tasks', 'Text-Bake auf Port 1 alle 20 min an QST via MD5DIG')])
        self.assertEqual(T.sending_changes(None, res['routing']), [])
        self.assertEqual([r['status'] for r in res['rows'][-2:]], [B.IGNORED, B.IGNORED])   # port 3 not taken


if __name__ == '__main__':
    unittest.main()
