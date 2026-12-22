"""PRIO 58e FWDNEG: drafts in the partner tab model (gui/bbs_gui/bbs_settings/partner_model.py) and the texts.
Nothing is stored without the sysop's click (doc/protokolle/bbs_fwdneg.md 3.3, 6.2). Invented calls only."""
import unittest

from cfg.string_tab_bbs import STR_TABLE_BBS
from gui.bbs_gui.bbs_settings import partner_model as pm


def draft(**kw):
    d = dict(call='MD2BBS', side='B', haddr='MD2BBS.#AB.DEU.EU', path=['MD5BBS'], bin=['B'], pn=True, bl=True,
             dist_out=['eu'], topic_out=[], window='', source='fwdneg', time=100.0)
    d.update(kw)
    return d


class Rows(unittest.TestCase):
    def test_rows_newest_first_bad_left_out(self):
        rows = pm.fwdneg_rows([draft(), draft(call='MD3BBS', time=200.0, bin=[], pn=False), {'call': ''}, 'x',
                               draft(call='NO CALL')])
        self.assertEqual([r['call'] for r in rows], ['MD3BBS', 'MD2BBS'])
        self.assertEqual(rows[1]['info_args'], ('+', '+', 'B', 'EU', '*', 'MD2BBS.#AB.DEU.EU'))
        self.assertEqual(rows[0]['info_args'][:3], ('-', '+', '-'))
        self.assertEqual(rows[1]['path'], ['MD5BBS'])
        self.assertEqual(rows[1]['actions'], ('take', 'reject'))
        self.assertEqual(STR_TABLE_BBS[rows[0]['info_key']][0].count('{}'), len(rows[0]['info_args']))


class Take(unittest.TestCase):
    def cfg(self):
        return {'fwd_bbs_cfg': {'MD4BBS': {'dest_call': 'MD4BBS', 'regio': '#XY.DEU.EU', 'pn_fwd': False,
                                           'via_calls': ['MD9DIG'], 'bl_dist_out': ['DL']}}}

    def test_new_partner_prefilled(self):
        cfg = self.cfg()
        new, err = pm.partner_from_draft(cfg, draft())
        self.assertEqual(err, '')
        entry = new['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual((entry['pn_fwd'], entry['bl_fwd'], entry['bl_dist_out'], entry['bl_top_out'],
                          entry['bin_mode'], entry['regio'], entry['fwd_mode']),
                         (True, True, ['EU'], [], True, '#AB.DEU.EU', 'AUTO'))
        self.assertEqual(cfg, self.cfg())                                   # nothing changed in place

    def test_existing_partner_keeps_other_fields(self):
        new, err = pm.partner_from_draft(self.cfg(), draft(call='MD4BBS', haddr='MD4BBS.#ZZ.DEU.EU', bin=[]))
        entry = new['fwd_bbs_cfg']['MD4BBS']
        self.assertEqual(err, '')
        self.assertEqual((entry['pn_fwd'], entry['bl_dist_out'], entry['via_calls'], entry['regio'],
                          entry['bin_mode']), (True, ['EU'], ['MD9DIG'], '#XY.DEU.EU', False))

    def test_path_window_and_foreign_haddr_not_taken(self):
        new, _ = pm.partner_from_draft(self.cfg(), draft(haddr='MD7BBS.#AB.DEU.EU', window='22:00-06:00'))
        entry = new['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual(entry['regio'], '')                                # H address of another call
        self.assertNotIn('window', entry)
        self.assertEqual(entry.get('via_calls'), [])                        # PATH is never a connect path (6.5)
        for haddr in ('MD2BBS', 'MD2BBS.#A B', ''):
            with self.subTest(haddr=haddr):
                new, _ = pm.partner_from_draft(self.cfg(), draft(haddr=haddr))
                self.assertEqual(new['fwd_bbs_cfg']['MD2BBS']['regio'], '')

    def test_bad_call(self):
        cfg = self.cfg()
        new, err = pm.partner_from_draft(cfg, draft(call='X'))
        self.assertTrue(err)
        self.assertEqual(new, cfg)


class Texts(unittest.TestCase):
    KEYS = ('bbs_fwdneg_btn', 'bbs_fwdneg_tip', 'bbs_fwdneg_kind_auth', 'bbs_fwdneg_kind_code', 'bbs_fwdneg_code_btn',
            'bbs_fwdneg_code_text', 'bbs_fwdneg_drafts', 'bbs_fwdneg_info', 'bbs_fwdneg_take', 'bbs_fwdneg_reject',
            'bbs_fwdneg_started', 'bbs_fwdneg_not_started', 'bbs_lbl_fwdneg_accept', 'bbs_tip_fwdneg_accept',
            'bbs_lbl_fwdneg_send_path', 'bbs_lbl_fwdneg_block')

    def test_all_languages(self):
        for key in self.KEYS:
            with self.subTest(key=key):
                row = STR_TABLE_BBS[key]
                self.assertEqual(len(row), 11)
                self.assertGreaterEqual(len(set(row[2:])), 8)              # translated (ES = PT for 'Descartar')
                self.assertEqual({t.count('{}') for t in row}, {row[0].count('{}')})


if __name__ == '__main__':
    unittest.main()
