"""PRIO 125 (user 28.12., screenshot live): route audit B1c 'no configured partner knows {dest}' took pairs with
via == dest - the box itself as a former direct partner (old R: lines: the path is the box alone) - and the sysop
report then went to that box about the way to itself. Now such a pair is no path over another box: no B1c of its own,
left out of the vias, never a report box. The report text: 'Über {box} geht kein Weg mehr zu {dest}'.
Invented calls (MD<n>xxx) only."""
import unittest

from cfg.string_tab_stat import STR_TABLE_STAT
from core.route_audit import rules as rl
from core.route_audit import sysop_report as sr
from tests.test_route_audit_bbs import NOW, H, OWN, run, source


def gone(src):
    return {s.id: s for s in run(rl.rule_b1, src) if s.id.endswith('|gone')}


class TestB1cSelf(unittest.TestCase):

    def test_former_direct_partner_alone_is_silent(self):
        src = source()
        src['paths'].append({'path': ['MD4BBD'], 'dest': 'MD4BBD', 'region': '#NRW.DEU', 'seen': NOW - H})
        src['paths'].append({'path': ['MD4BBD-2'], 'dest': 'MD4BBD', 'region': '#NRW.DEU', 'seen': NOW - H})
        self.assertNotIn('B1|bbs|MD4BBD|gone', gone(src))

    def test_self_pair_left_out_of_the_vias_and_the_report(self):
        src = source()
        src['partners']['MD2BBB']['configured'] = False
        src['paths'].append({'path': ['MD1BBA'], 'dest': 'MD1BBA', 'region': '#NRW.DEU', 'seen': NOW - H})
        sug = gone(src)['B1|bbs|MD1BBA|gone']
        self.assertEqual(sug.reason_params['via'], 'MD2BBB')
        self.assertEqual(sr.boxes_of(sug, OWN), ['MD2BBB'])

    def test_report_never_to_the_destination(self):
        src = source()
        src['partners']['MD2BBB']['configured'] = False
        sug = gone(src)['B1|bbs|MD1BBA|gone']
        sug.reason_params['via'] = 'MD2BBB,MD1BBA-1'          # a stored suggestion of before the fix
        self.assertEqual(sr.boxes_of(sug, OWN), ['MD2BBB'])

    def test_report_text(self):
        de, en = STR_TABLE_STAT['ra_rp_hint_b1c'][:2]
        self.assertTrue(de.startswith('Über {box} geht kein Weg mehr zu {dest}.'), de)
        self.assertTrue(en.startswith('No path to {dest} goes over {box} any more.'), en)


if __name__ == '__main__':
    unittest.main()
