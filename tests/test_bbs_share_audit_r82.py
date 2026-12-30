"""
KOORDINATION>BBS-263/266, SECURITY>BBS-136 (user 29.12.: no step-up for sharing): the sharing switches of the box
(netx, netx_routes, netx_links, netx_udb per partner; netx_tell_ip_links, wp_server of the box) - one list
(bbs_share_audit.SHARING) and one audit line per change, with key, partner, old -> new, account and way, on every
way: BBS.apply_cfg (GUI, bbs.cfg_apply, wizard), bbs.netx_set, cfg.set / cfg.patch / cfg.set_many, cfg.import.
On and off alike; a counter test without the list is silent. bbs.netx_set asks no step-up any more. Invented calls
MD<n>xxx, RFC 5737 addresses only.
"""
import cli  # noqa: F401  (import order)
import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from bbs import bbs_share_audit as sa
from cfg.default_config import getNew_BBS_cfg, getNew_BBS_FWD_cfg
from core.ui_port.actor import running


def base_cfg():
    cfg = getNew_BBS_cfg()
    cfg.update(user='MD1BBS', sysop='MD7SYP', regio='#TST.DEU.EU', wp_server=False, netx_tell_ip_links=False)
    cfg['fwd_bbs_cfg'] = {'MD2BBX': dict(getNew_BBS_FWD_cfg(), dest_call='MD2BBX', port_id=1, netx=False,
                                         netx_routes=False, netx_links=False, netx_udb=False)}
    cfg['fwd_port_cfg'] = {1: dict(block_time=3, send_limit=1, conn_limit=1)}
    return cfg


def lines(sec):
    return [c.kwargs for c in sec.audit.call_args_list if c.args == ('bbs', 'sharing_set')]


class Changes(unittest.TestCase):
    def test_list_is_the_spec(self):
        self.assertEqual(sa.SHARING, {'netx', 'netx_routes', 'netx_links', 'netx_udb', 'netx_tell_ip_links',
                                      'wp_server'})

    def test_each_key_on_and_off(self):
        for key in sa.SHARING_PARTNER:
            old = base_cfg()
            new = copy.deepcopy(old)
            new['fwd_bbs_cfg']['MD2BBX'][key] = True
            with self.subTest(key=key):
                self.assertEqual(sa.changes(old, new), [('MD2BBX', key, False, True)])
                self.assertEqual(sa.changes(new, old), [('MD2BBX', key, True, False)])
        for key in sa.SHARING_BOX:
            old = base_cfg()
            new = dict(old, **{key: True})
            with self.subTest(key=key):
                self.assertEqual(sa.changes(old, new), [('', key, False, True)])
                self.assertEqual(sa.changes(new, old), [('', key, True, False)])

    def test_new_renamed_and_removed_partner(self):
        old = base_cfg()
        new = copy.deepcopy(old)
        new['fwd_bbs_cfg']['MD3BBS'] = dict(getNew_BBS_FWD_cfg(), dest_call='MD3BBS', netx=True)
        self.assertEqual(sa.changes(old, new), [('MD3BBS', 'netx', sa.GONE, True)])
        on = copy.deepcopy(old)
        on['fwd_bbs_cfg']['MD2BBX']['netx_links'] = True
        renamed = copy.deepcopy(on)
        renamed['fwd_bbs_cfg']['MD4BBS'] = renamed['fwd_bbs_cfg'].pop('MD2BBX')
        self.assertEqual(sa.changes(on, renamed), [('MD2BBX', 'netx_links', True, sa.GONE),
                                                   ('MD4BBS', 'netx_links', sa.GONE, True)])

    def test_no_change_no_line(self):
        old = base_cfg()
        self.assertEqual(sa.changes(old, copy.deepcopy(old)), [])
        new = copy.deepcopy(old)
        new['fwd_bbs_cfg']['MD3BBS'] = dict(getNew_BBS_FWD_cfg(), dest_call='MD3BBS')    # new partner, all off
        new['fwd_auto_reroute'] = True                                                  # not a sharing switch
        new['fwd_bbs_cfg']['MD2BBX']['netx_interval'] = 'monthly'
        self.assertEqual(sa.changes(old, new), [])

    def test_other_form_reads_as_the_box_reads_it(self):
        old = base_cfg()
        new = copy.deepcopy(old)
        new['fwd_bbs_cfg']['MD2BBX']['netx'] = 1                    # K1: 1 is no True - the box does not share
        self.assertEqual(sa.changes(old, new), [])

    def test_missing_key_reads_the_old_value(self):
        old = base_cfg()
        del old['wp_server']                                        # a kept config: wp_server stays off
        self.assertEqual(sa.changes(old, dict(old, wp_server=True)), [('', 'wp_server', False, True)])

    def test_broken_input_never_raises(self):
        self.assertEqual(sa.changes(None, 'x'), [])
        with mock.patch('core.security.get_security', side_effect=RuntimeError('x')):
            self.assertEqual(sa.audit(base_cfg(), dict(base_cfg(), wp_server=True), 'w'), 0)


