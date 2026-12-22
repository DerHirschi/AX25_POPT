"""BS1: rules and models of the BBS settings (bbs/bbs_cfg_check.py, gui/bbs_gui/bbs_settings/*_model.py).

Test matrix DEV-BBS/berichte/TESTMATRIX_BBS_EINSTELLUNGEN.md (Q1-Q6, 1.1-1.8). Invented calls MD<n>xxx,
addresses RFC 5737, ports 10093+n.
"""
import copy
import os
import re
import subprocess
import sys
import unittest

from bbs import bbs_cfg_check as chk
from cfg.default_config import getNew_BBS_cfg
from cfg.string_tab_bbs import _DE_EN
from gui.bbs_gui.bbs_settings import general_model, ports_model

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class TestRules(unittest.TestCase):
    def test_regio_ok(self):
        """ 1.1 """
        for text, norm in (('#HH.DEU.EU', '#HH.DEU.EU'), ('NRW.DEU.EU', 'NRW.DEU.EU'), ('', ''),
                           ('#hh.deu.eu', '#HH.DEU.EU'), ('#SAW.SAA.DEU.EU', '#SAW.SAA.DEU.EU')):
            self.assertEqual(chk.check_regio(text), (norm, ''), text)

    def test_regio_wrong(self):
        """ 1.2 """
        self.assertEqual(chk.check_regio('#HH..EU')[1], 'bbs_err_regio_part')
        self.assertEqual(chk.check_regio('#HH.DEU')[1], 'bbs_err_regio_continent')
        self.assertEqual(chk.check_regio('#H-H.DEU.EU')[1], 'bbs_err_regio_part')
        self.assertEqual(chk.check_regio('#HAMBURG.DEU.EU')[1], 'bbs_err_regio_part')
        self.assertEqual(chk.check_regio('DEU')[1], 'bbs_err_regio_short')

    def test_call(self):
        """ 1.3: like validate_ax25Call, NOCALL is an error """
        self.assertEqual(chk.check_call('md1bbs'), ('MD1BBS', ''))
        self.assertEqual(chk.check_call('MD1BBS-15'), ('MD1BBS-15', ''))
        self.assertEqual(chk.check_call('MD1BBS-16')[1], 'bbs_err_call')
        self.assertEqual(chk.check_call('MD1-B-1')[1], 'bbs_err_call')      # validate_ax25Call would raise
        self.assertEqual(chk.check_call('NOCALL')[1], 'bbs_err_call_missing')
        self.assertEqual(chk.check_call('')[1], 'bbs_err_call_missing')
        self.assertEqual(chk.check_call('MD1BBS-1', ssid=False)[1], 'bbs_err_call_ssid')

    def test_lists(self):
        """ 1.4: comma, spaces, doubles, lower case; order kept """
        self.assertEqual(chk.check_call_list('md2bbs, MD3BBS-1 md2bbs;MD4BBS'), (['MD2BBS', 'MD3BBS', 'MD4BBS'], []))
        self.assertEqual(chk.check_call_list('MD2BBS X'), (['MD2BBS'], ['X']))
        self.assertEqual(chk.check_word_list(['local', 'LOKAL', 'local', 'TOOLONGX', '*']),
                         (['LOCAL', 'LOKAL'], ['TOOLONGX', '*']))

    def test_port_ranges(self):
        """ 1.8 """
        self.assertEqual(chk.check_port_cfg(dict(block_time=3, send_limit=1, conn_limit=1)), [])
        errs = chk.check_port_cfg(dict(block_time='x', send_limit=-1, conn_limit=0))
        self.assertEqual([(f, k) for f, k, _ in errs], [('block_time', 'bbs_err_number'),
                                                        ('send_limit', 'bbs_err_range'),
                                                        ('conn_limit', 'bbs_err_range')])
        self.assertEqual(chk.check_port_cfg(dict(block_time=3, send_limit=1, conn_limit=10)), [])

    def test_partner(self):
        ports = {1: 'KISSSER', 2: 'AXIP'}
        good = dict(dest_call='MD2BBS', port_id=1, via_calls=['MD5DIG'], fwd_mode='AUTO', sf_pw_type='OFF',
                    t_o_dead_conn=5, t_o_next_conn=30)
        self.assertEqual(chk.check_partner('MD2BBS', good, ports, ('MD1BBS',)), ([], []))

        def keys(cfg, key='MD2BBS'):
            return [(f, k) for f, k, _ in chk.check_partner(key, dict(good, **cfg), ports, ('MD1BBS',))[0]]
        self.assertEqual(keys({}, 'MD3BBS'), [('dest_call', 'bbs_err_partner_key')])
        self.assertEqual(keys(dict(dest_call='MD1BBS-2'), 'MD1BBS'), [('dest_call', 'bbs_err_partner_own')])
        self.assertEqual(keys(dict(port_id=9)), [('port_id', 'bbs_err_port_unknown')])
        self.assertEqual(keys(dict(port_id=2, axip_add=('', 0))), [('axip_add', 'bbs_err_axip_host'),
                                                                   ('axip_add', 'bbs_err_axip_port')])
        self.assertEqual(keys(dict(port_id=2, axip_add=('192.0.2.7', 10093))), [])
        self.assertEqual(keys(dict(via_calls=['MD5DIG'] * 8)), [('via_calls', 'bbs_err_via_many')])
        self.assertEqual(keys(dict(fwd_mode='XX', sf_pw_type='RSA')), [('fwd_mode', 'bbs_err_choice'),
                                                                     ('sf_pw_type', 'bbs_err_choice')])
        self.assertEqual(keys(dict(t_o_dead_conn=0)), [('t_o_dead_conn', 'bbs_err_range')])


