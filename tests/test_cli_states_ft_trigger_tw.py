"""
TESTWACHE-212 module 1 (standard test, every full run): the head triggers of the file transfer and of COMP in
wrong CLI states, seen at a real PoPT instance S through the user's link (harness tests/cli_states_harness.py,
form mock). List of the triggers and gaps: DEV-Testwache/berichte/TW210_abdeckung_comp_ft.md (section 0).

Two sides per trigger:
  a) counter-check: in the right state (command state of the box, state 1) the trigger starts the reception or
     the request (#BIN#, AutoBIN, #DIDADIT#, YAPP SI, YAPP RI, //COMP 1, #HUF:ON#, the SID offer as first line,
     7PLUS in a PN to an own call or in a bulletin);
  b) it does NOT start in wrong states: as a line in a mail written to the PoPT BBS (state 8), in the converse,
     in a TALK chat, in the game lobby, in the forward stream, in the middle of a line and in the monitor (UI frame).

Measure: the manual (doc/protokolle) and the rule of the user for the FT heads and COMP (hard expectations;
GCV-61 fixed 2d3a5f1a9). VORSCHLAG / POPT_FUNK_T212_SOLL: for later cases without a rule (none at the moment).
  - FFT section 1/2 (foreign_protocols_file_transfer.md): a #BIN# header is a line of its own (CR #BIN# ... CR),
    YAPP SI stands at the start of its line part or is a frame of its own -> in the middle of a line no start.
  - comp.md 3.1: only a frame that is the control line itself switches; "A line quoted in a mail, ... or after
    other text in the same frame never switches"; comp.md 6: the first line of the peer only is read for a SID;
    comp.md 9: the monitor only displays.
  - 7plus.md / bbs_forward.md 3.10: parts are collected from a PN to an own call or from a bulletin only.
What S sees is read in S (hooks below: a spy on the FT head lookup of every connection, the COMP state of the
link, the offers to the 7PLUS inbox). Calls MD1Fxx only, AXIP on 127.0.0.1 only.
"""
import binascii
import os
import sys
import time
import unittest

from cli_states_harness import PairCase, form_classes, BOX_CALL, NODE_CALL, PROMPT, T
from test_cli_states_bbs_tw import TITLE_Q, TEXT_Q, OK_LOCAL, _b

VORSCHLAG = ('TW212 VORSCHLAG (no rule in the manual, the coordination sets it): a head trigger never in the '
             'text of a mail, never in the converse, only in the command state or when a reception is expected')
SOLL = bool(os.environ.get('POPT_FUNK_T212_SOLL'))
vorschlag = unittest.skipUnless(SOLL, VORSCHLAG + ' - run with POPT_FUNK_T212_SOLL=1')
# Rule of the user (TW212, coordination 31.12.): a file transfer head (#BIN#, AutoBIN, #DIDADIT#, YAPP SI/RI)
# starts only where a reception is expected (command state, an own command that waits for it: FS GET, upload);
# never in the text of a mail (state 8), in the converse, in a chat (TALK), in a game, in the forward stream -
# there it stays text. The same for COMP (//COMP 1, #HUF:ON#; decided 31.12.): never in a mail or the converse, the
# COMP offer by the SID at the start (also of a forward) stays. Hard expectation; GCV-61 (F212-1) fixed 2d3a5f1a9.

TO = 'MD1FZZ'
SI = b'\x05\x01'


def ri_frame(spec: bytes) -> bytes:
    return b'\x05\x02' + bytes([len(spec)]) + spec


# ------------------------------------------------------------------ hooks in S
def _base(call) -> str:
    return str(call or '').upper().split('-')[0].strip()


