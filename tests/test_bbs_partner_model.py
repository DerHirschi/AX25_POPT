""" BS3: Tk-free model of the forward partner list and editor (gui/bbs_gui/bbs_settings/partner_model.py),
    test matrix TESTMATRIX_BBS_EINSTELLUNGEN.md 3.1-3.8, 3.11. """
import importlib.util
import os
import types
import unittest

from bbs import bbs_cfg_check as chk
from bbs import bbs_fwd_partner as fp
from cfg.default_config import getNew_BBS_FWD_cfg, getNew_BBS_cfg
from cfg.string_tab_bbs import _DE_EN

_HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_spec = importlib.util.spec_from_file_location(
    'partner_model', os.path.join(_HERE, 'gui', 'bbs_gui', 'bbs_settings', 'partner_model.py'))
pm = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(pm)

PORTS = {0: 'KISSSER', 1: 'AXIP', 2: 'TELNET'}
OWN = ('MD1BBS', 'MD1ABC')


def cfg_with(**partners):
    cfg = getNew_BBS_cfg()
    cfg['user'] = 'MD1BBS'
    cfg['fwd_bbs_cfg'] = {}
    for call, extra in partners.items():
        entry = dict(getNew_BBS_FWD_cfg(), dest_call=call)
        entry.update(extra)
        cfg['fwd_bbs_cfg'][call] = entry
    return cfg


class TestList(unittest.TestCase):
    def test_calls_and_rows(self):
        cfg = cfg_with(MD3BBS={}, MD2BBS=dict(port_id=1))
        cfg['fwd_bbs_cfg']['NOCALL'] = dict(getNew_BBS_FWD_cfg())
        self.assertEqual(pm.partner_calls(cfg), ['MD2BBS', 'MD3BBS'])          # 3.4 placeholder not shown
        rows = pm.list_rows(cfg, {'MD2BBS': dict(state='connected', last_err='')})
        self.assertEqual([(r['call'], r['port_id'], r['state']) for r in rows],
                         [('MD2BBS', 1, 'connected'), ('MD3BBS', 0, '')])


