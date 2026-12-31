"""
TESTWACHE-208 (standard test, user wish): station data of the other station at a SYSOP station (User CLI, prefix
'//') seen over a real link, in the forms of tests/cli_states_harness.py (mock-up = full duplex without TXD/T2 first).
The measure is the handbook (doc/AX25_PoPT: "Info und Benutzerangaben", "Steuerzeilen", "Stationskennung {PoPT-…}",
"Pipe, QSO-Farben und WinSTOP"; data/help/de name.txt, qth.txt, loc.txt, si.txt):
- NAME (N), QTH, LOC [<Wert>]: "Gespeichert wird nur das erste Wort"; a new value replaces the old one; without a
  value the stored one is shown. The lines #NAM#, #QTH#, #LOC# store "wie NAME, QTH und LOC".
- '?' in the station ID: the station does not know the name. To a WinSTOP ID with '?' PoPT sends //N, //QTH, //LOC;
  if its name, QTH or locator is missing, //SI once; its answer //NAME, //QTH, //LOC fills its entry.
- $destName in the C text: the name of the other station if known, else its call.
Every check of a stored value reads the user DB of S (hook station_data_hooks:udb). Each test has its own call.
"""
import os
import re
import unittest

from cli_states_harness import PairCase, form_classes
from station_data_hooks import SYS_CALL, SYS_NAME, SYS_QTH

SID = r'\{PoPT-[^}\r]*\}'
CTX_END = r'CTX-END'
EMPTY = {'Name': '', 'QTH': '', 'LOC': ''}


def _user(**attrs):
    return {'attrs': dict(EMPTY, **attrs)}


class _Base(PairCase):
    S_CFG = {'hook': 'station_data_hooks:setup_sysop'}

    def udb(self, call):
        return self.pair.hook('station_data_hooks:udb', call=call)

    def start(self, call):
        """ link to the SYSOP station, the user types at once (no wait for anything); C text read """
        s = self.pair.open(call, SYS_CALL)
        s.prompt_call = None
        s.ctext = s.expect(CTX_END, msg=call + ' C text')
        sid = re.search(SID, s.ctext)
        if self.FORM != 'mock' and sid and sid.group(0).endswith('?}'):
            # forms real/delay: the user side is a PoPT terminal (station name 'TW207 <call>', cli_states_agent);
            # S's '?' makes it send '//N TW207 <call>' by itself (handbook: Stationskennung, '?'). Wait for S's
            # answer first, so the test's own lines never share a frame with it; only the first word is stored
            s.expect(r': TW207\r', msg=call + ' automatic //N of the PoPT terminal')
            self.stored(call, Name='TW207')
        return s

    def line(self, s, text, answer, msg=''):
        s.send(text)
        return s.expect(answer, msg=msg or text)

    def stored(self, call, **want):
        """ the user DB of S holds want (waits a moment: the line may still be on its way) """
        got = {}
        for _ in range(50):
            got = self.udb(call) or {}
            if all(got.get(k) == v for k, v in want.items()):
                return got
            s = self.pair.s
            s.cmd('clis')           # a round trip to S instead of a fixed sleep
        self.fail('%s: user DB %r, want %r' % (call, {k: got.get(k) for k in want}, want))


class _Unknown(_Base):
    """ unknown station: no name, QTH, locator in the user DB of S """
    USERS = {'MD1TSA': _user(), 'MD1TSB': _user(), 'MD1TSC': _user(), 'MD1TSD': _user(), 'MD1TSE': _user()}

    def test_id_and_greeting_of_an_unknown_station(self):
        s = self.start('MD1TSA')
        sid = re.search(SID, s.ctext)
        self.assertIsNotNone(sid, s.ctext)
        self.assertTrue(sid.group(0).endswith('?}'), sid.group(0))       # S does not know the name
        self.assertIn('HELLO MD1TSA CTX-END', s.ctext)                    # $destName = call
        s.disc()

    def test_sysop_commands_fill_the_fields(self):
        s = self.start('MD1TSB')
        self.line(s, '//N Max', r': Max\r')
        self.line(s, '//QTH Neustadt', r': Neustadt\r')
        self.line(s, '//LOC jo41bb', r': JO41BB')
        self.stored('MD1TSB', Name='Max', QTH='Neustadt', LOC='JO41BB')
        d = self.udb('MD1TSB')
        self.assertTrue(d['Distance'], d)                   # the distance from the locator
        s.disc()

    def test_control_lines_fill_the_fields(self):
        s = self.start('MD1TSC')
        self.line(s, '#NAM# Max', r': Max\r')
        self.line(s, '#QTH# Neustadt', r': Neustadt\r')
        self.line(s, '#LOC# JO41BB', r': JO41BB')
        self.stored('MD1TSC', Name='Max', QTH='Neustadt', LOC='JO41BB')
        s.disc()

    def test_only_the_first_word_sysop(self):
        """ name.txt / qth.txt: "Nur das erste Wort wird gespeichert" """
        s = self.start('MD1TSD')
        self.line(s, '//N Max Mustermann', r'Max[^\r]*\r')
        self.line(s, '//QTH Bad Homburg', r'Bad[^\r]*\r')
        self.stored('MD1TSD', Name='Max', QTH='Bad')
        s.disc()

    @unittest.expectedFailure
    def test_only_the_first_word_control_lines(self):
        """ KNOWN GCV-47 (B208-1): stored 'MaxMustermann' / 'BadHomburg' (blanks removed, cli_cmd_userDB._field_text).
            #NAM#/#QTH# store "wie NAME und QTH" = the first word """
        s = self.start('MD1TSE')
        self.line(s, '#NAM# Max Mustermann', r'Max[^\r]*\r')
        self.line(s, '#QTH# Bad Homburg', r'Bad[^\r]*\r')
        self.stored('MD1TSE', Name='Max', QTH='Bad')
        s.disc()