def spy_install(core) -> bool:
    """ hook in S: record every FT start of a connection (class wide) and every mail offered to the 7PLUS inbox """
    from ax25.ax25_l3 import ax25Connection as mod
    cls = mod.AX25Conn
    if getattr(cls, '_t212_spy', None) is None:
        orig = cls._ft_check_incoming_ft
        log = []

        offers = []

        def wrapped(self, data):
            # runs after the COMP unpacking of the same frame: the SID offers of the link so far (comp.md 7)
            comp = getattr(self, 'comp', None)
            got = sorted(getattr(comp, '_offered', ()) or ()) if comp is not None else []
            if got and not getattr(self, '_t212_offer', False):
                self._t212_offer = True
                offers.append(dict(call=_base(self.to_call_str), offered=got))
            before = self.ft_obj
            orig(self, data)
            ft = self.ft_obj
            if ft is not None and ft is not before:
                cl = getattr(self, 'cli', None)
                log.append(dict(call=_base(self.to_call_str), own=_base(self.my_call_str),
                                proto=getattr(ft, 'param_protocol', ''), ri=getattr(ft, 'ri_spec', None) is not None,
                                hdr=binascii.hexlify(bytes(getattr(ft, 'rx_header', b'') or b'')).decode(),
                                st=getattr(cl, 'state_index', None), cli=getattr(cl, 'cli_name', None)))
        cls._ft_check_incoming_ft = wrapped
        cls._t212_spy = log
        cls._t212_offers = offers
    inbox = core.get_bbs().sevenplus_inbox()
    if getattr(inbox, '_t212', None) is None:
        orig_offer = inbox.offer
        inbox._t212 = []

        def offer(msg):
            got = orig_offer(msg)
            body = (msg or {}).get('msg', b'')
            if isinstance(body, str):
                body = body.encode('latin-1', 'ignore')
            if b'go_7+.' in bytes(body or b''):
                inbox._t212.append(dict(sender=_base(msg.get('sender')), receiver=_base(msg.get('receiver')),
                                        typ=str(msg.get('message_type', '')), taken=bool(got)))
            return got
        inbox.offer = offer
    return True


def spy_ft(core, call: str) -> list:
    from ax25.ax25_l3 import ax25Connection as mod
    return [e for e in (getattr(mod.AX25Conn, '_t212_spy', None) or []) if e['call'] == _base(call)]


def spy_offers(core, call: str) -> list:
    from ax25.ax25_l3 import ax25Connection as mod
    return [e for e in (getattr(mod.AX25Conn, '_t212_offers', None) or []) if e['call'] == _base(call)]


def spy_7plus(core, sender: str) -> list:
    inbox = core.get_bbs().sevenplus_inbox()
    return [e for e in (getattr(inbox, '_t212', None) or []) if e['sender'] == _base(sender)]


def link_info(core, call: str) -> list:
    """ hook in S: per connection of call: COMP family switched on (None), the SID offers, FT protocol, CLI state """
    out = []
    for c in core.connection_manager.get_all_connections().values():
        if _base(c.to_call_str) != _base(call):
            continue
        comp = getattr(c, 'comp', None)
        act = comp.active() if comp is not None else None
        ft = getattr(c, 'ft_obj', None)
        cl = getattr(c, 'cli', None)
        out.append(dict(own=_base(c.my_call_str), comp=getattr(act, 'family', None) if act is not None else None,
                        offered=sorted(getattr(comp, '_offered', ()) or ()) if comp is not None else [],
                        ft=getattr(ft, 'param_protocol', None) if ft is not None else None,
                        st=getattr(cl, 'state_index', None), cli=getattr(cl, 'cli_name', None)))
    return out


class _FwdStub:
    """ stands in for the BBS forward session of a connection (bbs_connection): records the received stream """

    def __init__(self):
        self.rx = bytearray()

    def connection_rx(self, data) -> bool:
        self.rx.extend(bytes(data))
        return True

    def __getattr__(self, name):
        return lambda *a, **kw: None


def fwd_stub(core, call: str, on: bool = True) -> str:
    """ hook in S: the user's connection gets a forward session stub (on) or loses it again; the stream so far """
    for c in core.connection_manager.get_all_connections().values():
        if _base(c.to_call_str) != _base(call):
            continue
        stub = c.bbs_connection if isinstance(c.bbs_connection, _FwdStub) else None
        if on and stub is None:
            stub = c.bbs_connection = _FwdStub()
        data = bytes(stub.rx) if stub is not None else b''
        if not on:
            c.bbs_connection = None
        return data.decode('latin-1')
    return None


def mh_count(core, call: str) -> int:
    ent = core.get_mh().mh_get_data_fm_call(call)
    return int(getattr(ent, 'pac_n', 0) or 0) if ent else 0


def ui_frame(src: str, dest: str, info: bytes) -> bytes:
    """ AXIP datagram of a UI frame src > dest (command, no digis), PID F0 """
    from ax25_mock_peer import _addr, crc_x25
    frame = _addr(dest, False, True) + _addr(src, True, False) + bytes([0x03, 0xF0]) + bytes(info)
    crc = crc_x25(frame)
    return frame + bytes([crc & 0xFF, crc >> 8])