class Ways(unittest.TestCase):
    def setUp(self):
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def box(self):
        from test_bbs_apply_cfg import FakeCfg, bare_bbs
        fake = FakeCfg(base_cfg())
        p = mock.patch('bbs.bbs_main.POPT_CFG', fake)
        p.start()
        self.addCleanup(p.stop)
        box = bare_bbs()
        box.set_pms_cfg = lambda: None
        return box, fake

    def test_apply_cfg_on_and_off(self):
        box, fake = self.box()
        new = fake.get_BBS_cfg()
        new['fwd_bbs_cfg']['MD2BBX']['netx'] = True
        with running('MD5ADM (admin)'):
            self.assertTrue(box.apply_cfg(new)[0])
        self.assertEqual(lines(self.sec), [dict(by='MD5ADM (admin)', key='netx', partner='MD2BBX', old='off',
                                                new='on', way='bbs.cfg_apply')])
        new = fake.get_BBS_cfg()
        new['fwd_bbs_cfg']['MD2BBX']['netx'] = False
        box.apply_cfg(new)
        self.assertEqual(lines(self.sec)[1], dict(by='system', key='netx', partner='MD2BBX', old='on', new='off',
                                                  way='bbs.cfg_apply'))

    def test_apply_cfg_refused_no_line(self):
        box, fake = self.box()
        new = fake.get_BBS_cfg()
        new['wp_server'] = True
        new['user'] = ''                                            # check_all refuses: nothing written
        self.assertFalse(box.apply_cfg(new)[0])
        self.assertEqual(lines(self.sec), [])

    def test_netx_set(self):
        box, _fake = self.box()
        self.assertEqual(box.netx_set('', 'netx_tell_ip_links', True), (True, []))
        self.assertEqual([(k['key'], k['new'], k['way']) for k in lines(self.sec)],
                         [('netx_tell_ip_links', 'on', 'bbs.netx_set')])
        box.netx_set('MD2BBX', 'netx_routes', True)
        box.netx_set('MD2BBX', 'netx_routes', False)
        self.assertEqual([(k['partner'], k['new']) for k in lines(self.sec)[1:]], [('MD2BBX', 'on'),
                                                                                    ('MD2BBX', 'off')])

    def test_counter_without_the_list_silent(self):
        box, fake = self.box()
        new = fake.get_BBS_cfg()
        new['wp_server'] = True
        with mock.patch.object(sa, 'SHARING_BOX', ()):
            box.apply_cfg(new)
        self.assertEqual(lines(self.sec), [])

    def cfg_port(self):
        from cfg.popt_config import Main_CFG
        from core.ui_port import cfg_port
        cfg = Main_CFG()
        cfg.request_save = lambda *a, **k: None
        p = mock.patch.object(cfg_port, '_cfg', lambda: cfg)
        p.start()
        self.addCleanup(p.stop)
        return cfg_port, cfg

    def test_cfg_set_and_patch(self):
        from cfg_tmpdir import TmpDataDirMixin
        tmp = TmpDataDirMixin()
        tmp.setUp()
        self.addCleanup(tmp.tearDown)
        cfg_port, cfg = self.cfg_port()
        version, value = cfg.get_area('bbs_main')
        value = dict(copy.deepcopy(value), netx_tell_ip_links=True)       # factory off
        with running('MD5ADM (admin)'):
            cfg_port._cfg_set(None, 'bbs_main', value, version)
        self.assertEqual([(k['key'], k['new'], k['way'], k['by']) for k in lines(self.sec)],
                         [('netx_tell_ip_links', 'on', 'cfg.set', 'MD5ADM (admin)')])
        version, _value = cfg.get_area('bbs_main')
        cfg_port._cfg_patch(None, 'bbs_main', {'netx_tell_ip_links': False}, version)
        self.assertEqual([(k['key'], k['new'], k['way']) for k in lines(self.sec)[1:]],
                         [('netx_tell_ip_links', 'off', 'cfg.patch')])

    def test_cfg_import(self):
        from core.ui_port import cfg_transfer_port as tp
        cfg = SimpleNamespace(data=base_cfg())
        cfg.get_BBS_cfg = lambda: copy.deepcopy(cfg.data)
        before = tp._bbs_now(cfg)
        cfg.data['fwd_bbs_cfg']['MD2BBX']['netx_udb'] = True
        tp._audit_bbs_sharing(before, tp._bbs_now(cfg))
        self.assertEqual([(k['partner'], k['key'], k['way']) for k in lines(self.sec)],
                         [('MD2BBX', 'netx_udb', 'cfg.import')])
        tp._audit_bbs_sharing(None, tp._bbs_now(cfg))                   # no config before: no line, no error
        self.assertEqual(len(lines(self.sec)), 1)