class TestNewCopyRename(unittest.TestCase):
    def test_3_1_new(self):
        cfg = cfg_with()
        cfg['fwd_bbs_cfg']['NOCALL'] = dict(getNew_BBS_FWD_cfg())
        new, err = pm.new_partner(cfg, 'md2bbs-3')
        self.assertEqual(err, '')
        entry = new['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual((entry['dest_call'], entry['fwd_mode'], entry['fwd_in_l4']), ('MD2BBS', 'AUTO', False))
        self.assertNotIn('l4_hint_sent', entry)
        self.assertNotIn('NOCALL', new['fwd_bbs_cfg'])                         # 3.4 never created again
        self.assertNotIn('MD2BBS', cfg['fwd_bbs_cfg'])                          # input unchanged
        self.assertEqual(pm.new_partner(new, 'MD2BBS')[1], 'bbs_err_partner_exists')
        self.assertTrue(pm.new_partner(new, 'X')[1])

    def test_3_2_copy(self):
        cfg = cfg_with(MD2BBS=dict(port_id=1, conn_script=['C MD2BBS'], l4_hint_sent=True, fwd_mode='FBB',
                                   pn_fwd_h_out=['DEU']))
        new, err = pm.copy_partner(cfg, 'MD2BBS', 'MD3BBS')
        self.assertEqual(err, '')
        entry = new['fwd_bbs_cfg']['MD3BBS']
        self.assertEqual((entry['dest_call'], entry['port_id'], entry['conn_script'], entry['fwd_mode'],
                          entry['pn_fwd_h_out']), ('MD3BBS', 1, ['C MD2BBS'], 'FBB', ['DEU']))
        self.assertNotIn('l4_hint_sent', entry)
        entry['conn_script'].append('x')
        self.assertEqual(cfg['fwd_bbs_cfg']['MD2BBS']['conn_script'], ['C MD2BBS'])   # no shared lists
        self.assertEqual(pm.copy_partner(cfg, 'MD9BBS', 'MD3BBS')[1], 'bbs_err_partner_unknown')

    def test_3_3_rename(self):
        sched = dict(getNew_BBS_FWD_cfg()['scheduler_cfg'], repeat_min=42)
        cfg = cfg_with(MD2BBS=dict(scheduler_cfg=sched))
        new, err = pm.rename_partner(cfg, 'MD2BBS', 'MD4BBS')
        self.assertEqual(err, '')
        self.assertEqual(list(new['fwd_bbs_cfg']), ['MD4BBS'])
        self.assertEqual(new['fwd_bbs_cfg']['MD4BBS']['scheduler_cfg']['repeat_min'], 42)

    def test_3_11_delete(self):
        new, err = pm.delete_partner(cfg_with(MD2BBS={}, MD3BBS={}), 'md2bbs')
        self.assertEqual((err, list(new['fwd_bbs_cfg'])), ('', ['MD3BBS']))
        self.assertEqual(pm.delete_partner(new, 'MD2BBS')[1], 'bbs_err_partner_unknown')


class TestFormCollect(unittest.TestCase):
    def test_round_trip_keeps_everything_else(self):
        cfg = cfg_with(MD2BBS=dict(port_id=1, axip_add=('192.0.2.7', 10093), via_calls=['MD5DIG'],
                                   pn_fwd_h_out=['DEU'], future_key='x', l4_hint_sent=True))
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        self.assertEqual((form['axip_host'], form['axip_port'], form['via_calls']), ('192.0.2.7', '10093', 'MD5DIG'))
        self.assertTrue(all(isinstance(v, (str, bool)) for v in form.values()))
        new, errors = pm.collect(cfg, 'MD2BBS', form, PORTS, OWN)
        self.assertEqual(errors, [])
        self.assertEqual(new, cfg)

    def test_change_fields(self):
        cfg = cfg_with(MD2BBS={})
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        form.update(via_calls='md5dig, md6dig', t_o_dead_conn='3', fwd_mode='fbb', noConnect=True)
        new, errors = pm.collect(cfg, 'MD2BBS', form, PORTS, OWN)
        self.assertEqual(errors, [])
        e = new['fwd_bbs_cfg']['MD2BBS']
        self.assertEqual((e['via_calls'], e['t_o_dead_conn'], e['fwd_mode'], e['noConnect']),
                         (['MD5DIG', 'MD6DIG'], 3, 'FBB', True))

    def test_3_5_errors_with_field(self):
        cases = [
            (dict(dest_call='MD7BBS'), 'MD2BBS.dest_call', 'bbs_err_partner_key'),
            (dict(port_id='5'), 'MD2BBS.port_id', 'bbs_err_port_unknown'),
            (dict(port_id='1', axip_host='', axip_port='10093'), 'MD2BBS.axip_add', 'bbs_err_axip_host'),
            (dict(port_id='1', axip_host='192.0.2.7', axip_port='0'), 'MD2BBS.axip_add', 'bbs_err_axip_port'),
            (dict(port_id='1', axip_host='192.0.2.7', axip_port='70000'), 'MD2BBS.axip_add', 'bbs_err_axip_port'),
            (dict(port_id='1', axip_host='192.0.2.7', axip_port='x'), 'MD2BBS.axip_add', 'bbs_err_number'),
            (dict(via_calls=' '.join(f'MD{i}DIG' for i in range(1, 9))), 'MD2BBS.via_calls', 'bbs_err_via_many'),
            (dict(fwd_mode='XYZ'), 'MD2BBS.fwd_mode', 'bbs_err_choice'),
            (dict(t_o_dead_conn='0'), 'MD2BBS.t_o_dead_conn', 'bbs_err_range'),
            (dict(t_o_next_conn='1441'), 'MD2BBS.t_o_next_conn', 'bbs_err_range'),
            (dict(t_o_next_conn='abc'), 'MD2BBS.t_o_next_conn', 'bbs_err_number'),
            (dict(regio='#ABC.DEU'), 'MD2BBS.regio', None),
        ]
        for change, field, key in cases:
            cfg = cfg_with(MD2BBS={})
            form = pm.form_from_cfg(cfg, 'MD2BBS')
            form.update(change)
            new, errors = pm.collect(cfg, 'MD2BBS', form, PORTS, OWN)
            fields = [e[0] for e in errors]
            self.assertIn(field, fields, change)
            self.assertEqual(len(errors), 1, (change, errors))
            if key:
                self.assertEqual(errors[0][1], key, change)
        new, errors = pm.collect(cfg_with(MD1BBS={}), 'MD1BBS', pm.form_from_cfg(cfg_with(MD1BBS={}), 'MD1BBS'),
                                 PORTS, OWN)
        self.assertEqual([e[1] for e in errors], ['bbs_err_partner_own'])

    def test_3_7_password_warning_only(self):
        cfg = cfg_with(MD2BBS=dict(sf_pw_type='MD5'))
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        self.assertFalse(any('pw' in k and k != 'sf_pw_type' for k in form))     # never a password field
        _new, errors = pm.collect(cfg, 'MD2BBS', form, PORTS, OWN, has_bbs_pw=lambda c: False)
        self.assertEqual(errors, [])
        self.assertEqual(pm.warnings(cfg, 'MD2BBS', PORTS, OWN, has_bbs_pw=lambda c: False),
                         [('MD2BBS.sf_pw_type', 'bbs_warn_sf_pw_missing', 'MD2BBS')])
        self.assertEqual(pm.warnings(cfg, 'MD2BBS', PORTS, OWN, has_bbs_pw=lambda c: True), [])
        off = cfg_with(MD2BBS={})
        self.assertEqual(pm.warnings(off, 'MD2BBS', PORTS, OWN, has_bbs_pw=lambda c: False), [])

    def test_texts_exist(self):
        for key in ('bbs_err_partner_exists', 'bbs_err_partner_unknown', 'bbs_warn_sf_pw_missing',
                    'bbs_err_number', 'bbs_err_range', 'bbs_err_choice', 'bbs_err_port_unknown'):
            self.assertIn(key, _DE_EN, key)


class TestBS3Additions(unittest.TestCase):
    """ MULTICAST>BBS-5: pn_fwd_alter_path in the editor, has_bbs_pw for the window, texts """
    def test_alter_path_in_form(self):
        cfg = cfg_with(MD2BBS=dict(pn_fwd_alter_path=True))
        form = pm.form_from_cfg(cfg, 'MD2BBS')
        self.assertTrue(form['pn_fwd_alter_path'])
        form['pn_fwd_alter_path'] = False
        new, errors = pm.collect(cfg, 'MD2BBS', form, PORTS, OWN)
        self.assertEqual(errors, [])
        self.assertFalse(new['fwd_bbs_cfg']['MD2BBS']['pn_fwd_alter_path'])

    def test_has_bbs_pw_yes_no_only(self):
        import functools
        import logging
        from bbs.bbs_fwd_pw import has_bbs_pw
        users = {'MD2BBS': types.SimpleNamespace(bbs_pw='secret-test'), 'MD3BBS': types.SimpleNamespace(bbs_pw='')}
        db = types.SimpleNamespace(get_entry=lambda call, add_new=False: users.get(call))
        fnc = functools.partial(has_bbs_pw, db)
        self.assertIs(fnc('md2bbs-1'), True)
        self.assertIs(fnc('MD3BBS'), False)
        self.assertIs(fnc('MD9BBS'), False)
        bad = types.SimpleNamespace(get_entry=lambda call, add_new=False: 1 / 0)
        logging.disable(logging.CRITICAL)
        self.addCleanup(logging.disable, logging.NOTSET)
        self.assertIs(has_bbs_pw(bad, 'MD2BBS'), False)
        cfg = cfg_with(MD2BBS=dict(sf_pw_type='MD5'), MD3BBS=dict(sf_pw_type='MD5'))
        self.assertEqual(pm.warnings(cfg, 'MD2BBS', PORTS, OWN, fnc), [])
        self.assertEqual(len(pm.warnings(cfg, 'MD3BBS', PORTS, OWN, fnc)), 1)

    def test_texts_bs3(self):
        keys = ['bbs_tab_partner', 'bbs_p_none', 'bbs_p_delete_confirm', 'bbs_p_pw_missing', 'bbs_lbl_axip_port',
                'bbs_lbl_pn_fwd_alter_path'] + [f'bbs_tip_{f}' for f in (
                    'dest_call', 'via_calls', 'axip_add', 'port_id', 'fwd_mode', 'sf_pw_type', 'reverseFWD',
                    'noConnect', 't_o_next_conn', 't_o_dead_conn', 't_o_increment', 'fwd_in_l4', 'fwd_on_beacon',
                    'pn_fwd_alter_path')]
        for key in keys:
            de, en = _DE_EN[key]
            self.assertTrue(de and en, key)
        self.assertEqual(_DE_EN['bbs_p_delete_confirm'][0].count('{}'), 1)


class TestFieldStates(unittest.TestCase):
    def test_3_8(self):
        st = pm.field_states(dict(fwd_mode='W0RLI', port_id='0', noConnect=True), PORTS)
        self.assertFalse(st['bin_mode'])
        self.assertFalse(st['axip_host'])
        self.assertTrue(st['via_calls'])     # R48 (user): a stale Via must stay deletable with noConnect
        self.assertFalse(st['schedule'])
        st = pm.field_states(dict(fwd_mode='AUTO', port_id='1', noConnect=False), PORTS)
        self.assertTrue(st['bin_mode'] and st['axip_host'] and st['axip_port'] and st['via_calls'] and st['schedule'])


class _Conn:
    def __init__(self, call, port_id, typ='KISSSER', host='', l4=False):
        self.to_call_str = call
        self.port_id = port_id
        self.own_port = types.SimpleNamespace(port_kind='TELNET' if typ == 'TELNET' else '', port_typ=typ)
        self.axip_add = (host, 10093)
        self.circuit = object() if l4 else None
        self.is_local_link = lambda: False
        self.is_incoming_conn = True


class TestAgreesWithForward(unittest.TestCase):
    """ 3.6: what check_partner lets through, why_not_partner accepts for the matching connection """
    def test_table(self):
        cases = [
            (dict(port_id=0, dest_call='MD2BBS-1'), _Conn('MD2BBS-1', 0)),      # SSID: entered as connected
            (dict(port_id=1, axip_add=('192.0.2.7', 10093)), _Conn('MD2BBS', 1, 'AXIP', '192.0.2.7')),
            (dict(port_id=0, fwd_in_l4=True), _Conn('MD2BBS', 0, l4=True)),
        ]
        for extra, conn in cases:
            cfg = cfg_with(MD2BBS=extra)
            errors, _w = chk.check_partner('MD2BBS', cfg['fwd_bbs_cfg']['MD2BBS'], PORTS, OWN)
            self.assertEqual(errors, [], extra)
            self.assertEqual(fp.why_not_partner(cfg['fwd_bbs_cfg']['MD2BBS'], conn), '', extra)
        # an SSID that differs from the connection: accepted (user decision BBS-76), another base call is not
        self.assertEqual(fp.why_not_partner(dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0),
                                            _Conn('MD2BBS-1', 0)), '')
        self.assertTrue(fp.why_not_partner(dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=0),
                                           _Conn('MD2BBT', 0)))
        # AXIP without address: the editor needs one to connect out; incoming N148 accepts it (logged), the
        # switch axip_no_addr_strict refuses it without a password
        bad = dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=1, axip_add=('', 0))
        self.assertTrue(chk.check_partner('MD2BBS', bad, PORTS, OWN)[0])
        self.assertEqual(fp.why_not_partner(bad, _Conn('MD2BBS', 1, 'AXIP', '192.0.2.7')), '')
        self.assertTrue(fp.why_not_partner(dict(bad, axip_no_addr_strict=True),
                                           _Conn('MD2BBS', 1, 'AXIP', '192.0.2.7')))
        telnet = dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBS', port_id=2)
        self.assertTrue(fp.why_not_partner(telnet, _Conn('MD2BBS', 2, 'TELNET')))


