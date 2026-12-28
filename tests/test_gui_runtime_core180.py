""" KOORDINATION>CORE-180 (GUI-247, SECURITY>KOORDINATION-719 MUSS 1-5): remote GUI switched on for this start
only (web/gui_runtime.py) and its use in web/service.py """
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import copy
import unittest
from types import SimpleNamespace
from unittest import mock

from cfg.popt_config import POPT_CFG
from web import gui_runtime as gr
from web.service import WebService

SAVED_HOST = '192.0.2.5'
PORT = 10093


def web(**gui):
    area = {'enabled': False, 'host': SAVED_HOST, 'port': PORT}
    area.update(gui)
    return {'gui': area}


class FakeListener:
    def __init__(self, area, area_cfg):
        self.area, self.cfg = area, dict(area_cfg)
        self.address = (self.cfg.get('host'), self.cfg.get('port'))
        self.stopped = False

    def start(self):
        return ''

    def stop(self):
        self.stopped = True


class Base(unittest.TestCase):
    def setUp(self):
        gr.reset_for_tests()
        self.addCleanup(gr.reset_for_tests)
        patcher = mock.patch('core.security.audit_file.audit_offline', return_value=True)
        self.audit = patcher.start()
        self.addCleanup(patcher.stop)


class TestChoice(Base):
    def test_bad_variant(self):
        self.assertEqual(gr.choose('everywhere', web(), admin_ok=True), gr.BAD_VARIANT)
        self.assertEqual(gr.current(), '')

    def test_already_on(self):
        self.assertEqual(gr.choice_problem(gr.LOOPBACK, web(enabled=True), admin_ok=True), gr.ALREADY_ON)

    def test_no_admin_login(self):
        self.assertEqual(gr.choose(gr.LOOPBACK, web(), admin_ok=False), gr.NO_ADMIN)
        self.assertEqual(gr.current(), '')
        self.audit.assert_not_called()

    def test_start_problem_of_the_effective_section(self):
        problem = gr.choose(gr.STORED, web(port=23), admin_ok=True)       # a port browsers block
        self.assertIn('blocked', problem)
        self.assertEqual(gr.current(), '')

    def test_after_seal_never(self):
        gr.seal()
        self.assertEqual(gr.choose(gr.LOOPBACK, web(), admin_ok=True), gr.SEALED)
        self.assertEqual(gr.current(), '')

    def test_core_init_seals(self):
        from core import popt_core
        popt_core._seal_gui_runtime()
        self.assertEqual(gr.choice_problem(gr.LOOPBACK, web(), admin_ok=True), gr.SEALED)

    def test_loopback_audited(self):
        self.assertEqual(gr.choose(gr.LOOPBACK, web(), admin_ok=True), '')
        self.assertEqual(gr.current(), gr.LOOPBACK)
        self.audit.assert_called_once_with('gui', 'enabled_runtime', by='start_choice', port=PORT, tls='off',
                                           variant='loopback', host='127.0.0.1')

    def test_stored_audited_without_host(self):
        self.assertEqual(gr.choose(gr.STORED, web(), admin_ok=True), '')
        args, kwargs = self.audit.call_args
        self.assertEqual(args, ('gui', 'enabled_runtime'))
        self.assertEqual(kwargs, {'by': 'start_choice', 'port': PORT, 'tls': 'off', 'variant': 'stored'})

    def test_audit_failure_does_not_stop(self):
        self.audit.side_effect = RuntimeError('disk')
        with self.assertLogs('PoPT', level='ERROR'):
            self.assertEqual(gr.choose(gr.LOOPBACK, web(), admin_ok=True), '')
        self.assertEqual(gr.current(), gr.LOOPBACK)


