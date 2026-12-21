"""CONV C/H/R/S: sysop commands of the converse host links (cli/cli_commands/cli_cmd_conv.py), against a mock
of the LocalConverse interface of DEV-Converse (feature/converse@38ccc50b, see the module docstring)."""
import unittest

from cli.cli_commands.cli_cmd_conv import CliCmdConv, link_table, status_lines
from cli.cli_main.cliMain import split_cmd_line
from cli_fake import make_cli


class MockConverse:
    """ LocalConverse interface for the host links; checks like converse/permlinks.normalize_link (short) """
    def __init__(self):
        self.rows = [dict(name='md2xyz', call='MD2XYZ', mode='l2', port_id=1, via=['MD3ABC'], state='up',
                          locked=False, tries=1, next_try=None, reason='', enabled=True),
                     dict(name='tnn01', call='MD1ABC', mode='l4', port_id=-1, via=[], state='idle',
                          locked=True, tries=3, next_try=150.0, reason='loop detect', enabled=True),
                     # fe4c7d2a: a switched-off partner (or main switch off) has state 'off', next_try None
                     dict(name='old', call='MD1OLD', mode='l2', port_id=0, via=[], state='off',
                          locked=False, tries=0, next_try=None, reason='', enabled=False)]
        self.hostname, self.enabled, self.calls = 'md1nod', False, []

    def link_rows(self):
        return [dict(r) for r in self.rows]

    def host_status(self):
        return dict(enabled=self.enabled, hostname=self.hostname, ssid=0, links=len(self.rows),
                    up=sum(r['state'] == 'up' for r in self.rows), locked=sum(r['locked'] for r in self.rows),
                    trace=False)

    def set_link(self, entry):
        self.calls.append(('set_link', entry))
        if len(entry['call']) > 9:
            return False, 'bad call'
        return True, ''

    def remove_link(self, name):
        self.calls.append(('remove_link', name))
        return (True, '') if any(r['name'] == name for r in self.rows) else (False, 'unknown name')

    def enable_link(self, name, on):
        self.calls.append(('enable_link', name, on))
        return (True, name) if any(r['name'] == name for r in self.rows) else (False, 'unknown name')

    def set_hostname(self, name):
        self.calls.append(('set_hostname', name))
        if self.rows[0]['state'] == 'up':
            return False, 'links open'
        return True, name or 'md1nod'

    def set_host_enabled(self, on):
        self.calls.append(('set_host_enabled', on))
        return True, ''

    def restart_links(self):
        self.calls.append(('restart_links',))
        return True, 'restarted'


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
        for word in ('Hallo', 'Clara', 'Ruhe', 'Servus', 'CH', 'HOSTX', 'SS'):     # not a sub command
            self.assertEqual(CliCmdConv.sub_of([word]), '', word)
        for word, sub in (('links', 'C'), ('host', 'H'), ('restart', 'R'), ('status', 'S')):
            self.assertEqual(CliCmdConv.sub_of([word]), sub)

    def test_conv_word_enters_converse_for_users(self):
        c = self._cli(sysop=False)
        c._connection.enter_converse_cli.return_value = True
        self.assertEqual(self.run_cmd(c, 'Hallo'), '')
        self.assertEqual(c._connection.enter_converse_cli.call_count, 1)
        self.assertEqual(self.conv.calls, [])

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
        self.assertRegex(lines[3], r'^old +MD1OLD +0 +off +0$')
        self.assertTrue(all(len(ln) <= 79 for ln in lines))
        self.assertEqual(link_table([]), [link_table([])[0], '(no partners)'])

    def test_learned_host_name_in_note(self):
        # CONVERSE>CLI-9 (a): the name the partner calls itself, when it differs; a reason wins
        row = dict(name='tnn', call='MD2NOD', mode='l2', port_id=1, via=[], enabled=True, state='up',
                   locked=False, tries=0, next_try=None, reason='', host='md2nod')
        self.assertTrue(link_table([row])[1].endswith('host md2nod'))
        self.assertNotIn('host', link_table([dict(row, host='')])[1])          # automatic: nothing
        self.assertNotIn('host', link_table([dict(row, host='TNN')])[1])       # same as the name
        line = link_table([dict(row, reason="wrong host: md2xx")])[1]
        self.assertTrue(line.endswith('wrong host: md2xx'))
        self.assertNotIn('host md2nod', line)

    def test_status_state_and_waiting_time(self):
        # CONVERSE>CLI-9 (b): state, and how long the longest waiting partner is not up ('since')
        import time
        lines = status_lines(dict(enabled=True, state='error', since=time.time() - 725))
        self.assertIn('State      : error for 12:0', '\r'.join(lines))
        self.assertIn('State      : up', '\r'.join(status_lines(dict(enabled=True, state='up', since=None))))
        self.assertIn('State      : -', '\r'.join(status_lines({})))                 # before r26: no field
        self.assertTrue(all(len(line) <= 79 for line in lines))

    def test_set_remove_switch(self):
        c = self._cli()
        self.assertIn('Partner md5new set', self.run_cmd(c, 'C', 'MD5NEW', 'MD5NEW', '2', 'via', 'md3abc'))
        self.assertEqual(self.conv.calls[-1], ('set_link', dict(name='md5new', call='MD5NEW', mode='l2',
                                                                port_id=2, via=['MD3ABC'])))   # enabled kept
        self.run_cmd(c, 'C', 'nr', 'MD1ABC', 'l4')
        self.assertEqual(self.conv.calls[-1][1]['mode'], 'l4')
        self.run_cmd(c, 'C', 'fbb', 'MD5FBB', 'ACCEPT')
        self.assertEqual(self.conv.calls[-1][1]['mode'], 'accept')
        self.assertIn('Error: bad call', self.run_cmd(c, 'C', 'x', 'MD1ABCDEFGH', '0'))
        self.assertIn('removed', self.run_cmd(c, 'C', '-', 'md2xyz'))
        self.assertIn('Error: unknown name', self.run_cmd(c, 'C', '-', 'nope'))
        self.run_cmd(c, 'C', 'tnn01', 'off')
        self.assertEqual(self.conv.calls[-1], ('enable_link', 'tnn01', False))
        self.run_cmd(c, 'C', 'tnn01', 'ON')
        self.assertEqual(self.conv.calls[-1], ('enable_link', 'tnn01', True))
        self.assertIn('Error: unknown name', self.run_cmd(c, 'C', 'nope', 'ON'))
        self.assertIn('CONV C <name>', self.run_cmd(c, 'C', 'x', 'MD1ABC', 'port'))
        self.assertIn('CONV C <name>', self.run_cmd(c, 'C', 'x'))

    def test_hostname_restart_status(self):
        c = self._cli()
        self.assertIn('Host name: md1nod', self.run_cmd(c, 'H'))
        self.assertIn('Error: links open', self.run_cmd(c, 'HOSTNAME', 'Popt99'))     # link md2xyz is up
        self.assertEqual(self.conv.calls[-1], ('set_hostname', 'popt99'))
        self.conv.rows[0]['state'] = 'idle'
        self.assertIn('Host name popt99', self.run_cmd(c, 'H', 'Popt99'))
        self.assertIn('Host name md1nod', self.run_cmd(c, 'H', '-'))              # node call, as returned
        self.assertEqual(self.conv.calls[-1], ('set_hostname', ''))
        self.assertIn('dialing again', self.run_cmd(c, 'R'))
        self.assertEqual(self.conv.calls[-1], ('restart_links',))
        out = self.run_cmd(c, 'S')
        self.assertIn('Host links : off', out)
        self.assertIn('Links      : 0 up / 3', out)               # md2xyz set idle above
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

    def test_conv_channel(self):
        # CONV <number> -> enter_converse_cli(channel=<int>); LocalConverse checks 0..32767 (3f20d614)
        c = self._cli(sysop=False)
        enter = c._connection.enter_converse_cli
        enter.return_value = True
        for word, kw in (('5', {'channel': 5}), ('0', {'channel': 0}), ('32768', {'channel': 32768}),
                         ('Hallo', {}), ('-1', {})):
            enter.reset_mock()
            self.assertEqual(self.run_cmd(c, word), '', word)
            enter.assert_called_once_with(**kw)
        enter.reset_mock()
        self.run_cmd(c)
        enter.assert_called_once_with()
        self.assertEqual(CliCmdConv.channel_of(['12']), 12)
        self.assertIsNone(CliCmdConv.channel_of(['x12']))

    def test_conv_o_lists_without_login(self):
        # CONV O -> LocalConverse.online_text(sysop, encoding) bytes, no converse entry, prompt follows
        calls = []

        class Online(MockConverse):
            def online_text(self, sysop=False, encoding='UTF-8'):
                calls.append((sysop, encoding))
                return 'Kanal 0: MD1ABC MD1DEF\r\nKanal 7: MD2XYZ\r\n'.encode(encoding)
        for sysop in (False, True):
            c = self._cli(sysop=sysop, conv=Online())
            out = self.run_cmd(c, 'o')
            self.assertEqual(out, '\rKanal 0: MD1ABC MD1DEF\rKanal 7: MD2XYZ\r')
            self.assertEqual(c._connection.enter_converse_cli.call_count, 0)
            self.assertFalse(c.skip_prompt)
            self.assertEqual(calls[-1], (sysop, c.cli_encoding[0]))
        c = self._cli(sysop=False)                                         # converse without online_text
        self.assertIn('not available', self.run_cmd(c, 'O'))
        self.assertEqual(c._connection.enter_converse_cli.call_count, 0)

    def test_plain_conv_unchanged(self):
        c = self._cli()
        c._connection.enter_converse_cli.return_value = True
        self.assertEqual(self.run_cmd(c), '')
        self.assertEqual(self.run_cmd(c, '5'), '')
        self.assertEqual(self.conv.calls, [])


