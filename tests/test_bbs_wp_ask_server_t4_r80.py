"""PRIO 153 T4 (R80, bbs_netx.md 3.11 + bbs_fwdneg.md 2.4, SECURITY>BBS-117): WP query and WP server, FWDNEG LOC /
NETX - written by DEV-Testwache BEFORE the build, from the spec text (KOORDINATION>TESTWACHE-152). Every class
skips until its part is built.

Seams (BBS>TESTWACHE-29; where the answer left a detail open, the form below - rename here with the build):
  bbs_wp_server.parse_request(text) -> [request]  'MD2ABC' (a call), 'MD*' / 'MD2*' (a pattern), '?' (all)
  bbs_wp.parse_answer(text, now=None) -> WpResult  also the FBB answer form 'On <d> <CALL> @ ...' (no /U)
  bbs_wp_server.WpServer(rows_fnc, clock, own='MD1BBS').answer(text, sender, session_call, local=False)
      -> (lines | None, reason); lines = the body of the 'WP Reply' PN, the trailer '[ From WP @ <own> ]' last.
      rows_fnc() -> rows of the user DB that WP out may send (wp_rows: source U/M, public only - not checked here),
      row = dict(call, haddr, zip, name, qth, changed_date=epoch)
  bbs_wp_ask.WpAsk(data_dir, clock)
      .start(partner, popt=False, calls=None) -> bool   calls None: 'all'
      .next_request(partner, popt=False) -> [request line] | None   due now: the lines of the next request PN
      .answer_in(partner, session_call, calls) -> bool  an answer PN (the calls of its lines) - counted or not
      .cancel(partner) / .restart(partner)
      state file <data_dir>/bbs_wp_ask.json (0600)
  bbs_fwdneg.OfferBlock.add('LOC' / 'NETX', value) -> offer()['loc'] / ['netx'];  encode_offer writes both
  bbs_cfg_compat.NEW_KEYS: wp_server (box), wp_ask_auto / wp_ask_gap_h (partner), fwd_auto_reroute (box, T3)
Invented calls only (MD<n>xxx); the FBB answer form is rebuilt from the spec text, no capture file.
"""
import cli  # noqa: F401  (import order)
import datetime
import importlib
import json
import os
import shutil
import stat
import string
import tempfile
import unittest

NOW = 1798761600.0          # 2027-01-01 00:00 UTC
DAY = 86400.0
HOUR = 3600.0
TODAY = datetime.datetime.utcfromtimestamp(NOW)


def _mod(name):
    try:
        return importlib.import_module(name)
    except ImportError:
        return None


WS = _mod('bbs.bbs_wp_server')
WA = _mod('bbs.bbs_wp_ask')
from bbs import bbs_wp, bbs_fwdneg, bbs_cfg_compat  # noqa: E402

ALL_FBB = [f'{c}* ?' for c in string.ascii_uppercase + string.digits]      # A* ? .. Z* ?, 0* ? .. 9* ?


# ============================================================ 3.11.1 request form
@unittest.skipUnless(WS is not None and hasattr(WS, 'parse_request'), 'T4: bbs_wp_server.parse_request')
class TestRequestParser(unittest.TestCase):
    def req(self, text):
        return WS.parse_request(text)

    def test_forms(self):
        self.assertEqual(self.req('MD2ABC ?\r'), ['MD2ABC'])
        self.assertEqual(self.req('M* ?\rMD* ?\rMD2* ?\r'), ['M*', 'MD*', 'MD2*'])
        self.assertEqual(self.req('?\r'), ['?'])
        self.assertEqual(self.req('md2abc ?\r'), ['MD2ABC'])

    def test_wildcard_rule(self):
        for bad in ('* ?', '*A ?', 'M*D ?', 'MD2A* ?', '** ?', 'M? ?', 'MD2ABC'):
            with self.subTest(bad):
                self.assertEqual(self.req(bad + '\r'), [])

    def test_mixed_mail_update_lines_and_text_skipped(self):
        text = ('Hello WP\r'
                'On 261230 MD5USR/U @ MD5BBS.#TST.DEU.EU zip 12345 Paul Berlin\r'
                'MD2ABC ?\r'
                'some text\r'
                'MD3* ?\r')
        self.assertEqual(self.req(text), ['MD2ABC', 'MD3*'])
        self.assertEqual([r['call'] for r in bbs_wp.parse(text, TODAY).rows], ['MD5USR'])     # 3.9 update