class TestSuggestionRows(unittest.TestCase):
    """ PRIO 58c: rows for the 'Suggest partners' list (MULTICAST>BBS-11) """
    SUGS = [dict(kind='direct', subject='MD5BBS', n=50, days=10, share=0.254, hops=3, via='MD3BBS', med_s=7260,
                 how='netrom'),
            dict(kind='direct', subject='MD6BBS', n=20, days=5, share=0.1, hops=2, via='MD3BBS', med_s=None, how='mh'),
            dict(kind='second', subject='ABC.NLD.EU', n=30, via='MD3BBS'),
            dict(kind='partner_bad', subject='MD3BBS', reasons=['dup'], offers=60, dup=55, connects=0, conn_err=0),
            dict(kind='partner_bad', subject='MD4BBS', reasons=['conn'], offers=0, dup=0, connects=12, conn_err=8),
            dict(kind='partner_bad', subject='MD8BBS', reasons=['dup', 'conn'], offers=60, dup=55, connects=12,
                 conn_err=8),
            dict(kind='unknown', subject='X'), dict(kind='direct', subject='')]

    def test_rows(self):
        rows = pm.suggestion_rows(self.SUGS)
        self.assertEqual([(r['kind'], r['subject']) for r in rows],
                         [(h['kind'], h['subject']) for h in self.SUGS[:6]])
        self.assertEqual(rows[0]['info_args'], (50, 10, 25, 3, 'MD3BBS', 121, 'NET/ROM'))
        self.assertEqual((rows[1]['info_key'], rows[1]['info_args'][5:]), ('bbs_suggest_info_direct_nomed', ('MH',)))
        self.assertEqual(rows[0]['actions'], ('accept', 'decline', 'later'))
        self.assertNotIn('accept', rows[2]['actions'])
        self.assertNotIn('accept', rows[3]['actions'])
        self.assertEqual([r['info_key'] for r in rows[3:]],
                         ['bbs_suggest_info_bad_dup', 'bbs_suggest_info_bad_conn', 'bbs_suggest_info_bad_both'])
        self.assertEqual(rows[5]['info_args'], (55, 60, 8, 12))
        self.assertEqual(pm.suggestion_rows(None), [])

    def test_texts_format(self):
        keys = ('bbs_btn_suggest', 'bbs_suggest_title', 'bbs_suggest_hint', 'bbs_suggest_col_kind',
                'bbs_suggest_col_subject', 'bbs_suggest_col_info', 'bbs_suggest_accept', 'bbs_suggest_decline',
                'bbs_suggest_later', 'bbs_suggest_loading', 'bbs_suggest_empty', 'bbs_suggest_error',
                'bbs_suggest_no_bbs')
        for key in keys:
            self.assertIn(key, _DE_EN, key)
        for row in pm.suggestion_rows(self.SUGS):
            for text in _DE_EN[row['kind_key']] + _DE_EN[row['info_key']]:
                text.format(*row['info_args'])          # every placeholder has an argument
            self.assertNotIn('{', _DE_EN[row['info_key']][1].format(*row['info_args']))


if __name__ == '__main__':
    unittest.main()
