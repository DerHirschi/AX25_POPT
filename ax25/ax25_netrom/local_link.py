"""
Local interlink (TNN: the local hosts of a node): a user in the CLI of one PoPT station
connects to another PoPT station of this host (node CLI 'BBS', BBS 'NODE'). No L3/L4, no
frame on a port.

A local link is a pair of LocalLinkSession objects wired to each other in place of a
NET/ROM circuit:
  uplink side: linked with the user's connection like the node CLI 'C <node>' (cli_uplink),
  target side: incoming session of the target station, runs its CLI (like an L4 CONREQ).
Whatever one side sends goes into the other side's wire buffer (any thread). It is delivered
in that side's cron() (core thread, engine.core_task). The side that ends first marks the
other one; that side ends in its next cron, after the data still on the wire.
The target side can link on (BBS -> NODE): it is a complete session, as an L4 session is.
"""
import time

from classes.CLbuffers import ByteArrayBuffer
from ax25.ax25_l3.fwd_connect import (alias_hop_is_own, answer_by_alias, fwd_state, is_end_answer, norm_call,
                                      parse_answer,
                                      target_matches, known_alias_call)
from ax25.ax25_netrom.l4_session import NetRomL4Session
from cfg.logger_config import logger
from fnc.ansi_strip import conn_text_out


PRP_PARTS_PER_CRON = 64     # C8: PRP payloads moved onto the wire per cron (a local link has no send window)
PRP_PARTS_AT_END = 4096     # C8: at the end of the link the whole PRP send buffer goes (bounded, never a hang)


