"""U7-6 (KOORDINATION>USERDB-52): learned link parameters of a peer as text, Tk-free (UserDB/peer_params_view.py) -
rows per parameter with confidence, "at least" for lower bounds, XID, ports, info line, texts in 11 languages.
Calls invented (MD<n>xxx)."""
import unittest

from cfg.constant import LANG_IND
from cfg.string_tab_userdb import STR_TABLE_USERDB
from UserDB import peer_params as pp
from UserDB import peer_params_view as pv

NOW = 1_800_000_000
EN = 1


def fmt(epoch):
    return f'T{int(epoch)}'


def record(port=0, links=6, **kw):
    rec = pp.empty_record('MD2XYZ', port, now=NOW - 1000)
    rec['links'] = links
    rec['last_seen'] = NOW
    for i in range(6):
        rec['samples']['t1'].append([4.0 + i * 0.2, 1.0, NOW - 600 + i, i])
        rec['samples']['resp'].append([0.4, 0.5, NOW - 500 + i, i])
    rec.update(kw)
    return pp.normalize(rec)


class RowsTest(unittest.TestCase):
    def test_rows_in_order_with_texts(self):
        rows = pv.table_rows(record(maxframe_min=4, paclen_min=236), EN, fmt, NOW)
        self.assertEqual(['T1', 'Response time', 'T3', 'N2', 'MaxFrame', 'Paclen'], [r[0] for r in rows])
        t1 = rows[0]
        self.assertTrue(t1[1].startswith('4.'), t1)
        self.assertTrue(t1[1].split(' · ')[0].endswith(' s'), t1)
        self.assertEqual('4.0 s – 5.0 s', t1[2])
        self.assertIn(t1[3], ('sure', 'usable', 'weak', 'unknown'))
        self.assertEqual('6', t1[4])
        self.assertEqual(fmt(NOW - 600 + 5), t1[5])
        self.assertEqual('0.40 s', rows[1][1])                       # below 1 s: two decimals
        self.assertEqual('6', rows[1][4])                            # stored samples, not the weighted n
        self.assertEqual(('T3', '', '', 'unknown', '', ''), rows[2])  # nothing measured
        self.assertEqual('at least 4', rows[4][1])
        self.assertEqual('weak', rows[4][3])
        self.assertEqual('at least 236', rows[5][1])

    def test_xid_wins(self):
        rec = record(maxframe_min=4, xid={'t1_ms': 3000, 'n2': 10, 'window_rx': 7})
        rows = {r[0]: r for r in pv.table_rows(rec, EN, fmt, NOW)}
        self.assertEqual('3.0 s (XID)', rows['T1'][1].split(' · ')[0])
        self.assertEqual('sure', rows['T1'][3])
        self.assertEqual('10 (XID)', rows['N2'][1])
        if pp.value(rec, 'maxframe_min')['source'] == 'xid':
            self.assertNotIn('at least', rows['MaxFrame'][1])

    def test_no_record(self):
        self.assertEqual([], pv.table_rows(None, EN, fmt))
        self.assertEqual('', pv.info_line(None, EN, fmt))

    def test_german(self):
        rows = pv.table_rows(record(paclen_min=128), 0, fmt, NOW)
        self.assertEqual('Antwortzeit', rows[1][0])
        self.assertEqual('mindestens 128', rows[5][1])


class InfoAndPortsTest(unittest.TestCase):
    def test_info_line(self):
        line = pv.info_line(record(modulo=8, dama=True, sw='MD-Node 1.0'), EN, fmt)
        self.assertEqual(f'Modulo 8 · DAMA yes · software MD-Node 1.0 · links 6 · first {fmt(NOW - 1000)} · '
                         f'last {fmt(NOW)}', line)
        line = pv.info_line(record(dama=None, sw=''), EN, fmt)
        self.assertIn('DAMA  ·', line)
        self.assertIn('software  ·', line)

    def test_ports(self):
        recs = [record(port=3), record(port=0), None, record(port=1)]
        self.assertEqual([0, 1, 3], pv.ports(recs))
        self.assertEqual(3, pv.record_for(recs, 3)['port'])
        self.assertIsNone(pv.record_for(recs, 7))
        self.assertEqual([], pv.ports(None))

    def test_empty_text(self):
        self.assertEqual('Not available (no database).', pv.empty_text(EN, available=False))
        self.assertEqual('Nothing learned yet.', pv.empty_text(EN))
        self.assertIn('switched off', pv.empty_text(EN, learning_on=False))


class StringsTest(unittest.TestCase):
    def test_all_languages(self):
        keys = [k for k in STR_TABLE_USERDB if k.startswith('pp_')]
        self.assertGreaterEqual(len(keys), 20)
        for key in keys:
            texts = STR_TABLE_USERDB[key]
            self.assertEqual(len(LANG_IND), len(texts), key)
            self.assertTrue(all(t.strip() for t in texts), key)
        for texts in (STR_TABLE_USERDB['pp_at_least'], STR_TABLE_USERDB['pp_info']):
            counts = {t.count('{}') for t in texts}
            self.assertEqual(1, len(counts), texts)

    def test_level_keys_cover_levels(self):
        for level in pp.LEVELS:
            self.assertIn('pp_level_' + level, STR_TABLE_USERDB)


if __name__ == '__main__':
    unittest.main()
