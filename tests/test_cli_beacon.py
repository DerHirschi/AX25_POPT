import cli  # noqa: F401  (import order, see ENTWICKLER_HANDBUCH 5.3)
"""
CLI BEACON like TNN (PRIO 9 E3, SKIZZE_PRIO9_CLI 4): list for everybody; new, text, on/off, delete with the SYS
login or beacon_sysop for a proven call; through schedule/beacon_api (DEV-Scheduler) on a fake config.
"""
import copy
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from cli_fake import make_cli, resolve
from cli.cli_commands import cli_cmd_beacon as B
from schedule import beacon_api as api
from cfg.default_config import getNew_BEACON_cfg


class FakeCfg:
    def __init__(self, beacons=()):
        self.beacons = [copy.deepcopy(b) for b in beacons]
        self.saved = 0

    def get_Beacon_tasks(self):
        return self.beacons

    def set_Beacon_tasks(self, beacons):
        self.beacons = [copy.deepcopy(b) for b in beacons]

    def request_save(self):
        self.saved += 1
        return True

    @staticmethod
    def get_port_CFG_fm_id(port_id):
        return {'parm_StationCalls': ['MD1NOD-%d' % port_id]}


def beacon(text='Hallo', typ='Text', on=True, port=1, via=('MD1DIG',)):
    b = getNew_BEACON_cfg()
    b.update(port_id=port, dest_call='BEACON', via_calls=list(via), text=text, own_call='MD1NOD', typ=typ,
             is_enabled=on, text_filename='/home/x/secret.txt' if typ == 'File' else '')
    b['scheduler_cfg']['repeat_min'] = 30
    return b


class BeaconBase(unittest.TestCase):
    def setUp(self):
        self.cfg = FakeCfg([beacon(), beacon(typ='File', text=''), beacon(typ='MH', text='', on=False)])
        for target in ('schedule.beacon_api._cfg', ):
            p = patch(target, return_value=self.cfg)
            p.start()
            self.addCleanup(p.stop)
        p = patch('cfg.popt_config.POPT_CFG', self.cfg)
        p.start()
        self.addCleanup(p.stop)

    def cli(self, sysop=False, rights=(), unproven=False, call='MD2ABC'):
        c, _ = make_cli('NODE', sysop=sysop, call=call)
        mod = c._beacon_cmds
        mod._popt_handler = MagicMock()
        mod._popt_handler.get_all_port_ids.return_value = [0, 1, 2]
        c.rights_manager.is_cli_right.side_effect = lambda call, right, *a, **k: right in rights
        c.call_unproven = lambda: unproven
        c.is_unproven_guest = lambda: unproven
        return c

    def run_cmd(self, c, args=''):
        c.set_parameter([a.encode() for a in args.split()])
        return c._beacon_cmds.cmd_beacon()

    def admin(self):
        return self.cli(rights=('beacon_sysop',))

    def new(self, c, args, text=b'x\r'):
        out = self.run_cmd(c, args)
        if c.state_index != B.BEACON_TEXT_STATE:
            return out
        c._raw_input = text
        return c._beacon_cmds.text_state()



class TestRead(BeaconBase):
    def test_resolver(self):
        c, _ = make_cli('NODE')
        self.assertEqual(resolve(c, 'BE'), 'BEACON')
        self.assertEqual(resolve(c, 'BEL'), 'BELL')
        box, _ = make_cli('BOX')
        self.assertNotEqual(resolve(box, 'BEACON'), 'BEACON')

    def test_list_for_everybody(self):
        out = self.run_cmd(self.cli())
        self.assertIn('BEACON', out)
        self.assertIn('MD1DIG', out)
        self.assertIn('Hallo', out)
        self.assertIn('(File)', out)
        self.assertIn('(MH)', out)
        self.assertNotIn('secret', out)              # never a file name
        self.assertTrue(all(len(line) <= 79 for line in out.split('\r')))

    def test_one_beacon(self):
        out = self.run_cmd(self.cli(), '1')
        self.assertIn('Sender: MD1NOD', out)
        self.assertIn('Hallo', out)
        self.assertIn('No beacon 9.', self.run_cmd(self.cli(), '9'))

    def test_empty(self):
        self.cfg.beacons = []
        self.assertIn('No beacons set up.', self.run_cmd(self.cli()))


