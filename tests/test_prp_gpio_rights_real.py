"""
PRIO 106, KOORDINATION after SECURITY on e7b6e95b1: remote GPIO over the REAL rights path - the real
PRPRightsManager (core/rights policy with its caps, cap_role min_role admin), no fake of the decision.
  UI:  two real PRP-UI hubs -> GpioService with wiring.make_has_right (is_cli_right(call, name, True))
  CLI: GPIO command -> cliMain.sysop_right(name, login_too=True) -> rights_manager.is_cli_right
With the rights given as own rights of the call, reading and switching go through; without them they are refused;
a level (also 'admin') never gives them (explicit_only). Needs DEV-Rechte's gpio_read / gpio_set (e7b6e95b1): the
test is skipped on a branch without them and runs once both are picked together (R72).
"""
import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)

import os
import shutil
import tempfile
import unittest
from types import SimpleNamespace
from unittest import mock

from cli_fake import make_cli
from core.rights.registry import default_registry
from prp.prp_gpio import backend, client as C, proto as P, wiring
from prp.prp_gpio.server import GpioService
from prp.prp_ui.hub import PRPDatagramHub
from prp.prp_ui.ui_sig import UISigStore
from prp_gpio_fake import FakeAudit, FakeGpio
from test_rights_n54 import RightsCase, _FakeDB, entry


def _have_gpio_rights() -> bool:
    try:
        return default_registry().known('gpio.read') and default_registry().known('gpio.set')
    except Exception:       # an older registry: the rights are not there yet
        return False


BOTH = 'MD1GPI'
READ = 'MD2RD'
NONE = 'MD3NO'
ADMIN = 'MD4ADM'
PI = 'MD5PI'


class Base(RightsCase):
    def setUp(self):
        super().setUp()
        self.entries = {BOTH: entry(rights={'no_login': [], 'with_login': ['gpio_read', 'gpio_set']}),
                        READ: entry(rights={'no_login': [], 'with_login': ['gpio_read']}),
                        NONE: entry(rights={'no_login': ['MH'], 'with_login': []}),
                        ADMIN: entry(rights='admin')}
        self.gpio = FakeGpio()
        self.audit = FakeAudit()


@unittest.skipUnless(_have_gpio_rights(), 'needs gpio_read / gpio_set of DEV-Rechte (e7b6e95b1, R72)')
class UiRealRightsTest(Base):
    def setUp(self):
        super().setUp()
        self.dir = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.dir)
        self.now = [1000.0]
        self.air = []
        core = SimpleNamespace(userDB=_FakeDB(self.entries))
        self.svc = GpioService(lambda: self.gpio, wiring.make_has_right(core), self.audit, clock=lambda: self.now[0])
        self.pi_store = UISigStore(os.path.join(self.dir, 'pi.json'), clock=lambda: self.now[0],
                                   security=lambda: mock.Mock())
        self.pi_hub = self._hub(self.pi_store)
        self.pi_hub.register_service(P.SERVICE_ID, P.SERVICE_NAME, self.svc.handle, max_digis=P.MAX_DIGIS)

    def _hub(self, store):
        return PRPDatagramHub(store, lambda *f, _s=store: self.air.append((_s,) + f), lambda port: 100.0,
                              enabled=lambda: True, cfg=lambda: {'mode': 'aggressive'},
                              clock=lambda: self.now[0], rng=lambda: 0.0)

    def operator(self, call):
        key = bytes(range(16))
        self.pi_store.set_key(PI, call, key)
        store = UISigStore(os.path.join(self.dir, call + '.json'), clock=lambda: self.now[0],
                           security=lambda: mock.Mock())
        store.set_key(call, PI, key)
        hub = self._hub(store)
        return hub, C.GpioClient(hub, call, PI, 0, clock=lambda: self.now[0])

    def run_air(self, op_hub, cli, rounds=12):
        for _ in range(rounds):
            cli.tick()
            for hub in (op_hub, self.pi_hub):
                hub.process()
            while self.air:
                src, _port, own, peer, vias, info = self.air.pop(0)
                dst = self.pi_hub if src is not self.pi_store else op_hub
                dst.rx(0, {'pid_hex': '0xf0', 'payload': info, 'from_call_str': own, 'to_call_str': peer,
                           'via_calls_str_c_bit': [(c, True) for c in vias], 'axip_add': ('', 0)})
            self.now[0] += 5

    def pin(self, cli, bcm):
        return next(r for r in cli.rows()['pins'] if r['bcm'] == bcm)

    def test_both_rights_read_and_switch(self):
        hub, cli = self.operator(BOTH)
        cli.refresh()
        self.run_air(hub, cli)
        self.assertEqual(cli.rows()['error'], '')
        self.assertTrue(self.pin(cli, 17)['settable'])
        self.assertTrue(self.pin(cli, 22)['level'])
        cli.set_pin(17, 1, 60)
        self.run_air(hub, cli)
        self.assertEqual(self.pin(cli, 17)['pending'], 'confirmed')
        self.assertEqual(self.gpio.writes, [(17, 1, 60, BOTH, 'ui')])

    def test_read_right_only(self):
        hub, cli = self.operator(READ)
        cli.refresh()
        self.run_air(hub, cli)
        self.assertEqual(cli.rows()['error'], '')
        self.assertFalse(self.pin(cli, 17)['settable'])                 # SET_MASK 0 without gpio_set
        cli.set_pin(17, 1, 60)
        self.run_air(hub, cli)
        self.assertEqual(self.pin(cli, 17)['pending'], 'refused:NO_SET_RIGHT')
        self.assertEqual(self.gpio.writes, [])

    def test_no_right_and_admin_level_refused(self):
        for call in (NONE, ADMIN):
            with self.subTest(call=call):
                hub, cli = self.operator(call)
                cli.refresh()
                self.run_air(hub, cli)
                self.assertEqual(cli.rows()['error'], 'NO_READ_RIGHT')
                self.assertFalse(cli.rows()['layout'])
        self.assertEqual(self.gpio.writes, [])