# ------------------------------------------------------------------ tests
_CALLS = ['MD1F' + a + b for a in 'ABCDEFG' for b in 'ABCDEFGHIJKLMNOPQRSTUVWXY']


class _FtTrig(PairCase):
    # every user may switch COMP on (UserDB comp_peer 'on'): a //COMP 1 that is not taken shows the state rule,
    # not the permission
    USERS = dict({c: {'attrs': {'comp_peer': 'on'}} for c in _CALLS}, **{TO: {}})
    S_CFG = {'ft': {'share_enabled': True, 'share_yapp_ri': True}, 'files': {'t212.txt': 'T212 share file\n'}}
    _next = 0

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        assert cls.pair.hook('test_cli_states_ft_trigger_tw:spy_install') is True

    def user(self) -> str:
        """ a call of its own for every test (a link that ends has no effect on the next test) """
        cls = type(self)
        call = _CALLS[cls._next]
        cls._next += 1
        return call

    # -- reading S
    def ft_starts(self, call: str) -> list:
        return self.pair.hook('test_cli_states_ft_trigger_tw:spy_ft', call=call)

    def wait_ft(self, call: str, t: float = None) -> list:
        end = time.monotonic() + (t or T)
        got = []
        while time.monotonic() < end:
            got = self.ft_starts(call)
            if got:
                return got
            time.sleep(0.1)
        return got

    def info(self, call: str) -> dict:
        got = [x for x in self.pair.hook('test_cli_states_ft_trigger_tw:link_info', call=call)]
        return got[0] if got else {}

    def wait_comp(self, call: str, family: str, t: float = None) -> dict:
        end = time.monotonic() + (t or T)
        inf = {}
        while time.monotonic() < end:
            inf = self.info(call)
            if inf.get('comp') == family:
                return inf
            time.sleep(0.1)
        return inf

    def offers_7plus(self, call: str) -> list:
        return self.pair.hook('test_cli_states_ft_trigger_tw:spy_7plus', sender=call)

    def stored_body(self, subject: str) -> bytes:
        got = [m for m in self.pair.hook('test_cli_states_bbs_tw:box_mails', marker=subject.split(' ')[0] + ' ')
               if m['table'] == 'pms_in_msg' and _b(m['subject']) == subject.encode()]
        self.assertEqual(len(got), 1, got)
        return _b(got[0]['msg'])

    # -- states
    def box(self, call: str):
        return self.pair.connect(call, BOX_CALL)

    def probe(self, s, msg: str = ''):
        """ the command state still runs commands (an FT start would take the line as file data) """
        self.assertRegex(s.cmd('OP', t=10), 'OP :', msg)

    def mail(self, call: str, title: str, to: str = TO, cmd: str = 'SP'):
        s = self.box(call)
        s.send('%s %s' % (cmd, to))
        s.expect(TITLE_Q)
        s.send(title)
        s.expect(TEXT_Q)
        return s

    def end_mail(self, s, msg: str = '', t: float = 8):
        return s.cmd('/EX', until=OK_LOCAL + r'|Ok\.[^>]*' + PROMPT[BOX_CALL], t=t)

    def converse(self, call: str):
        s = self.pair.connect(call, NODE_CALL)
        s.send('CONV')
        s.expect(r'Converse')
        s.send('/channel')
        s.expect(r'You are talking to channel')
        return s

    def conv_probe(self, s, msg: str = ''):
        s.send('/channel')
        s.expect(r'You are talking to channel', t=8, msg=msg)

    def assert_no_ft(self, call: str, where: str):
        got = self.ft_starts(call)
        self.assertEqual(got, [], '%s started a file transfer at S: %r' % (where, got))

    # ================================================================ a) counter-checks: command state
    def _cmd_starts(self, line: bytes, proto: str, ri: bool = False):
        call = self.user()
        s = self.box(call)
        s.send(line, eol=b'')
        got = self.wait_ft(call)
        self.assertTrue(got, 'no FT start for %r in the command state' % line)
        self.assertEqual(got[0]['proto'], proto, got)
        self.assertEqual(got[0]['ri'], ri, got)
        self.assertEqual(got[0]['st'], 1, got)
        s.disc()
        return got

    def test_a_cmd_bin_plain_starts(self):
        self._cmd_starts(b'#BIN#100\r', 'Bin')

    def test_a_cmd_autobin_starts(self):
        self._cmd_starts(b'#BIN#100#|12345#t212.bin\r', 'AutoBin')

    def test_a_cmd_didadit_starts(self):
        self._cmd_starts(b'\r#DIDADIT#\r', 'DIDADIT')

    def test_a_cmd_yapp_si_starts(self):
        self._cmd_starts(SI, 'Yapp')

    def test_a_cmd_yapp_ri_request(self):
        self._cmd_starts(ri_frame(b't212.txt'), 'Yapp', ri=True)

    def test_a_cmd_comp_sp_switches(self):
        call = self.user()
        s = self.box(call)
        s.send('//COMP 1')
        inf = self.wait_comp(call, 'sp')
        self.assertEqual(inf.get('comp'), 'sp', inf)
        s.disc()

    def test_a_cmd_comp_top_switches(self):
        call = self.user()
        s = self.box(call)
        s.send('#HUF:ON#')
        inf = self.wait_comp(call, 'top')
        self.assertEqual(inf.get('comp'), 'top', inf)
        s.disc()

    def test_a_first_line_sid_offers(self):
        """ comp.md 6: the first line of the peer is read for a SID ({PoPT-...C}: offer of SP) """
        call = self.user()
        s = self.pair.open(call, BOX_CALL)
        s.send('{PoPT-2.0.83-C}')
        s.expect(PROMPT[BOX_CALL], t=T + 20)
        end = time.monotonic() + 10
        inf = self.info(call)
        while 'sp' not in inf.get('offered', []) and time.monotonic() < end:
            time.sleep(0.1)
            inf = self.info(call)
        self.assertIn('sp', inf.get('offered', []), inf)
        s.disc()

    def _first_line_sid(self, sid: str, t: float = None):
        call = self.user()
        s = self.pair.open(call, BOX_CALL)
        s.send(sid)
        s.send('T212 after the sid')          # a second frame: the spy reads the offers of the first one
        end = time.monotonic() + (t or T)
        got = []
        while not got and time.monotonic() < end:
            got = self.pair.hook('test_cli_states_ft_trigger_tw:spy_offers', call=call)
            if not got and self.pair.srv_state(call, BOX_CALL) is None and s.l3() is None:
                break
            time.sleep(0.1)
        s.disc()
        return got[0] if got else {}

    def test_a_first_line_box_sid_offers(self):
        """ comp.md 7: the COMP offer of a box SID (forward start) stays - flag C with a name of the SP family """
        inf = self._first_line_sid('[POPT-2.0.83-BCFHM$]')
        self.assertIn('sp', inf.get('offered', []), inf)

    def test_a_first_line_fbb_sid_no_offer(self):
        """ comp.md 7: C in the SID of another box (FBB) is no COMP offer """
        inf = self._first_line_sid('[FBB-7.0-ABCFHMR$]', t=4)
        self.assertEqual(inf.get('offered', []), [], inf)

    def _7plus_mail(self, call, to, cmd, title):
        from fnc import sevenplus
        part = sevenplus.encode(b'T212 seven plus test data\n' * 3, 't212.txt')[0]
        s = self.mail(call, title, to=to, cmd=cmd)
        for ln in part.rstrip(b'\r').split(b'\r'):
            s.send(ln)
        self.assertRegex(self.end_mail(s), r'Ok\.')
        end = time.monotonic() + 10
        got = []
        while time.monotonic() < end:
            got = self.offers_7plus(call)
            if got:
                break
            time.sleep(0.1)
        s.disc()
        return got

    def test_a_7plus_pn_own_call_taken(self):
        """ 7plus.md / bbs_forward.md 3.10: a PN to an own call (the BBS sysop) is collected """
        call = self.user()
        got = self._7plus_mail(call, NODE_CALL, 'SP', 'T212 7p own')
        self.assertTrue(got and got[0]['taken'], got)

    def test_a_7plus_bulletin_taken(self):
        call = self.user()
        got = self._7plus_mail(call, 'TEST', 'SB', 'T212 7p bl')
        self.assertTrue(got and got[0]['taken'], got)

    # ================================================================ b) mail text (state 8)
    def _mail_line(self, raw: bytes, title: str, check_body: bool = True):
        call = self.user()
        s = self.mail(call, title)
        s.send(raw, eol=b'')
        s.send('T212 line after')
        try:
            ans = self.end_mail(s)
        except AssertionError as ex:
            raise AssertionError('mail not ended, the text after %r went elsewhere; FT starts at S %r, link %r: %s'
                                 % (raw, self.ft_starts(call), self.info(call), ex)) from None
        self.assertRegex(ans, r'Ok\.')
        self.assert_no_ft(call, 'a mail line %r' % raw)
        inf = self.info(call)
        self.assertIsNone(inf.get('comp'), inf)
        if check_body:
            body = self.stored_body(title)
            self.assertIn(raw.strip(b'\r') + b'\r', body)
            self.assertIn(b'T212 line after\r', body)
        s.disc()
        return call

    def test_b_mail_bin_plain(self):
        self._mail_line(b'#BIN#100\r', 'T212 m bin')

    def test_b_mail_autobin(self):
        self._mail_line(b'#BIN#100#|12345#t212.bin\r', 'T212 m autobin')

    def test_b_mail_didadit(self):
        self._mail_line(b'#DIDADIT#\r', 'T212 m didadit')

    def test_b_mail_yapp_si_frame(self):
        self._mail_line(SI, 'T212 m si', check_body=False)

    def test_b_mail_yapp_ri_frame(self):
        self._mail_line(ri_frame(b't212.txt'), 'T212 m ri', check_body=False)

    def test_b_mail_comp_sp_own_frame(self):
        self._mail_line(b'//COMP 1\r', 'T212 m comp sp')

    def test_b_mail_comp_top_own_frame(self):
        self._mail_line(b'#HUF:ON#\r', 'T212 m comp top')

    def test_b_mail_comp_after_text_in_frame(self):
        """ comp.md 3.1: a //COMP 1 after other text in the same frame never switches """
        call = self.user()
        s = self.mail(call, 'T212 m comp quoted')
        s.send(b'quoted text\r//COMP 1\r', eol=b'')
        self.assertRegex(self.end_mail(s), r'Ok\.')
        self.assertIsNone(self.info(call).get('comp'))
        self.assertIn(b'quoted text\r//COMP 1\r', self.stored_body('T212 m comp quoted'))
        s.disc()

    def test_b_mail_sid_line_no_offer(self):
        """ comp.md 6: only the first line of the peer is read for a SID - a SID in a mail offers nothing """
        call = self.user()
        s = self.mail(call, 'T212 m sid')
        s.send('{PoPT-2.0.83-C}')
        self.assertRegex(self.end_mail(s), r'Ok\.')
        self.assertEqual(self.info(call).get('offered'), [])
        self.assertIn(b'{PoPT-2.0.83-C}\r', self.stored_body('T212 m sid'))
        s.disc()

    def test_b_mail_comp_command_is_text(self):
        """ help sp.txt: every line up to /EX is text - also the CLI command COMP ON """
        call = self.user()
        s = self.mail(call, 'T212 m comp cmd')
        s.send('COMP ON')
        self.assertRegex(self.end_mail(s), r'Ok\.')
        self.assertIsNone(self.info(call).get('comp'))
        self.assertIn(b'COMP ON\r', self.stored_body('T212 m comp cmd'))
        s.disc()

    def test_b_7plus_pn_other_call_not_taken(self):
        """ 7plus.md / bbs_forward.md 3.10: a PN to someone else is not collected """
        call = self.user()
        got = self._7plus_mail(call, TO, 'SP', 'T212 7p other')
        self.assertFalse([e for e in got if e['taken']], got)

    def test_b_7plus_in_command_state_not_taken(self):
        """ 7PLUS is a mail format: typed as QSO text it is no mail """
        from fnc import sevenplus
        call = self.user()
        s = self.box(call)
        part = sevenplus.encode(b'T212 qso data\n', 't212q.txt')[0]
        s.send(part.split(b'\r')[0])
        s.expect(PROMPT[BOX_CALL], t=10)
        self.probe(s)
        self.assertEqual(self.offers_7plus(call), [])
        s.disc()

    # ================================================================ b) in the middle of a line
    def _cmd_mid(self, raw: bytes):
        call = self.user()
        s = self.box(call)
        s.send(raw, eol=b'')
        s.expect(PROMPT[BOX_CALL], t=10)
        self.probe(s, 'after %r' % raw)
        self.assert_no_ft(call, 'mid line %r' % raw)
        self.assertIsNone(self.info(call).get('comp'))
        s.disc()

    def test_b_mid_line_bin(self):
        self._cmd_mid(b'see #BIN#100\r')

    def test_b_mid_line_autobin(self):
        self._cmd_mid(b'see #BIN#100#|12345#t212.bin\r')

    def test_b_mid_line_didadit(self):
        self._cmd_mid(b'see #DIDADIT#\r')

    def test_b_mid_line_yapp_si(self):
        self._cmd_mid(b'see ' + SI + b'\r')

    def test_b_mid_line_yapp_ri(self):
        self._cmd_mid(b'x' + ri_frame(b't212.txt') + b'\r')

    def test_b_mid_line_comp_sp(self):
        self._cmd_mid(b'see //COMP 1\r')

    def test_b_mid_line_comp_top(self):
        self._cmd_mid(b'see #HUF:ON#\r')

    def test_b_mid_line_in_mail(self):
        call = self._mail_line(b'see #BIN#100 and #DIDADIT# and //COMP 1\r', 'T212 m mid')
        self.assertEqual(self.ft_starts(call), [])

    # ================================================================ b) converse
    def _conv_line(self, raw: bytes):
        call = self.user()
        s = self.converse(call)
        s.send(raw, eol=b'')
        try:
            self.conv_probe(s)
        except AssertionError as ex:
            raise AssertionError('converse: the line after %r went elsewhere; FT starts at S %r, link %r: %s'
                                 % (raw, self.ft_starts(call), self.info(call), ex)) from None
        self.assert_no_ft(call, 'a converse line %r' % raw)
        self.assertIsNone(self.info(call).get('comp'))
        s.disc()

    def test_b_conv_bin(self):
        self._conv_line(b'#BIN#100\r')

    def test_b_conv_didadit(self):
        self._conv_line(b'#DIDADIT#\r')

    # YAPP SI / RI are binary frames without a CR. In the command state the FT detection reads the frame (counter-check
    # a), test_a_cmd_yapp_*). In the converse the bytes are text: per the line end rule (TW-215, 4.) a half line waits
    # for its rest, so the case sends the CR that ends it; the half line case below sends it in its own frame.
    def test_b_conv_yapp_si(self):
        self._conv_line(SI + b'\r')

    def _conv_half_line(self, head: bytes):
        """ a trigger as a half line (frame without CR): nothing starts, and also not when the next frame ends the line
        with a lone CR; the line goes to the converse, the next line works """
        call = self.user()
        s = self.converse(call)
        s.send(head, eol=b'')
        self.assert_no_ft(call, 'a converse half line %r' % head)
        s.send(b'\r', eol=b'')
        try:
            self.conv_probe(s)
        except AssertionError as ex:
            raise AssertionError('converse: the line after the half line %r went elsewhere; FT starts at S %r, link %r: %s'
                                 % (head, self.ft_starts(call), self.info(call), ex)) from None
        self.assert_no_ft(call, 'a converse half line %r ended by a CR in the next frame' % head)
        self.assertIsNone(self.info(call).get('comp'))
        s.disc()

    def test_b_conv_half_line_yapp_si(self):
        self._conv_half_line(SI)

    def test_b_conv_half_line_bin(self):
        self._conv_half_line(b'#BIN#100')

    def test_b_conv_half_line_comp(self):
        self._conv_half_line(b'//COMP 1')

    def test_b_conv_comp_sp_own_frame(self):
        self._conv_line(b'//COMP 1\r')

    def test_b_conv_yapp_ri(self):
        # a RI frame with a CR appended is no RI frame (length byte); the real RI frame comes alone, without a CR: the
        # half line case (ri_frame, then the CR in its own frame)
        self._conv_half_line(ri_frame(b't212.txt'))

    def test_b_conv_comp_top_own_frame(self):
        self._conv_line(b'#HUF:ON#\r')

    def test_b_conv_mid_line(self):
        """ FFT 1/2, comp.md 3.1: in the middle of a line nothing starts, in the converse too """
        self._conv_line(b'see #BIN#100 #DIDADIT# //COMP 1 #HUF:ON#\r')

    # ================================================================ b) forward stream, chat (TALK), game lobby
    def test_b_fwd_stream_bin(self):
        """ a #BIN# line in the forward stream (mail reception) starts nothing: the forward session (here a stub as
            bbs_connection of the real link in S) gets the stream """
        call = self.user()
        s = self.box(call)
        self.assertEqual(self.pair.hook('test_cli_states_ft_trigger_tw:fwd_stub', call=call), '')
        s.send(b'#BIN#100\r', eol=b'')
        s.send(b'#BIN#100#|12345#t212.bin\r#DIDADIT#\r', eol=b'')
        s.send(b'//COMP 1\r', eol=b'')
        s.send('T212 fwd after')
        end = time.monotonic() + T
        got = ''
        while time.monotonic() < end and 'T212 fwd after' not in got:
            got = self.pair.hook('test_cli_states_ft_trigger_tw:fwd_stub', call=call)
            time.sleep(0.1)
        self.assertIn('#BIN#100\r#BIN#100#|12345#t212.bin\r#DIDADIT#\r//COMP 1\rT212 fwd after\r', got)
        self.assert_no_ft(call, 'the forward stream')
        self.assertIsNone(self.info(call).get('comp'), 'comp.md 6: no request is read in a forward')
        self.pair.hook('test_cli_states_ft_trigger_tw:fwd_stub', call=call, on=False)
        s.disc()

    def _talk(self, raw: bytes):
        a, b = self.user(), self.user()
        sb = self.pair.connect(b, NODE_CALL)
        sa = self.pair.connect(a, NODE_CALL)
        sa.send('TALK ' + b)
        sa.expect(r'Talk with %s' % b)
        sb.expect(r'talks to you')
        sa.send(raw, eol=b'')
        sa.send('T212 talk after')
        try:
            sb.expect(r'T212 talk after', t=8)
        except AssertionError as ex:
            raise AssertionError('TALK: the line after %r went elsewhere; FT starts at S %r: %s'
                                 % (raw, self.ft_starts(a), ex)) from None
        self.assertIn(raw.strip(b'\r').decode('latin-1'), sb.rest() + sb.all_text())
        self.assert_no_ft(a, 'a TALK line %r' % raw)
        sa.disc()
        sb.disc()

    def test_b_talk_bin(self):
        self._talk(b'#BIN#100\r')

    def test_b_talk_didadit(self):
        self._talk(b'#DIDADIT#\r')

    def _lobby(self, raw: bytes):
        call = self.user()
        s = self.pair.connect(call, NODE_CALL)
        s.send('GAME')
        s.expect(r'//<cmd>')
        self.assertEqual(self.pair.wait_srv_state(call, 21, own=NODE_CALL), 21, self.pair.srv_clis())
        s.send(raw, eol=b'')
        s.send('?')
        try:
            s.expect(r'//<cmd>', t=8)
        except AssertionError as ex:
            raise AssertionError('lobby: the line after %r went elsewhere; FT starts at S %r: %s'
                                 % (raw, self.ft_starts(call), ex)) from None
        self.assert_no_ft(call, 'a lobby line %r' % raw)
        s.disc()

    def test_b_game_lobby_bin(self):
        self._lobby(b'#BIN#100\r')

    def test_b_game_lobby_yapp_si(self):
        self._lobby(SI)

    def test_b_game_lobby_mid_line(self):
        self._lobby(b"see #BIN#100 #DIDADIT#\r")

    # ================================================================ b) monitor (UI frames)
    def test_b_monitor_ui_frames(self):
        """ FT starts belong to a connection, comp.md 9: the monitor only displays - UI frames of the user to the
            box change nothing on the user's link (command state) """
        call = self.user()
        s = self.box(call)
        n0 = self.pair.hook('test_cli_states_ft_trigger_tw:mh_count', call=call)
        infos = (b'#BIN#100\r', b'#BIN#100#|12345#t212.bin\r', b'\r#DIDADIT#\r', SI, ri_frame(b't212.txt'),
                 b'//COMP 1\r', b'#HUF:ON#\r')
        for info in infos:
            self.pair.mock.sock.sendto(ui_frame(call, BOX_CALL, info), ('127.0.0.1', self.pair.s_udp))
        end = time.monotonic() + T
        n1 = n0
        while time.monotonic() < end and n1 < n0 + len(infos):
            n1 = self.pair.hook('test_cli_states_ft_trigger_tw:mh_count', call=call)
            time.sleep(0.1)
        self.assertGreaterEqual(n1, n0 + len(infos), 'S did not hear the UI frames (MH)')
        self.probe(s)
        self.assert_no_ft(call, 'UI frames')
        inf = self.info(call)
        self.assertIsNone(inf.get('comp'), inf)
        self.assertEqual(inf.get('offered'), [], inf)
        s.disc()


globals().update(form_classes(_FtTrig, forms=('mock',)))

if __name__ == '__main__':
    unittest.main()
