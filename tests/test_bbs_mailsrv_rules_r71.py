"""KOORDINATION R71 (MUSS, Testwache guard test_tw_r71_facade_setters): bbs.mailsrv_apply gets the cfg.set rules.
bbs/mail_server/cfg_apply.mailsrv_items says what the command would write (area, old, new) for
net_admin.FACADE_ITEMS (DEV-Rechte): a TLS file from the net only with gui.remote_system, a listener (on, bind,
port) only with a step-up - and switching off is always allowed. Test addresses RFC 5737 / loopback only."""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
import copy
import unittest
from unittest import mock

from bbs.mail_server import cfg_apply as ca
from cfg.mail_srv_cfg import getNew_mail_srv_cfg, normalize_mail_srv_cfg


class Store:
    def __init__(self, **servers):
        self.cfg = normalize_mail_srv_cfg(getNew_mail_srv_cfg())
        for name, part in servers.items():
            self.cfg[name].update(part)

    def get_CFG_mail_srv(self):
        return copy.deepcopy(self.cfg)


class TestItems(unittest.TestCase):
    def test_old_and_new_as_apply_form(self):
        store = Store()
        [(area, old, new)] = ca.mailsrv_items({'cfg': {'pop3': {'tls_cert': '/tmp/x.pem'}}}, popt_cfg=store)
        self.assertEqual(area, 'bbs_mail_servers')
        self.assertEqual(old, store.cfg)
        self.assertEqual(new['pop3']['tls_cert'], '/tmp/x.pem')
        self.assertEqual(new['nntp'], store.cfg['nntp'])                    # the other servers as stored

    def test_switching_off_is_no_change(self):
        store = Store(pop3={'on': True, 'bind': '0.0.0.0', 'allow_plain': True}, nntp={'allow_post': True})
        [(_a, old, new)] = ca.mailsrv_items({'cfg': {'pop3': {'on': False, 'allow_plain': False}}}, popt_cfg=store)
        self.assertEqual(old, new)
        [(_a, old, new)] = ca.mailsrv_items({'cfg': {'nntp': {'allow_post': False}}}, popt_cfg=store)
        self.assertEqual(old, new)
        [(_a, old, new)] = ca.mailsrv_items({'cfg': {'pop3': {'on': False, 'bind': '192.0.2.9'}}}, popt_cfg=store)
        self.assertNotEqual(old['pop3']['bind'], new['pop3']['bind'])        # off plus a new bind: the bind counts
        self.assertEqual(old['pop3']['on'], new['pop3']['on'])

    def test_bad_cfg_refused(self):
        for cfg in (None, {}, {'pop3': 1}, {'pop3': {}, 'nntp': {}}, {'x': {}}):
            with self.assertRaises(TypeError, msg=cfg):
                ca.mailsrv_items({'cfg': cfg}, popt_cfg=Store())


class TestRedactedFromTheNet(unittest.TestCase):
    """ SECURITY>BBS-72: '***' from the net keeps the stored value, before the checks (as aprs.settings_save) """
    STORED = {'bind': '127.0.0.1', 'tls_cert': '/etc/popt/a.pem', 'port': 10093}

    def keep(self, form, origin='net', stored=None):
        with mock.patch('core.ui_port.commands.current_origin', return_value=origin):
            return ca.keep_redacted(form, self.STORED if stored is None else stored, 'pop3')

    def test_mark_keeps_the_stored_value_only_from_the_net(self):
        self.assertEqual(self.keep({'bind': '***', 'tls_cert': '***', 'port': 10094}),
                         {'bind': '127.0.0.1', 'tls_cert': '/etc/popt/a.pem', 'port': 10094})
        self.assertEqual(self.keep({'bind': '***'}, origin='local'), {'bind': '***'})
        with self.assertRaises(ValueError):
            self.keep({'tls_key': '***'})                                   # nothing stored there

    def test_the_command_puts_it_back_before_apply_form(self):
        import bbs.bbs_ui_port_mailsrv as port
        from core.ui_port.jobs import JobFailed
        got = []
        core = mock.Mock(get_bbs=lambda: None)
        with mock.patch.object(port, '_cfg', return_value={'pop3': dict(self.STORED)}), \
                mock.patch.object(port, 'apply_form', lambda form, mgr, **kw: got.append(form) or {'ok': True}), \
                mock.patch('core.ui_port.commands.current_origin', return_value='net'):
            port._mailsrv_apply(core, {'pop3': {'bind': '***', 'on': True}})
            with self.assertRaises(JobFailed):
                port._mailsrv_apply(core, {'pop3': {'tls_key': '***'}})
        self.assertEqual(got, [{'bind': '127.0.0.1', 'on': True}])

    def test_items_see_the_mark_as_no_change(self):
        store = Store(pop3={'bind': '127.0.0.1', 'tls_cert': '/etc/popt/a.pem'})
        [(_a, old, new)] = ca.mailsrv_items({'cfg': {'pop3': {'bind': '***', 'tls_cert': '***'}}}, popt_cfg=store)
        self.assertEqual(old, new)


class TestNetRules(unittest.TestCase):
    """ through net_admin as a remote admin sees it (needs DEV-Rechte's FACADE_ITEMS entry) """

    def setUp(self):
        from core.ui_port import net_admin as na
        if 'bbs.mailsrv_apply' not in getattr(na, 'FACADE_ITEMS', {}):
            self.skipTest('net_admin.FACADE_ITEMS without bbs.mailsrv_apply (DEV-Rechte)')
        import bbs.bbs_ui_port_mailsrv  # noqa: F401  (registers the command)
        from core.ui_port.commands import COMMANDS
        self.na, self.cmd = na, COMMANDS['bbs.mailsrv_apply']
        self.store = Store()
        p = mock.patch('cfg.popt_config.POPT_CFG.get_CFG_mail_srv', self.store.get_CFG_mail_srv)
        p.start()
        self.addCleanup(p.stop)

    def verdict(self, form, switch=False):
        args = {'cfg': form}
        with mock.patch.object(self.na, 'remote_system_on', return_value=switch):
            return self.na.refusal(self.cmd, 'net', 'admin', args, None), self.na.step_up_need(self.cmd, args, None)

    def test_tls_file_needs_the_remote_system_switch(self):
        why, _need = self.verdict({'pop3': {'tls_cert': '/tmp/x.pem'}})
        self.assertTrue(why)
        self.assertFalse(self.verdict({'pop3': {'tls_cert': '/tmp/x.pem'}}, switch=True)[0])

    def test_listener_needs_a_step_up(self):
        why, need = self.verdict({'pop3': {'on': True, 'bind': '0.0.0.0'}})
        self.assertTrue(why or need)

    def test_switching_off_and_harmless_fields_pass(self):
        self.store.cfg['pop3'].update(on=True, bind='0.0.0.0', allow_plain=True)
        self.assertEqual(self.verdict({'pop3': {'on': False}}), ('', ''))
        self.assertEqual(self.verdict({'pop3': {'allow_plain': False}}), ('', ''))
        self.assertEqual(self.verdict({'pop3': {'dele_mode': 'read'}}), ('', ''))
        self.assertEqual(self.verdict({'pop3': {'bind': '***'}}), ('', ''))      # the mark: unchanged


if __name__ == '__main__':
    unittest.main()
