"""
R66 (user 2026-12-26): MH, LMH, AXIP and the DX list at the node/box prompt save bytes on the air. Columns as wide
as this output needs, no blank at the end of a line, columns aligned. Byte limits for 20 entries as a ratchet
(R65 had MH 551, LMH 1366, AXIP 1143, DX list 1414 bytes for the same entries). Invented calls MD<n>xxx.
"""
import re
import unittest
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import MagicMock

import cli  # noqa: F401
from cli_fake import make_cli

LIMITS = {'MH': 460, 'LMH': 1240, 'AXIP': 770, 'DXL': 1140}
AGES = [5, 40, 75, 400, 3700, 7300, 40000, 90000, 200000, 700000]


def module():
    now = datetime.now()
    mh = {}
    for i in range(20):
        call = f'MD{i % 9 + 1}{"ABCDEFGHIJKLMNOPQRST"[i]}{"X" * (i % 3)}' + ('-%d' % (i % 16) if i % 4 else '')
        mh[call] = SimpleNamespace(own_call=call, port_id=[0, 1, 10][i % 3], route=['MD9DIG'] if i % 5 == 0 else [],
                                   last_seen=now - timedelta(seconds=AGES[i % 10] * (1 + i // 10)), pac_n=i * 37 % 1000)
    c, _ = make_cli('NODE')
    mod = c._my_heard_cmds
    mod._popt_handler = MagicMock()
    mod._popt_handler.get_all_port_ids.return_value = [0, 1, 10]
    mod._popt_handler.get_aprs_ais.return_value = None
    mod._mh = MagicMock()
    mod._mh.get_sort_mh_entry.return_value = mh
    mod._mh.get_AXIP_fm_DB_MH.side_effect = lambda call: (f'192.0.2.{len(call) * 7 % 250}', 10093 + len(call))
    mod._mh.dx_alarm_perma_hist = {
        now - timedelta(minutes=i * 13): dict(ts=now - timedelta(minutes=i * 13), via='MD9DIG' if i % 3 else '',
                                              loc='JO40AA', dist=12.6 * i, typ='NODE' if i % 2 else 'BBS',
                                              port_id=i % 3, call_str=list(mh)[i], reason='new') for i in range(20)}
    mod._user_db = MagicMock()
    mod._user_db.get_entry.side_effect = lambda call, add_new=False: (
        SimpleNamespace(LOC='JO40AA', Distance=len(call) * 11.3, TYP='NODE') if len(call) % 2 else None)
    return mod


def outputs():
    mod = module()
    return {'MH': mod._get_mh_out_cli(max_ent=20), 'LMH': mod._get_mh_long_out_cli(max_ent=20),
            'AXIP': mod._get_axip_out_cli(max_ent=20), 'DXL': mod._get_alarm_out_cli(max_ent=20)}


def lines(text):
    return [line for line in text.split('\r') if line]


class TestCompactLists(unittest.TestCase):
    def setUp(self):
        self.out = outputs()

    def test_no_blank_at_a_line_end(self):
        for name, text in self.out.items():
            for line in lines(text):
                self.assertFalse(line.endswith(' '), f'{name}: {line!r}')

    def test_byte_ratchet(self):
        for name, text in self.out.items():
            self.assertLessEqual(len(text.encode()), LIMITS[name], name)

    def test_calls_aligned(self):
        """ every call starts in the same column (MH: in each of the two halves) """
        for name, text in self.out.items():
            starts = set()
            for line in lines(text)[0 if name == 'MH' else 1:]:
                found = [m.start() for m in re.finditer(r'MD\d[A-Z]', line) if not line.startswith('MD9DIG', m.start())]
                starts.update(found if name == 'MH' else found[:1])
            self.assertEqual(len(starts), 2 if name == 'MH' else 1, (name, starts, text))

    def test_time_right_aligned(self):
        for name, col in (('LMH', 0), ('DXL', 0)):
            ends = {len(line.split()[col]) + (len(line) - len(line.lstrip(' '))) for line in lines(self.out[name])[1:]}
            self.assertEqual(len(ends), 1, name)

    def test_header_over_its_columns(self):
        head, first = lines(self.out['LMH'])[:2]
        self.assertTrue(head.startswith('-'))
        self.assertEqual(head.index('Call'), first.index('MD1A'))
        self.assertEqual(head.index('Packets') + len('Packets'), len(first))

    def test_mh_port_without_double_padding(self):
        self.assertIn(' P0 MD1A*', self.out['MH'])
        self.assertNotIn('P:', self.out['MH'])

    def test_two_entries_per_line(self):
        self.assertEqual(len(lines(self.out['MH'])), 10)


if __name__ == '__main__':
    unittest.main()
