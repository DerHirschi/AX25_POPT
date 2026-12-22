"""
Passive forward (PRIO 57, bbs/bbs_passive_fwd.py): monitored FBB forward between two listed stations.
Frames are built like PoPTCore.update_monitor hands them to the listeners. Calls are free inventions
(MD<n>xxx); MD1OWN is our BBS.
"""
import binascii
import unittest
from unittest import mock

import cli  # noqa: F401  (import order: avoids circular imports)
from bbs import bbs_passive_fwd as pf
from bbs.bbs_constant import FWD_RESP_OK, FWD_RESP_N_OK, FWD_RESP_HLD
from bbs.bbs_fnc import encode_fa_header, create_bin_mail_header, split_into_blocks, calculate_checksum, FBB_LZHUF
from cfg.default_config import getNew_BBS_cfg
from cfg import cfg_transfer

A, B = 'MD2AAA', 'MD3BBB'
OWN = 'MD1OWN'
SID_A = b'[FBB-7.0.10-ABFHMRX$]\r'
SID_B = b'[FBB-7.0.10-ABFHMRX$]\r'
SID_B1 = b'[FBB-7.0.10-AB1FHMRX$]\r'


def mail_text(bid, body=b'Hello passive world\r' * 20):
    return (b'R:261221/1200z @:MD2AAA.#TST.DEU.EU $:' + bid + b'\r'
            b'From: MD5USR@MD2AAA.#TST.DEU.EU\rTo: MD6USR@' + OWN.encode() + b'\r\r' + body)


def bin_mail(text, title=b'Test', b1=False, bad_checksum=False, bad_crc=False):
    if not b1:
        raw = bytearray(encode_fa_header(text, title.decode()))
    else:
        comp = bytes(FBB_LZHUF().encode(text))
        data = (binascii.crc_hqx(comp, 0) ^ (0x5A5A if bad_crc else 0)).to_bytes(2, 'little') + comp
        raw = create_bin_mail_header(title.decode()) + split_into_blocks(data) + bytes([4, calculate_checksum(data)])
        raw = bytearray(raw)
    if bad_checksum:
        raw[-1] = (raw[-1] + 1) & 0xFF
    return bytes(raw)


class Air:
    """ Frames of one connected session as the monitor sees them (I frames with N(S)/N(R), RR after a window) """

    def __init__(self, port_typ='KISSTCP', modulo=8, paclen=64):
        self.frames = []
        self.mod = modulo
        self.paclen = paclen
        self.vs = {A: 0, B: 0}
        self.vr = {A: 0, B: 0}      # frames received by this station
        self.port_typ = port_typ

    def conf(self, frm, to, flag, ns=0, nr=0, payload=b'', tx=False):
        return dict(tx=tx, port=1, port_conf={'parm_PortTyp': self.port_typ}, from_call_str=frm, to_call_str=to,
                    ctl_flag=flag, ctl_ns=ns, ctl_nr=nr, pid_hex='0xf0', payload=payload)

    def sabm(self, frm=A, to=B):
        self.frames.append(self.conf(frm, to, 'SABME' if self.mod == 128 else 'SABM'))
        self.frames.append(self.conf(to, frm, 'UA'))

    def send(self, frm, data, lose=(), repeat=()):
        """ data in paclen frames; lose: indexes the monitor misses (the partner gets them), repeat: sent twice """
        to = B if frm == A else A
        chunks = [data[i:i + self.paclen] for i in range(0, len(data), self.paclen)] or [b'']
        for i, chunk in enumerate(chunks):
            ns = self.vs[frm]
            f = self.conf(frm, to, 'I', ns=ns, nr=self.vr[frm], payload=chunk)
            if i not in lose:
                self.frames.append(f)
            if i in repeat:
                self.frames.append(dict(f))
            self.vs[frm] = (ns + 1) % self.mod
            self.vr[to] = (self.vr[to] + 1) % self.mod
            if (i + 1) % 4 == 0 or i == len(chunks) - 1:
                self.frames.append(self.conf(to, frm, 'RR', nr=self.vr[to]))

    def disc(self):
        self.frames.append(self.conf(A, B, 'DISC'))