class FakeLinkCLI:
    """ ConverseLinkCLI stand-in: records what it gets """
    def __init__(self):
        self.got = []

    def cli_exec(self, inp=b''):
        self.got.append(bytes(inp))


HOST = b'/\xff\x80HOST md2xyz PoPT-2.127 pm\r'


class TestConversRestOfFrame(unittest.TestCase):
    """ TNN host link: 'convers' and the /..HOST line in one frame (KOORDINATION>CLI-40) """
    def _cli(self, typ='NODE'):
        cli_obj, sent = make_cli(typ)
        self.link = FakeLinkCLI()
        conn = cli_obj._connection

        def enter(channel=None):
            self.channel = channel
            conn.cli = self.link
        conn.enter_converse_cli.side_effect = enter
        conn.cli = cli_obj
        cli_obj.change_cli_state(1)
        sent.clear()
        return cli_obj, sent

    def test_split_cmd_line(self):
        self.assertEqual(split_cmd_line(b'\rconvers\r' + HOST), (b'convers', HOST))
        self.assertEqual(split_cmd_line(b'convers\r\n' + HOST), (b'convers', HOST))
        self.assertEqual(split_cmd_line(b'convers\n' + HOST), (b'convers', HOST))
        self.assertEqual(split_cmd_line(b'MH 1'), (b'MH 1', b''))
        self.assertEqual(split_cmd_line(b'\r\n'), (b'', b''))

    def test_convers_and_host_in_one_frame(self):
        for frame in (b'convers\r' + HOST, b'CONVERS\r\n' + HOST, b'\rconvers\r' + HOST,
                      b'convers\r' + HOST + b'/\xff\x80USER md1abc md2xyz 0 -1 0\r'):
            with self.subTest(frame=frame):
                c, sent = self._cli()
                c.cli_exec(frame)
                self.assertEqual(c._connection.enter_converse_cli.call_count, 1)
                rest = frame.lstrip(b'\r').split(b'\r', 1)[1].lstrip(b'\n')
                self.assertEqual(self.link.got, [rest])          # unchanged, 0xFF kept, one call
                self.assertFalse(any(b'HOST' in s or b'not know' in s for s in sent))   # no echo

    def test_convers_alone_and_partial_rest(self):
        c, sent = self._cli()
        c.cli_exec(b'convers\r')
        self.assertEqual(self.link.got, [])
        c, sent = self._cli()
        c.cli_exec(b'convers\r/\xff\x80HO')                    # line cut by the frame: link CLI assembles
        self.assertEqual(self.link.got, [b'/\xff\x80HO'])

    def test_other_commands_exactly_as_before(self):
        # KOORDINATION>CLI-41: two commands or pasted lines in one frame behave exactly as before
        # 80f2c640 (whole input split at blanks only, no carry-over); only CONV/CONVERS take the first line.
        # Since PRIO 25 the NODE CLI runs such frames line by line (test_cli_frame_lines.py); BOX and
        # MCAST keep this old behaviour until their owners agree.
        def old_parse(inp):
            parts = (b'\r' + inp).split(b' ')
            return parts[0].upper().replace(b'\r', b'').replace(b'//', b''), [x.strip() for x in parts[1:]]

        frames = (b'MH\rPORT\r', b'ECHO a\rb\r', b'C MD1ABC\rhello there\r', b'ECHO x\r\nMH\r',
                  b'MH 1\r', b'\rMH\r', b'HELP\r\rHELP\r', b'CONNECT\rCONV\r', b'MH\rCONV\r')
        for typ, frame in [(t, f) for t in ('BOX', 'MCAST') for f in frames]:
            with self.subTest(typ=typ, frame=frame):
                c, sent = self._cli(typ)
                seen = {}
                fake = (lambda: (seen.setdefault('x', (c._cmd, list(c._parameter))), 'OUT\r')[1])
                c._command_set = {k: (v[0], fake, v[2], v[3]) for k, v in c._command_set.items()}
                c.cli_exec(frame)
                cmd, params = old_parse(frame)
                if 'x' in seen:
                    self.assertEqual(seen['x'][1], params)
                else:                                   # unknown / ambiguous: same answer as before
                    self.assertTrue(any(b'not know' in s for s in sent), sent)
                    self.assertNotIn(b'\r', cmd[:-1] if cmd.endswith(b'\r') else cmd)
                self.assertEqual(self.link.got, [])
                self.assertEqual(c._cmd_rest, b'')
                self.assertEqual(c._last_line, b'')    # nothing carried into the next pass, as before
                self.assertEqual(c._connection.enter_converse_cli.call_count, 0)

    def test_conv_with_channel_gives_rest_to_converse(self):
        c, sent = self._cli()
        c.cli_exec(b'conv 5\rhello\r')
        self.assertEqual(self.link.got, [b'hello\r'])
        self.assertEqual(self.channel, 5)


