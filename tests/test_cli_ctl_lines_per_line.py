"""
KOORDINATION>CORE-290 point 2: control lines (#NAM#, #QTH#, #LOC#) count per LINE, not per input. PoPT's own
answer to #REQUESTNAME sends #NAM#, #QTH# and #LOC# in one frame; the user CLI stored only the first of them
(cliMain_StrCmds.exec_str_cmd returned at the first match). The NODE/BOX/MCAST split their frames line by line
already (PRIO 25, GCV-44/48). Counter-checks: one control line per frame as before; a line refused by the rights
stores nothing while the others of the frame still run is the stand-in test below. Forms mock and real (as the
GCV-48 user lines: in delay the PoPT terminal sends its own //N in between).
"""
import types
import unittest

from cli_states_harness import form_classes
from test_station_data_states_tw import _Base, _user


class _CtlLines(_Base):
    USERS = {'MD1TCA': _user(), 'MD1TCB': _user(), 'MD1TCC': _user()}

    def test_all_three_in_one_frame(self):
        s = self.start('MD1TCA')
        s.send(b'#NAM# Erna\r#QTH# Kstadt\r#LOC# JO41BB\r', eol=b'')
        self.stored('MD1TCA', Name='Erna', QTH='Kstadt', LOC='JO41BB')
        s.disc()

    def test_crlf_and_lfcr(self):
        """ the line end rule (zeilenende.md): CR LF and LF CR are one line end each """
        s = self.start('MD1TCB')
        s.send(b'#NAM# Otto\r\n#QTH# Lstadt\n\r#LOC# JO46GG\r\n', eol=b'')
        self.stored('MD1TCB', Name='Otto', QTH='Lstadt', LOC='JO46GG')
        s.disc()

    def test_one_line_per_frame(self):
        """ counter-check: one control line per frame, as before """
        s = self.start('MD1TCC')
        self.line(s, '#NAM# Paul', r': Paul\r')
        self.line(s, '#QTH# Mstadt', r': Mstadt\r')
        self.stored('MD1TCC', Name='Paul', QTH='Mstadt')
        s.disc()


globals().update(form_classes(_CtlLines, forms=('mock', 'real')))


class TestRefusedLine(unittest.TestCase):
    """ stand-in: a line without its right stores nothing, the next line of the frame still runs """

    def test_refused_line_skipped(self):
        from cli.cli_main.cliMain_StrCmds import CliStrCommands
        done = []
        main = types.SimpleNamespace(new_last_line=b'', get_allowed_cmds=lambda: ['QTH'],
                                     set_parameter=lambda p: done.append(p[0]))
        sc = CliStrCommands.__new__(CliStrCommands)
        sc._cliMain = main
        sc._logTag = ''
        sc._str_cmd_exec = {b'#NAM#': lambda: 'name\r', b'#QTH#': lambda: 'qth\r'}
        self.assertEqual(sc.exec_str_cmd(b'#NAM# Erna\r#QTH# Kstadt\r'), 'qth\r')
        self.assertEqual(done, [b' Kstadt'])


if __name__ == '__main__':
    unittest.main()