class FakeBBS:
    def __init__(self, have=(), rej=None, incoming=()):
        self._pms_cfg = dict(getNew_BBS_cfg(), user=OWN, local_dist=['LOCAL'], passive_fwd=True,
                             passive_fwd_calls=[A, B], passive_fwd_hold_p=True, enable_fwd=True)
        self.have = set(have)
        self.rej = dict(rej or {})
        self.incoming = list(incoming)
        self.inserted = []
        self.paths = []
        self.listeners = []
        self._port_handler = mock.Mock()
        self._port_handler.add_monitor_listener.side_effect = self.listeners.append
        self._port_handler.remove_monitor_listener.side_effect = self.listeners.remove
        db = mock.Mock()
        db.bbs_insert_msg_fm_fwd.side_effect = lambda msg: (self.inserted.append(msg), self.have.add(msg['bid']))
        self._db = db

    def is_bid_in_db(self, bid):
        return FWD_RESP_N_OK if bid in self.have else FWD_RESP_OK

    def check_reject_tab(self, msg):
        return self.rej.get(msg.get('bid_mid'), '')

    def get_incoming_fwd_bids(self):
        return self.incoming

    def note_rx_path(self, lines, via_call='', typ='', passive=False):
        self.paths.append((list(lines), via_call, typ, passive))

    def get_db(self):
        return self._db

    def get_port_handler(self):
        return self._port_handler


def proposals(*lines):
    return b''.join(line + b'\r' for line in lines) + b'F>\r'


class Base(unittest.TestCase):
    def setUp(self):
        pf._STATS.counts.clear()
        self._p = [mock.patch.object(pf, 'logger'), mock.patch.object(pf, 'BBS_LOG')]
        for p in self._p:
            p.start()
        cfg_patch = mock.patch('cfg.popt_config.POPT_CFG.get_all_stationCalls', return_value=[OWN + '-1'])
        users_patch = mock.patch('cfg.popt_config.POPT_CFG.get_stat_CFGs_by_typ', return_value=['MD6USR'])
        self._p += [cfg_patch, users_patch]
        cfg_patch.start()
        users_patch.start()

    def tearDown(self):
        for p in self._p:
            p.stop()

    def run_air(self, air, bbs=None):
        bbs = bbs or FakeBBS()
        p = pf.PassiveForward(bbs)
        p.refresh(force=True)
        for f in air.frames:
            p.on_frame(f)
        p.cron()
        return bbs, p

    def session(self, a_lines, fs, mails, sid_b=SID_B, sid_a=SID_A, lose=(), repeat=(), air=None):
        """ B (called) sends its SID, A its SID and proposals, B answers FS, A sends the mails """
        air = air or Air()
        air.sabm()
        air.send(B, sid_b)
        air.send(A, sid_a + proposals(*a_lines))
        air.send(B, b'FS ' + fs + b'\r')
        air.send(A, b''.join(mails), lose=lose, repeat=repeat)
        air.send(B, b'FF\r')
        air.send(A, b'FQ\r')
        air.disc()
        return air