class TestRights(BeaconBase):
    def test_writing_needs_the_right(self):
        c = self.cli()
        for args in ('1 OFF', '1 TEXT x', '1 DEL Y', '1 30 BEACON'):
            self.assertIn('You lack the right beacon_sysop.', self.run_cmd(c, args), args)
        self.assertEqual(len(self.cfg.beacons), 3)
        self.assertTrue(self.cfg.beacons[0]['is_enabled'])

    def test_right_needs_a_proven_call(self):
        c = self.cli(rights=('beacon_sysop',), unproven=True)
        self.assertIn('You lack the right', self.run_cmd(c, '1 OFF'))
        c = self.cli(rights=('beacon_sysop',))

        def broken():
            raise RuntimeError('x')
        c.call_unproven = broken
        self.assertIn('You lack the right', self.run_cmd(c, '1 OFF'))      # fail closed

    def test_sys_may(self):
        self.assertIn('Beacon 1 changed.', self.run_cmd(self.cli(sysop=True), '1 OFF'))

    def test_function_right_text(self):
        from cli.cli_const import CLI_FUNCTION_RIGHTS
        self.assertEqual(CLI_FUNCTION_RIGHTS['beacon_sysop'], 'Baken setzen und ändern ohne SYS (beacon_sysop)')


class TestWrite(BeaconBase):
    def test_on_off(self):
        c = self.cli(sysop=True)          # GUI beacons: SYS only (SECURITY>CLI-19 SOLL 2)
        self.assertIn('Beacon 1 changed.', self.run_cmd(c, '1 OFF'))
        self.assertFalse(self.cfg.beacons[0]['is_enabled'])
        self.run_cmd(c, '1 ON')
        self.assertTrue(self.cfg.beacons[0]['is_enabled'])
        self.assertEqual(self.cfg.saved, 2)

    def test_text(self):
        c = self.cli(sysop=True)          # GUI beacons: SYS only (SECURITY>CLI-19 SOLL 2)
        self.assertIn('Beacon 1 changed.', self.run_cmd(c, '1 TEXT Neu hier $ver'))
        self.assertEqual(self.cfg.beacons[0]['text'], 'Neu hier $ver')
        self.assertIn('plain characters', self.run_cmd(c, '1 TEXT grüße'))
        self.assertIn('plain characters', self.run_cmd(c, '1 TEXT ' + 'x' * 80))
        self.assertEqual(self.cfg.beacons[0]['text'], 'Neu hier $ver')

    def test_delete_asks_first(self):
        c = self.cli(sysop=True)          # GUI beacons: SYS only (SECURITY>CLI-19 SOLL 2)
        out = self.run_cmd(c, '2 DEL')
        self.assertIn('BEACON 2 DEL Y', out)
        self.assertEqual(len(self.cfg.beacons), 3)
        self.assertIn('Beacon 2 deleted.', self.run_cmd(c, '2 DEL Y'))
        self.assertEqual(len(self.cfg.beacons), 2)

    def test_beacon_sysop_only_on_cli_beacons(self):
        """ SECURITY>CLI-19 SOLL 2: beacon_sysop without SYS never changes the beacons of the GUI """
        c = self.admin()
        for args in ('1 OFF', '1 ON', '1 TEXT neu', '2 DEL', '2 DEL Y'):
            self.assertIn('is from the GUI: change it only after SYS', self.run_cmd(c, args), args)
        self.assertEqual(len(self.cfg.beacons), 3)
        self.assertEqual(self.cfg.beacons[0]['text'], 'Hallo')
        self.new(c, '1 30 MD3INF')
        self.assertIn('Beacon 4 changed.', self.run_cmd(c, '4 OFF'))
        self.assertIn('Beacon 4 changed.', self.run_cmd(c, '4 TEXT anders'))
        self.run_cmd(c, '4 DEL')
        self.assertIn('Beacon 4 deleted.', self.run_cmd(c, '4 DEL Y'))

    def test_on_needs_the_minimum_interval(self):
        """ SOLL 2: ON never starts a GUI draft of 0.05 min, also not after SYS """
        self.cfg.beacons[0]['scheduler_cfg']['repeat_min'] = 0.05
        self.cfg.beacons[0]['is_enabled'] = False
        c = self.cli(sysop=True)
        self.assertIn('whole minutes from 10 to 1440', self.run_cmd(c, '1 ON'))
        self.assertFalse(self.cfg.beacons[0]['is_enabled'])
        self.assertIn('Beacon 1 changed.', self.run_cmd(c, '1 OFF'))

    def test_unicode_calls_refused(self):
        """ SOLL 1: MD1ÄB, MD1², fullwidth, Arabic digits never reach beacon_api """
        c = self.admin()
        for args in ('1 30 MD1\u00c4B', '1 30 MD1\u00b2', '1 30 \uff2d\uff24\uff11AB', '1 30 MD1AA-\u0661\u0662',
                     '1 30 MD3INF MD1\u00c4B', '1 30 MD1AA-+1'):
            out = self.run_cmd(c, args)
            self.assertIn('Not a valid call', out, args)
            self.assertNotEqual(c.state_index, B.BEACON_TEXT_STATE, args)

    def test_delete_takes_the_beacon_shown(self):
        """ NIT 3: an earlier beacon deleted between 'DEL' and 'DEL Y' - the other one is never hit """
        c = self.cli(sysop=True)
        self.run_cmd(c, '2 DEL')
        del self.cfg.beacons[0]                     # now beacon 2 is the MH beacon
        out = self.run_cmd(c, '2 DEL Y')
        self.assertNotIn('deleted', out)
        self.assertIn('BEACON 2 DEL Y', out)        # shown again, asked again
        self.assertEqual(len(self.cfg.beacons), 2)
        self.assertIn('Beacon 2 deleted.', self.run_cmd(c, '2 DEL Y'))

    def test_new_asks_for_the_text(self):
        c = self.admin()
        out = self.run_cmd(c, '2 20 MD3INF MD1DIG MD2DIG')
        self.assertIn('Text of the beacon', out)
        self.assertEqual(c.state_index, B.BEACON_TEXT_STATE)
        c._raw_input = b'Info line\r'
        out = c._beacon_cmds.text_state()
        self.assertIn('Beacon 4 set up.', out)
        self.assertEqual(c.state_index, B.CMD_STATE)
        b = self.cfg.beacons[3]
        self.assertEqual((b['port_id'], b['dest_call'], b['via_calls'], b['text'], b['own_call'], b['typ']),
                         (2, 'MD3INF', ['MD1DIG', 'MD2DIG'], 'Info line', 'MD1NOD-2', 'Text'))
        self.assertEqual(api.repeat_min(b), 20)
        self.assertEqual(tuple(b['cmd_poll']), (True, True))        # E1: like TNN

    def test_new_empty_line_cancels(self):
        c = self.admin()
        self.run_cmd(c, '1 30 MD3INF')
        c._raw_input = b'\r'
        self.assertIn('Cancelled', c._beacon_cmds.text_state())
        self.assertEqual(len(self.cfg.beacons), 3)
        self.assertEqual(c.state_index, B.CMD_STATE)

    def test_new_checked_before_the_text(self):
        c = self.admin()
        for args in ('7 30 MD3INF', '1 30 MD3INF X/Y', '1 30 NOTACALL!'):
            out = self.run_cmd(c, args)
            self.assertTrue('Refused:' in out or 'Not a valid call' in out, (args, out))
            self.assertNotEqual(c.state_index, B.BEACON_TEXT_STATE, args)
        self.assertEqual(len(self.cfg.beacons), 3)

    def test_interval_limits(self):
        """ SECURITY>CLI-16 S1 / KOORDINATION>CLI-65: whole minutes 10..1440, no 0.05, nan, inf """
        c = self.admin()
        for minutes in ('0.05', 'nan', 'inf', '9', '0', '1441', '-10', '1e3', '\u00b2\u00b2'):
            out = self.run_cmd(c, f'1 {minutes} MD3INF')
            self.assertIn('whole minutes from 10 to 1440', out, minutes)
            self.assertNotEqual(c.state_index, B.BEACON_TEXT_STATE, minutes)
        self.assertEqual(len(self.cfg.beacons), 3)
        self.assertIn('set up', self.new(c, '1 10 MD3INF'))
        self.assertIn('set up', self.new(c, '1 1440 MD3INF'))

    def test_at_most_3_from_the_cli_per_port(self):
        c = self.admin()
        for i in range(3):
            self.assertIn('set up', self.new(c, '2 30 MD3INF'), i)
        out = self.run_cmd(c, '2 30 MD3INF')
        self.assertIn('Already 3 beacons from the CLI on port 2', out)
        self.assertNotEqual(c.state_index, B.BEACON_TEXT_STATE)
        self.assertEqual(len(self.cfg.beacons), 6)
        self.assertEqual({b.get('origin') for b in self.cfg.beacons[3:]}, {'cli:MD2ABC'})
        self.assertIn('set up', self.new(c, '0 30 MD3INF'))            # another port: free
        self.assertIsNone(self.cfg.beacons[0].get('origin'))           # GUI beacons do not count

    def test_limit_counts_every_cli_caller(self):
        """ KOORDINATION>CLI-65: 3 per port over all CLI callers (beacon_api origin_prefix 'cli:') """
        for i, call in enumerate(('MD2ABC', 'MD3ABC', 'MD4ABC')):
            self.assertIn('set up', self.new(self.cli(rights=('beacon_sysop',), call=call), '2 30 MD3INF'), i)
        other = self.cli(rights=('beacon_sysop',), call='MD5ABC')
        self.assertIn('Already 3 beacons from the CLI on port 2', self.run_cmd(other, '2 30 MD3INF'))
        self.assertEqual(sorted(b.get('origin') for b in self.cfg.beacons[3:]),
                         ['cli:MD2ABC', 'cli:MD3ABC', 'cli:MD4ABC'])
        self.assertEqual(api.count_origin(port_id=2, prefix='cli:'), 3)

    def test_limit_checked_again_at_the_text(self):
        """ two sessions: both asked for the text, only as many as allowed are set up """
        c1, c2 = self.admin(), self.admin()
        self.new(c1, '2 30 MD3INF')
        self.new(c1, '2 30 MD3INF')
        self.run_cmd(c1, '2 30 MD3INF')
        self.run_cmd(c2, '2 30 MD3INF')
        c1._raw_input = b'one\r'
        self.assertIn('set up', c1._beacon_cmds.text_state())
        c2._raw_input = b'two\r'
        self.assertIn('Already 3 beacons', c2._beacon_cmds.text_state())
        self.assertEqual(len(self.cfg.beacons), 6)

    def test_usage(self):
        self.assertIn('HELP BEACON', self.run_cmd(self.admin(), 'X'))
        self.assertIn('HELP BEACON', self.run_cmd(self.admin(), '1 FOO'))


class TestTexts(unittest.TestCase):
    def test_every_language(self):
        from cfg.string_tab_stationtext import STR_TABLE_STATIONTEXT as S
        keys = [k for k in S if k.startswith('cli_bc_')]
        self.assertEqual(len(keys), 19)
        for k in keys:
            self.assertEqual(len(S[k]), 11, k)
            for i, text in enumerate(S[k]):
                self.assertEqual(text.count('{'), S[k][1].count('{'), (k, i))
                self.assertLessEqual(len(text), 78, (k, i))


class TestStringVarsWithoutConnection(unittest.TestCase):
    """ SECURITY>CLI-19 NIT 4: $lastConnDate / $lastConnTime in a beacon (no connection) - no error log """
    def test_no_connection_object(self):
        from cli import StringVARS as SV
        from log_assert import assert_no_logs
        for conn in (None, object(), SimpleNamespace(last_connect='')):
            with assert_no_logs(self, 'PoPT', level='ERROR'):
                self.assertEqual(SV.get_lastConnDate(connection=conn), '--/--')
                self.assertEqual(SV.get_lastConnTime(connection=conn), '--:--')


if __name__ == '__main__':
    unittest.main()