class TestGeneralModel(unittest.TestCase):
    def cfg(self):
        cfg = getNew_BBS_cfg()
        cfg.update(user='MD1BBS', sysop='MD7SYP', regio='#TST.DEU.EU', unknown_future_key={'a': 1})
        return cfg

    def test_round_trip(self):
        """ Q1/Q2: unchanged form gives the same config, unknown keys stay """
        cfg = self.cfg()
        new, errors = general_model.collect(cfg, general_model.form_from_cfg(cfg))
        self.assertEqual(errors, [])
        self.assertEqual(new, cfg)
        self.assertIsNot(new, cfg)
        new, _errors = general_model.collect(getNew_BBS_cfg(), general_model.form_from_cfg(getNew_BBS_cfg()))
        self.assertEqual(new, getNew_BBS_cfg())

    def test_web_bl_dist_list(self):
        """ web_bl_dist (webmail, DEV-Security M2): a list like local_dist, upper case, bad entries reported """
        cfg = self.cfg()
        form = general_model.form_from_cfg(cfg)
        form['web_bl_dist'] = 'deu, eu  deu w'                 # 'W' is a distributor word, not a call
        new, errors = general_model.collect(cfg, form)
        self.assertEqual((new['web_bl_dist'], errors), (['DEU', 'EU', 'W'], []))
        form['web_bl_dist'] = 'EU #X'
        self.assertEqual(general_model.collect(cfg, form)[1], [('web_bl_dist', 'bbs_err_list_entry', '#X')])
        errors = chk.check_general(dict(cfg, web_bl_dist=['EU', '#X']))[0]
        self.assertIn(('web_bl_dist', 'bbs_err_list_entry', '#X'), errors)

    def test_invalid_user_keeps_the_other_fields(self):
        """ F7 of the old tab: NOCALL lost all other fields silently; now an error and the rest is taken """
        form = general_model.form_from_cfg(self.cfg())
        form.update(user='NOCALL', local_theme='test poptst', regio='#HH.DEU')
        new, errors = general_model.collect(self.cfg(), form)
        self.assertEqual(new['local_theme'], ['TEST', 'POPTST'])
        self.assertEqual({(f, k) for f, k, _ in errors},
                         {('user', 'bbs_err_call_missing'), ('regio', 'bbs_err_regio_continent')})

    def test_pn_auto_path(self):
        """ 1.5: 0/1/2 kept, unknown 7 stays with a warning """
        cfg = self.cfg()
        for value in (0, 1, 2):
            form = general_model.form_from_cfg(dict(cfg, pn_auto_path=value))
            self.assertEqual(general_model.collect(cfg, form)[0]['pn_auto_path'], value)
        odd = dict(cfg, pn_auto_path=7)
        new, errors = general_model.collect(odd, general_model.form_from_cfg(odd))
        self.assertEqual((new['pn_auto_path'], errors), (7, []))
        self.assertIn(('pn_auto_path', 'bbs_warn_unknown_value', 7), general_model.warnings(odd))

    def test_sysop_is_box_warning(self):
        """ 1.6 """
        self.assertEqual(general_model.warnings(dict(self.cfg(), sysop='MD1BBS-1')),
                         [('sysop', 'bbs_warn_sysop_is_box', 'MD1BBS-1')])
        self.assertEqual(general_model.warnings(self.cfg()), [])