class TestPassiveTake(Base):
    def test_binary_private_mail_is_taken_and_held(self):
        air = self.session([b'FA P MD5USR ' + OWN.encode() + b' MD6USR 101_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'101_MD2AAA'))])
        bbs, p = self.run_air(air)
        self.assertEqual([m['bid'] for m in bbs.inserted], ['101_MD2AAA'])
        msg = bbs.inserted[0]
        self.assertEqual(msg['flag'], 'H')
        self.assertEqual(msg['fwd_path'], [])           # no routes from passive mails
        self.assertIn(b'Hello passive world', msg['msg'])
        self.assertEqual(p.stats().get('rx_P'), 1)

    def test_bulletin_with_crc_goes_on(self):
        air = self.session([b'FA B MD5USR WW TEST 102_MD2AAA 300'], b'+', [bin_mail(mail_text(b'102_MD2AAA'), b1=True)],
                           sid_a=SID_B1, sid_b=SID_B1)
        bbs, _p = self.run_air(air)
        self.assertEqual(len(bbs.inserted), 1)
        self.assertEqual(bbs.inserted[0]['flag'], '$')

    def test_bulletin_without_crc_is_held(self):
        """ R37 condition: plain B has only the 8 bit block sum: held, also a bulletin """
        air = self.session([b'FA B MD5USR WW TEST 108_MD2AAA 300'], b'+', [bin_mail(mail_text(b'108_MD2AAA'))])
        bbs, _p = self.run_air(air)
        self.assertEqual([(m['bid'], m['flag']) for m in bbs.inserted], [('108_MD2AAA', 'H')])

    def test_hold_off_private_mail_not_held(self):
        bbs = FakeBBS()
        bbs._pms_cfg['passive_fwd_hold_p'] = False
        air = self.session([b'FA P MD5USR ' + OWN.encode() + b' MD6USR 103_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'103_MD2AAA'), b1=True)], sid_a=SID_B1, sid_b=SID_B1)
        self.run_air(air, bbs)
        self.assertEqual(bbs.inserted[0]['flag'], '$')

    def test_b1_crc(self):
        air = self.session([b'FA B MD5USR WW TEST 104_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'104_MD2AAA'), b1=True)], sid_a=SID_B1, sid_b=SID_B1)
        bbs, _p = self.run_air(air)
        self.assertEqual(len(bbs.inserted), 1)

    def test_b1_crc_wrong_is_dropped(self):
        air = self.session([b'FA B MD5USR WW TEST 105_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'105_MD2AAA'), b1=True, bad_crc=True)], sid_a=SID_B1, sid_b=SID_B1)
        bbs, p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])
        self.assertEqual(p.stats().get('drop_checksum'), 1)

    def test_text_mail_fb(self):
        air = self.session([b'FB B MD5USR WW TEST 106_MD2AAA 300'], b'+',
                           [mail_text(b'106_MD2AAA', b'line\r') + b'\x1a\r'])
        bbs, _p = self.run_air(air)
        # R37 condition: a text mail has no checksum: held, also a bulletin
        self.assertEqual([(m['bid'], m['flag']) for m in bbs.inserted], [('106_MD2AAA', 'H')])

    def test_r_lines_go_to_net_data_as_passive(self):
        """ PRIO 58c: the stored mail's R: lines go to the network data, marked passive (it never reached us) """
        air = self.session([b'FB B MD5USR WW TEST 110_MD2AAA 300'], b'+',
                           [b'Test title\r' + mail_text(b'110_MD2AAA', b'line\r') + b'\x1a\r'])
        bbs, _p = self.run_air(air)
        self.assertEqual([m['bid'] for m in bbs.inserted], ['110_MD2AAA'])
        self.assertEqual(len(bbs.paths), 1)
        lines, _via, typ, passive = bbs.paths[0]
        self.assertTrue(lines and lines[0].startswith('R:261221/1200'), lines)
        self.assertEqual((typ, passive), ('B', True))

    def test_held_passive_mail_is_forwarded_only_after_release(self):
        """ Real (in-memory) DB: the forward check takes only '$'; the sysop's release makes it '$' """
        from db_fixtures import make_memory_db
        bbs = FakeBBS()
        db = make_memory_db(all_states=True)
        bbs._db = db
        air = self.session([b'FB B MD5USR WW TEST 109_MD2AAA 300'], b'+',
                           [mail_text(b'109_MD2AAA', b'line\r') + b'\x1a\r'])
        self.run_air(air, bbs)
        self.assertTrue(db.bbs_check_mid_exists('109_MD2AAA'))
        self.assertEqual([r for r in db.bbs_get_msg_fwd_check() if r[1] == '109_MD2AAA'], [])
        db.bbs_unhold_msg_by_BID(['109_MD2AAA'])
        self.assertEqual([r[1] for r in db.bbs_get_msg_fwd_check()], ['109_MD2AAA'])

    def test_repeated_frames_are_dropped_once(self):
        air = self.session([b'FA B MD5USR WW TEST 107_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'107_MD2AAA', b'x' * 2000))], repeat=(1, 3))
        bbs, _p = self.run_air(air)
        self.assertEqual(len(bbs.inserted), 1)

    def test_fs_order_minus_and_offset_are_skipped(self):
        lines = [b'FA B MD5USR WW T1 201_MD2AAA 300', b'FA B MD5USR WW T2 202_MD2AAA 300',
                 b'FA B MD5USR WW T3 203_MD2AAA 300']
        # 201 refused, 202 sent from an offset (start missing), 203 in full
        air = self.session(lines, b'-!50+', [bin_mail(mail_text(b'202_MD2AAA')), bin_mail(mail_text(b'203_MD2AAA'))])
        bbs, _p = self.run_air(air)
        self.assertEqual([m['bid'] for m in bbs.inserted], ['203_MD2AAA'])


class TestHeardStationsGetNothing(Base):
    """ R37 stage A finding: both stations of the heard session have the mail, it is never offered to them.
        Real (in-memory) DB, real forward lookup of the BBS (bulletin and private mail). """
    OTHER = 'MD4CCC'

    def _take_bulletin(self, bid=b'601_MD2AAA'):
        from db_fixtures import make_memory_db
        bbs = FakeBBS()
        db = make_memory_db(all_states=True)
        bbs._db = db
        air = self.session([b'FB B MD5USR WW TEST ' + bid + b' 300'], b'+', [mail_text(bid, b'line\r') + b'\x1a\r'])
        self.run_air(air, bbs)
        self.assertTrue(db.bbs_check_mid_exists(bid.decode()))
        return db, bid.decode()

    def _box(self, db):
        from bbs.bbs_main import BBS
        box = object.__new__(BBS)
        box._db = db
        box._logTag = 'T '
        box._pms_cfg = dict(getNew_BBS_cfg(), user=OWN)
        box._fwd_cfg = {A: {}, B: {}, self.OTHER: {}}
        return box

    @staticmethod
    def _bl(bid):
        return dict(mid=1, bid_mid=bid, path=[], receiver='WW', recipient_bbs='WW', subject='TEST')

    def test_marks_for_both_ends(self):
        db, bid = self._take_bulletin()
        self.assertEqual(db.bbs_get_in_marks(bid), ['PF_HEARD:' + A, 'PF_HEARD:' + B])

    def test_bulletin_only_to_other_partners(self):
        db, bid = self._take_bulletin()
        self.assertEqual(self._box(db)._get_fwd_bbs_bl(self._bl(bid)), [self.OTHER])

    def test_counter_check_without_marks_all_partners(self):
        """ the same mail without the marks would go back to A and B (the stage A finding) """
        db, bid = self._take_bulletin()
        db._commit_query_bin("DELETE FROM pms_in_mark;", ())
        self.assertEqual(sorted(self._box(db)._get_fwd_bbs_bl(self._bl(bid))), sorted([A, B, self.OTHER]))

    def test_private_mail_path_holds_heard_stations(self):
        db, bid = self._take_bulletin()
        box = self._box(db)
        path = ['R:261221/1200Z @:MD9XXX.#AA.DEU.EU $:' + bid]
        self.assertEqual(box._path_and_heard(dict(bid_mid=bid, path=path)), ['MD9XXX', A, B])
        self.assertEqual(box._path_and_heard(dict(bid_mid='NONE_MD2AAA', path=[])), [])

    def test_marks_go_with_the_mail_and_stay_single(self):
        db, bid = self._take_bulletin()
        db.bbs_add_in_marks(bid, ['PF_HEARD:' + A])            # set twice: one row
        self.assertEqual(len(db.bbs_get_in_marks(bid)), 2)
        msg_id = db._send_query_bin("SELECT MSGID FROM pms_in_msg WHERE BID = %s;", (bid,))[0][0]
        db.bbs_trash_in_msg_by_MID([msg_id])
        self.assertEqual(db.bbs_get_in_marks(bid), [])
        self.assertEqual(db._send_query_bin("SELECT COUNT(*) FROM pms_in_mark;", ())[0][0], 0)

    def test_marks_unknown_bid_and_empty(self):
        from db_fixtures import make_memory_db
        db = make_memory_db()
        self.assertFalse(db.bbs_add_in_marks('NONE_MD2AAA', ['PF_HEARD:' + A]))
        self.assertFalse(db.bbs_add_in_marks('', ['x']))
        self.assertEqual(db.bbs_get_in_marks(''), [])

    def test_mark_helpers(self):
        self.assertEqual(pf.heard_marks('MD2AAA-7', 'md3bbb', ''), ['PF_HEARD:MD2AAA', 'PF_HEARD:MD3BBB'])
        self.assertEqual(pf.heard_calls(['PF_HEARD:MD2AAA', 'OTHER', 'PF_HEARD:MD3BBB']), [A, B])


class TestRegularForwardAfterwards(Base):
    def test_regular_forward_refuses_what_passive_took(self):
        """ BBS-17 point 3: the partner offers the mail later, we answer '-' and only the text is saved """
        from bbs.bbs_fwd_connection import BBSConnection
        air = self.session([b'FA B MD5USR WW TEST 401_MD2AAA 300'], b'+', [bin_mail(mail_text(b'401_MD2AAA'))])
        bbs, _p = self.run_air(air)
        c = object.__new__(BBSConnection)
        c._logTag = 'T '
        c._dest_bbs_call = A
        c._bbs = mock.Mock()
        c._bbs.check_reject_tab.return_value = ''
        c._bbs.is_bid_in_db.side_effect = bbs.is_bid_in_db
        c._bbs.insert_incoming_fwd_bid.return_value = True
        answers, _trigger = c._parse_header([b'FA B MD5USR WW TEST 401_MD2AAA 300',
                                             b'FA B MD5USR WW TEST 402_MD2AAA 300'])
        self.assertEqual(answers, '-+')


class TestPassiveRefuse(Base):
    def test_gap_in_mail_is_dropped(self):
        air = self.session([b'FA B MD5USR WW TEST 301_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'301_MD2AAA', b'y' * 3000))], lose=(2,))
        bbs, p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])
        self.assertEqual(p.stats().get('drop_gap'), 1)

    def test_gap_seen_only_by_nr(self):
        """ The monitor misses frames 1..3; the next frame it hears would have a matching N(S) only after a
            wrap, but the partner's RR confirms frames we never heard first """
        d = pf._Dir(A, 8)
        self.assertTrue(d.on_i(0, b'a'))
        d.buf = b'x'
        d.on_ack(4)                     # partner confirms 0..3, we have only 0
        self.assertTrue(d.broken)
        self.assertEqual(d.expect, 4)

    def test_repeat_of_confirmed_frame_is_no_gap(self):
        """ The sender missed the partner's RR and sends a confirmed frame again (seen in the L2 simulation) """
        d = pf._Dir(A, 8)
        self.assertTrue(d.on_i(0, b'a'))
        d.on_ack(1)
        self.assertFalse(d.on_i(0, b'a'))
        self.assertFalse(d.broken)
        self.assertTrue(d.on_i(1, b'b'))

    def test_wrap_mod8_without_ack_is_caught_by_payload(self):
        d = pf._Dir(A, 8)
        for ns in range(3):
            d.on_i(ns, bytes([ns]))
        d.buf = b'x'
        self.assertFalse(d.on_i(5, b'new'))     # ahead: gap, not a repeat
        self.assertTrue(d.broken)

    def test_next_block_after_gap_syncs(self):
        air = Air()
        air.sabm()
        air.send(B, SID_B)
        air.send(A, SID_A + proposals(b'FA B MD5USR WW TEST 302_MD2AAA 300'))
        air.send(B, b'FS +\r')
        air.send(A, bin_mail(mail_text(b'302_MD2AAA', b'z' * 3000)), lose=(1,))
        # B proposes (A's mails are over: sync), A answers, B sends; then A again
        air.send(B, proposals(b'FA B MD5USR WW TEST 303_MD3BBB 300'))
        air.send(A, b'FS +\r')
        air.send(B, bin_mail(mail_text(b'303_MD3BBB')))
        air.send(A, proposals(b'FA B MD5USR WW TEST 304_MD2AAA 300'))
        air.send(B, b'FS +\r')
        air.send(A, bin_mail(mail_text(b'304_MD2AAA')))
        air.disc()
        bbs, p = self.run_air(air)
        self.assertEqual([m['bid'] for m in bbs.inserted], ['303_MD3BBB', '304_MD2AAA'])
        self.assertEqual(p.stats().get('drop_gap'), 1)

    def test_fs_count_mismatch_takes_nothing(self):
        air = self.session([b'FA B MD5USR WW T1 312_MD2AAA 300', b'FA B MD5USR WW T2 313_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'312_MD2AAA'))])
        bbs, _p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])

    def test_bad_checksum(self):
        air = self.session([b'FA B MD5USR WW TEST 305_MD2AAA 300'], b'+',
                           [bin_mail(mail_text(b'305_MD2AAA'), bad_checksum=True)])
        bbs, p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])
        self.assertEqual(p.stats().get('drop_checksum'), 1)

    def test_known_bid_not_taken(self):
        air = self.session([b'FA B MD5USR WW TEST 306_MD2AAA 300'], b'+', [bin_mail(mail_text(b'306_MD2AAA'))])
        bbs, _p = self.run_air(air, FakeBBS(have={'306_MD2AAA'}))
        self.assertEqual(bbs.inserted, [])

    def test_regular_receive_running_wins(self):
        air = self.session([b'FA B MD5USR WW TEST 307_MD2AAA 300'], b'+', [bin_mail(mail_text(b'307_MD2AAA'))])
        bbs, p = self.run_air(air, FakeBBS(incoming=['307_MD2AAA']))
        self.assertEqual(bbs.inserted, [])
        self.assertEqual(p.stats().get('drop_have'), 1)

    def test_rejected_and_held_by_reject_table(self):
        air = self.session([b'FA B MD5USR WW T1 308_MD2AAA 300', b'FA B MD5USR WW T2 309_MD2AAA 300'], b'++',
                           [bin_mail(mail_text(b'308_MD2AAA')), bin_mail(mail_text(b'309_MD2AAA'))])
        bbs, _p = self.run_air(air, FakeBBS(rej={'308_MD2AAA': 'R', '309_MD2AAA': FWD_RESP_HLD}))
        self.assertEqual([(m['bid'], m['flag']) for m in bbs.inserted], [('309_MD2AAA', 'H')])

    def test_private_mail_not_for_us(self):
        air = self.session([b'FA P MD5USR MD9XYZ MD6USR 310_MD2AAA 300'], b'+', [bin_mail(mail_text(b'310_MD2AAA'))])
        bbs, _p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])

    def test_session_start_not_heard(self):
        air = self.session([b'FA B MD5USR WW TEST 311_MD2AAA 300'], b'+', [bin_mail(mail_text(b'311_MD2AAA'))])
        air.frames = air.frames[2:]     # no SABM/UA
        bbs, _p = self.run_air(air)
        self.assertEqual(bbs.inserted, [])


class TestPassiveFilter(Base):
    def _count(self, bbs, frames):
        p = pf.PassiveForward(bbs)
        p.refresh(force=True)
        for f in frames:
            p.on_frame(f)
        return p, len(p._q)

    def test_one_end_not_listed(self):
        bbs = FakeBBS()
        bbs._pms_cfg['passive_fwd_calls'] = [A, 'MD9ZZZ']
        _p, n = self._count(bbs, Air().frames + [Air().conf(A, B, 'SABM')])
        self.assertEqual(n, 0)

    def test_off_by_default_and_not_hooked(self):
        bbs = FakeBBS()
        bbs._pms_cfg = dict(getNew_BBS_cfg(), user=OWN)
        p, n = self._count(bbs, [Air().conf(A, B, 'SABM')])
        self.assertEqual(n, 0)
        self.assertEqual(bbs.listeners, [])

    def test_hook_and_unhook(self):
        bbs = FakeBBS()
        p = pf.PassiveForward(bbs)
        p.refresh(force=True)
        self.assertEqual(bbs.listeners, [p.on_frame])
        bbs._pms_cfg['passive_fwd'] = False
        p.refresh(force=True)
        self.assertEqual(bbs.listeners, [])

    def test_axip_tx_own_and_ui_ignored(self):
        air = Air(port_typ='AXIP')
        frames = [air.conf(A, B, 'SABM'), Air().conf(A, B, 'SABM', tx=True), Air().conf(A, B, 'UI'),
                  Air().conf(OWN + '-1', B, 'SABM')]
        bbs = FakeBBS()
        bbs._pms_cfg['passive_fwd_calls'] = [A, B, OWN]
        _p, n = self._count(bbs, frames)
        self.assertEqual(n, 0)

    def test_queue_bound(self):
        bbs = FakeBBS()
        p = pf.PassiveForward(bbs)
        p.refresh(force=True)
        f = Air().conf(A, B, 'RR')
        for _ in range(pf.Q_MAX + 5):
            p.on_frame(f)
        self.assertEqual(len(p._q), pf.Q_MAX)
        self.assertEqual(p.stats().get('drop_queue'), 5)

    def test_sessions_per_port_bound(self):
        bbs = FakeBBS()
        calls = ['MD2AA' + c for c in 'ABCDEF']
        bbs._pms_cfg['passive_fwd_calls'] = calls + [B]
        p = pf.PassiveForward(bbs)
        p.refresh(force=True)
        for c in calls:
            p.on_frame(Air().conf(c, B, 'SABM'))
        p.cron()
        self.assertEqual(len(p._sessions), pf.SESSIONS_MAX)


class TestPassiveConfig(unittest.TestCase):
    def test_defaults(self):
        cfg = getNew_BBS_cfg()
        self.assertIs(cfg['passive_fwd'], False)
        self.assertEqual(cfg['passive_fwd_calls'], [])
        self.assertIs(cfg['passive_fwd_hold_p'], True)

    def test_import_never_switches_on(self):
        self.assertIn(('passive_fwd',), cfg_transfer.IMPORT_NEVER_SWITCHED_ON['bbs_main'])

    def test_listen_ports(self):
        self.assertTrue(pf.listen_port({'parm_PortTyp': 'KISSSER'}))
        self.assertTrue(pf.listen_port({'parm_PortTyp': 'AXIP', 'parm_axip_Multicast': True}))
        self.assertFalse(pf.listen_port({'parm_PortTyp': 'AXIP'}))
        self.assertFalse(pf.listen_port({'parm_PortTyp': 'AXIP', 'parm_axip_Multicast': False}))
        self.assertFalse(pf.listen_port({'parm_PortTyp': 'TELNET', 'parm_axip_Multicast': True}))
        self.assertFalse(pf.listen_port({}))

    def test_norm_calls(self):
        self.assertEqual(pf.norm_calls('md2aaa-3, MD3BBB md2aaa x!y'), ['MD2AAA', 'MD3BBB'])

    def test_sid_features(self):
        self.assertEqual(pf.sid_features('[FBB-7.0.10-AB1FHMRX$]'), 'AB1FHMRX$')
        self.assertEqual(pf.sid_features('hello'), '')


if __name__ == '__main__':
    unittest.main()