class TestConvWithRealConverse(unittest.TestCase):
    """ CONV C/H/R/S end to end against the real LocalConverse (DEV-Converse, in ai-dev since R24):
    the interface of the mock above must match; settings in a patched POPT_CFG, no PoPT, no network """

    def setUp(self):
        from unittest.mock import MagicMock, patch
        from types import SimpleNamespace
        from cfg.converse_cfg import normalize_converse_cfg
        from cli.LocalConverse import LocalConverse
        self.store = normalize_converse_cfg({'host_enabled': False, 'host_links': [
            {'name': 'md2nod', 'call': 'MD2NOD', 'mode': 'l2', 'port_id': 1, 'via': ['MD5DIG'],
             'enabled': True}]})

        def put(value):
            self.store = normalize_converse_cfg(value)
        for name, fn in (('get_converse_cfg', lambda: normalize_converse_cfg(self.store)),
                         ('set_converse_cfg', put), ('request_save', lambda: True)):
            patcher = patch('cfg.popt_config.POPT_CFG.' + name, side_effect=fn)
            patcher.start()
            self.addCleanup(patcher.stop)
        handler = MagicMock()
        handler.get_routing_engine.return_value = SimpleNamespace(node_call='MD1NOD')
        self.lc = LocalConverse(handler, clock=lambda: 1_000_000.0)
        self.cli, _sent = make_cli('NODE', sysop=True)
        self.cli._connection.own_port.popt_handler.get_loConverse.return_value = self.lc

    def run_cmd(self, *params):
        self.cli.set_parameter([p.encode() for p in params])
        return self.cli._command_set['CONV'][1]()

    def test_list_set_switch_remove(self):
        out = self.run_cmd('C')
        self.assertIn('md2nod', out)
        self.assertIn('1 via MD5DIG', out)
        self.assertIn('off', out)                                       # master switch off
        self.assertIn('Partner md5new set', self.run_cmd('C', 'md5new', 'MD5NEW', '2', 'via', 'md3abc'))
        self.assertEqual([l['name'] for l in self.store['host_links']], ['md2nod', 'md5new'])
        self.assertIn('Partner nr set', self.run_cmd('C', 'nr', 'MD1ABC', 'L4'))
        self.assertEqual(self.store['host_links'][-1]['mode'], 'l4')
        self.run_cmd('C', 'md5new', 'OFF')
        self.assertFalse(self.store['host_links'][1]['enabled'])
        self.assertIn('Error', self.run_cmd('C', 'nope', 'ON'))
        self.assertIn('removed', self.run_cmd('C', '-', 'md5new'))
        self.assertEqual([l['name'] for l in self.store['host_links']], ['md2nod', 'nr'])
        for line in self.run_cmd('C').split('\r'):
            self.assertLessEqual(len(line), 79, line)

    def test_hostname_status_restart(self):
        self.assertIn('Host name: md1nod', self.run_cmd('H'))
        self.assertIn('Host name popt99', self.run_cmd('H', 'Popt99'))
        self.assertEqual(self.store['hostname'], 'popt99')
        self.assertIn('Host name md1nod', self.run_cmd('H', '-'))
        out = self.run_cmd('S')
        self.assertIn('Host links : off', out)
        self.assertIn('Links      : 0 up / 1', out)
        self.assertIn('Host links on', self.run_cmd('S', 'ON'))
        self.assertTrue(self.store['host_enabled'])
        self.assertIn('dialing again', self.run_cmd('R'))

    def test_users_get_no_sub_commands(self):
        cli_obj, _sent = make_cli('NODE', sysop=False)
        cli_obj._connection.own_port.popt_handler.get_loConverse.return_value = self.lc
        cli_obj.set_parameter([b'S', b'ON'])
        self.assertIn('SYS', cli_obj._command_set['CONV'][1]())
        self.assertFalse(self.store['host_enabled'])

if __name__ == '__main__':
    unittest.main()
