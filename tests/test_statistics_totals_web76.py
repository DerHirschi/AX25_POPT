"""
WEB-76 (user, statistics window): sum and pseudo rows of every table (berichte/BEFUND_WEB76_STAT_TABELLEN.md).

Rules (KOORDINATION>WEB-76):
1. no total row where the KPI boxes of the view show the same sum - APRS types / decisions, automation rules /
   actions, external processes, log sources, mesh ports, security kinds;
2. where it stays: labelled (also when a provider leaves the first cell empty), only summable columns (port types:
   the bytes only as the real column sum), never on no data (window and CSV);
3. no pseudo rows: '?' (port types), '…' (file transfer reasons), '-' / 'manual' (security) are labelled rows;
   the top hosts sum says it is the sum of the top N, translated;
4. checked with the data of the provider tests (x1) and ten times as much (x10), and with empty data.
The fixtures are those of the provider tests (their setUp). Calls MD<n>xxx, addresses RFC 5737.
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import csv
import io
import tkinter as tk
import unittest

from core.statistics.csv_export import write as write_csv
from core.statistics.types import ROW_MANUAL, ROW_NO_SERVICE, ROW_REST, Table
from fnc.str_fnc import get_strTab


def fixture(test_case, cls):
    """ the provider of an existing test class, set up as its tests are (cleanups run with test_case) """
    inst = cls()
    inst.setUp()
    test_case.addCleanup(inst.doCleanups)
    if hasattr(inst, 'tearDown'):
        test_case.addCleanup(inst.tearDown)
    return inst


def kpis(prov, start, end):
    return {k.id: k.value for k in prov.kpis(start, end)}


class TestDroppedWhereTheKpisSum(unittest.TestCase):
    """ rule 1: the table has no total row, its columns add up to the KPI boxes of the same view """

    def test_aprs_types_and_decisions(self):
        from test_statistics_aprs_traffic import H0, NOW, TestWithRing
        prov = fixture(self, TestWithRing).prov
        types, dec = prov.table('types', H0, NOW), prov.table('decisions', H0, NOW)
        self.assertIsNone(types.total)
        self.assertIsNone(dec.total)
        self.assertEqual(sum(r[1] for r in types.rows), kpis(prov, H0, NOW)['rx'])

    def test_automation_rules_and_actions(self):
        from test_statistics_automation import H0, TestAutomationProvider
        inst = fixture(self, TestAutomationProvider)
        prov, now = inst.prov, inst.now
        rules, actions = prov.table('rules', H0, now), prov.table('actions', H0, now)
        self.assertIsNone(rules.total)
        self.assertIsNone(actions.total)
        got = kpis(prov, H0, now)
        self.assertEqual(sum(r[4] for r in rules.rows), got['fired'])
        self.assertEqual(sum(r[5] for r in rules.rows), got['brake'])
        self.assertEqual(sum(r[3] for r in actions.rows), got['actions'])
        self.assertEqual(sum(r[4] for r in actions.rows), got['action_errors'])

    def test_extproc_instances_no_runtime_sum(self):
        import time
        from core.statistics.extproc_provider import ExtProcStatProvider
        from test_ext_process_stat_hourly import TestExtProcStatHourly
        inst = fixture(self, TestExtProcStatHourly)
        inst.mgr.start('dw1')
        inst.run_for(6)
        prov = ExtProcStatProvider(get_manager=lambda: inst.mgr)
        now = time.time()
        table = prov.table('instances', now - 3600, now)
        self.assertTrue(table.rows)
        self.assertIsNone(table.total)

    def test_log_sources(self):
        from test_statistics_log_ring import NOW, TestProvider
        prov = fixture(self, TestProvider).prov
        table = prov.table('sources', NOW - 86400, NOW)
        self.assertIsNone(table.total)
        got = kpis(prov, NOW - 86400, NOW)
        self.assertEqual((sum(r[1] for r in table.rows), sum(r[2] for r in table.rows)), (got['warn'], got['alarm']))

    def test_mesh_ports_and_nodes(self):
        from test_statistics_mesh import TestMeshProvider
        inst = fixture(self, TestMeshProvider)
        prov, now = inst.prov, inst.now
        self.assertIsNone(prov.table('ports', now - 3600, now).total)
        nodes = prov.table('nodes', now - 3600, now)
        self.assertEqual(nodes.total[0], f'Total {len(nodes.rows)}')       # a count of real nodes stays

    def test_security_kinds(self):
        from test_security_stat_provider import H0, NOW, StatCase
        prov = fixture(self, StatCase).prov
        start = H0 - 48 * 3600
        kinds = prov.table('kinds', start, NOW)
        self.assertTrue(kinds.rows)
        self.assertIsNone(kinds.total)
        self.assertEqual(sum(r[2] for r in kinds.rows), kpis(prov, start, NOW)['events'])


class TestLabelledAndOnlySums(unittest.TestCase):
    """ rule 2: a total row that stays is labelled and adds up only what can be added up """

    def port(self):
        from test_statistics_port_provider import T, TestPortProvider
        inst = fixture(self, TestPortProvider)
        return inst, T

    def test_port_types_labelled_bytes_are_the_column_sum(self):
        inst, t = self.port()
        tab = inst.prov.table('types', t, t + 3 * 3600)
        self.assertEqual(tab.total[0], 'Total')
        self.assertEqual(tab.total[1], sum(r[1] for r in tab.rows))
        self.assertEqual(tab.total[2], sum(r[2] for r in tab.rows))     # not DATA_W_HEADER
        self.assertIsNone(tab.total[4])                                 # an average is never summed
        self.assertNotIn('?', [r[0] for r in tab.rows])

    def test_port_types_rest_row_labelled_bytes_empty(self):
        inst, t = self.port()
        from stat_fake import row
        inst.mh.rows[0].append(row('2026-12-19 10:07:00', 0, N_pack=7))        # 7 frames of no known type
        tab = inst.prov.table('types', t, t + 3 * 3600)
        rest = [r for r in tab.rows if r[0] == ROW_REST]
        self.assertEqual(len(rest), 1, tab.rows)
        self.assertEqual(rest[0][1], 4)         # 7 more frames, 3 of the type counters were already past N_pack
        self.assertEqual(tab.total[1], sum(r[1] for r in tab.rows))
        self.assertIsNone(tab.total[2])         # the rest has no bytes: no column sum to show

    def test_port_kinds_labelled(self):
        from test_statistics_port_provider import T, TestPortKinds
        inst = fixture(self, TestPortKinds)
        tab = inst.prov.table('port_kinds', T, inst.now)
        self.assertEqual(tab.total, ['Total', 3, 15, 3, 2, 3])

    def test_no_total_on_no_data(self):
        inst, t = self.port()
        far = t + 400 * 86400
        self.assertIsNone(inst.prov.table('types', far, far + 3600).total)
        self.assertIsNone(inst.prov.table('ports', far, far + 3600).total)

    def test_top_hosts_say_top_n(self):
        from test_security_stat_provider import H0, NOW, StatCase
        prov = fixture(self, StatCase).prov
        hosts = prov.table('top_hosts', H0 - 48 * 3600, NOW)
        key, n = hosts.total[0].split('|')
        self.assertEqual((key, int(n)), ('stat_sec_top_sum', len(hosts.rows)))
        self.assertEqual(hosts.total[1], sum(r[1] for r in hosts.rows))
        for lang in range(11):
            text = get_strTab('stat_sec_top_sum', lang).format(n)
            self.assertIn(n, text, lang)
            self.assertNotIn('newest', get_strTab('stat_sec_top_sum_cut', lang) if lang != 1 else '', lang)


class TestPseudoRows(unittest.TestCase):
    """ rule 3: no unexplained helper keys as rows """

    def test_ft_overflow_reason(self):
        from core.statistics.ft_stats import MAX_REASONS, OVERFLOW_REASON
        from test_statistics_filetransfer import TestFtProvider
        inst = fixture(self, TestFtProvider)
        stats = inst.stats
        stats._reasons.clear()
        for idx in range(MAX_REASONS):
            stats._reasons[f'reason {idx}'] = 1
        stats._reasons[OVERFLOW_REASON] = 3
        rows = inst.prov.table('reasons', inst.now - 3600, inst.now).rows
        self.assertIn([ROW_REST, 3], rows)
        self.assertNotIn(OVERFLOW_REASON, [r[0] for r in rows])

    def test_security_no_service_and_manual(self):
        from test_security_stat_provider import H0, NOW, StatCase
        inst = fixture(self, StatCase)
        inst.write('actions', [{'t': H0 - 24 * 3600 + 120, 'action': 'ban', 'key': '198.51.100.9', 'until': 0},
                               {'t': H0 - 24 * 3600 + 130, 'action': 'alert', 'ip': '198.51.100.9'}])
        start = H0 - 48 * 3600
        rules = [r[0] for r in inst.prov.table('ban_rules', start, NOW).rows]
        self.assertIn(ROW_MANUAL, rules)
        self.assertNotIn('manual', rules)
        services = [r[0] for r in inst.prov.table('services', start, NOW).rows]
        self.assertIn(ROW_NO_SERVICE, services)
        self.assertNotIn('-', services)

    def test_security_manual_source_is_labelled(self):
        from test_security_stat_provider import H0, NOW, StatCase
        inst = fixture(self, StatCase)
        inst.write('actions', [{'t': H0 - 24 * 3600 + 140, 'action': 'ban', 'key': '198.51.100.10', 'until': 9,
                                'source': 'manual'}])                    # admin / CLI ban by hand
        rules = [r[0] for r in inst.prov.table('ban_rules', H0 - 48 * 3600, NOW).rows]
        self.assertIn(ROW_MANUAL, rules)
        self.assertNotIn('manual', rules)

    def test_labels_in_every_language(self):
        for key in (ROW_REST, ROW_NO_SERVICE, ROW_MANUAL, 'stat_win_total'):
            texts = [get_strTab(key, lang) for lang in range(11)]
            self.assertTrue(all(t and t != key for t in texts), key)
        self.assertEqual(get_strTab('stat_win_total', 2), 'Totaal')      # NL was the English 'Total'
        self.assertEqual(get_strTab('stat_win_total', 0), 'Summe')


class TestInflated(unittest.TestCase):
    """ rule 4: ten times the data - still no total where the KPIs sum, labelled where it stays """

    def test_port_types_x10(self):
        from test_statistics_port_provider import T, TestPortProvider
        inst = fixture(self, TestPortProvider)
        for pid in list(inst.mh.rows):
            inst.mh.rows[pid] = inst.mh.rows[pid] * 10
        tab = inst.prov.table('types', T, T + 3 * 3600)
        self.assertEqual(tab.total[0], 'Total')
        self.assertEqual(tab.total[1], sum(r[1] for r in tab.rows))
        self.assertEqual(tab.total[2], sum(r[2] for r in tab.rows))

    def test_aprs_x10(self):
        from test_statistics_aprs_traffic import H0, NOW, TestWithRing
        inst = fixture(self, TestWithRing)
        for _ in range(9):
            for hour in range(4):
                inst.st.at(hour, 'rx_rf', 'type:pos')
        types = inst.prov.table('types', H0, NOW)
        self.assertIsNone(types.total)
        self.assertEqual(sum(r[1] for r in types.rows), kpis(inst.prov, H0, NOW)['rx'])


class TestCsv(unittest.TestCase):
    def rows(self, table):
        out = io.StringIO()
        write_csv(out, table)
        return list(csv.reader(io.StringIO(out.getvalue())))

    def test_helper_rows_and_key_label_readable(self):
        got = self.rows(Table('t', [[ROW_REST, 2], [ROW_NO_SERVICE, 1], [ROW_MANUAL, 1]],
                              total=['stat_sec_top_sum|3', 4]))
        self.assertEqual(got, [['other', '2'], ['no service', '1'], ['manual', '1'], ['Total', '4']])

    def test_only_a_labelled_total_and_never_on_no_data(self):
        self.assertEqual(self.rows(Table('t', [['a', 1], ['b', 2]], total=['Total', 3]))[-1], ['Total', '3'])
        self.assertEqual(self.rows(Table('t', [['a', 1], ['b', 2]], total=['', 3])), [['a', '1'], ['b', '2']])
        self.assertEqual(self.rows(Table('t', [], total=['Total', 0])), [])


class TestWindowTable(unittest.TestCase):
    def setUp(self):
        try:
            self.root = tk.Tk()
        except tk.TclError as ex:
            self.skipTest(f'no display: {ex}')
        self.root.withdraw()

    def tearDown(self):
        if hasattr(self, 'root'):
            self.root.destroy()

    def cells(self, table, lang=0):
        from gui.plots.statistic.panels import TablePanel
        tdef = {'id': 't', 'columns': [{'id': 'k', 'title_key': 'k', 'unit': 'text'},
                                       {'id': 'n', 'title_key': 'n', 'unit': 'count'}]}
        panel = TablePanel(self.root, tdef, lambda k: get_strTab(k, lang))
        panel.pack()
        panel.set_data(table)
        tree = panel.tree.tree
        return [tuple(tree.item(i, 'values')) for i in tree.get_children('')]

    def test_pie_and_bars_label_helper_rows(self):
        from gui.plots.statistic.panels import ChartPanel
        panel = ChartPanel.__new__(ChartPanel)
        panel._tr = lambda k: get_strTab(k, 0)
        values, labels = panel._pie_rows(Table('types', [['I', 5], [ROW_REST, 2]]))
        self.assertEqual(labels, ['I', 'übrige'])
        self.assertEqual(panel._row_label(ROW_NO_SERVICE), 'ohne Dienst')
        self.assertEqual(panel._row_label(7), '7')

    def test_no_total_row_on_no_data(self):
        self.assertEqual(self.cells(Table('t', [], total=['Total', 0])), [])

    def test_an_unlabelled_total_gets_the_label(self):
        self.assertEqual(self.cells(Table('t', [['a', 1]], total=['', 1]))[-1], ('Summe', '1'))

    def test_key_label_with_args_and_helper_rows(self):
        got = self.cells(Table('t', [[ROW_REST, 2], [ROW_NO_SERVICE, 1], [ROW_MANUAL, 1]],
                               total=['stat_sec_top_sum|3', 4]), lang=0)
        self.assertEqual(got, [('übrige', '2'), ('ohne Dienst', '1'), ('manuell (ohne Regel)', '1'),
                               ('Summe der Top 3', '4')])


if __name__ == '__main__':
    unittest.main()