class LocalLinkSession(NetRomL4Session):
    net_label = 'local'

    def __init__(self, popt_handler, dest_call: str, own_call: str, port_id: int = -1, incoming: bool = False,
                 fixed_rights_level: str = '', call_unproven: bool = False, auto_login: bool = True):
        self._call_unproven = call_unproven is True     # C5: the user's call was only claimed before this link
        # N191 (KOORDINATION, SECURITY>CORE-83): a local connect of a GUI operator never sends the stored SYS
        # password (UserDB sys_pw_autologin) - set before the CLI is built, cliMain._auto_login_allowed reads it
        self.auto_login_off = auto_login is not True
        self._wire = None                   # the other side of the local link
        self._wire_rx = ByteArrayBuffer()   # data from the other side (any thread -> cron)
        self._wire_end = ''                 # set by the other side when it has ended
        self._connect_pending = False       # uplink side: report 'Connected' in the next cron
        self._start_pending = False         # target side: start the station CLI in the next cron
        self.local_chain = ()               # stations of the user's local chain, this one last
        self.reconnect_str = ''             # uplink side: '*** Reconnected to <this>'
        # R48: uplink of the BBS forward over the own node (core/routing/local_link.connect_outgoing): the answers
        # of the node to our connect script move the remote call on (fwd_connect rules, as on an AX.25 link)
        self.onward_detect = False
        self.call_by_alias = False
        self._onward_taken = False          # the uplink went on to the partner ('connected to' taken)
        super().__init__(popt_handler, dest_call=dest_call, own_call=own_call, port_id=port_id,
                         incoming=incoming, fixed_rights_level=fixed_rights_level)
        self.uid = 'LL' + self.uid[2:]

    @property
    def call_unproven(self) -> bool:
        """ C5 (rights bug hunt R42): the user's call is unproven on the connection that came in here (alias,
            'reconnected to', Telnet guest); the station CLI then treats it like a claimed one. It goes on with
            every further local link, as this session is the user's connection there. """
        return self._call_unproven or self.call_by_alias is True or self._onward_taken is True   # RECHTE-96

    # ------------------------------------------------------------------ onward connect (forward over the node)
    def expect_onward_connect(self, target: str):
        """ same as AX25Conn: a script step without 'C' in it announces its target """
        if self.onward_detect and target:
            fwd_state(self).expect_target(target, time.time(), explicit=True)

    def _onward_rx(self, data: bytes):
        """ Core thread, uplink of connect_outgoing: an expected 'connected to' answer takes the call of the next
            hop (only one our script asked for; fwd_connect, Security SOLL S1). 'reconnected to' takes nothing: the
            forward task ends on it by its timeout. """
        fwd = fwd_state(self)
        if self.bbs_connection is not None:
            fwd.rx_gap()                    # forward protocol data, no node answers
            return
        now = time.time()
        for line in fwd.rx_lines(data):
            answer = parse_answer(line)
            expect = fwd.expecting(now)
            if answer is None:
                if expect is not None and is_end_answer(line):
                    fwd.expect = None
                continue
            again, call, alias = answer
            if again or expect is None or not target_matches(expect['target'], call, alias,
                                                             known_alias_call(self, fwd, expect['target'])):
                continue
            if alias_hop_is_own(expect['target'], call):
                # BBS-243 a): an alias target resolved to one of our own calls - never our own next hop
                logger.info(f'{self._log_ctx()} onward connect to an own call by alias ignored')
                continue
            fwd.expect = None
            self._onward_taken = True
            old = self.to_call_str
            self.to_call_str = self.to_call_str_add = norm_call(call)
            self.call_by_alias = answer_by_alias(expect['target'], call)     # GCV-73
            # as AX25Conn: the text so far was the node's (greeting, C-text, prompt), not the partner's - the
            # forward start looks for the partner's SID in it (TESTWACHE>BBS-11 H48-BBS-2)
            self.rx_buf_rawData = bytearray()
            self.rx_buf_last_data = bytearray()
            logger.info(f'{self._log_ctx()} onward connect {old} -> {self.to_call_str}')
            from ax25.ax25_l3.ax25Connection import renew_prp
            renew_prp(self, old)            # R83-2 D1: PRP talks to the partner now, not to the node

    # R83-1 C8 (KOORDINATION>CORE-349/355): PRP over a local link as over a NET/ROM circuit (NetRomL4Session._init_prp,
    # PRP phase 7). The _DummyPRP here came with the interlink itself (53fbc874c) - no security reason was given, it
    # was left out. Safe to lift: the PRP login, the rights (PRP rights of the call, admin only for the level admin,
    # N54) and the signed admin requests are those of any incoming PoPT link; the node side only answers while it
    # runs its CLI, a linked-on side (is_link) passes PRP frames through untouched (_has_prp) - so the sysop station
    # reaches the foreign station end to end after the node connected on.
    def _prp_cron(self):
        """ PRP tasker, then the PRP send buffer (text and frames, in order) onto the wire """
        self._prp_remote.tasker()
        self._prp_to_wire(PRP_PARTS_PER_CRON)

    def _prp_to_wire(self, parts: int):
        prp = self._prp_remote
        wire = self._wire
        if wire is None or self._wire_end:
            return
        for _ in range(parts):
            payload = prp.prp_tx_buffer.get_payload_fm_tx_buffer(int(self.parm_PacLen), raw_buf=self._prp_raw_out)
            if not payload:
                break
            wire._wire_rx.buffer_write(bytes(payload))
            self.tx_byte_count += len(payload)

    def _prp_flush_plain(self):
        """ the session became a link (node linked on): text left in the PRP send buffer goes as it is """
        if self._has_prp or self._prp_raw_out.is_empty:
            return
        data = self._prp_raw_out.buffer_flush()
        wire = self._wire
        if data and wire is not None and not self._wire_end:
            wire._wire_rx.buffer_write(bytes(data))
            self.tx_byte_count += len(data)

    def _log_ctx(self) -> str:
        return f'Local link {self.my_call_str}>{self.to_call_str}:'

    def _node_str(self, user) -> str:
        return self.reconnect_str or str(getattr(user, 'my_call_str', ''))

    def is_local_link(self) -> bool:
        return True

    def onward_gone(self) -> bool:
        """ Security SOLL (SECURITY>BBS-40): the uplink went on to the partner and the node's link to it has ended
            (object reference, not the node's 'reconnected' text). The uplink is back at the node CLI then: nothing
            more may go there under the box's call. """
        if not self._onward_taken:
            return False
        target = self._wire
        return target is None or not (getattr(target, 'is_link', False)
                                       and getattr(target, 'LINK_Connection', None) is not None)

    def _from_gone_onward(self) -> bool:
        """ target side of connect_outgoing: the box's uplink went on to a partner over this session, and that
            link has ended """
        wire = self._wire
        check = getattr(wire, 'onward_gone', None)
        return wire is not None and getattr(wire, 'onward_detect', False) is True and callable(check) \
            and check() is True

    # ------------------------------------------------------------------ wire
    def send_data(self, data: bytes, gui_echo=True, file_trans=False, use_prp=False, from_cli=False):
        if self._disconnected or not data or not isinstance(data, (bytes, bytearray)):
            return False
        if self.onward_gone():
            return False                    # never into the node CLI after the partner left
        data = bytes(data)
        if self.ft_obj is not None and not file_trans:
            return False
        wire = self._wire
        if wire is None or self._wire_end:
            return False
        if not file_trans:
            # R83-2 D4: no ESC sequences to a peer that shows no ANSI, as NetRomL4Session / AX25Conn (spec 2.5) - the
            # node's texts went out unfiltered over a local link and reached a user without ANSI through its uplink
            data = conn_text_out(self, data)
            if not data:
                return True
        self._link_holder_reset()
        if self.onward_detect:
            fwd = fwd_state(self)
            if self.bbs_connection is not None or self.ft_obj is not None:
                # forward/file data is no command: a mail line 'C <call>' must set no expectation (SECURITY>BBS-42)
                fwd.note_tx_gap()
                fwd.expect = None
            else:
                fwd.note_tx(data, time.time())     # a connect command of the script (fwd_connect)
        else:
            self._onward_tx(data, file_trans or from_cli)  # GCV-76: the operator's local connect to the node
        if use_prp and self._has_prp and self._prp_remote.prp_tx_esc_cli(data):
            if gui_echo:                    # CLI-ESC over PRP, as NetRomL4Session / AX25Conn (C8)
                no_eol = data.endswith(b'\n') or data.endswith(b'\r')
                self.send_gui_QSO_PRPstatus(data=self._prp_remote.get_cli_esc_sender_status(), tx=True,
                                            no_eol=no_eol)
                self._send_gui_QSO_tx(data)
            return True
        if gui_echo:
            self._send_gui_QSO_tx(data)
        self.tx_pack_count += 1
        if self._has_prp:
            # C8: text and queued PRP frames go in order, at once - a local link has no send window, and a CLI
            # clear_tx_buff ('C <call>' at the node) must not eat text already sent (the greeting, P115)
            self._prp_raw_out.buffer_write(data)
            self._prp_to_wire(PRP_PARTS_AT_END)
            return True
        self.tx_byte_count += len(data)
        wire._wire_rx.buffer_write(data)
        return True

    def cron(self):
        """ Core thread """
        if self._disconnected:
            return
        if self._connect_pending:
            self._connect_pending = False
            self.on_netrom_connected()
        if self._start_pending:
            self._start_pending = False
            self.start_cli()
        data = self._wire_rx.buffer_flush()
        if data and self._from_gone_onward():
            # target side: the box's data was sent while the partner was still linked here, it arrives after the
            # partner left - never into the node CLI under the box's call (SECURITY>BBS-42 SOLL)
            logger.info(f'{self._log_ctx()} {len(data)} bytes from the box dropped, the partner has left')
            data = b''
        if data:
            if self.onward_detect:
                self._onward_rx(bytes(data))
            self.receive_netrom_data(bytes(data))
        if self.onward_gone():
            # the partner's link at the node ended: close now, not by the forward task's timeout (SECURITY>BBS-40)
            logger.info(f'{self._log_ctx()} link to the partner ended at the node, closing')
            self.conn_disco()
            return
        super().cron()          # linked partner -> send_data(), BBS forward, PRP (C8)
        self._prp_flush_plain()
        if self._wire_end and not self._disconnected:
            self._other_side_ended(self._wire_end)

    def _other_side_ended(self, reason: str):
        link = self.LINK_Connection
        if self.is_link and link is not None:
            # text still waiting for the linked user (e.g. the BBS 'bye') goes before
            # '*** Reconnected to'
            data = self.LINK_rx_buff.buffer_flush()
            if data:
                link.tx_buf_rawData.buffer_write(bytes(data))
        logger.info(f'{self._log_ctx()} ended by the other side')
        self.on_netrom_disconnect(reason)

    def conn_disco(self):
        """ This side ends: CLI quit / GUI (target side), the user's connection (uplink side) """
        if self._disconnected:
            return
        if self.cli_uplink:
            # ended by the user's connection: no '*** Reconnected' back to it
            self.LINK_Connection = None
            self.is_link = False
            cm = getattr(self._popt_handler, 'connection_manager', None)
            if cm is not None:
                cm.del_link(self.uid)
        wire = self._wire
        if wire is not None and not wire._wire_end:
            # C8: what waits in the PRP send buffer (the CLI's '73' before quit) goes onto the wire first
            if self._has_prp:
                self._prp_to_wire(PRP_PARTS_AT_END)
            else:
                self._prp_flush_plain()
            wire._wire_end = 'disc'
        logger.info(f'{self._log_ctx()} disconnected')
        self.on_netrom_disconnect('disc')
