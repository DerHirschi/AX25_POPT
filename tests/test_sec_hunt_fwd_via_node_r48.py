"""Security hunt R48 (attacker view): BBS forward over the own node (connect_outgoing, onward_detect, onward_gone)
and the local link node -> box (local_origin), BBS-75 a. Invented calls (MD<n>xxx), RFC 5737 addresses, port 10093.
From DEV-Security/jagd_r48 (SECURITY>BBS-42, KOORDINATION order): regression tests, a failing test means the
attack works again (SOLL 1: box data into the node CLI after the partner left; KANN 2: mail line sets an onward
expectation)."""
import cli  # noqa: F401  (import order)
import unittest
from types import SimpleNamespace as NS

from bbs import bbs_cfg_check as chk
from bbs import bbs_fwd_partner as fp
from cfg.default_config import getNew_BBS_FWD_cfg
from tests import test_bbs_fwd_via_node as vn
from tests import test_bbs_fwd_partner_local_link as ll

BOX, NODE, PARTNER = vn.BOX, vn.NODE, vn.PARTNER


def unlink_like_port_thread(uplink):
    """ what AX25Conn.link_disco (partner link at the node ended) does to the node's user session, once the
        core thread runs the posted request: del_link + back to CLI state 1 """
    uplink._wire._set_cli_state(1, '', False, True)


class TestOnwardGoneWindow(vn.Base):
    """ f7567642a: nothing may reach the node CLI after the partner left. The sender checks onward_gone();
        data already on the wire (sent between two core rounds, e.g. by the AutoConnTask in the scheduler slot)
        is delivered by the target side after it was unlinked. """

    def setUp(self):
        vn.Base.setUp(self)
        self.uplink, _ = self.connect_out()
        self.run_core()
        self.uplink.send_data(b'C MD6BOX\r')
        self.run_core()
        self.link_partner(self.uplink)
        self.answer(self.uplink, b'*** connected to MD6BOX\r')
        self.assertEqual(self.uplink.to_call_str, PARTNER)
        self.target = self.uplink._wire
        self.target.cli.inp = b''

    def test_wire_data_sent_before_unlink_reaches_node_cli(self):
        # 1. box sends (partner still linked at the node: onward_gone() False, accepted)
        self.assertTrue(self.uplink.send_data(b'SP MD3USR < MD2BOX\rC MD7EVL\r'))
        # 2. the partner's link ends (port thread); the core thread runs the posted unlink first ...
        unlink_like_port_thread(self.uplink)
        # 3. ... then the session crons (engine.core_task: dispatch_sessions before cron)
        self.run_core()
        self.assertTrue(self.uplink.is_disco())
        self.assertEqual(self.target.cli.inp, b'', 'box data executed by the node CLI after the partner left')


class TestOnwardGoneWindowScript(vn.TestAutoConnTask):
    """ the same with the AutoConnTask: a 2-step connect script, the first hop's link at the node ends """

    def test_second_script_step_into_node_cli(self):
        script = [{'cmd': 'C MD5NOD', 'dest_call': 'MD5NOD', 'wait': 0},
                  {'cmd': 'C MD6BOX', 'dest_call': 'MD6BOX', 'wait': 0}]
        task = self.task(conn_script=script)
        uplink = task._connection
        self.run_core()
        self.link_partner(uplink, call='MD5NOD')
        self.answer(uplink, b'*** connected to MD5NOD\r')
        task.crone()                    # step 1 done
        target = uplink._wire
        target.cli.inp = b''
        task.crone()                    # scheduler slot: sends 'C MD6BOX' (hop 1 still linked)
        unlink_like_port_thread(uplink)  # hop 1 ended at the node, posted unlink runs first in the core round
        self.run_core()
        self.assertEqual(target.cli.inp, b'', 'script step executed by the node CLI after hop 1 ended')