# ============================================================ FBB answer form (3.11 head, 3.11.2 answers)
FBB_ANSWER = ('On 261229 MD5USR @ MD5BBS.#TST.DEU.EU zip 12345 Paul Berlin\r'
              'On 261228 MD6USR @ MD6BBS zip ? ? ?\r'
              'On 261227 MD7USR @ MD7BBS.#TST.DEU.EU zip ? MD7BBS> ?\r'
              '***  MD9XYZ not found.\r'
              '[ From WP @ MD4FBB ]\r')


@unittest.skipUnless(hasattr(bbs_wp, 'parse_answer'), 'T4: bbs_wp.parse_answer')
class TestAnswerParser(unittest.TestCase):
    def test_fbb_answer_lines(self):
        res = bbs_wp.parse_answer(FBB_ANSWER, TODAY)
        rows = {r['call']: r for r in res.rows}
        self.assertIn('MD5USR', rows)
        self.assertEqual((rows['MD5USR']['haddr'], rows['MD5USR'].get('zip'), rows['MD5USR'].get('name'),
                          rows['MD5USR'].get('qth')), ('MD5BBS.#TST.DEU.EU', '12345', 'Paul', 'Berlin'))
        self.assertIn('MD6USR', rows)
        self.assertNotIn('zip', rows['MD6USR'])                 # unknown fields '?' are never returned
        self.assertNotIn('MD9XYZ', rows)

    def test_prompt_as_name_is_dropped(self):
        """ names and QTH come unfiltered (a line had a prompt as name): the reader drops that line """
        rows = {r['call']: r for r in bbs_wp.parse_answer(FBB_ANSWER, TODAY).rows}
        self.assertNotEqual(rows.get('MD7USR', {}).get('name'), 'MD7BBS>')

    def test_update_form_counts_too(self):
        res = bbs_wp.parse_answer('On 261229 MD5USR/U @ MD5BBS zip ? Paul ?\r[ From WP @ MD4FBB ]\r', TODAY)
        self.assertEqual([r['call'] for r in res.rows], ['MD5USR'])


# ============================================================ 3.11.3 WP server
def rows(n, start=NOW - 300 * DAY, prefix='MD'):
    out = []
    for i in range(n):
        call = f'{prefix}{2 + i % 7}{string.ascii_uppercase[i // 26 % 26]}{string.ascii_uppercase[i % 26]}'
        out.append(dict(call=call, haddr=f'MD1BBS.#TST.DEU.EU', zip='12345', name=f'N{i}', qth='Town',
                        changed_date=start + i * HOUR, locator='AA00AA', A='10.0.0.7'))
    return out