@unittest.skipUnless(_have_gpio_rights(), 'needs gpio_read / gpio_set of DEV-Rechte (e7b6e95b1, R72)')
class CliRealRightsTest(Base):
    def setUp(self):
        super().setUp()
        for obj, name, new in ((wiring, 'switch_on', lambda: True), (wiring, 'make_audit', lambda by='cli': self.audit),
                               (wiring, 'notice', mock.Mock()), (backend, 'get_backend', lambda core=None: self.gpio)):
            p = mock.patch.object(obj, name, new)
            p.start()
            self.addCleanup(p.stop)

    def cli(self, call, sysop=True):
        c, _ = make_cli('NODE', sysop=sysop, call=call)
        c.rights_manager = self.manager(self.entries)
        return c

    def run_cmd(self, c, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return c._gpio_cmds.cmd_gpio()

    def test_both_rights(self):
        c = self.cli(BOTH)
        self.assertIn('Relais', self.run_cmd(c))
        self.assertIn('DONE', self.run_cmd(c, 'SET 17 1 60'))
        self.assertEqual(self.gpio.writes, [(17, 1, 60, BOTH, 'cli')])

    def test_read_only(self):
        c = self.cli(READ)
        self.assertIn('Relais', self.run_cmd(c))
        self.assertIn('NO_SET_RIGHT', self.run_cmd(c, 'SET 17 1 60'))
        self.assertEqual(self.gpio.writes, [])

    def test_refused(self):
        for call in (NONE, ADMIN):
            with self.subTest(call=call):
                self.assertIn('NO_READ_RIGHT', self.run_cmd(self.cli(call)))
        self.assertIn('SYS', self.run_cmd(self.cli(BOTH, sysop=False), 'SET 17 1 60'))
        self.assertEqual(self.gpio.writes, [])

    def test_without_login_the_rights_path_refuses(self):
        """ RECHTE>PRP-9: not only the SYS check of the command - the real rights path itself refuses without the
        login, also for a call with both own rights; counter-check with the login """
        rm = self.manager(self.entries)
        for item in ('gpio_read', 'gpio_set'):
            with self.subTest(item=item):
                self.assertIs(rm.is_cli_right(BOTH, item, False), False)
                self.assertIs(rm.is_cli_right(BOTH, item, True), True)
                self.assertIs(self.cli(BOTH, sysop=False).sysop_right(item, login_too=True), False)
                self.assertIs(self.cli(BOTH, sysop=True).sysop_right(item, login_too=True), True)
        c = self.cli(BOTH, sysop=False)
        svc = c._gpio_cmds._service()                     # the CLI's GpioService, its rights without the login
        with self.assertRaises(Exception) as ctx:
            svc.set_pins(BOTH, [(17, 1, 60)], 'cli')
        self.assertEqual(getattr(ctx.exception, 'status', None), P.ST_NO_READ_RIGHT)
        self.assertEqual(self.gpio.writes, [])
        self.assertEqual(self.audit.entries[-1][2]['result'], 'NO_READ_RIGHT')


if __name__ == '__main__':
    unittest.main()