class TestEffective(Base):
    def test_without_override_unchanged(self):
        saved = web()
        self.assertIs(gr.effective_web_cfg(saved), saved)

    def test_only_enabled_and_loopback_host(self):
        saved = web(step_up=True, remote_system=True, secrets_plain=True, allow_plain=True, behind_proxy=True,
                    tls_cert='c.pem', tls_key='k.pem')
        before = copy.deepcopy(saved)
        gr.choose(gr.LOOPBACK, saved, admin_ok=True)
        area = gr.effective_web_cfg(saved)['gui']
        self.assertEqual(saved, before)                         # MUSS 1: the saved dict is never changed
        self.assertEqual((area['enabled'], area['host'], area['port']), (True, '127.0.0.1', PORT))
        self.assertEqual((area['step_up'], area['remote_system'], area['secrets_plain']), (True, True, True))
        self.assertEqual((area['allow_plain'], area['behind_proxy']), (False, False))     # forced for gui
        self.assertEqual((area['tls_cert'], area['tls_key']), ('c.pem', 'k.pem'))

    def test_stored_keeps_host(self):
        gr.choose(gr.STORED, web(), admin_ok=True)
        self.assertEqual(gr.effective_web_cfg(web())['gui']['host'], SAVED_HOST)

    def test_saved_config_stays_off(self):
        """ MUSS 1: get_web_cfg and a save of the whole section keep enabled False """
        saved = POPT_CFG.get_web_cfg()
        self.addCleanup(POPT_CFG.set_web_cfg, copy.deepcopy(saved))
        self.assertNotEqual(saved.get('gui', {}).get('enabled'), True)
        self.assertEqual(gr.choose(gr.LOOPBACK, admin_ok=True), '')
        POPT_CFG.set_web_cfg(POPT_CFG.get_web_cfg())            # a form saved meanwhile
        self.assertIsNot(POPT_CFG.get_web_cfg().get('gui', {}).get('enabled'), True)


class TestService(Base):
    def make(self, value):
        made = []

        def factory(area, area_cfg):
            made.append(FakeListener(area, area_cfg))
            return made[-1]
        svc = WebService(get_cfg=lambda: value, listener_factory=factory, accounts=object())
        self.addCleanup(svc.stop)
        return svc, made

    def test_off_without_override(self):
        svc, made = self.make(web())
        self.assertEqual(svc.start()['gui'], 'off')
        self.assertEqual(made, [])
        self.assertEqual(svc.status()['gui']['runtime'], '')

    def test_on_with_override(self):
        gr.choose(gr.LOOPBACK, web(), admin_ok=True)
        svc, made = self.make(web())
        self.assertEqual(svc.start()['gui'], '')
        self.assertEqual(made[0].cfg['host'], '127.0.0.1')
        self.assertEqual(svc.status()['gui']['runtime'], 'loopback')

    def test_apply_keeps_the_listener(self):
        gr.choose(gr.STORED, web(), admin_ok=True)
        svc, made = self.make(web())
        svc.start()
        svc.apply('GUI')                                        # a save of an unchanged section
        self.assertEqual(len(made), 1)
        self.assertFalse(made[0].stopped)


class TestEndedBySave(Base):
    """ SOLL 1 of SECURITY>KOORDINATION-722: a saved change of the gui section ends the override """
    def setUp(self):
        super().setUp()
        self.value = web()
        made = []

        def factory(area, area_cfg):
            made.append(FakeListener(area, area_cfg))
            return made[-1]
        self.made = made
        self.svc = WebService(get_cfg=lambda: self.value, listener_factory=factory, accounts=object())
        self.addCleanup(self.svc.stop)
        sec = mock.patch('core.security.get_security')
        self.engine = sec.start().return_value
        self.addCleanup(sec.stop)

    def test_saved_port_changed_ends_it(self):
        gr.choose(gr.LOOPBACK, web(), admin_ok=True)
        self.assertEqual(self.svc.start()['gui'], '')
        self.value = web(port=PORT + 1)                         # the sysop saved the remote GUI anew
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(self.svc.apply('GUI')['gui'], 'off')
        self.assertEqual(gr.current(), '')
        self.assertTrue(self.made[0].stopped)
        self.assertEqual(self.svc.status()['gui']['runtime'], '')
        self.engine.audit.assert_any_call('gui', 'runtime_ended', variant='loopback', reason='saved_changed')
        self.engine.audit.assert_any_call('web', 'area_off', call='GUI', area='gui')     # the switch itself

    def test_ended_for_good(self):
        gr.choose(gr.STORED, web(), admin_ok=True)
        self.svc.start()
        self.value = web(port=PORT + 1)
        self.svc.apply('GUI')
        self.value = web()                                      # back to the old values: stays off
        self.svc.apply('GUI')
        self.assertEqual(gr.current(), '')
        self.assertNotIn('gui', self.svc.listeners)

    def test_saved_on_keeps_it_running(self):
        gr.choose(gr.LOOPBACK, web(), admin_ok=True)
        self.svc.start()
        self.value = web(enabled=True, host='127.0.0.1')        # saved on for good
        self.svc.apply('GUI')
        self.assertEqual(gr.current(), '')
        self.assertIn('gui', self.svc.listeners)

    def test_unchanged_save_keeps_it(self):
        gr.choose(gr.LOOPBACK, web(), admin_ok=True)
        self.svc.start()
        self.value = dict(web(), bbs={'enabled': False})        # another area saved
        self.svc.apply('GUI')
        self.assertEqual(gr.current(), 'loopback')
        self.engine.audit.assert_not_called()

    def test_without_engine_offline_line(self):
        self.engine.audit.side_effect = RuntimeError('no engine')
        gr.choose(gr.LOOPBACK, web(), admin_ok=True)
        self.audit.reset_mock()
        self.svc.start()
        self.value = web(port=PORT + 1)
        self.svc.apply('GUI')
        self.audit.assert_called_once_with('gui', 'runtime_ended', by='core', variant='loopback',
                                           reason='saved_changed')