@unittest.skipUnless(WS is not None and hasattr(WS, 'WpServer'), 'T4: bbs_wp_server.WpServer')
class TestServer(unittest.TestCase):
    def setUp(self):
        self.clock = [NOW]
        self.data = rows(250)

    def server(self, data=None):
        fnc = (lambda: list(self.data)) if data is None else (lambda: list(data))
        try:
            return WS.WpServer(fnc, lambda: self.clock[0], own='MD1BBS')
        except TypeError:
            return WS.WpServer(fnc, lambda: self.clock[0])

    @staticmethod
    def body(lines):
        return [ln for ln in lines if ln.startswith('On ')]

    def test_answer_form(self):
        lines, why = self.server().answer('MD2AA ?\r', 'MD8USR', 'MD2BBB')
        self.assertTrue(lines, why)
        self.assertRegex(lines[0], r'^On \d{6} MD2AA @ MD1BBS\.#TST\.DEU\.EU zip 12345 N0 Town$')
        self.assertNotIn('/U', lines[0])
        self.assertTrue(lines[-1].startswith('[ From WP @ '), lines[-1])
        text = '\r'.join(lines)
        self.assertNotIn('AA00AA', text)                            # never the locator
        self.assertNotIn('10.0.0.7', text)                          # never the field A

    def test_not_found(self):
        lines, _why = self.server().answer('MD9ZZZ ?\r', 'MD8USR', 'MD2BBB')
        self.assertIn('***  MD9ZZZ not found.', lines)

    def test_all_at_most_100_newest_first(self):
        lines, _why = self.server().answer('?\r', 'MD8USR', 'MD2BBB')
        body = self.body(lines)
        self.assertEqual(len(body), 100)
        newest = sorted(self.data, key=lambda r: -r['changed_date'])[:100]
        self.assertEqual([ln.split()[2] for ln in body], [r['call'] for r in newest])

    def test_pattern_hits_newest_first(self):
        lines, _why = self.server().answer('MD3* ?\r', 'MD8USR', 'MD2BBB')
        calls = [ln.split()[2] for ln in self.body(lines)]
        want = [r['call'] for r in sorted(self.data, key=lambda r: -r['changed_date']) if r['call'].startswith('MD3')]
        self.assertEqual(calls, want[:100])

    def test_second_request_within_30_days_only_changes(self):
        srv = self.server()
        srv.answer('?\r', 'MD8USR', 'MD2BBB')
        self.clock[0] += 2 * HOUR
        self.data.append(dict(rows(1, start=NOW + HOUR, prefix='MD')[0], call='MD9NEW'))
        lines, _why = srv.answer('?\r', 'MD8USR', 'MD2BBB')
        self.assertEqual([ln.split()[2] for ln in self.body(lines)], ['MD9NEW'])

    def test_per_session_partner_6_a_day_1_hour_apart(self):
        srv, answered = self.server(), 0
        for n in range(10):
            lines, _why = srv.answer('MD2AA ?\r', f'MD8U{string.ascii_uppercase[n]}', 'MD2BBB')  # changing senders
            answered += lines is not None
            lines2, _w = srv.answer('MD2AA ?\r', 'MD8XYZ', 'MD2BBB')                           # no hour between
            self.assertIsNone(lines2)
            self.clock[0] += HOUR + 1
        self.assertEqual(answered, 6)               # forged changing senders over one partner: 6 at most

    def test_20_answers_a_day_in_all(self):
        srv, answered = self.server(), 0
        for n in range(30):
            lines, _why = srv.answer('MD2AA ?\r', 'MD8USR', f'MD{2 + n % 7}B{string.ascii_uppercase[n % 26]}')
            answered += lines is not None
        self.assertEqual(answered, 20)

    def test_at_most_20_request_lines_and_4_kib(self):
        many = ''.join(f'{r["call"]} ?\r' for r in self.data[:30])
        lines, _why = self.server().answer(many, 'MD8USR', 'MD2BBB')
        self.assertEqual(len(self.body(lines)), 20)
        big = 'MD2AA ?\r' + 'x' * 4200 + '\r'
        lines, why = self.server().answer(big, 'MD8USR', 'MD2BBB')
        self.assertIsNone(lines)
        self.assertTrue(why)

    def test_limit_counts_the_session_not_the_sender_or_r_lines(self):
        srv = self.server()
        self.assertIsNotNone(srv.answer('MD2AA ?\r', 'MD8USR', 'MD2BBB')[0])
        self.assertIsNone(srv.answer('MD2AA ?\r', 'MD8USR', 'MD2BBB')[0])              # same session < 1 h
        self.assertIsNotNone(srv.answer('MD2AA ?\r', 'MD8USR', 'MD3CCC')[0])           # another session partner


