"""CONV C/H/R/S: sysop commands of the converse host links (cli/cli_commands/cli_cmd_conv.py), against a mock
of the LocalConverse interface agreed with DEV-Converse (see the module docstring)."""
import unittest

from cli.cli_commands.cli_cmd_conv import CliCmdConv, link_table
from cli_fake import make_cli


class MockConverse:
    """ LocalConverse interface for the host links; checks like converse/permlinks.normalize_link (short) """
    def __init__(self):
        self.rows = [dict(name='md2xyz', call='MD2XYZ', mode='l2', port_id=1, via=['MD3ABC'], state='up',
                          locked=False, tries=1, next_try=None, reason='', enabled=True),
                     dict(name='tnn01', call='MD1ABC', mode='l4', port_id=-1, via=[], state='idle',
                          locked=True, tries=3, next_try=150.0, reason='loop detect', enabled=True)]
        self.hostname, self.enabled, self.calls = 'md1nod', False, []

    def links(self):
        return [dict(r) for r in self.rows]

    def status(self):
        return dict(enabled=self.enabled, hostname=self.hostname, ssid=0, links=len(self.rows),
                    up=sum(r['state'] == 'up' for r in self.rows), locked=sum(r['locked'] for r in self.rows))

    def set_link(self, entry):
        self.calls.append(('set_link', entry))
        if len(entry['call']) > 9:
            return False, 'bad call'
        return True, ''

    def remove_link(self, name):
        self.calls.append(('remove_link', name))
        return (True, '') if any(r['name'] == name for r in self.rows) else (False, 'unknown name')

    def link_up(self, name):
        self.calls.append(('link_up', name))
        return True, ''

    def link_down(self, name):
        self.calls.append(('link_down', name))
        return True, ''

    def set_hostname(self, name):
        self.calls.append(('set_hostname', name))
        return True, ''

    def set_host_enabled(self, on):
        self.calls.append(('set_host_enabled', on))
        return True, ''

    def restart_links(self):
        self.calls.append(('restart_links',))


class TestConvHostCommands(unittest.TestCase):
    def _cli(self, sysop=True, conv=None):
        cli_obj, _sent = make_cli('NODE', sysop=sysop)
        self.conv = MockConverse() if conv is None else conv
        cli_obj._connection.own_port.popt_handler.get_loConverse.return_value = self.conv
        return cli_obj

    def run_cmd(self, cli_obj, *params):
        cli_obj.set_parameter([p.encode() for p in params])
        return cli_obj._command_set['CONV'][1]()

    def test_sub_of(self):
        self.assertEqual(CliCmdConv.sub_of(['c']), 'C')
        self.assertEqual(CliCmdConv.sub_of(['HOSTNAME', 'x']), 'H')     # TNN long form
        self.assertEqual(CliCmdConv.sub_of(['5']), '')                  # channel
        self.assertEqual(CliCmdConv.sub_of(['O']), '')                  # online list: DEV-Converse
        self.assertEqual(CliCmdConv.sub_of([]), '')

    def test_only_sysop(self):
        c = self._cli(sysop=False)
        for sub in ('C', 'H', 'R', 'S'):
            with self.subTest(sub=sub):
                self.assertIn('Sysop login (SYS) required', self.run_cmd(c, sub))
        self.assertEqual(self.conv.calls, [])

    def test_list(self):
        out = self.run_cmd(self._cli(), 'C')
        lines = out.strip('\r').split('\r')
        self.assertTrue(lines[0].startswith('Name'))
        self.assertIn('1 via MD3ABC', lines[1])
        self.assertIn('L4', lines[2])
        self.assertIn('locked loop detect', lines[2])
        self.assertIn('2:30', lines[2])
        self.assertTrue(all(len(ln) <= 79 for ln in lines))
        self.assertEqual(link_table([]), [link_table([])[0], '(no partners)'])

    def test_set_remove_switch(self):
        c = self._cli()
        self.assertIn('Partner md5new set', self.run_cmd(c, 'C', 'MD5NEW', 'MD5NEW', '2', 'via', 'md3abc'))
        self.assertEqual(self.conv.calls[-1], ('set_link', dict(name='md5new', call='MD5NEW', mode='l2',
                                                                port_id=2, via=['MD3ABC'], enabled=True)))
        self.run_cmd(c, 'C', 'nr', 'MD1ABC', 'l4')
        self.assertEqual(self.conv.calls[-1][1]['mode'], 'l4')
        self.run_cmd(c, 'C', 'fbb', 'MD5FBB', 'ACCEPT')
        self.assertEqual(self.conv.calls[-1][1]['mode'], 'accept')
        self.assertIn('Error: bad call', self.run_cmd(c, 'C', 'x', 'MD1ABCDEFGH', '0'))
        self.assertIn('removed', self.run_cmd(c, 'C', '-', 'md2xyz'))
        self.assertIn('Error: unknown name', self.run_cmd(c, 'C', '-', 'nope'))
        self.run_cmd(c, 'C', 'tnn01', 'off')
        self.assertEqual(self.conv.calls[-1], ('link_down', 'tnn01'))
        self.run_cmd(c, 'C', 'tnn01', 'ON')
        self.assertEqual(self.conv.calls[-1], ('link_up', 'tnn01'))
        self.assertIn('CONV C <name>', self.run_cmd(c, 'C', 'x', 'MD1ABC', 'port'))
        self.assertIn('CONV C <name>', self.run_cmd(c, 'C', 'x'))

    def test_hostname_restart_status(self):
        c = self._cli()
        self.assertIn('Host name: md1nod', self.run_cmd(c, 'H'))
        self.run_cmd(c, 'HOSTNAME', 'Popt99')
        self.assertEqual(self.conv.calls[-1], ('set_hostname', 'popt99'))
        self.run_cmd(c, 'H', '-')
        self.assertEqual(self.conv.calls[-1], ('set_hostname', ''))
        self.assertIn('dialing again', self.run_cmd(c, 'R'))
        self.assertEqual(self.conv.calls[-1], ('restart_links',))
        out = self.run_cmd(c, 'S')
        self.assertIn('Host links : off', out)
        self.assertIn('Links      : 1 up / 2', out)
        self.run_cmd(c, 'S', 'on')
        self.assertEqual(self.conv.calls[-1], ('set_host_enabled', True))

    def test_without_interface(self):
        # before V2b: LocalConverse without the methods -> short answer, no exception
        c = self._cli(conv=object())
        for params in (('C',), ('C', 'a', 'MD1ABC', '0'), ('H',), ('R',), ('S',), ('S', 'ON')):
            with self.subTest(params=params):
                self.assertIn('not available', self.run_cmd(c, *params))

    def test_broken_interface(self):
        class Broken(MockConverse):
            def set_link(self, entry):
                raise RuntimeError('boom')
        c = self._cli(conv=Broken())
        self.assertIn('Error', self.run_cmd(c, 'C', 'a', 'MD1ABC', '0'))

    def test_plain_conv_unchanged(self):
        c = self._cli()
        c._connection.enter_converse_cli.return_value = True
        self.assertEqual(self.run_cmd(c), '')
        self.assertEqual(self.run_cmd(c, '5'), '')
        self.assertEqual(self.conv.calls, [])


if __name__ == '__main__':
    unittest.main()