class TestPortsModel(unittest.TestCase):
    TYPES = {0: 'KISSSER', 1: 'AXIP', 2: 'TELNET', 3: 'INTERN', 4: 'TNC-EMU-TCP-SRV'}

    def test_only_radio_ports_hidden_entries_stay(self):
        """ 1.7 """
        cfg = getNew_BBS_cfg()
        cfg['fwd_port_cfg'] = {0: dict(block_time=3, send_limit=1, conn_limit=1, extra='x'),
                               2: dict(block_time=9, send_limit=9, conn_limit=9)}
        form = ports_model.form_from_cfg(cfg, self.TYPES)
        self.assertEqual(sorted(form), [0, 1])
        new, errors = ports_model.collect(cfg, form)
        self.assertEqual(errors, [])
        self.assertEqual(new['fwd_port_cfg'][2], cfg['fwd_port_cfg'][2])
        self.assertEqual(new['fwd_port_cfg'][0]['extra'], 'x')
        # port 1 is AXIP: the factory values of an IP link (R43)
        self.assertEqual(new['fwd_port_cfg'][1], dict(block_time=3, send_limit=0, conn_limit=2))

    def test_range_errors_keep_old_value(self):
        cfg = getNew_BBS_cfg()
        cfg['fwd_port_cfg'] = {0: dict(block_time=3, send_limit=1, conn_limit=1)}
        form = ports_model.form_from_cfg(cfg, self.TYPES)
        form[0].update(conn_limit='0', send_limit='abc')
        new, errors = ports_model.collect(copy.deepcopy(cfg), form)
        self.assertEqual({(f, k) for f, k, _ in errors}, {('0.conn_limit', 'bbs_err_range'),
                                                          ('0.send_limit', 'bbs_err_number')})
        self.assertEqual(new['fwd_port_cfg'][0], cfg['fwd_port_cfg'][0])


class TestTextsAndImports(unittest.TestCase):
    def test_every_key_has_a_text(self):
        """ Q6: every key the rules and models can return is in the string table (DE and EN) """
        src = ''
        for path in ('bbs/bbs_cfg_check.py', 'gui/bbs_gui/bbs_settings/general_model.py',
                     'gui/bbs_gui/bbs_settings/ports_model.py'):
            with open(os.path.join(ROOT, *path.split('/')), encoding='utf-8') as f:
                src += f.read()
        keys = set(re.findall(r"'(bbs_(?:err|warn)_[a-z_]+)'", src))
        self.assertGreater(len(keys), 10)
        for key in sorted(keys):
            self.assertIn(key, _DE_EN, key)
            self.assertTrue(all(_DE_EN[key]), key)
        for field in general_model.FIELDS + ports_model.FIELDS:
            self.assertIn(f'bbs_tip_{field}', _DE_EN, field)

    def test_no_tk(self):
        """ Q4: the rules and models load in a process where tkinter cannot be imported """
        # gui/__init__.py itself loads Tk (matplotlib): the model files are loaded by path, without the package
        code = ("import sys, importlib.util as u; sys.modules['tkinter'] = None; sys.modules['_tkinter'] = None\n"
                "import bbs.bbs_cfg_check\n"
                "for name in ('general_model', 'ports_model'):\n"
                "    spec = u.spec_from_file_location(name, f'gui/bbs_gui/bbs_settings/{name}.py')\n"
                "    spec.loader.exec_module(u.module_from_spec(spec))\n"
                "print('ok')")
        res = subprocess.run([sys.executable, '-c', code], cwd=ROOT, capture_output=True, text=True, timeout=120,
                             env=dict(os.environ, POPT_LOG_LEVEL='CRITICAL'))
        self.assertEqual(res.stdout.strip().splitlines()[-1:], ['ok'], res.stderr[-2000:])



class TestBalanceHours58d(unittest.TestCase):
    def test_form_and_bounds(self):
        cfg = getNew_BBS_cfg()
        form = general_model.form_from_cfg(cfg)
        self.assertEqual(form['fwd_balance_fail_h'], '6')
        for raw, value, err in (('12', 12, ''), ('1', 1, ''), ('168', 168, ''), ('0', 6, 'bbs_err_range'),
                                ('169', 6, 'bbs_err_range'), ('x', 6, 'bbs_err_number')):
            new, errors = general_model.collect(cfg, dict(form, fwd_balance_fail_h=raw))
            self.assertEqual(new['fwd_balance_fail_h'], value, raw)
            self.assertEqual([e[1] for e in errors if e[0] == 'fwd_balance_fail_h'], [err] if err else [], raw)


if __name__ == '__main__':
    unittest.main()