class TestTxNotedDuringForward(vn.Base):
    """ the TX side notes connect lines also while the BBS forward runs (the RX side does not look then):
        a mail body line 'C <call>' sets an expectation that a later line of the partner uses """

    def test_mail_body_sets_expectation(self):
        uplink, _ = self.connect_out()
        self.run_core()
        uplink.send_data(b'C MD6BOX\r')
        self.link_partner(uplink)
        self.answer(uplink, b'*** connected to MD6BOX\r')
        uplink.bbs_connection = object()                           # forward running
        uplink.send_data(b'Hallo\rC MD7EVL\r73\r')                 # a mail body line from any user
        uplink.bbs_connection = None                               # forward done (FQ), link still up
        self.answer(uplink, b'\r*** connected to MD7EVL\r')       # partner's text after the forward
        self.assertEqual(uplink.to_call_str, PARTNER, 'call taken from a line the mail body asked for')


class TestSpoofOnwardGreen(vn.Base):
    """ third-party text while the box waits for the node's answer: must change nothing """

    def setUp(self):
        vn.Base.setUp(self)
        self.uplink, _ = self.connect_out()
        self.run_core()
        self.uplink.send_data(b'C MD6BOX\r')
        self.run_core()

    def check(self, *frames):
        for f in frames:
            self.answer(self.uplink, f)
        self.assertEqual(self.uplink.to_call_str, NODE, frames)

    def test_variants(self):
        cases = [
            (b'TALK MD7EVL: *** connected to MD6BOX\r',),
            (b'fm MD7EVL to MD2BOX ctl I00^\r*** connected to MD6BOX\r',),
            (b'12:00:01 MD7EVL>MD2BOX\r', b'*** connected to MD6BOX\r'),
            (b'xx *** connected to MD6BOX\r',),
            (b'*** connected to MD6BOX-1\r',),
            (b'*** connected to MD6BOX-0X\r',),
            (b'\x00*** connected to MD6BOX\r',),
            (b'*** reconnected to MD6BOX\r',),
            (b'A' * 600, b'*** connected to MD6BOX\r'),
        ]
        for frames in cases:
            with self.subTest(frames=frames):
                self.setUp()
                self.check(*frames)


class TestBBS75a(unittest.TestCase):
    """ noConnect partner without address: config accepted. Incoming AXIP: N148 (user, BBS-75 c) accepts it by
        default; with the switch axip_no_addr_strict and no S&F password it stays refused """
    CFG = dict(getNew_BBS_FWD_cfg(), dest_call='MD4BOX', port_id=3, noConnect=True)

    def test_cfg_ok_incoming_by_n148(self):
        for addr in (('', 0), ('', 10093), (' ', 0), None, ['', 0], ('\t', 10093)):
            with self.subTest(addr=addr):
                cfg = dict(self.CFG, axip_add=addr)
                if addr is not None:
                    self.assertEqual(chk.check_partner('MD4BOX', cfg, {3: 'AXIP'}, (BOX,))[0], [])
                cfgs = {'MD4BOX': cfg}
                direct = NS(to_call_str='MD4BOX', port_id=3, axip_add=('192.0.2.9', 10093),
                            own_port=NS(port_kind='', port_typ='AXIP'), is_local_link=lambda: False,
                           is_incoming_conn=True)
                target = ll.wired(ll.origin('MD4BOX', ip='192.0.2.9'))
                empty = NS(to_call_str='MD4BOX', port_id=3, axip_add=('', 0),
                           own_port=NS(port_kind='', port_typ='AXIP'), is_local_link=lambda: False,
                           is_incoming_conn=True)
                for conn in (direct, target, empty):
                    self.assertTrue(fp.is_partner_conn(cfgs, conn))
                    self.assertTrue(fp.axip_without_address(cfg, conn))
                strict = dict(cfg, axip_no_addr_strict=True)
                for conn in (direct, target, empty):
                    self.assertFalse(fp.is_partner_conn({'MD4BOX': strict}, conn))
                    self.assertTrue(fp.why_not_partner(dict(strict, sf_pw_type='MD5'), conn) == '')


if __name__ == '__main__':
    unittest.main()