class TestHeadlessReady(Base):
    """ MUSS 6: the countdown starts without GUI only when all holds - never with the override """
    def ready(self, saved, admin_ok=True, busy=False):
        seen = []

        def in_use(host, port):
            seen.append((host, port))
            return busy
        return gr.headless_ready(saved, admin_ok=admin_ok, in_use=in_use), seen

    def test_all_holds(self):
        self.assertEqual(self.ready(web(enabled=True, host='127.0.0.1')), ('', [('127.0.0.1', PORT)]))

    def test_saved_off_even_with_override(self):
        gr.choose(gr.LOOPBACK, web(), admin_ok=True)
        self.assertEqual(self.ready(web())[0], gr.NOT_ON)

    def test_start_problem(self):
        self.assertIn('blocked', self.ready(web(enabled=True, port=23))[0])

    def test_no_admin(self):
        self.assertEqual(self.ready(web(enabled=True), admin_ok=False)[0], gr.NO_ADMIN)

    def test_port_busy(self):
        self.assertEqual(self.ready(web(enabled=True), busy=True)[0], gr.PORT_BUSY.format(port=PORT))

    def test_port_check_error_counts_as_busy(self):
        def broken(host, port):
            raise OSError('x')
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertEqual(gr.headless_ready(web(enabled=True), admin_ok=True, in_use=broken),
                             gr.PORT_BUSY.format(port=PORT))

    def test_real_port_check(self):
        import socket
        srv = socket.socket()
        self.addCleanup(srv.close)
        srv.bind(('127.0.0.1', 0))
        srv.listen(1)
        port = srv.getsockname()[1]
        self.assertTrue(gr._port_in_use('0.0.0.0', port))
        srv.close()
        self.assertFalse(gr._port_in_use('127.0.0.1', port))


class TestAdminLogin(unittest.TestCase):
    def db(self, **entries):
        return SimpleNamespace(get_database=lambda: entries)

    def test_admin_with_password(self):
        ent = SimpleNamespace(gui_role='admin', gui_pw_hash='h')
        with mock.patch('UserDB.rights_manager.gui_role_of', return_value='admin') as role:
            self.assertTrue(gr.admin_login_exists(self.db(MD1ABC=ent)))
        role.assert_called_once()

    def test_blocked_or_other_role(self):
        ents = {'MD1ABC': SimpleNamespace(gui_role='admin', gui_pw_hash='h'),
                'MD2ABC': SimpleNamespace(gui_role='operator', gui_pw_hash='h'),
                'MD3ABC': SimpleNamespace(gui_role='admin', gui_pw_hash=None)}
        with mock.patch('UserDB.rights_manager.gui_role_of', return_value=''):     # MD1ABC blocked
            self.assertFalse(gr.admin_login_exists(self.db(**ents)))

    def test_unreadable_db_is_none(self):
        def broken():
            raise RuntimeError('db')
        with self.assertLogs('PoPT', level='WARNING'):
            self.assertFalse(gr.admin_login_exists(SimpleNamespace(get_database=broken)))


if __name__ == '__main__':
    unittest.main()
