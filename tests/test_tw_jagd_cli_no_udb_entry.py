"""
Testwache hunt R67 (KOORDINATION: b9ba6a199 / Core 93f98b966): a one-character call has no user DB entry. Not only
the managed digi: the station connects the node itself and types EVERY CLI command of CLI_DEF_CMD_ALL, without and
with a parameter (name, QTH, locator, mail, language, page stop, encoding ...). No ERROR/exception in the log, the
node answers, the link ends cleanly. Real code (tests/node_e2e_sim.py), invented calls.
"""
import unittest
from unittest import mock

import node_e2e_sim
from cli.cli_const import CLI_DEF_CMD_ALL
from node_e2e_sim import NodeSim

SKIP = {'BYE', 'QUIT', 'C', 'C!', 'CONNECT', 'CONV', 'D', 'R'}     # end the link or connect on
# the node sim stubs the port handler: these four fail the same way for a normal call (no user DB question)
SIM_GAPS = {'BWSTAT', 'CHIST', 'CSTAT', 'DXLIST'}
PARAM = {'NAME': b'Tester', 'QTH': b'Testort', 'LOC': b'JO40AA', 'ZIP': b'12345', 'PRMAIL': b'MD5ABC@MD5BBS',
         'EMAIL': b'x@example.org', 'WEB': b'example.org', 'LANG': b'2', 'OP': b'10', 'UMLAUT': b'UTF-8'}


class TestOneCharStationEveryCommand(unittest.TestCase):
    def run_cmds(self, with_param):
        with mock.patch.object(node_e2e_sim, 'CALL_A', 'A'), NodeSim(mode='node') as sim:
            self.assertTrue(sim.run_until(sim.a_up, max_s=60), f'no link; {sim.errors.lines}')
            sim.run_for(5)
            bad = []
            for cmd in CLI_DEF_CMD_ALL:
                if cmd in SKIP or cmd in SIM_GAPS:
                    continue
                arg = PARAM.get(cmd, b'1') if with_param else b''
                sim.a.tx_raw += cmd.encode() + (b' ' + arg if arg else b'') + b'\r'
                n = len(sim.errors.lines)
                try:
                    sim.run_for(8)
                except Exception as ex:     # noqa: BLE001  collect, go on with the next command
                    bad.append((cmd, repr(ex)[:90]))
                    sim.run_for(1)
                bad += [(cmd, line[:90]) for line in sim.errors.lines[n:]]
            self.assertTrue(sim.a.rx_data, 'the node answered nothing')
            self.assertTrue(sim.a_up(), 'a command broke the link')
            sim.a.conn_disco()
            self.assertTrue(sim.run_until(lambda: sim.a.closed and not sim.d_conns(), max_s=300))
            self.assertEqual(bad, [])

    def test_every_command_bare(self):
        self.run_cmds(False)

    def test_every_command_with_parameter(self):
        self.run_cmds(True)


if __name__ == '__main__':
    unittest.main()