class Offline(unittest.TestCase):
    """ SECURITY>BBS-137 SOLL 1: without a running BBS (apply_offline) the same lines - per caller """
    def setUp(self):
        self.sec = mock.Mock()
        p = mock.patch('core.security.get_security', return_value=self.sec)
        p.start()
        self.addCleanup(p.stop)

    def test_apply_offline_writes_the_line(self):
        from bbs import bbs_cfg_check
        from test_bbs_apply_cfg import FakeCfg
        fake = FakeCfg(base_cfg())
        new = fake.get_BBS_cfg()
        new['fwd_bbs_cfg']['MD2BBX']['netx'] = True
        self.assertTrue(bbs_cfg_check.apply_offline(new, fake)[0])
        self.assertEqual([(k['key'], k['new'], k['way']) for k in lines(self.sec)], [('netx', 'on', 'bbs.cfg_apply')])
        bad = fake.get_BBS_cfg()
        bad.update(wp_server=True, user='')
        self.assertFalse(bbs_cfg_check.apply_offline(bad, fake)[0])          # refused: nothing written, no line
        self.assertEqual(len(lines(self.sec)), 1)

    def test_bbs_cfg_apply_without_bbs(self):
        from bbs_settings_link import DirectLink
        from test_bbs_apply_cfg import FakeCfg
        import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.cfg_apply)
        fake = FakeCfg(base_cfg())
        new = fake.get_BBS_cfg()
        new['netx_tell_ip_links'] = True
        with mock.patch('cfg.popt_config.POPT_CFG', fake):
            answer = DirectLink(None).request('bbs.cfg_apply', cfg=new).poll()
        self.assertEqual(answer[1]['note'], 'bbs_apply_offline', answer)
        self.assertEqual([(k['key'], k['way']) for k in lines(self.sec)], [('netx_tell_ip_links', 'bbs.cfg_apply')])

    def test_wizards_name_their_way(self):
        import test_wizard_bbs as wb
        import test_wizard_fwd as wf
        for mod, state in ((wb, {'kind': 'fwd', 'regio': '#HH.DEU.EU'}), (wf, wf.PARTNER)):
            with self.subTest(wizard=mod.__name__), mock.patch.object(sa, 'audit', wraps=sa.audit) as audit:
                run = mod._walk(dict(state))
                run.ctx = {'cfg': mod._FakeCfg(), 'bbs': None, 'backup': None}
                run.finish()
                self.assertEqual([c.args[2] for c in audit.call_args_list], ['wizard'])

    def test_import_that_fails_after_bbs_main_still_audits(self):
        """ SOLL 2: bbs_main written, a later section fails -> the line is there """
        from collections import OrderedDict
        from cfg import cfg_transfer as T
        from core.ui_port import cfg_transfer_port as tp
        from core.ui_port.jobs import JobFailed
        cfg = SimpleNamespace(data=base_cfg())
        cfg.get_BBS_cfg = lambda: copy.deepcopy(cfg.data)

        def apply_import(*_a, **_k):
            cfg.data['wp_server'] = True                                    # bbs written ...
            raise T.TransferError('a later section')                        # ... then the import fails
        doc = {'sections': OrderedDict(bbs={'bbs_main': {}})}
        with mock.patch.object(tp, '_path', lambda _p, path: path), \
                mock.patch.object(T, 'load_export', return_value=doc), \
                mock.patch.object(tp, '_ui_sections', return_value=set()), \
                mock.patch.object(tp, '_cfg', return_value=cfg), \
                mock.patch.object(tp, '_fetch_running', lambda *_a: None), \
                mock.patch.object(T, 'apply_import', apply_import):
            with self.assertRaises(JobFailed):
                tp._cfg_import(None, 'export.popt', None, None, False)
        self.assertEqual([(k['key'], k['new'], k['way']) for k in lines(self.sec)], [('wp_server', 'on', 'cfg.import')])


class NoStepUp(unittest.TestCase):
    def test_netx_set_asks_nothing(self):
        import bbs.bbs_ui_port_settings  # noqa: F401  (registers bbs.netx_set)
        from core.ui_port import net_admin
        from core.ui_port.commands import COMMANDS
        rec = SimpleNamespace(account='MD5ADM', id=7)
        for name in sorted(sa.SHARING - {'netx_udb'}):
            with self.subTest(name=name):
                args = {'call': '' if name in sa.SHARING_BOX else 'MD2BBX', 'name': name, 'value': True}
                self.assertFalse(net_admin.step_up_need(COMMANDS['bbs.netx_set'], args, rec))
        self.assertNotIn('bbs.netx_set', net_admin.STEP_UP_IF)
        self.assertFalse(hasattr(net_admin, 'OPEN_ON'))
        with open(net_admin.__file__, encoding='utf-8') as f:          # KANN 1: the head names the user decision
            self.assertIn('or a\n    # user decision: warning and audit instead of a step-up', f.read())


if __name__ == '__main__':
    unittest.main()