# ============================================================ 3.11.2 PoPT asks
@unittest.skipUnless(WA is not None and hasattr(WA, 'WpAsk'), 'T4: bbs_wp_ask.WpAsk')
class TestAsk(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix='popt_wpask_')
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.clock = [NOW]
        self.ask = self.new()

    def new(self):
        return WA.WpAsk(self.dir, lambda: self.clock[0])

    def test_all_at_fbb_starts_with_the_patterns(self):
        self.assertTrue(self.ask.start('MD4FBB'))
        self.assertEqual(self.ask.next_request('MD4FBB'), ALL_FBB)          # FBB 7.0.15 does not know '?'

    def test_all_at_popt_is_question_mark(self):
        self.ask.start('MD2BBB', popt=True)
        self.assertEqual(self.ask.next_request('MD2BBB', popt=True), ['?'])

    def test_calls_at_most_100_lines(self):
        calls = [f'MD{2 + i % 7}A{string.ascii_uppercase[i % 26]}{string.ascii_uppercase[i // 26 % 26]}'
                 for i in range(150)]
        self.ask.start('MD4FBB', calls=calls)
        self.assertLessEqual(len(self.ask.next_request('MD4FBB')), 100)

    def test_one_open_request_per_partner_two_partners_at_once(self):
        for p in ('MD4FBB', 'MD5FBB', 'MD6FBB'):
            self.ask.start(p, calls=['MD2ABC'])
        self.assertTrue(self.ask.next_request('MD4FBB'))
        self.assertIsNone(self.ask.next_request('MD4FBB'))                  # one open request per partner
        self.assertTrue(self.ask.next_request('MD5FBB'))
        self.assertIsNone(self.ask.next_request('MD6FBB'))                  # 2 partners with an open request

    def test_answer_only_in_the_asked_partners_session(self):
        self.ask.start('MD4FBB', calls=['MD2ABC'])
        self.ask.next_request('MD4FBB')
        self.assertFalse(self.ask.answer_in('MD4FBB', 'MD9EVL', ['MD2ABC']))   # From names it: not enough
        self.assertTrue(self.ask.answer_in('MD4FBB', 'MD4FBB', ['MD2ABC']))

    def test_cut_answer_runs_in_parts(self):
        self.ask.start('MD2BBB', popt=True)
        self.ask.next_request('MD2BBB', popt=True)
        self.ask.answer_in('MD2BBB', 'MD2BBB', [f'MD{n}XYZ' for n in range(100)])      # exactly 100: cut
        self.clock[0] += 7 * HOUR                                                       # past the 6 h gap
        nxt = self.ask.next_request('MD2BBB', popt=True)
        self.assertTrue(nxt and all(ln in ALL_FBB for ln in nxt), nxt)

    @staticmethod
    def patterns(lines):
        return [ln[:-3] for ln in lines or () if ln.endswith('* ?')]

    def full(self, pats):
        """ an answer with 100 calls under each pattern (a 'full' answer: cut) """
        return [f'{p}{n:03d}' for p in pats for n in range(100)]

    def test_full_pattern_answer_refines_to_three_characters(self):
        self.ask.start('MD4FBB')
        self.ask.next_request('MD4FBB')
        self.ask.answer_in('MD4FBB', 'MD4FBB', self.full(['M']))               # 100 under M*
        seen = []
        for _ in range(40):
            self.clock[0] += 7 * HOUR
            pats = self.patterns(self.ask.next_request('MD4FBB'))
            seen += pats
            mine = [p for p in pats if p.startswith('MD')][:1]                   # MD*, then MDA*: both full
            self.ask.answer_in('MD4FBB', 'MD4FBB', self.full(mine))
        self.assertIn('MD', seen)
        self.assertIn('MDA', seen)
        self.assertEqual([p for p in seen if len(p) > 3], [])                    # a full 3-character answer stays cut

    def test_gap_and_no_answer_in_7_days(self):
        calls = [f'MD{2 + i % 7}A{string.ascii_uppercase[i % 26]}{string.ascii_uppercase[i // 26 % 26]}'
                 for i in range(150)]
        self.ask.start('MD4FBB', calls=calls)                               # two request mails
        first = self.ask.next_request('MD4FBB')
        self.assertTrue(first)
        self.clock[0] += 6 * DAY
        self.assertIsNone(self.ask.next_request('MD4FBB'))                 # still open
        self.clock[0] += 1 * DAY + 1
        self.assertIsNotNone(self.ask.next_request('MD4FBB'))              # "no answer": the next one

    def test_state_file_0600_survives_restart(self):
        self.ask.start('MD4FBB', calls=['MD2ABC'])
        self.ask.next_request('MD4FBB')
        path = os.path.join(self.dir, 'bbs_wp_ask.json')
        self.assertTrue(os.path.isfile(path))
        if os.name == 'posix':
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        with open(path, encoding='utf-8') as f:
            json.load(f)
        again = self.new()
        self.assertIsNone(again.next_request('MD4FBB'))                    # the open request was kept
        self.assertTrue(again.answer_in('MD4FBB', 'MD4FBB', ['MD2ABC']))

    def test_cancel_and_restart(self):
        self.ask.start('MD4FBB')
        self.ask.next_request('MD4FBB')
        self.ask.cancel('MD4FBB')
        self.clock[0] += 8 * DAY
        self.assertIsNone(self.ask.next_request('MD4FBB'))                 # open patterns dropped
        self.ask.restart('MD4FBB')
        self.assertEqual(self.ask.next_request('MD4FBB'), ALL_FBB)          # again from the start

    def test_at_most_200_requests_a_run(self):
        self.ask.start('MD4FBB')
        sent = 0
        for _ in range(260):
            pats = self.patterns(self.ask.next_request('MD4FBB'))
            if pats:
                sent += 1
                self.ask.answer_in('MD4FBB', 'MD4FBB', self.full(pats[:60]))    # 60 full a time: the run grows
            self.clock[0] += 7 * HOUR
        self.assertGreater(sent, 150)                                            # the run had work enough
        self.assertLessEqual(sent, 200)


