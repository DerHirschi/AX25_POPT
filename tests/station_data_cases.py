"""
TESTWACHE-208 cases (templates, FORM None) of tests/test_station_data_states_*tw.py - one module per form, each
under 5 min (standard test, user wish): station data of the other station at a SYSOP station (User CLI, prefix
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
import re
import unittest

from cli_states_harness import PairCase, BOX_CALL, NODE_CALL, PROMPT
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
        """ name.txt: "Nur das erste Wort wird gespeichert"; qth.txt: "Der ganze Text wird gespeichert" (user
            decision 31.12., KOORDINATION>PRP-163) """
        s = self.start('MD1TSD')
        self.line(s, '//N Max Mustermann', r'Max[^\r]*\r')
        self.line(s, '//QTH Bad   Homburg', r'Bad Homburg[^\r]*\r')
        self.stored('MD1TSD', Name='Max', QTH='Bad Homburg')
        s.disc()

    def test_only_the_first_word_control_lines(self):
        """ GCV-47 (B208-1, fixed): stored were 'MaxMustermann' / 'BadHomburg' (blanks removed,
            cli_cmd_userDB._field_text). #NAM#/#QTH# store "wie NAME und QTH": the first word, QTH the whole text
            (KOORDINATION>PRP-163) """
        s = self.start('MD1TSE')
        self.line(s, '#NAM# Max Mustermann', r'Max[^\r]*\r')
        self.line(s, '#QTH# Bad Homburg', r'Bad Homburg[^\r]*\r')
        self.stored('MD1TSE', Name='Max', QTH='Bad Homburg')
        s.disc()


class _Lines(_Base):
    """ several command lines in one frame (a terminal may send them so; PoPT's own //SI answer is one output
        '//NAME ..\r//QTH ..\r//LOC ..'): every line runs, none is lost. The handbook limits only the control
        lines ("je Eingang zaehlt nur die erste") """
    USERS = {'MD1TSL': _user()}

    def test_si_answer_lines_in_one_frame(self):
        """ GCV-48 (B208-2, fixed): every '//' line of an input runs - before only the first one, QTH and LOC
            were lost """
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


class _Charset(_Base):
    """ character set of the other station (handbook "Stationskennung {PoPT-…}": digit 0 CP437, 1 ASCII with
        umlauts written out, 3 Latin-1, 4 UTF-8; UMLAUT (UM) <ä>: "erkennt am mitgeschickten ä die Kodierung ...
        PoPT speichert den Wert im UserDB-Eintrag"). Umlauts both ways: the stored value and S's answer in the
        station's bytes. The user side sends bytes (Session.send with bytes) """
    USERS = {'MD1TZA': _user(), 'MD1TZB': _user(), 'MD1TZC': _user(), 'MD1TZD': _user(Name='Jürgen'),
             'MD1TZE': _user(Encoding='CP437'), 'MD1TZF': _user(), 'MD1TZG': _user(), 'MD1TZH': _user(),
             'MD1TZI': _user()}

    def _flag(self, call, flag, raw, echo, enc):
        s = self.start(call)
        s.send(('{WinSTOP-1.05-%s}' % flag).encode())
        # the answer in the station's bytes (texts of the agent are latin-1 views of the bytes)
        self.line(s, b'//N ' + raw, re.escape(': ' + echo.decode('latin-1')) + r'\r')
        self.stored(call, Name='Jürgen', Encoding=enc)
        s.disc()

    def test_cp437(self):
        self._flag('MD1TZA', '0', b'J\x81rgen', b'J\x81rgen', 'CP437')

    def test_latin_1(self):
        """ GCV-64 (fixed): a Latin-1 station (ID digit 3) is stored as LATIN_1, not as CP437 """
        self._flag('MD1TZB', '3', b'J\xfcrgen', b'J\xfcrgen', 'LATIN_1')

    def test_utf_8(self):
        self._flag('MD1TZC', '4', 'Jürgen'.encode('utf-8'), 'Jürgen'.encode('utf-8'), 'UTF-8')

    def test_ascii_ae_writes_umlauts_out(self):
        s = self.start('MD1TZD')
        s.send(b'{WinSTOP-1.05-1}')
        self.line(s, '//N', r'Name: Juergen\r')
        self.stored('MD1TZD', Name='Jürgen', Encoding='ASCII-AE')
        s.disc()

    def test_encoding_from_the_user_db_without_id(self):
        s = self.start('MD1TZE')
        self.line(s, b'#NAM# J\x81rgen', re.escape(': J\x81rgen') + r'\r')
        self.stored('MD1TZE', Name='Jürgen', Encoding='CP437')
        s.disc()

    def test_umlaut_command_sets_and_keeps_the_encoding(self):
        s = self.start('MD1TZF')
        self.line(s, b'//UM \xe4', r'LATIN_1\r')
        self.line(s, b'//QTH K\xf6ln', re.escape(': K\xf6ln') + r'\r')
        self.stored('MD1TZF', QTH='Köln', Encoding='LATIN_1')
        s.disc()
        self.assertTrue(self.pair.srv_gone('MD1TZF'))
        s2 = self.start('MD1TZF')                       # next connect, no station ID: Latin-1 from the user DB
        self.line(s2, b'//QTH', re.escape('QTH: K\xf6ln') + r'\r')
        s2.disc()

    def test_cp437_detected_without_id(self):
        """ user decision on GCV-55: the character set of a new station is detected; CP437 bytes without a station
            ID -> CP437 """
        s = self.start('MD1TZH')
        self.line(s, b'//N J\x81rgen', re.escape(': J\x81rgen') + r'\r')
        self.stored('MD1TZH', Name='Jürgen')
        s.disc()

    def test_detection_wins_over_the_id(self):
        """ GCV-55 (user decision, fixed): station ID (WinSTOP format, digit 4 = UTF-8) and the detected bytes
            (CP437) disagree -> the detection wins, a short info in the status line. Seen: 'Jrgen' stored, no info.
            The info: some ui event kind of S that a plain ASCII line of the same station does not bring """
        s = self.start('MD1TZI')
        s.send(b'{WinSTOP-1.05-4}')
        m0 = self.pair.hook('station_data_hooks:events_mark')
        self.line(s, '//QTH Testort', r': Testort\r')
        self.stored('MD1TZI', QTH='Testort')
        m1 = self.pair.hook('station_data_hooks:events_mark')
        plain = set(self.pair.hook('station_data_hooks:events_since', mark=m0)[:m1 - m0])
        self.line(s, b'//N J\x81rgen', r': J[^\r]*\r')
        self.stored('MD1TZI', Name='Jürgen')
        new = set(self.pair.hook('station_data_hooks:events_since', mark=m1)) - plain
        self.assertTrue(new, 'no info of the core about the character set')
        s.disc()

    def test_wrong_bytes_for_the_encoding_store_no_garbage(self):
        """ UTF-8 station (flag 4) sends a CP437 byte: no control character or replacement sign is stored (the
            byte is dropped, 'Jrgen': decoded with 'ignore'; the handbook says nothing about it) """
        s = self.start('MD1TZG')
        s.send(b'{WinSTOP-1.05-4}')
        s.send(b'//N J\x81rgen')
        s.expect(r': J[^\r]*\r')
        got = self.udb('MD1TZG')
        self.assertTrue(got['Name'].isprintable() and '\ufffd' not in got['Name'], got)
        s.disc()


class _Limits(_Base):
    """ limits (UserDB SELF_SET_MAX: Name 20, QTH 40, LOC 10; only printable text; a locator only if plausible,
        Maidenhead 4/6/8/10, upper case) and the NODE (NA) and BOX (NAME, #NAM#) ways of the same fields """
    OLD = dict(Name='Alt', QTH='Altstadt', LOC='JO40AA')
    USERS = {'MD1TGA': _user(**OLD), 'MD1TGB': _user(**OLD), 'MD1TGC': _user(**OLD), 'MD1TGD': _user(**OLD),
             'MD1TGE': _user(**OLD), 'MD1TGF': _user(), 'MD1TGG': _user()}

    def test_cut_to_the_view_length(self):
        s = self.start('MD1TGA')
        self.line(s, '//N ' + 'N' * 25, r': N{20}\r')
        self.line(s, '//QTH ' + 'Q' * 45, r': Q{40}\r')
        self.stored('MD1TGA', Name='N' * 20, QTH='Q' * 40)
        s.disc()

    def test_locator_forms(self):
        s = self.start('MD1TGB')
        for loc, want in (('jo41', 'JO41'), ('JO41BB12', 'JO41BB12'), ('jo41bb12cc', 'JO41BB12CC')):
            with self.subTest(loc=loc):
                self.line(s, '//LOC ' + loc, ': %s' % want)
                self.stored('MD1TGB', LOC=want)
        s.disc()

    def test_implausible_locator_keeps_the_old(self):
        s = self.start('MD1TGC')
        self.line(s, '//LOC JO40AB', r': JO40AB')
        for bad in ('XX99', 'JO40ZZ', 'JO40AB1', 'J0', '12AB'):
            with self.subTest(bad=bad):
                self.line(s, '//LOC ' + bad, r'Locator: JO40AB')
                self.line(s, '#LOC# ' + bad, r'Locator: JO40AB')
        self.stored('MD1TGC', LOC='JO40AB')
        s.disc()

    def test_control_characters_are_not_stored(self):
        s = self.start('MD1TGD')
        self.line(s, b'//N M\x1b[2Jax\x07', r': M[^\r]*\r')
        got = self.udb('MD1TGD')
        self.assertTrue(got['Name'].isprintable(), got)
        self.assertNotIn('\x1b', got['Name'])
        s.disc()

    def test_umlauts_utf_8_default(self):
        """ GCV-55 (B208-3, fixed; user decision: the character set of a new station is detected): a new user DB entry
            has Encoding 'CP437' (UserDBmain.Client), the UTF-8 bytes are stored as 'J\u251c\u2562rg' """
        s = self.start('MD1TGE')
        self.line(s, '//N Jörg', re.escape(': ' + 'Jörg'.encode('utf-8').decode('latin-1')) + r'\r')
        self.line(s, '#QTH# Görlitz', re.escape(': ' + 'Görlitz'.encode('utf-8').decode('latin-1')) + r'\r')
        self.stored('MD1TGE', Name='Jörg', QTH='Görlitz')
        s.disc()

    def test_node_way(self):
        s = self.pair.connect('MD1TGF', NODE_CALL)
        s.cmd('NA Max')
        s.cmd('QTH Neustadt')
        s.cmd('LOC JO41BB')
        self.stored('MD1TGF', Name='Max', QTH='Neustadt', LOC='JO41BB')
        s.send('Q')
        s.wait_gone()

    def test_box_way(self):
        s = self.pair.connect('MD1TGG', BOX_CALL)
        s.cmd('NAME Max')
        s.cmd('#QTH# Neustadt', until=r': Neustadt\r')    # a control line gets no prompt
        s.cmd('LOC JO41BB')
        self.stored('MD1TGG', Name='Max', QTH='Neustadt', LOC='JO41BB')
        s.send('Q')
        s.wait_gone()


class _Remote(_Base):
    """ counter-check over the GUI ways (query userdb.entry, admin): what the station set over the link is what the
        local GUI and the remote GUI show (tests/gui_compare: one value, every way) """
    USERS = {'MD1TRA': _user(), 'MD1TRB': _user(Name='Erna', QTH='Testdorf', LOC='JO40AA')}
    KEYS = ('Name', 'QTH', 'LOC', 'Encoding', 'Software')

    def ways(self, call):
        db = self.udb(call)
        loc = self.pair.hook('station_data_hooks:local_entry', call=call)
        net = self.pair.hook('station_data_hooks:remote_entry', call=call)
        self.assertIsInstance(net, dict, net)
        value = net.get('value', net)
        for k in self.KEYS:
            with self.subTest(field=k):
                self.assertEqual(loc.get(k), db.get(k), ('local', k))
                self.assertEqual(value.get(k), db.get(k), ('remote', k))
        return value

    def test_set_over_the_link(self):
        s = self.start('MD1TRA')
        s.send(b'{WinSTOP-1.05-0}')
        self.line(s, b'//N J\x81rgen', re.escape(': J\x81rgen') + r'\r')
        self.line(s, '#QTH# Neustadt', r': Neustadt\r')
        self.line(s, '//LOC JO41BB', r': JO41BB')
        self.stored('MD1TRA', Name='Jürgen', QTH='Neustadt', LOC='JO41BB', Encoding='CP437')
        v = self.ways('MD1TRA')
        self.assertEqual((v['Name'], v['Software']), ('Jürgen', 'WinSTOP-1.05'))
        s.disc()

    def test_seeded_station(self):
        v = self.ways('MD1TRB')
        self.assertEqual((v['Name'], v['QTH'], v['LOC']), ('Erna', 'Testdorf', 'JO40AA'))


class _States(_Base):
    """ the lines in other CLI states (handbook: control lines "vor den Befehlen" of the CLIs; game.txt: "//<cmd>
        CLI-Befehl" at the table and in the lobby; talk.txt: "Jede Zeile geht an die Station"; sp.txt: the text of a
        mail). Code: exec_str_cmd only in state 1 (cliMain._s1), ACHAT and GAME run '//' lines as CLI commands.
        At the NODE (no prefix, NAME is NA) and the BOX """
    USERS = {'MD1TSS': _user(), 'MD1TST': _user(), 'MD1TSU': _user(), 'MD1TSV': _user(), 'MD1TSX': _user(),
             'MD1TSZ': _user()}

    def node(self, call):
        return self.pair.connect(call, NODE_CALL)

    def test_achat(self):
        """ ACHAT (state 10): '#NAM#' is chat text, never stored; '//NA <name>' runs as a CLI command (code; the
            help achat.txt lists only the chat commands) """
        s = self.node('MD1TSS')
        ans = s.cmd('ACHAT', until=r'=== APRS Chat[^\r]*\r|' + PROMPT[NODE_CALL])
        if self.pair.wait_srv_state('MD1TSS', 10, NODE_CALL, t=3) != 10:
            # S has only an AXIP port and no APRS service (cli_states_agent): no chat to enter here
            s.send('Q')
            s.wait_gone()
            self.skipTest('ACHAT not entered at S: %r' % ans[-200:])
        s.send('#NAM# Max')
        self.line(s, '//NA', r'Name: \r')
        self.line(s, '//NA Chat', r': Chat\r')
        self.stored('MD1TSS', Name='Chat')
        s.cmd('//EXIT')
        self.assertEqual(self.pair.srv_state('MD1TSS', NODE_CALL), 1)
        s.send('Q')
        s.wait_gone()

    def test_game_lobby(self):
        """ GAME lobby (state 21): '#NAM#' is lobby input, never stored; '//NA <name>' is a CLI command (game.txt) """
        s = self.node('MD1TST')
        s.send('GAME')
        self.assertEqual(self.pair.wait_srv_state('MD1TST', 21, NODE_CALL), 21)
        s.send('#NAM# Max')
        self.line(s, '//NA', r'Name: \r')
        self.line(s, '//NA Spiel', r': Spiel\r')
        self.stored('MD1TST', Name='Spiel')
        s.send('EXIT')
        self.assertEqual(self.pair.wait_srv_state('MD1TST', 1, NODE_CALL), 1)
        s.send('Q')
        s.wait_gone()

    def test_talk(self):
        """ TALK (state 11): every line goes to the partner as text, also '#NAM#' and '//NA'; nothing stored """
        b = self.node('MD1TSV')
        a = self.node('MD1TSU')
        a.send('TALK MD1TSV')
        self.assertEqual(self.pair.wait_srv_state('MD1TSU', 11, NODE_CALL), 11)
        a.send('#NAM# Max')
        a.send('//NA Max')
        b.expect(r'#NAM# Max', msg='talk line at the partner')
        b.expect(r'//NA Max', msg='talk line at the partner')
        a.send('/Q')
        self.assertEqual(self.pair.wait_srv_state('MD1TSU', 1, NODE_CALL), 1)
        for call in ('MD1TSU', 'MD1TSV'):
            self.assertEqual(self.udb(call)['Name'], '', call)
        for x in (a, b):
            x.send('Q')
            x.wait_gone()

    def test_box_mail_text(self):
        """ writing a mail (state 8): the lines are mail text, nothing stored """
        from test_cli_states_bbs_tw import TITLE_Q, TEXT_Q, OK_LOCAL, _b
        s = self.pair.connect('MD1TSX', BOX_CALL)
        s.send('SP MD1TSZ')
        s.expect(TITLE_Q)
        s.send('T208 lines')
        s.expect(TEXT_Q)
        s.send('#NAM# Max')
        s.send('NAME Max')
        s.send('#QTH# Neustadt')
        s.cmd('/EX', until=OK_LOCAL + '|' + PROMPT[BOX_CALL])
        got = [m for m in self.pair.hook('test_cli_states_bbs_tw:box_mails', marker='T208 lines')
               if m['table'] == 'pms_in_msg']
        self.assertEqual(len(got), 1, got)
        self.assertTrue(_b(got[0]['msg']).startswith(b'#NAM# Max\rNAME Max\r#QTH# Neustadt\r'), got)
        d = self.udb('MD1TSX')
        self.assertEqual((d['Name'], d['QTH']), ('', ''), d)
        s.send('Q')
        s.wait_gone()


class _UdsImport(_Base):
    """ known station from a UDB GET file (handbook "User-DB: UDB GET ...": "Import: Kommt eine solche Datei von
        genau der Station, deren Rufzeichen im Kopf steht, landet sie in einer Vorschau. PoPT uebernimmt nichts von
        selbst, nur was der Sysop dort auswaehlt"). Then the station is known at the SYSOP station """
    USERS = {'MD1TUA': _user(), 'MD1TUC': _user(), 'MD1TUD': _user()}
    BOX_PEER = 'MD2TUB'

    def imp(self, records, sender=None, link=None, apply=True):
        return self.pair.hook('station_data_hooks:uds_import', sender=sender or self.BOX_PEER,
                              link=link or self.BOX_PEER, records=records, apply=apply)

    def test_preview_first_then_known(self):
        got = self.imp([['MD1TUA', {'name': 'Udo', 'qth': 'Udorf', 'loc': 'JO43DD'}]], apply=False)
        self.assertTrue(got['rid'], got)
        self.assertEqual(self.udb('MD1TUA')['Name'], '')                # nothing taken by itself
        got = self.imp([['MD1TUA', {'name': 'Udo', 'qth': 'Udorf', 'loc': 'JO43DD'}]])
        self.assertEqual(got['err'], '', got)
        self.stored('MD1TUA', Name='Udo', QTH='Udorf', LOC='JO43DD')
        s = self.start('MD1TUA')
        sid = re.search(SID, s.ctext)
        self.assertIsNotNone(sid, s.ctext)
        self.assertFalse(sid.group(0).endswith('?}'), sid.group(0))
        self.assertIn('HELLO Udo CTX-END', s.ctext)
        s.send('{WinSTOP-1.05-4}')
        before = self.line(s, '//N', r'Name: Udo\r')
        self.assertNotIn('//SI', before)
        s.disc()

    def test_other_sender_than_the_link_refused(self):
        got = self.imp([['MD1TUC', {'name': 'Falsch'}]], sender='MD2TUX', link=self.BOX_PEER)
        self.assertFalse(got['rid'], got)
        self.assertEqual(self.udb('MD1TUC')['Name'], '')

    def test_own_value_of_the_station_stays(self):
        """ a value the station set itself (source U, rank above the file's C) is not replaced by the import """
        s = self.start('MD1TUD')
        self.line(s, '//N Selbst', r': Selbst\r')
        s.disc()
        self.stored('MD1TUD', Name='Selbst')
        got = self.imp([['MD1TUD', {'name': 'Fremd', 'qth': 'Fremdort'}]])
        self.assertTrue(got['rid'], got)
        d = self.stored('MD1TUD', QTH='Fremdort')
        self.assertEqual(d['Name'], 'Selbst', d)


# two groups, one module each per form: every module under 5 min (delay on ws2)
TEMPLATES = (_Unknown, _Lines, _Overwrite, _Known, _Charset)
TEMPLATES_B = (_Limits, _Remote, _States, _UdsImport)