class _Lines(_Base):
    """ several command lines in one frame (a terminal may send them so; PoPT's own //SI answer is one output
        '//NAME ..\r//QTH ..\r//LOC ..'): every line runs, none is lost. The handbook limits only the control
        lines ("je Eingang zaehlt nur die erste") """
    USERS = {'MD1TSL': _user()}

    @unittest.expectedFailure
    def test_si_answer_lines_in_one_frame(self):
        """ KNOWN GCV-48 (B208-2): only the first '//' line of an input runs (cliMain._is_prefix), QTH and LOC
            are lost """
        s = self.start('MD1TSL')
        s.send('//NAME Willi\r//QTH Wstadt\r//LOC JO42CC')
        s.expect(r': Willi\r', msg='first line')
        self.stored('MD1TSL', Name='Willi', QTH='Wstadt', LOC='JO42CC')
        s.disc()


class _Overwrite(_Base):
    """ a station with stored values: a new value replaces it, an empty one shows it and changes nothing """
    OLD = dict(Name='Alt', QTH='Altstadt', LOC='JO40AA')
    USERS = {'MD1TSF': _user(**OLD), 'MD1TSG': _user(**OLD), 'MD1TSH': _user(**OLD)}

    def test_sysop_commands_replace(self):
        s = self.start('MD1TSF')
        self.line(s, '//N Neu', r': Neu\r')
        self.line(s, '//QTH Neustadt', r': Neustadt\r')
        self.line(s, '//LOC JO50BB', r': JO50BB')
        self.stored('MD1TSF', Name='Neu', QTH='Neustadt', LOC='JO50BB')
        s.disc()

    def test_control_lines_replace(self):
        s = self.start('MD1TSG')
        self.line(s, '#NAM# Neu', r': Neu\r')
        self.line(s, '#QTH# Neustadt', r': Neustadt\r')
        self.line(s, '#LOC# JO50BB', r': JO50BB')
        self.stored('MD1TSG', Name='Neu', QTH='Neustadt', LOC='JO50BB')
        s.disc()

    def test_without_value_shows_and_keeps(self):
        s = self.start('MD1TSH')
        self.line(s, '//N', r'Name: Alt\r')
        self.line(s, '//QTH', r'QTH: Altstadt\r')
        self.line(s, '//LOC', r'Locator: JO40AA')
        self.line(s, '#NAM#', r'Name: Alt\r')
        self.stored('MD1TSH', **self.OLD)
        s.disc()


class _Known(_Base):
    """ known station (user DB seed): greeted by name, S's ID without '?', no //SI, no //N """
    USERS = {'MD1TSK': _user(Name='Erna', QTH='Testdorf', LOC='JO40AA'),
             'MD1TSW': _user()}

    def test_seeded_station(self):
        s = self.start('MD1TSK')
        sid = re.search(SID, s.ctext)
        self.assertIsNotNone(sid, s.ctext)
        self.assertFalse(sid.group(0).endswith('?}'), sid.group(0))
        self.assertIn('HELLO Erna CTX-END', s.ctext)
        s.send('{WinSTOP-1.05-4}')                  # a WinSTOP that knows us
        before = self.line(s, '//N', r'Name: Erna\r')
        self.assertNotIn('//SI', before)
        self.assertNotIn('//N ', before)
        self.stored('MD1TSK', Name='Erna', QTH='Testdorf', LOC='JO40AA', Software='WinSTOP-1.05')
        s.disc()

    def test_known_through_the_winstop_exchange(self):
        """ unknown WinSTOP with '?': S sends //N, //QTH, //LOC and //SI; the answer fills the entry; the next
            connect: greeted by name, no '?', no //SI """
        s = self.start('MD1TSW')
        s.send('{WinSTOP-1.05-4?}')
        got = s.expect(r'//SI\r', msg='//SI of S')
        self.assertIn('//N %s\r' % SYS_NAME, got)
        self.assertIn('//QTH %s\r' % SYS_QTH, got)
        self.assertIn('//LOC JO40AA\r', got)                    # 6 characters to a non-PoPT station
        self.line(s, '//NAME Willi', r': Willi\r')
        self.line(s, '//QTH Wstadt', r': Wstadt\r')
        self.line(s, '//LOC JO42CC', r': JO42CC')
        self.stored('MD1TSW', Name='Willi', QTH='Wstadt', LOC='JO42CC')
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TSW'))
        s2 = self.start('MD1TSW')
        sid = re.search(SID, s2.ctext)
        self.assertIsNotNone(sid, s2.ctext)
        self.assertFalse(sid.group(0).endswith('?}'), sid.group(0))
        self.assertIn('HELLO Willi CTX-END', s2.ctext)
        s2.send('{WinSTOP-1.05-4}')
        before = self.line(s2, '//N', r'Name: Willi\r')
        self.assertNotIn('//SI', before)
        self.assertNotIn('//N ', before)
        s2.disc()


# forms of this module; POPT_FUNK_T208_FORMS=mock.real.delay picks some (suite.sh passes POPT_FUNK_* only)
CORE_FORMS = tuple(f for f in (os.environ.get('POPT_FUNK_T208_FORMS') or 'mock').split('.') if f)
for _t in (_Unknown, _Lines, _Overwrite, _Known):
    globals().update(form_classes(_t, CORE_FORMS))


if __name__ == '__main__':
    unittest.main()