# ============================================================ 3.11.4 FWDNEG LOC / NETX
class TestFwdnegKeys(unittest.TestCase):
    def offer(self, *lines):
        """ an offer with HADDR first (without it an offer is NEG NO proto, bbs_fwdneg.md 2.4) """
        block = bbs_fwdneg.OfferBlock()
        if not any(key == 'HADDR' for key, _v in lines):
            block.add('HADDR', 'MD2BBS.#TST.DEU.EU')
        for key, value in lines:
            block.add(key, value)
        return block.offer()

    @unittest.skipUnless('loc' in bbs_fwdneg.new_offer(), 'T4: NEG LOC not built')
    def test_loc_strict(self):
        self.assertEqual(self.offer(('LOC', 'aa00aa')).get('loc', '').upper(), 'AA00AA')
        self.assertEqual(self.offer(('LOC', 'RR99XX')).get('loc', '').upper(), 'RR99XX')
        for bad in ('AA00A', 'AA00AAA', 'SA00AA', 'AA00AY', 'AA0OAA', '10.0.0.1', 'AA00AA X', ''):
            with self.subTest(bad):
                self.assertFalse(self.offer(('LOC', bad)).get('loc'))

    @unittest.skipUnless('netx' in bbs_fwdneg.new_offer(), 'T4: NEG NETX not built')
    def test_netx_list_and_encode(self):
        offer = self.offer(('NETX', 'status,routes,udb'))
        self.assertEqual(list(offer.get('netx')), ['status', 'routes', 'udb'])
        out = bbs_fwdneg.encode_offer(dict(bbs_fwdneg.new_offer(haddr='MD1BBS.#TST.DEU.EU'), loc='AA00AA',
                                           netx=['status']))
        self.assertIn('NEG LOC AA00AA', out)
        self.assertIn('NEG NETX status', out)

    def test_old_station_skips_unknown_keys(self):
        """ an older station: LOC / NETX are unknown keywords - no error, the rest of the offer stands """
        offer = self.offer(('HADDR', 'MD2BBS.#TST.DEU.EU'), ('LOC', 'AA00AA'), ('NETX', 'status'), ('PN', 'yes'))
        self.assertEqual(offer.get('haddr'), 'MD2BBS.#TST.DEU.EU')
        self.assertTrue(offer.get('pn'))


# ============================================================ defaults: new installation on, taken-over config off
class TestDefaults(unittest.TestCase):
    CASES = (('wp_server', 'box', False, True), ('fwd_auto_reroute', 'box', False, True),
             ('wp_ask_auto', 'partner', False, False), ('wp_ask_gap_h', 'partner', None, 6))

    def test_k1_keys(self):
        for key, scope, old, factory in self.CASES:
            with self.subTest(key):
                if key not in bbs_cfg_compat.NEW_KEYS:
                    self.skipTest(f'{key} not built yet')
                spec = bbs_cfg_compat.NEW_KEYS[key]
                self.assertEqual(spec['scope'], scope)
                if old is not None:
                    self.assertEqual(bbs_cfg_compat.new_key({}, key), old)             # taken over: as before
                    self.assertIs(bbs_cfg_compat.new_key({key: 1}, key), old)         # only a real bool counts
                new = (bbs_cfg_compat.factory_new_install({}) if scope == 'box'
                       else bbs_cfg_compat.factory_new_partner({}))
                self.assertEqual(new.get(key), factory)                               # new installation

    def test_gap_hours_range(self):
        if 'wp_ask_gap_h' not in bbs_cfg_compat.NEW_KEYS:
            self.skipTest('wp_ask_gap_h not built yet')
        nk = bbs_cfg_compat.new_key
        self.assertEqual(nk({'wp_ask_gap_h': 168}, 'wp_ask_gap_h'), 168)
        self.assertEqual(nk({'wp_ask_gap_h': 1}, 'wp_ask_gap_h'), 1)
        for bad in (0, 169, -1, '6', 6.5, True):
            with self.subTest(bad):
                self.assertEqual(nk({'wp_ask_gap_h': bad}, 'wp_ask_gap_h'), 6)


if __name__ == '__main__':
    unittest.main()
