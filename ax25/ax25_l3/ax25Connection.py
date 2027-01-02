"""
    PoPT - AX25 L3 Connection
    AX.25 PROT Packet Handling
"""
import logging
import random
import threading
import time
import zlib
from collections import deque
from collections.abc import Mapping
from datetime import datetime

from ax25.ax25_netrom.l4_setup import l4_uplink_in_setup
from ax25.ax25_l3.ax25_L3_StateTab import AX25L3_STATE_TAB, S1Frei, S2Aufbau
from ax25.ax25_l3.ax25RTT import RTT
from ax25.ax25_l3 import link_timing
from ax25.ax25_l3.ax25Pid8 import Pid8Reassembler, segment, PID_SEGMENT
from ax25.ax25_l3.rnr_courtesy import (COURTESY_BOOL, COURTESY_INT, NO_COURTESY_PORT_TYPES, REASONS, STATES,
                                       Courtesy, courtesy_cfg)
from ax25.ax25_l3.fwd_connect import (answer_by_alias, by_alias, fwd_state, is_end_answer, is_progress_line, norm_call,
                                      parse_answer, parse_bare_connect, parse_end_hop, answer_after_progress,
                                      target_matches, alias_hop_is_own, is_call, target_candidate,
                                      is_side_stop, known_alias_call)
from cfg.constant import TAG_QSO_PRP_STATUS_RX, TAG_QSO_PRP_STATUS_TX, CLI_TYP_PIPE, CLI_TYP_NO_CLI, CLI_TYP_TASK_FWD, \
    CLI_TYP_TNC, CLI_TYP_NODE, CLI_TYP_CONVERSE, CLI_TYP_MCAST
from classes.CLbuffers import ByteArrayBuffer, ListBuffer
from cli.cli_frontends.cliConv import ConverseCLI
from cli.cli_frontends.cliConvLink import CLI_TYP_CONV_LINK
from cli import CLI_OPT, NoneCLI
from ax25.ax25_util.pipe_endpoint import ConnPipeEndpoint
from ax25.ax25_l2.ax25dec_enc import AX25Frame, describe_frmr, bl2str, mod8_i_frame_on_eax
from ax25.ax25_l3 import peer_params
from ax25.ax25_ports.telnet.telnet_charset import link_charset
from core import auto_login_gate, qso_secret
from cfg.port_kind import port_kind
from ax25.ax25Error import AX25DecodingERROR
from ax25.ax25_l3.eax_config import (normalize_eax_cfg, eax_peer, eax_peer_set, xid_refused, xid_refused_set,
                                     xid_setup_keep, xid_setup_take, xid_answer_due)
from ax25.ax25_l2.ax25_xid import encode_xid_info, decode_xid_info
from cfg.default_config import getNew_pipe_cfg, getNew_station_cfg
from fnc.conn_charset import conn_encoding
from cfg.logger_config import logger, LOG_BOOK
from cfg.log_helpers import fmt_logbook, log_throttled, safe_text
from cfg.popt_config import POPT_CFG
from UserDB import userdb_meta as udb_meta
from fnc.ansi_strip import conn_text_out
from fnc.ax25_fnc import reverse_uid
from fnc.str_fnc import conv_time_DE_str
from prp import PRPremote
from ax25.ax25_ft.ax25FileTransfer import FileTransport, ft_rx_header_lookup, ft_discard_rx
from ax25.ax25_ft.ft_transport import ft_link_end
from ax25.ax25_ft.share_upload import pending_grant
from ax25.ax25_comp.conn_comp import ConnComp, default_family as comp_default_family, station_allows
from fnc.loc_fnc import locator_distance
from core.boxmail.hub import boxmail_link_end, boxmail_tap
from cli.conv_detect import conv_tap


def _ch_of(conn) -> int:
    """ P151: the channel of a QSO line when it is written (core/ui_port/streams.pump_qso files it there, also when
        the connection moved before the pump) """
    try:
        return int(conn.ch_index or 0)
    except (AttributeError, TypeError, ValueError):
        return 0


# AXIP links (no shared radio channel): floor of the initial round trip time (T1 = 3 x IRTT) and
# upper limit of the automatic T2, both in the units of calc_irtt (IRTT ms, T2 s). Live test 2026-12-20.
AXIP_IRTT_MIN    = 500
# PRIO 198 (AX25_POLL_BURST_SCHUTZ.md, user decision 2026-12-29): estimate of a half duplex peer for the T1 burst guard
PEER_TXD_MIN_S   = 0.5      # its TXD, at least
PEER_T2_S        = 3.0      # its T2, at least (AX.25 2.2 default)
AXIP_T2_AUTO_MAX = 0.2
T2_LEARN_MIN_S = 0.01      # PRIO 50 F2: lower limit of the learned T2 (10 ms)
# R50 (KOORDINATION>AX25-78, foreign_protocols_ax25.md L11): automatic T2 on a radio port =
# air time of one full frame (bit stuffing) + T2_LATENCY_S + reserve for a peer keying each frame anew
# (own Kiss TXD + Tail + Slot, at most T2_RESERVE_MAX_S). A gap of the peer's burst longer than T2 raises
# T2 of the link to T2_GAP_FACTOR x gap + T2_LATENCY_S, at most air time + T2_CAP_ADD_S and T2_PEER_T1_S (below)
T2_LATENCY_S     = 0.05
T2_RESERVE_MAX_S = 1.0
T2_GAP_FACTOR    = 1.2
T2_CAP_ADD_S     = 1.5
# R50-T2-1 (Testwache, KOORDINATION>AX25-80): a measured T2 stays so low that our answer (T2 + latency + RR on air:
# TXD, frame, tail) is on air before a peer T1 of T2_PEER_T1_S; stage 1 alone is never lowered by it
T2_PEER_T1_S     = 3.0
AXIP_SRTT_MAX    = 10000    # ms, measured round trip used for T1 at most (T1 = 3 x SRTT <= 30 s)
# R41 (live capture 22.12.): lower limit of T1 on every port type, port parameter parm_T1_min (ms). Before only AXIP had
# one (3 x AXIP_IRTT_MIN = 1.5 s); a fast KISS port (high baud, TXD 0) went down to 3 x 50 ms and repeated I frames and
# DISC every 0.2 s while the peer still waited out its T2 (1.5-3 s). Factory value 3 s = the initial T1 of AX.25 2.2.
T1_MIN_MS_DEFAULT = 3000


def t1_min_s(port_cfg) -> float:
    """ parm_T1_min of a port config in seconds, within PORT_LIMITS (a broken value: the factory value) """
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    low, high = PORT_LIMITS['parm_T1_min']
    try:
        value = int(float((port_cfg or {}).get('parm_T1_min', T1_MIN_MS_DEFAULT)))
    except (TypeError, ValueError):
        value = T1_MIN_MS_DEFAULT
    return min(max(value, low), high) / 1000

# R42 (c2, decision DEV-Plan-Protokoll AX25-28): upper limit of the grown T1, port parameter parm_T1_max (ms). AX.25
# 2.2 grows T1 without a limit (2^(RC+1) x SRT); the limit is PoPT's choice: a dead peer is found in reasonable time
# and a link in timer recovery does not wait minutes between two polls (YAPP over a digi: gaps up to 120 s).
T1_MAX_MS_DEFAULT = 30000


def t1_max_s(port_cfg) -> float:
    """ parm_T1_max of a port config in seconds, within PORT_LIMITS (a broken value: the factory value) """
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    low, high = PORT_LIMITS['parm_T1_max']
    try:
        value = int(float((port_cfg or {}).get('parm_T1_max', T1_MAX_MS_DEFAULT)))
    except (TypeError, ValueError):
        value = T1_MAX_MS_DEFAULT
    return min(max(value, low), high) / 1000

# AX-HT1 (R42): random addition to T1, port parameter parm_T1_jitter (percent of T1). Two stations that do not hear
# each other (hidden behind a digi) and start at once otherwise stay in step: both answer the same repeat of the digi
# at once and collide there, polls included (node e2e model: 5 of 8 seeds hung). Not in AX.25 2.2 (T1 = 2 x SRT);
# TNN randomises only the channel access (persistence) and leaves hidden stations to DAMA.
T1_JITTER_PCT_DEFAULT = 30     # node e2e model, 32 seeds: 0 % 11/32 free, 25 % all (max 347 s), 30 % all (max 177 s)


def t1_jitter(port_cfg) -> float:
    """ parm_T1_jitter of a port config as a fraction 0..0.5, within PORT_LIMITS (a broken value: the factory value) """
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    low, high = PORT_LIMITS['parm_T1_jitter']
    try:
        value = int(float((port_cfg or {}).get('parm_T1_jitter', T1_JITTER_PCT_DEFAULT)))
    except (TypeError, ValueError):
        value = T1_JITTER_PCT_DEFAULT
    return min(max(value, low), high) / 100


def t1_hold_total_s(port_cfg) -> float:
    """ parm_T1_hold_total of a port config in seconds, within PORT_LIMITS (a broken value: the factory value);
        0 = no total cap """
    from ax25.ax25_ports.port_limits import PORT_LIMITS
    low, high = PORT_LIMITS['parm_T1_hold_total']
    try:
        value = int(float((port_cfg or {}).get('parm_T1_hold_total', TX_HOLD_TOTAL_S)))
    except (TypeError, ValueError):
        value = int(TX_HOLD_TOTAL_S)
    return float(min(max(value, low), high))


def _norm_call(call) -> str:
    """ 'md2bbb-0 ' -> 'MD2BBB' (compare calls: case and SSID 0 do not count) """
    call = str(call or '').strip().upper()
    return call[:-2] if call.endswith('-0') else call


# GCV-61: a file transfer header or COMP request of the peer is expected in the command state of the CLI only
_TRIGGER_CLI_STATE = 1
_NO_CLI_STATE = object()
_TRIGGER_QUIET_CLIS = frozenset((CLI_TYP_CONVERSE, CLI_TYP_MCAST, CLI_TYP_CONV_LINK))   # every line is chat there

# EAX.25 (PLAN_PROTOKOLL P3): window limits per modulus. Modulo 128 at most 63 (half the modulus, PE1CHL:
# frames out of order can be told from old ones; resequencing needs it)
K_MAX_MOD8   = 7
NR_ERROR_RESETS_MAX = 3   # link resets for an invalid N(R) in a row without an acknowledged frame, then DISC
# R53 peer reset (spec AX25_PEER_RESET.md): SABM(E) from the peer on an established link with our frames open.
# SABMs closer than PEER_RESET_BUNDLE_S to the last one are one attempt of the peer (its T1 x N2, live: 3 SABM
# 2.4 s apart); after PEER_RESET_BUNDLES_MAX bundles with no frame of ours acknowledged, DISC
PEER_RESET_BUNDLE_S = 30.0
PEER_RESET_BUNDLE_MAX_S = 60.0    # ... and a bundle ends 60 s after its first SABM (a SABM every 25 s: new bundles)
PEER_RESET_BUNDLES_MAX = 3
# R53 fix (mcast soak seeds 17/19): a SABM(E) less than this after the last one of the peer, on an established
# link, is a copy or a repeat of it - UA, no second reset (spec AX25_PEER_RESET.md 2a)
PEER_SABM_REPEAT_S = 3.0
NR_ERROR_IN_ROW = 3       # an invalid N(R) counts as an N(R) error only in this many frames in a row ...
NR_ERROR_HOLD_S = 10.0    # ... over at least this long, with no valid N(R) in between (late copies: port groups)
POLL_OPEN_STATES = (7, 11, 12, 13)    # timer recovery: our poll waits for its final (TX confirmation: no samples)
# Security review COMP B5 (R42): rx_buf_rawData (the QSO text since the last '*** connected to', read by the PMS
# forward start of AutoConnTask after its connect script) keeps only its newest bytes. Before it grew over the whole
# link (with COMP TOP up to 8/3 bytes per received byte).
RX_RAW_MAX = 32768

# sources of a measured end of transmission (on_frame_transmitted): Dire Wolf's PTT lines (R41) and the radio's PTT
# line on a GPIO input, with edges or polled (R79 S2, poptGPIO/ptt_confirm.py SOURCE_GPIO / SOURCE_GPIO_POLL)
TX_END_SOURCES = frozenset(('ptt', 'gpio', 'gpio_poll'))
TX_HOLD_STEP_S = 1.0      # TX confirmation section 5 rule 6: T1 anchor still at the TNC -> T1 again in this long
TX_HOLD_MAX_S = 150.0     # ... at most this long per T1 start (the tracker's limit gives 'none' before)
TX_HOLD_TOTAL_S = 300.0   # ... and at most this long per link since the peer was heard last (PLAN-PROTOKOLL>AX25-37 b;
#                           port parameter parm_T1_hold_total, 0 = no total cap, only TX_HOLD_MAX_S per T1 start)
# rule 7 (TX_BESTAETIGUNG 5c, P99 B): the anchor is on the air, but another station's carrier holds the channel
# (port.channel_busy_s(), Dire Wolf's DCD lines): the peer cannot answer yet - T1 again in TX_HOLD_STEP_S. Only with
# the port switch parm_T1_hold_dcd (factory off). Fixed limits of their own, also with parm_T1_hold_total 0: a stuck
# carrier or a lost 'DCD 0' line never freezes the link
DCD_BUSY_MIN_S = 0.5      # the carrier has been up at least this long
DCD_HOLD_MAX_S = 30.0     # ... held at most this long per T1 start
DCD_HOLD_TOTAL_S = 120.0  # ... and at most this long per link since the peer was heard last
DISCO_FLUSH_S = 300.0     # conn_disco with data still to send: DISC after this long without progress (data left)
K_MAX_MOD128 = 63
_IS_FLAGS    = ('I', 'RR', 'RNR', 'REJ', 'SREJ')
MOD8_I_ON_EAX = object()     # _frame_for_modulo: a modulo-8 I frame on a modulo-128 link (spec L10)



_MINIMAL_CFG_LOGGED = set()


def _minimal_digi_stat_cfg(call: str) -> dict:
    """ R35 (b): a digi call with a digi_cfg entry but no station config: its links get a minimal config (no CLI,
        PacLen/MaxFrame 0 = the port's AX.25 parameters) instead of a refusal. INFO once per call. {} if call is no
        enabled digi. """
    call = str(call or '')
    for key in (call, call.split('-')[0]):
        if key and POPT_CFG.get_digi_is_enabled(key):
            if key not in _MINIMAL_CFG_LOGGED:
                _MINIMAL_CFG_LOGGED.add(key)
                logger.info(f"Digi {key}: no station config, its links use the AX.25 parameters of the port")
            return dict(getNew_station_cfg(), stat_parm_Call=key)
    return {}


def _busy_args(reason, on, call: str):
    """ R52-RNR-1: reason is a text, on a flag (bool or 0/1); a swapped call fails loudly """
    if not isinstance(reason, str) or isinstance(on, str) or not isinstance(on, (bool, int)):
        raise TypeError(f'{call}: got reason={reason!r}, on={on!r}')



def drain_left_qso(conn) -> int:
    """ GCV-104 (Jagd R83 J83-5): a forced cleanup (cleanup_force: shutdown, a SABM right after the DISC, GCV-81)
        removes the object with lines still in rx_tx_buf_guiData - nobody reads them any more: the QSO stream takes
        them only on a channel (end_line of connection_manager.end_connection), the QSO store (qso_drain_task, 0.5 s)
        never again. They go to the QSO store now, as qso_drain_task would have moved them; on a channel with the
        stream on they stay for end_line. Returns the number of entries moved. Never raises. """
    handler = getattr(conn, '_popt_handler', None)
    streamed = getattr(getattr(handler, 'ui_streams', None), 'qso_on', False) is True
    if streamed and int(getattr(conn, 'ch_index', 0) or 0):
        return 0
    get_store = getattr(handler, 'get_qso_store', None)
    try:
        store = get_store() if callable(get_store) else None
        return int(store.drain_conn(conn)) if store is not None else 0
    except Exception as ex:
        logger.warning(f"conn_cleanup {getattr(conn, 'uid', '?')}: QSO lines left not kept: {ex!r}")
        return 0


def station_user_db_ent(conn):
    """ the user DB entry of the station (created if new). GCV-91 (handbook 4: UTF-8 is the default): a NEW Telnet
        station - no entry yet, or a held guest's volatile one - gets UTF-8 instead of the entry default CP437; a
        stored value stays, a radio / AX.25 station keeps the default as before. A function (as fwd_state): test
        stand-ins call _set_user_db_ent unbound """
    is_telnet = getattr(getattr(conn, 'own_port', None), 'port_kind', '') == 'TELNET'
    known = is_telnet and conn._userDB.get_entry(conn.to_call_str, add_new=False) is not None
    ent = conn._userDB.get_entry(conn.to_call_str)
    if is_telnet and ent is not None and (not known or getattr(ent, 'volatile', False)):
        ent.Encoding = 'UTF-8'
    return ent


def hop_is_node(conn) -> bool:
    """ fwd_connect 6.: the current hop of the link is a node the sysop set: user DB TYP NODE of source M, the value
        unchanged since (meta crc). Never a hop taken from a node's line (alias, short command: call_by_alias), never
        a type learned from a station ident (Security SECURITY>CORE-33). A 'reconnected to' back to a hop we proved
        ourselves counts (its stored call_by_alias is False: 'm', 'B', 'm' at a node, SECURITY>CORE-35) """
    if getattr(conn, 'call_by_alias', False) is not False:
        return False
    ent = getattr(conn, 'user_db_ent', None)
    typ = getattr(ent, 'TYP', '')
    if typ != CLI_TYP_NODE:
        return False
    item = udb_meta.clean_meta(getattr(ent, 'meta', None)).get('typ')
    return item is not None and item[1] == 'M' and item[4] == udb_meta.value_crc(typ)


def onward_rx(conn, raw_data: bytes) -> bool:
    """ the onward connect detection of a link our operator (or a connect script) built: AX25Conn and, GCV-76,
        the L4 and local link sessions of a terminal channel (NetRomL4Session.onward_rx). True: the call changed """
    # Only on a connection WE built: a node reports the next hop with this line. On an incoming
    # connection the remote station writes it and would take over the call, the CLI rights, the
    # user DB entry and the SYS auto login of any other call (finding R17b).
    if conn.is_incoming_conn:
        return False
    if getattr(conn, 'pipe', None) is not None or conn.__dict__.get('app_bind') is not None:
        return False        # data of a pipe / an app is never the node's answer to our operator
    # the link's own line buffer (fwd_connect.rx_lines): a line split over frames is looked at once (R34), only
    # from a real line start, no monitor output or its payload (Security SOLL 2, 3)
    now = time.time()
    fwd = fwd_state(conn)
    changed = False
    pend = fwd.pend_check(raw_data)     # GCV-113: a prompt of the read window counts once its line ended
    if pend is not None and pend['back'] is not None:
        # GCV-103/114: the prompt of the hop confirmed a back / end line of the read window
        changed = _onward_line(conn, fwd, pend['back'], now)
    data = fwd.rx_lines(raw_data)
    for line in data:
        if changed:
            # one change per frame, as before: the rest is the new hop's text, it may confirm the route (7d)
            if fwd.route is None:
                break
            _route_decided(conn, fwd.route_line(line.decode('ASCII', 'ignore'), now))
            continue
        if _onward_line(conn, fwd, line, now):
            changed = True
    if not changed and fwd.rx_buf and fwd.answer_cand is not None and not fwd.rx_broken:
        # GCV-107: the prompt naming the call of a candidate answer confirms it
        text = fwd.frame_prompt()
        if text is not None and not is_side_stop(text):
            cand = fwd.answer_check(text, now, prompt=True)
            if cand is not None:
                changed = _onward_line(conn, fwd, cand, now)
                fwd.confirmed = None
    if changed or data or fwd.rx_buf:
        # CORE-FWDCONN-R83 7b/7d/7e: the frame end as a prompt (learnt, end of a read window, the route decided)
        _route_decided(conn, fwd.frame_end(norm_call(conn.to_call_str), now))
    return changed


def onward_tx(conn, data: bytes):
    """ a line of our operator to the node (AX25Conn, GCV-76 L4): it answers a prompt of the read window that
        confirmed a back / end line (GCV-114): that line is taken first, then our line counts (fwd_connect.note_tx:
        it may open a new expectation) """
    now = time.time()
    fwd = fwd_state(conn)
    cand = fwd.read_tail
    if cand is not None and cand['back'] is not None and len(fwd.rx_buf) == cand['n'] and \
            (b'\r' in data or b'\n' in data):
        fwd.read_tail = None
        fwd.read_until, fwd.read_back = 0.0, None
        _onward_line(conn, fwd, cand['back'], now)
    fwd.note_tx(data, now)


def _names_current(conn, call: str, alias: str) -> bool:
    """ GCV-109: a back line names the hop the link is on now (its call, SSID exact; or, with no call in the line,
        its alias) """
    if is_call(call):
        return norm_call(call) == norm_call(conn.to_call_str)
    own_alias = str(getattr(conn, '_to_call_alias', '') or '').upper()
    return bool(own_alias) and (call or '').upper() == own_alias and not alias


def _onward_line(conn, fwd, line: bytes, now: float) -> bool:
    """ one complete line of the remote side: True when it changed the link's call """
    if fwd.answer_cand is not None:
        # GCV-107: a line naming the call of a candidate answer confirms it: the answer is taken now
        text = line.decode('ASCII', 'ignore')
        cand = fwd.answer_check(text, now, reading=fwd.reading(now))
        taken = cand is not None and _onward_line(conn, fwd, cand, now)
        fwd.confirmed = None
        if taken:
            _route_decided(conn, fwd.route_line(text, now))
            return True
    if fwd.route is not None:
        # CORE-FWDCONN-R83 7d: the lines after a call change confirm its route (or not)
        _route_decided(conn, fwd.route_line(line.decode('ASCII', 'ignore'), now))
    uid = getattr(conn, 'uid', '')
    answer = parse_answer(line)
    bare = False
    reading = fwd.reading(now)
    end_call = None
    if answer is None:
        if fwd.expecting(now) is not None and is_end_answer(line):
            logger.debug(f"Conn {uid}: onward connect to {fwd.expect['target']} did not come off")
            fwd.expect = None
            return False
        found = parse_bare_connect(line) if fwd.expecting(now) is not None else None
        if found is None and fwd.expecting(now) is not None:
            answer = answer_after_progress(line)        # V-18: '... Link setup ...*** connected to X'
            if answer is not None and answer[0]:
                answer = None                           # only the answer to our C, no back line
        if found is not None:
            # 7a: a bare 'Connected to' only while our own connect waits (Linux NET/ROM, unknown nodes)
            answer, bare = (False, found[0], found[1]), True
        elif answer is None:
            end_call = parse_end_hop(line) if fwd.expecting(now) is None else None
            if end_call is None:
                if fwd.typed(now) and line.strip() and not is_progress_line(line):
                    fwd.typed_used()        # 6.: any other line of the node ends the short command's window
                return False
    tmp_line = line.decode('ASCII', 'ignore').strip()
    typed = False
    if end_call is not None or answer[0]:
        if reading:
            # 7b: the text of a mail or a list we read (until the next prompt), no node's line. GCV-103: it waits
            # for the prompt of the hop it goes to (frame_end, pend_check), else it stays text
            if end_call is not None:
                below = fwd.hops[-1] if fwd.hops and norm_call(end_call) == norm_call(conn.to_call_str) else None
            else:
                below = fwd.hop_below(answer[1], answer[2])
            if below is not None:
                fwd.read_back = (safe_text(tmp_line), norm_call(below[0]), bytes(line))
            logger.debug(f"Conn {uid}: '{safe_text(tmp_line)}' ignored, in the read window")
            return False
        if end_call is not None:
            # 7c: the current hop is gone, the node below speaks again
            hop = fwd.end_hop(end_call, conn.to_call_str)
            if hop is None:
                logger.debug(f"Conn {uid}: '{safe_text(tmp_line)}' ignored, {end_call} is not the current hop "
                             f"above a hop below")
                return False
        else:
            # KOORDINATION>AX25-46, PP AX25-50: any hop below, also without our leave command (the remote side
            # ended by itself)
            again, call, alias = answer
            hop = fwd.back_to(call, alias)
            if hop is None:
                if fwd.expect is not None and _names_current(conn, call, alias):
                    # GCV-109 (A2-I, Xnet): the node aborted our connect and says we are back at it - no hop to
                    # take off, but the expectation ends (M-12 without a hop)
                    logger.debug(f"Conn {uid}: onward connect to {fwd.expect['target']} ends, back at the node")
                    fwd.expect = None
                    return False
                logger.debug(f"Conn {uid}: '{tmp_line}' ignored, {call} was no hop below on this link")
                return False
        call, alias = hop[0], hop[1]   # MUSS AX25-36, PP AX25-50: the stored hop and its alias
        # SECURITY>CORE-35 SOLL: a hop entry without its state counts as unproven
        unproven = hop[2] is not False if len(hop) > 2 else True
        reconnect = True
        fwd.typed_used()                # CORE-35 KANN: the reconnect is the answer to the line before it
        if fwd.expect is not None:
            # M-12 (KOORDINATION 31.12.): the command went to the hop that is gone, its expectation ends
            logger.debug(f"Conn {uid}: onward connect to {fwd.expect['target']} ends with the way back")
            fwd.expect = None
    else:
        again, call, alias = answer
        expect = fwd.expecting(now)
        if expect is None:
            # fwd_connect 6.: after a line of ours without connect command ('m' of a node), only on a node
            # the sysop set, always unproven (Security SECURITY>CORE-32/33)
            weak = None if bare or (fwd.typed(now) and hop_is_node(conn)) else fwd.weak_word(now)
            confirmed = fwd.take_confirmed(call) if not bare else None
            if confirmed is None and weak is not None:
                # GCV-110: our line was one word (an alias command of the node, 'BOX' = 'C MD2BBS'): a known
                # assignment fits at once, an unknown one waits for the prompt of the call
                known = known_alias_call(conn, fwd, weak)
                if known != norm_call(call):
                    if known is None:
                        fwd.answer_wait(line, call, weak, conn.to_call_str, safe_text(tmp_line), now, weak=True)
                        logger.debug(f"Conn {uid}: '{safe_text(tmp_line)}' after '{weak}' waits for the prompt "
                                     f"of {call}")
                    fwd.typed_used()
                    return False
            elif confirmed is None and (bare or not fwd.typed(now) or not hop_is_node(conn)):
                logger.debug(f"Conn {uid}: '{safe_text(tmp_line)}' ignored, no connect command of ours "
                             f"before it")
                return False
            typed = True
            fwd.typed_used()
        elif not target_matches(expect['target'], call, alias, known_alias_call(conn, fwd, expect['target'])):
            if target_candidate(expect['target'], call, alias, known_alias_call(conn, fwd, expect['target'])):
                # GCV-107: an alias whose call we do not know: the next line or prompt must name the call
                fwd.answer_wait(line, call, expect['target'], conn.to_call_str, safe_text(tmp_line), now)
                logger.debug(f"Conn {uid}: '{safe_text(tmp_line)}' to {expect['target']} waits for a line or "
                             f"prompt of {call}")
                return False
            # never another destination than typed (Security SOLL S1): foreign text in the window
            logger.debug(f"Conn {uid}: '{tmp_line}' ignored, not the destination {expect['target']}")
            return False
        elif alias_hop_is_own(expect['target'], call):
            # BBS-243 a): an alias target resolved to one of our own calls - never our own next hop
            logger.info(f"Conn {uid}: '{safe_text(tmp_line)}' ignored, alias {expect['target']} names an own "
                        f"call")
            return False
        unproven = True if typed else answer_by_alias(expect['target'], call)    # GCV-73
        if not typed:
            fwd.learn_alias(conn.to_call_str, alias, call)      # GCV-107: 'Connected to TNN5:MD5TNN' on this node
        reconnect = False
        fwd.hops.append((norm_call(conn.to_call_str), str(getattr(conn, '_to_call_alias', '') or ''),
                         getattr(conn, 'call_by_alias', False) is True))
        if not typed:
            fwd.expect = None
        fwd.typed_used()
    _onward_change(conn, fwd, tmp_line, call, alias, unproven, reconnect, typed, now)
    return True


def renew_prp(conn, old_call: str) -> bool:
    """ R83-2 D1 (user 02.01.): the link went on from the node to its next hop - PRP now talks to that station.
        The PRP instance was built for the node (its call for the PRP password, the auto login right, the auth
        call and the admin client call): the login over 'Interlink > node > NET/ROM > station' looked up the node's
        password ('no PRP password for <node>') and never went out. A new instance for the new call, the old one
        closed as at the end of a link (its GUI jobs end: a new PRP instance number, prp_ui_port). AX.25, NET/ROM
        and local sessions alike (_new_prp); a link without real PRP (stand-ins, _DummyPRP) stays as it is """
    old = conn.__dict__.get('_prp_remote')
    new = getattr(conn, '_new_prp', None)
    call = str(getattr(conn, 'to_call_str', '') or '')
    if old is None or not callable(new) or not isinstance(getattr(old, 'to_call_str', None), str):
        return False
    if old.to_call_str == call:
        return False
    close = getattr(old, 'close', None)
    if callable(close):
        try:
            close()
        except Exception as ex:     # noqa: BLE001 - the new instance is built anyway
            logger.warning(f"Conn {getattr(conn, 'uid', '')}: closing the PRP of {safe_text(old_call)} failed: "
                           f"{ex!r}")
    conn._prp_remote = new()
    logger.info(f"Conn {getattr(conn, 'uid', '')}: PRP now for {safe_text(call)} (was {safe_text(old.to_call_str)})")
    return True


def _onward_change(conn, fwd, tmp_line: str, call: str, alias: str, unproven: bool, reconnect: bool, typed: bool,
                   now: float):
    uid = getattr(conn, 'uid', '')
    call = norm_call(call)                  # SOLL 4: 'MD6NOD-0' is MD6NOD (user DB, logbook)
    old_call = conn.to_call_str
    conn.to_call_str = call
    conn._to_call_alias = alias
    conn.call_by_alias = unproven       # before the user DB entry and the CLI (R43)
    conn.call_by_reconnect = reconnect
    conn.call_by_line = True
    if reconnect:
        # Security AX25-39 NIT: old and new call, so a wrong assignment can be followed in the log
        log_throttled(logger, logging.INFO, ('fwd_reconnect', uid),
                      f"Conn {uid}: {old_call} -> back to {call} on the node's 'reconnected to', unproven "
                      f"(no SYS auto login)")
    elif typed:
        logger.info(f"Conn {uid}: {safe_text(old_call)} -> {safe_text(call)} taken from the node's answer "
                    f"after a line of ours without connect command, unproven (CLI rights, user DB type, "
                    f"no SYS auto login)")
    elif unproven:
        logger.info(f"Conn {uid}: {call} taken from the node's answer to an alias, unproven for CLI rights "
                    f"and the user DB type")
    conn.tx_byte_count  = 0
    conn.rx_byte_count  = 0
    conn.rx_buf_rawData = bytearray()
    conn._set_user_db_ent()
    #conn._set_packet_param()
    renew_prp(conn, old_call)       # R83-2 D1: before the CLI, whose identity check starts the handshake
    conn._reinit_cli()
    # Security SOLL 2 (SECURITY>CORE-32): an unproven call is marked in the logbook
    book_line = f"{safe_text(tmp_line, 120)} (unbestätigt)"     # call_by_line: always (CORE>RECHTE-5)
    LOG_BOOK.info(fmt_logbook(int(conn.ch_index), conn.my_call_str, book_line, conn.uid, int(conn.port_id)))
    gui = conn._popt_handler.get_gui()
    if hasattr(gui, 'add_LivePath_plot') and hasattr(gui, 'on_channel_status_change'):
        # the reached call is spoken on the user channels 1-10 only, never on a service connection (forward
        # task, BBS forward ...: KOORDINATION>CORE-54, conn_sound_ok); wait=False: interrupts the connect
        # announcement instead of queueing behind it. As before only with a window (TODO)
        announce = getattr(getattr(conn._popt_handler, 'connection_manager', None), 'announce_call', None)
        if callable(announce):
            announce(conn, str(conn.to_call_str))
    # S1 U4 (CORE>AX25-35): live path and channel state as UI events, no call into the window
    # NETZ_LAGEBILD 4.1 (D3): the reached call as an onward hop, kind of 3.3, never proven
    from core.netgraph.live import learn_livepath, onward_kind
    kind = onward_kind(conn._popt_handler, old_call, conn.to_call_str, conn.port_id)
    # CORE-FWDCONN-R83 7d: the path at once, the edge only when the next prompt or C text confirms it
    hops = learn_livepath(conn._popt_handler, int(conn.ch_index), int(conn.port_id), str(conn.my_call_str),
                          [[str(conn.to_call_str), kind, False, str(alias or '')]], edges=False)
    _route_decided(conn, fwd.check_route(conn.to_call_str, old_call, kind, reconnect, now))
    events = getattr(conn._popt_handler, 'ui_events', None)
    if events is not None:
        events.publish('livepath', node=str(conn.to_call_str), ch_id=int(conn.ch_index),
                       port_id=int(conn.port_id), path=[], my_call=str(conn.my_call_str), hops=hops)
        events.publish('channel_changed', what='channel')


def _route_decided(conn, decided):
    """ CORE-FWDCONN-R83 7d: a confirmed onward connect learns its edge; a back / end learns none (the path went
        back); 'nicht eindeutig' is logged and counts as no route """
    if not decided:
        return
    check, result = decided
    uid = getattr(conn, 'uid', '')
    if result != 'confirmed':
        logger.info(f"Conn {uid}: route {safe_text(check.prev)} -> {safe_text(check.call)} not clear (nicht "
                    f"eindeutig): no prompt or text of {safe_text(check.call)} after the change, not counted")
        return
    if check.back:
        return
    from core.netgraph.live import learn_onward_edge
    learn_onward_edge(conn._popt_handler, int(conn.port_id), check.prev, check.call, check.kind)



def _hold_while_setup(conn, data, gui_echo, file_trans, use_prp, from_cli) -> bool:
    """ GCV-53: text given while our connect is set up (state 2, SABM out, no UA yet) waits here and goes after
        the UA, in its order, with its QSO echo only then (behind '*** Connected to'): before, S2's accept
        emptied the send buffer - the text never went out, but the QSO showed it as sent. No link (DM, T1/N2,
        end): it is dropped, never shown as sent. Not during our own link reset (FRMR): its data stays as it is.
        A function (as fwd_state): test stand-ins call send_data unbound """
    state = conn.__dict__.get('_l3_state_exec')
    if file_trans or getattr(state, 'stat_index', 0) != 2 or conn.__dict__.get('_own_link_reset'):
        return False
    conn.__dict__.setdefault('_setup_held', []).append((bytes(data), gui_echo, use_prp, from_cli))
    return True


def _drop_setup_held(conn):
    held, conn.__dict__['_setup_held'] = conn.__dict__.get('_setup_held') or [], []
    if held:
        logger.info(f"Conn {conn.__dict__.get('uid', '?')}: no link - {sum(len(x[0]) for x in held)} bytes given "
                    f"during the connect not sent")


def _takes_digi(link_conn) -> bool:
    """ the linked connection sits on a real AX.25 port that can join a digi (not an L4 session's _DummyPort) """
    return callable(getattr(getattr(link_conn, 'own_port', None), 'accept_digi_conn', None))


def prp_may_run(conn) -> bool:
    """ B1 (DEV-PRP): PRP runs only on a connection that serves our CLI - not on a link (digi, node), a file
    transfer, a BBS forward, a pipe, an app binding or a node interlink: the states in which _app_cron does not run
    the CLI and so the PRP tasker stands. NET/ROM L4 gates the same way (_has_prp). Any object (tests, holders) """
    def has(name):
        return getattr(conn, name, None) is not None
    if getattr(conn, 'is_link', False) or has('LINK_Connection') or has('l3_link'):
        return False
    if has('ft_obj') or has('bbs_connection') or has('pipe') or has('app_bind'):
        return False
    return getattr(conn, 'cli_type', '') != CLI_TYP_TASK_FWD


class AX25Conn:
    app_bind = None     # app binding (TNC2 emulator); class default for subclasses without __init__
    comp = None         # ConnComp (online compression); class default for subclasses without __init__
    rx_frame_count = 0  # every frame of the peer (I, S, U), the link is alive (FT Tc); class default as above
    modulo = 8      # 8 or 128 (EAX.25, set when SABME/UA establish the link); class default for light subclasses
    _eax_sent = False       # last connect request was SABME (P3c/P3d)
    # TX confirmation (R41, doc/protokolle/TX_BESTAETIGUNG.md section 5): class defaults for subclasses without __init__
    _t1_anchor = None       # the queued frame (I, or command with P) that started T1 last; its confirmation moves T1
    SEND_FROM_CLI = True    # send_data takes from_cli (L4 sessions, Telnet, local links do not: check this first)
    _t1_dur = 0.0           # duration of T1 set by set_T1, s (incl. retry growth, without the EAX block)
    _t1_jit = 1.0           # factor 1 + the random part of the last set_T1 (AX-HT1), also for T1 from the TX end
    _srtt_end = None        # smoothed answer time measured from the end of our transmission, s (None: no sample yet)
    _t1_hold_since = None   # rule 6: time of the first hold of this T1 start (None: not held)
    _t1_hold_last = None    # rule 6: time of the last hold of this T1 start
    _hold_total_s = 0.0     # rule 6: time held since the peer was heard last (TX_HOLD_TOTAL_S)
    _hold_rx_mark = -1      # rx_frame_count when _hold_total_s started; another value = progress, a new budget
    _dcd_hold_since = None  # rule 7: time of the first carrier hold of this T1 start
    _dcd_total_s = 0.0      # rule 7: time held for a carrier since the peer was heard last (DCD_HOLD_TOTAL_S)
    _dcd_total_told = False
    _hold_total_told = False    # the INFO line about TX_HOLD_TOTAL_S was written (once until progress)
    # PRIO 65 D3b station debug (DEV-Logs core/diag/station_debug.py): None = off. On, it is an object with
    # event(name, **values) that only queues (L2 thread, never raises, never logs itself). Each hook below is one
    # 'if self.diag is not None' and reads values only: with it off the frames stay bit for bit as before.
    diag = None
    _own_link_reset = False     # S2 after our SABM(E) on FRMR: UA goes back to the session (link_reset_own)
    _digi_rx = False            # caller's link of a digi, not yet joined (ax25Digi, accept_digi_rx)
    _eax_tries = 0          # SABME sent on this connection
    _eax_fallen = False     # eax_mode 'try' fell back to SABM
    eax_request = False     # onward link of a digi whose caller used SABME (P3f): 'accept' calls like 'try'

    def __init__(self, ax25_frame, port, rx=True, stat_cfg_fallback: str = '', stat_cfg_alias_of: str = '',
                 digi_rx: bool = False):
        """ AX25 L3 Connection
        digi_rx: the caller's link of a digi (ax25Digi): its SABM is answered here, but it gets its channel and
        is announced (logbook, history, sound) only when the digi joins it (add_rx_conn_cron)
        stat_cfg_fallback: station whose config is used when the own call has none
        (outgoing connection of a remote user, e.g. 'C' in the node CLI or a NET/ROM downlink)
        stat_cfg_alias_of: own call is the routing alias of this station (incoming connect
        to the node alias, TNN istome()): its config and CLI are used as our own """
        auto_login_gate.mark_built(self)    # built for a GUI client below admin: both marks (SECURITY>CORE-85)
        self._stat_cfg_fallback = str(stat_cfg_fallback or '')
        self._stat_cfg_alias_of = str(stat_cfg_alias_of or '')
        self._stat_cfg_borrowed = False   # True: config of the fallback station is used
        """ Global Stuff """
        self.own_port           = port
        self._popt_handler      = port.popt_handler
        self._userDB            = self._popt_handler.userDB
        """ Port Config Parameter """
        self.port_id: int       = self.own_port.port_id
        self._port_cfg :dict    = POPT_CFG.get_port_CFG_fm_id(self.port_id)

        self.port_name: str     = self._port_cfg.get('parm_PortName', '')
        self.parm_PacLen        = self._port_cfg.get('parm_PacLen', 160)  # Max Pac len
        self.parm_MaxFrame      = self._port_cfg.get('parm_MaxFrame', 3)  # Max (I) Frames
        self.parm_MaxFrameAuto  = self._port_cfg.get('parm_MaxFrameAuto', True)  # Max (I) Frames
        self._parm_TXD          = self._port_cfg.get('parm_TXD', 400)  # TX Delay for RTT Calculation !! Need to be high on AXIP for T1 calculation
        #self._parm_Kiss_TXD     = 0
        #self._parm_Kiss_Tail    = 0
        #if self.own_port.tnc_protocol.is_enabled:
        # not at module level: ax25.ax25_ports/__init__ loads ax25Port -> ax25Connection (import cycle when
        # ax25Connection is imported first, e.g. funk_sim); test_r41_kiss_defaults_channel checks it
        from ax25.ax25_ports.port_limits import KISS_DEFAULTS
        self._parm_Kiss_TXD     = self._port_cfg.get('parm_kiss_TXD', KISS_DEFAULTS['parm_kiss_TXD'])
        self._parm_Kiss_Tail    = self._port_cfg.get('parm_kiss_Tail', KISS_DEFAULTS['parm_kiss_Tail'])
        self._parm_T2           = int(self._port_cfg.get('parm_T2', 2888))  # T2 (Response Delay Timer) Default: 2888 / (parm_baud / 100)
        self._parm_T3           = self._port_cfg.get('parm_T3', 180)  # T3 (Inactive Link Timer)
        self._parm_T1_min       = t1_min_s(self._port_cfg)     # s, lower limit of T1 (R41)
        self._parm_T1_max       = t1_max_s(self._port_cfg)     # s, upper limit of the grown T1 (R42 c2)
        self._parm_T1_jitter    = t1_jitter(self._port_cfg)    # fraction, random addition to T1 (AX-HT1, R42)
        self._parm_T1_hold_total = t1_hold_total_s(self._port_cfg)  # s, total T1 hold per link (rule 6, R42; 0 = off)
        self.parm_N2            = self._port_cfg.get('parm_N2', 20)  # Max Try   Default 20
        self._parm_baud         = self._port_cfg.get('parm_baud', 1200)  # Baud for calculating Timer
        """ Config new Connection Address """
        #####################################
        ax25_conf = ax25_frame.get_frame_conf()
        self._init_address(ax25_conf, rx)
        """ GUI Stuff """
        self.ch_index: int = 0
        self._my_locator   = POPT_CFG.get_guiCFG_locator()
        """ Station CFG Parameter """
        self._stat_cfg      = {}
        self._my_call_alias = ''
        self._to_call_alias = ''
        # the remote call was taken from a node's answer to an alias we typed (fwd_connect): unproven for CLI rights
        # and the user DB type (Security NIT to 7dd85bd2, R43, evaluated by the CLI)
        self.call_by_alias = False
        # ... went back to an earlier hop on a node's 'reconnected to' line (fwd_connect): unproven too, never SYS
        # auto login (Security MUSS AX25-36); call_unproven is either
        self.call_by_reconnect = False
        # ... any call change by a node's line (fwd_connect): never the SYS auto login (KOORDINATION>AX25-44)
        self.call_by_line = False
        """ IO Buffer AX25 Packet Handling """
        self.tx_buf_ctl   = []     # Buffer for CTL (S) Frame to send on next Cycle
        self.tx_buf_2send = []     # Buffer for Sending. Will be processed in ax25PortHandler
        self.tx_buf_unACK = {}     # Buffer for UNACK I-Frames
        self.rx_buf_last_data = bytearray()     # Buffers for last Frame
        """ TX Buffer for PRP """
        """ IO Buffer For GUI / CLI """
        self.tx_buf_rawData:ByteArrayBuffer = ByteArrayBuffer()     # Buffer for TX RAW Data that is not packed yet into a Frame

        # L3 (NET/ROM, INP, FlexNet) interlink: frames (pid, payload) queued by the routing worker.
        # deque append/popleft are atomic, the port thread is the only consumer.
        self._tx_buf_l3: deque = deque()
        self._l3_pid8          = Pid8Reassembler()   # PID 0x08 segments of the interlink (TNN pid8frag)
        self._rx_pid           = 0xF0
        self.l3_link           = None   # Routing link handler if this connection is a node interlink
        self.l2_end_reason     = ''     # '' / 'busy' (DM on SABM) / 'failed' (N2 on SABM)
        self.l2_end_cause      = ''     # NETROM-105: why the link ended, text for the routing log
        self.l3_disco_why      = ''     # NETROM-105: why the routing ended it (set before conn_disco)
        # online compression SP //COMP / TOP #HUF# (ax25/ax25_comp, doc/protokolle/comp.md)
        self.comp              = self._new_comp()
        self._is_tx_buffer     = lambda : (self.comp.tx_waiting() or bool(self._tx_buf_l3) or
                                           (not self.comp.holding() and
                                            ((self._prp_remote.is_tx_buffer() and self.prp_active()) or
                                             not self.tx_buf_rawData.is_empty)))
        # RX
        self.rx_buf_rawData    = bytearray()  # Buffer RX QSO for AutoConnTask
        self.rx_tx_buf_guiData = ListBuffer() # Buffer for GUI QSO Window ('TX', data), ('RX', data)
        """ DIGI / Link to other Connection for Auto processing """
        self.LINK_Connection    = None
        self.LINK_rx_buff       = ByteArrayBuffer()
        self.is_link            = False
        self.is_link_remote     = False
        self.digi_call          = ''
        self.is_digi            = False
        """ Port Variablen"""
        # TODO Private / Clean Up / OPT
        self.modulo = 8    # sequence numbers modulo 8 or 128 (EAX.25); seq_inc()/seq_dist(), never a plain % 8
        self.vs  = 0   # Sendefolgenummer     / N(S) = V(R)  TX
        self.vr  = 0   # Empfangsfolgezählers / N(S) = V(R)  TX
        self._nr = -1  # Empfangsfolge Gegenstation / ACK
        self._ns = -1  # Sendefolge Gegenstation / ACK
        self._frame_payload = bytearray()  # Payload of received Frame
        self.t1  = 0   # ACK
        self.t2  = 0   # Respond Delay
        self.t3  = 0   # Connection Hold
        self.n2  = 0   # Fail Counter / No Response Counter
        self._await_disco = False
        self._disco_deadline = 0.0   # conn_disco: DISC at this time, even with data left (DISCO_FLUSH_S w/o progress)
        self._disco_low = None       # conn_disco: fewest bytes still to send so far (progress = a new minimum)
        self.diag = None            # D3b station debug, set by DEV-Logs' switch (class comment)
        self.cleanup_force = False   # hard disconnect (shutdown, PRIO 34): leave without waiting for the GUI
        """ S-Packet / CTL Vars"""
        self.REJ_is_set: bool = False
        self.is_RNR: bool     = False   # own busy: at least one busy reason is set (busy_reasons, R43)
        self._busy_reasons    = set()
        """ Max Frame Auto """
        self._MaxFrameCFG       = 0
        self._autoMaxFrameScore = 0
        self._is_resented       = False
        """ Timer Calculation & other Data for Statistics """
        self.IRTT = 0
        self.calc_irtt()
        self.RTT_Timer = RTT(self)
        self.tx_byte_count = 0
        self.rx_byte_count = 0
        self.tx_pack_count = 0
        self.rx_pack_count = 0
        self.rx_frame_count = 0
        """ Connection Start Time """
        self.time_start = datetime.now()
        """ File Transfer Stuff """
        self.ft_queue = []
        self.ft_obj   = None
        self.ft_discard = None      # block rests of an aborted DIDADIT reception (FT-QSO1, ft_discard_rx)
        """ App binding (TNC2 emulator, DEV-TNC): on_rx(conn, data), on_event(conn, kind, info) """
        self.app_bind = None
        """ BBS Control """
        self.bbs_connection = None
        """ Link Holder / Not related to Link Connection Stuff """
        self.link_holder_on: bool      = False
        self.link_holder_interval: int = 30  # Minutes
        self.link_holder_timer         = time.time()
        self.link_holder_text: str     = '\r'
        """ User DB Entry """
        self.user_db_ent    = self._get_user_db_ent()
        self.last_connect   = None
        if hasattr(self.user_db_ent, 'last_conn'):
            self.last_connect = self.user_db_ent.last_conn

        self.set_distance()
        self.set_station_cfg()  # Station Individual Parameter
        """ CLI CFG """
        self.cli_remote     = True
        self.noty_bell      = False
        self.cli = NoneCLI(self)
        self.cli_type = ''
        """ Pipe CFG """""" PoPT Remote Protocol (PRP) """
        self._prp_remote = self._new_prp()
        #self._prp_remote        = init_prpAX25L3(self._popt_handler, self)
        """"""
        pipe_cfg = POPT_CFG.get_conn_pipe_CFG(call=str(self.my_call_str),
                                              port_id=getattr(self.own_port, 'port_id', -1))
        if not all((pipe_cfg,
                   pipe_cfg.get('pipe_parm_Proto', False))):
            """ Init CLI """
            self._init_cli()
            if self.cli_type == CLI_TYP_PIPE:
                # E13.90 (pipe.md 3.1): a station for a pipe without a connected pipe on this port - the link is
                # disconnected, not left open to swallow the data
                logger.warning(f"Conn {self.uid}: station {self.my_call_str} is a pipe station, but no connected "
                               f"pipe for port {getattr(self.own_port, 'port_id', '?')} - disconnected")
                self._await_disco = True
            if hasattr(self.user_db_ent, 'sys_pw_autologin'):
                if not self.user_db_ent.sys_pw_autologin and not rx:
                    self.cli.change_cli_state(state=1)
                elif self.user_db_ent.sys_pw_autologin and not rx:
                    self.cli.change_cli_state(state=6)
            else:
                if not rx:
                    self.cli.change_cli_state(state=1)
        else:
            """ Init Pipe """
            if not self.set_pipe(pipe_cfg):
                self._await_disco = True
        """ Routing: incoming node interlink ? (before CLI/C-Text is triggered) """
        if rx:
            self._claim_l3_link()
        """ Init State Tab """
        self._digi_rx = bool(digi_rx)
        if rx:
            self.set_T1()
            self.set_T3()
            self._l3_state_exec = S1Frei(self)
            self.handle_rx(ax25_frame)
        else:
            # self.t2 = time.time() + 5
            self._l3_state_exec = S2Aufbau(self)
            # self.cli.change_cli_state(state=1)

    ########################
    # AX25 L3 State CTL
    def change_l3_state(self, state_id: int):
        old = getattr(getattr(self, '_l3_state_exec', None), 'stat_index', 0)
        self._l3_state_exec = AX25L3_STATE_TAB[state_id][0](self)
        new = self._l3_state_exec.stat_index
        if self.diag is not None:
            self.diag.event('state', old=old, new=new, state_name=type(self._l3_state_exec).__name__,
                            reason=str(getattr(self, 'l2_end_reason', '') or ''))
        # kept with or without an app binding: an app bound to a link that is already up gets no
        # 'connected' from a later state change (review R20a)
        if new < 2 <= old and (self.__dict__.get('_busy_reasons') or getattr(self, 'is_RNR', False)):
            self.clear_busy()               # R52-RNR-4: given up in state 2 (own reset unanswered, N2) - all go
        elif old >= 5 > new and (self.__dict__.get('_busy_reasons') or getattr(self, 'is_RNR', False)):
            if new == 2 and self.__dict__.get('_own_link_reset'):
                # our link reset (FRMR, N2 polls without final): the session goes on after the UA, as a reset by
                # the peer (spec 3.5): only 'courtesy' goes; pipe and file transfer keep their own busy flag
                # and would never ask again (S2 _rx_UA: back to 8 while is_RNR)
                self._courtesy_end(send=False)
            else:
                self.clear_busy()           # R52 decision 2: DISC, DM, N2 failure - all busy reasons go
        first_up = new >= 5 and not getattr(self, '_l2_was_up', False)
        if new >= 5:
            if old < 5:
                self._nr_bad = None         # link up (again): no N(R) error count from before (KANN 3)
            self._l2_was_up = True
            if self.__dict__.get('_n2_after_setup') is not None:     # B1: the port's N2 once the link is up
                self.parm_N2, self._n2_after_setup = self._n2_after_setup, None
        if getattr(self, 'app_bind', None) is not None:
            self._emit_state_event(old, new, first_up)

    ########################
    # Link events for an app binding (TNC2 emulator, DEV-TNC: B-0188/B-0191, TNC>AX25-1)
    def _emit_event(self, kind: str, info: dict):
        """ Link event to the bound app: app_bind.on_event(conn, kind, info). Without a binding nothing
        happens. Never raises (L2 thread of the port).
        kind / info:
          'connected'     {'dir': 'fm' (incoming) | 'to' (outgoing)}
          'disconnected'  {'dir': 'fm' (remote or link ended it) | 'to' (we sent DISC),
                           'reason': '' | 'busy' (DM on our SABM) | 'failed' (N2 on our SABM)}
          'reset'         {'dir': 'fm' (SABM from the remote while connected) | 'to' (our SABM, N2)}
          'frmr'          {'dir': 'fm', 'frmr': bytes (I-field: 3 bytes on modulo 8, 5 on modulo 128),
                           'frmr_text': describe_frmr() line (only for a decodable field)}  """
        binder = getattr(self, 'app_bind', None)
        if binder is None:
            return
        try:
            binder.on_event(self, kind, dict(info))
        except Exception as ex:
            logger.error(f"Conn {getattr(self, 'uid', '?')}: app binding event {kind} failed: {ex!r}")

    def _emit_state_event(self, old: int, new: int, first_up: bool):
        """ Events from a state change: 'connected' once, when the link is up for the first time (an app
        bound later does not get it), 'reset' on our SABM from a connected state (-> 2), 'disconnected' once
        when the link ends (-> 1/0 from a state >= 2). """
        if first_up:
            self._emit_event('connected', {'dir': 'fm' if self.is_incoming_conn else 'to'})
        elif new == 2 and old >= 5:
            self._emit_event('reset', {'dir': 'to'})
        elif new <= 1 < old and not getattr(self, '_app_ev_ended', False):
            self._app_ev_ended = True
            self._emit_event('disconnected', {'dir': 'to' if old == 4 else 'fm',
                                              'reason': str(getattr(self, 'l2_end_reason', '') or '')})

    @property
    def pipe(self):
        """ the pipe of this connection for its readers (connection manager, routing, GUI): the pipe endpoint
            bound as app binding (S6), else None. The old AX25Pipe is gone (R40 MUSS-3). """
        bind = self.__dict__.get('app_bind')
        return bind if isinstance(bind, ConnPipeEndpoint) else None

    @property
    def l3_state_id(self):
        return self._l3_state_exec.stat_index

    ########################
    # INIT
    def set_station_cfg(self):
        stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self.my_call_str)
        if not stat_cfg:
            stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self.my_call)
            if not stat_cfg and self._stat_cfg_fallback:
                stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self._stat_cfg_fallback)
                if not stat_cfg:
                    stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self._stat_cfg_fallback.split('-')[0])
                self._stat_cfg_borrowed = bool(stat_cfg)
            if not stat_cfg and self._stat_cfg_alias_of:
                stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self._stat_cfg_alias_of)
                if not stat_cfg:
                    stat_cfg = POPT_CFG.get_stat_CFG_fm_call(self._stat_cfg_alias_of.split('-')[0])
            if not stat_cfg and self._stat_cfg_fallback:
                stat_cfg = _minimal_digi_stat_cfg(self._stat_cfg_fallback)
                self._stat_cfg_borrowed = self._stat_cfg_borrowed or bool(stat_cfg)
            if not stat_cfg:
                logger.error(f"No Station Config for {self.my_call_str}")
                raise ConnectionError

        self._stat_cfg = stat_cfg
        self._set_packet_param()

        return True

    def _get_user_db_ent(self):
        return station_user_db_ent(self)

    def _set_user_db_ent(self):
        self.user_db_ent = station_user_db_ent(self)
        if self.user_db_ent is None:
            return
        self.user_db_ent.Connects += 1
        self.last_connect = self.user_db_ent.last_conn
        self.user_db_ent.last_conn = conv_time_DE_str()

        self.set_distance()
        # TODO disable CLI for node ect.
        """
        if self.user_db_ent.TYP in NO_REMOTE_STATION_TYPE:
            self.cli_remote = False
        else:
            self.cli_remote = True
        """

    def set_distance(self):
        if self.user_db_ent:
            if self._my_locator and self.user_db_ent.LOC:
                self.user_db_ent.Distance = locator_distance(self._my_locator, self.user_db_ent.LOC)

    def _set_packet_param(self):
        if self._stat_cfg.get('stat_parm_PacLen', 0):
            self.parm_PacLen = int(self._stat_cfg.get('stat_parm_PacLen', 0))
        else:
            self.parm_PacLen = int(self._port_cfg.get('parm_PacLen', 160))

        if self._stat_cfg.get('stat_parm_MaxFrame', 0):
            self.parm_MaxFrame = int(self._stat_cfg.get('stat_parm_MaxFrame', 0))
        else:
            self.parm_MaxFrame = int(self._port_cfg.get('parm_MaxFrame', 3))

        # self.user_db_ent = USER_DB.get_entry(self.to_call_str)

        if self.user_db_ent:
            if int(self.user_db_ent.pac_len):
                self.parm_PacLen = int(self.user_db_ent.pac_len)
            if int(self.user_db_ent.max_pac):
                self.parm_MaxFrame = int(self.user_db_ent.max_pac)
        self._paclen_auto_apply()
        self._dx_apply()

    # C4 (user 29.12., KOORDINATION>CORE-237, AX25>CORE-34): the learnt PacLen of the peer
    PACLEN_AUTO_REPEATS = 2         # repeats of a frame above the own PacLen, then back to it for this link

    def _paclen_auto_apply(self):
        """ A new direct link raises PacLen to the peer's learnt paclen_min (store cache, no DB here: R52) -
            only raising, at most the port's paclen_auto_max; never with a fixed station or user DB PacLen, a DX mode
            on the port, or the switch off. Before _dx_apply (the DX cap and XID, later, still win) and before
            calc_irtt (T1 follows the frame size). Never raises into the link start. """
        self.__dict__['_paclen_own'] = None
        try:
            if self.via_calls or not peer_params.paclen_auto_on():
                return
            if int(self._stat_cfg.get('stat_parm_PacLen', 0) or 0):
                return
            if self.user_db_ent and int(getattr(self.user_db_ent, 'pac_len', 0) or 0):
                return
            if self._dx_overlay() is not None:
                return
            get_store = getattr(self._popt_handler, 'get_peer_params', None)
            store = get_store() if callable(get_store) else None
            learnt = store.paclen_learned(self.to_call_str, self.port_id) if store is not None else None
            if not learnt:
                return
            from ax25.ax25_ports.port_limits import paclen_auto_max
            own = int(self.parm_PacLen)
            new = min(int(learnt), paclen_auto_max(self._port_cfg))
            if new <= own:
                return
            self.parm_PacLen = new
            self.__dict__['_paclen_own'] = own
            self.__dict__['_paclen_repeats'] = 0
            self.calc_irtt()                    # T1 for the larger frames (AX25>CORE-34 point 3)
            log_throttled(logger, logging.INFO, ('paclen_auto', self.to_call_str, self.port_id),
                          f"Conn {getattr(self, 'uid', '?')}: PacLen {own} -> {new} (learnt from "
                          f"{self.to_call_str})")
        except Exception as ex:     # noqa: BLE001 - the link starts with its own PacLen
            logger.debug(f"Conn {getattr(self, 'uid', '?')}: learnt PacLen not used: {ex!r}")

    def _paclen_auto_repeat(self, frames):
        """ C4 (AX25>CORE-34 point 1): after PACLEN_AUTO_REPEATS repeats of frames larger than the own PacLen this
            link goes back to it - a raised link must not hang on a bad HF/1200 Bd path """
        own = self.__dict__.get('_paclen_own')
        if not own:
            return
        big = sum(1 for pac in frames if len(getattr(pac, 'payload', b'') or b'') > own)
        if not big:
            return
        self.__dict__['_paclen_repeats'] = self.__dict__.get('_paclen_repeats', 0) + big
        if self.__dict__['_paclen_repeats'] < self.PACLEN_AUTO_REPEATS:
            return
        logger.info(f"Conn {getattr(self, 'uid', '?')}: PacLen {self.parm_PacLen} -> {own} (repeats)")
        self.parm_PacLen = own
        self.__dict__['_paclen_own'] = None
        self.calc_irtt()

    ###################################################################
    # DX mode (PRIO 53 E8, planung/AUTOMATION/SKIZZE_DXMODUS.md §10): PacLen/MaxFrame overlay of the port
    def _dx_overlay(self):
        """ the port's DX overlay {'paclen', 'maxframe', 'eax_maxframe'} (each optional) or None: DX mode off, no
            core, a pipe or an app binding (TNC2 emulator: set there on purpose, X11). Never raises """
        if getattr(self, 'pipe', None) is not None or getattr(self, 'app_bind', None) is not None:
            return None
        get_dx = getattr(getattr(self, '_popt_handler', None), 'get_dx_mode', None)
        if get_dx is None:
            return None
        try:
            dx = get_dx()
            overlay = dx.overlay(self.port_id) if dx is not None else None
        except Exception as ex:
            logger.debug(f"Conn {getattr(self, 'uid', '?')}: DX overlay not read: {ex!r}")
            return None
        # a read-only Mapping (MappingProxyType from core/dx_mode.py), not necessarily a dict
        return overlay if isinstance(overlay, Mapping) and overlay else None

    @staticmethod
    def _dx_cap(value: int, cap) -> int:
        """ the minimum of value and cap, at least 1; no or a bad cap: value """
        try:
            cap = int(cap)
        except (TypeError, ValueError):
            return value
        if cap <= 0:
            return value
        return max(1, min(int(value), cap))

    def _dx_apply(self):
        """ end of _set_packet_param (a new link; links already up keep their values, X6): the DX overlay can
            only lower PacLen/MaxFrame (the minimum: never raises a smaller own value). Auto MaxFrame and XID work
            below it. The values before stay in _dx_base: a pipe or app binding set later takes them back """
        self._dx_base = None
        self._dx_eax_cap = None
        overlay = self._dx_overlay()
        if not overlay:
            return
        self._dx_eax_cap = overlay.get('eax_maxframe')     # for _eax_maxframe at SABME/UA of this link
        base = (int(self.parm_PacLen), int(self.parm_MaxFrame))
        paclen = self._dx_cap(base[0], overlay.get('paclen'))
        maxframe = self._dx_cap(base[1], overlay.get('maxframe'))
        if (paclen, maxframe) == base:
            return
        self._dx_base = base
        self.parm_PacLen, self.parm_MaxFrame = paclen, maxframe
        logger.info(f"Conn {getattr(self, 'uid', '?')}: DX mode, PacLen {base[0]} -> {paclen}, "
                    f"MaxFrame {base[1]} -> {maxframe}")

    def _dx_undo(self):
        """ a pipe or app binding comes: its link is not capped (X11), the values before the overlay again """
        self._dx_eax_cap = None
        base = self.__dict__.pop('_dx_base', None)
        if base:
            self.parm_PacLen, self.parm_MaxFrame = base

    ###################################################################
    # Converse Interconnect
    def enter_converse_cli(self, channel=None):
        """ channel: join this converse channel instead of 0 (CONV <channel>, DEV-CLI) """
        cli = ConverseCLI(self, channel=channel)
        # A refused login (call already in the converse) has switched back to the previous CLI
        if not cli.has_left():
            self.cli = cli
        #self.cli_type = str(self.cli.cli_name)

    # ========= TX
    def send_data(self,
                  data: bytes,
                  gui_echo=True,
                  file_trans=False,
                  use_prp=False,
                  from_cli=False
                  ):
        """
        Normale Daten von CLI oder GUI(QSO)
        :param data:        bytes = Daten
        :param gui_echo:    bool = TX-Echo an GUI zurück
        :param file_trans:  bool = Ist Filetransfer (Daten sind für Dateiübertragung)
        :param use_prp:     bool = PRP nutzen, wenn es Sinn macht (Daten komprimiert werden können)
        :param from_cli:    bool = text of our CLI (its answers, ECHO of the remote side's line): never a connect
                            command of ours for the onward connect detection (Security AX25-36, DEV-CLI CLI>AX25-8)
        :return: bool
        """
        if self._await_disco:
            return False
        if self.ft_obj is not None and not file_trans:
            # #BIN# sender: operator text goes as 'SP\-' chat frames between the file data (ax25_ft)
            return bool(data) and isinstance(data, (bytes, bytearray)) and self.ft_obj.send_chat(data)
        if not data:
            return False
        if not isinstance(data, (bytes, bytearray)):
            logger.error(f"Incorrect Datatype: data({type(data)}) should be bytes or bytearray")
            return False
        if _hold_while_setup(self, data, gui_echo, file_trans, use_prp, from_cli):
            return True
        if not file_trans:
            # R82 (cli_station_ident_login.md 2.5): no ESC sequences to a peer that shows no ANSI
            data = conn_text_out(self, data)
            if not data:
                return True                             # only a sequence (or its held start): nothing to send
        self._link_holder_reset()
        if not file_trans and not self.is_incoming_conn:
            if from_cli or self.__dict__.get('app_bind') is not None:
                # our CLI's text, or data of an app binding (pipe backend, TNC emulator): no command, and its line
                # is none either (fwd_connect 6.: a pipe line never opens the short command window)
                fwd_state(self).note_tx_gap()
            else:
                onward_tx(self, data)       # a connect command to the node (fwd_connect)
        # Send via PRP CLI-ESC (not while the connection serves a link, a transfer, a forward or a pipe: B1)
        if use_prp and self.prp_active():
            # Version Check & CLI-ESC enabled & is sendet compressed?
            if self._prp_remote.prp_tx_esc_cli(data):
                if gui_echo:
                    no_eol = False if not data.endswith(b'\n') and not data.endswith(b'\r') else True
                    # PRP Status Msg an QSO Fenster senden
                    self.send_gui_QSO_PRPstatus(
                        data=self._prp_remote.get_cli_esc_sender_status(),
                        tx=True,
                        no_eol=no_eol)
                    # TX Echo senden
                    self._send_gui_QSO_tx(data)

                return True

        self.tx_buf_rawData.buffer_write(data)
        # TX Echo senden
        if gui_echo:
            self._send_gui_QSO_tx(data)
        return True


    def _get_payload_fm_tx_buffer(self):
        """ PRP-Prio > normale CLI (Raw-TX-Buffer) > PRP-Stream, siehe prp/prp_tx_buffer.py;
            COMP: control lines first, packed when compression is on (ax25_comp.conn_comp) """
        def read_plain(n: int):
            if not self.prp_active():
                # B1: no PRP bytes into a link, a file transfer, a forward or a pipe - what PRP queued waits
                return self.tx_buf_rawData.buffer_read(int(n))
            return self._prp_remote.prp_tx_buffer.get_payload_fm_tx_buffer(int(n), raw_buf=self.tx_buf_rawData)
        if self.comp is None:
            return read_plain(int(self.parm_PacLen))
        return self.comp.payload(int(self.parm_PacLen), read_plain)

    def _comp_rx(self, data, requests: bool = True) -> bytearray:
        """ COMP unpack; an error in the decoder (Security review COMP B6) leaves the data as it came and is logged
            throttled: one broken frame of the peer does not end the receive path of the link. requests False
            (GCV-61): no //COMP / #HUF# request of the peer is read, unpacking and switching off still act """
        try:
            if requests:
                return bytearray(self.comp.rx(data))        # as before (stand-ins with rx(data) keep working)
            return bytearray(self.comp.rx(data, requests=False))
        except Exception as ex:
            log_throttled(logger, logging.WARNING, ('comp_rx', getattr(self, 'uid', '')),
                          f"Conn {getattr(self, 'uid', '')}: COMP unpacking failed, data passed on as received: {ex!r}")
            return bytearray(data)

    def _comp_end_for_link(self):
        """ Security review COMP B4: a link passes text unchanged in both ways (the RX path skips COMP); compression
            that is on with this station ends with its off line before the link starts, or only TX would stay packed """
        comp = getattr(self, 'comp', None)
        if comp is None or comp.active() is None:
            return
        try:
            comp.stop()
        except Exception as ex:
            logger.warning(f"Conn {getattr(self, 'uid', '')}: COMP off before the link failed: {ex!r}")

    def _new_comp(self) -> ConnComp:
        """ COMP of this connection; outgoing: when we called, the peer's SID counts only before our first text
            (comp.md 7, Security SOLL S1) """
        return ConnComp(peer_allowed=self._comp_peer_allowed, notice=self._comp_notice,
                        family_default=comp_default_family(), busy=self._comp_busy,
                        outgoing=lambda: not self.is_incoming_conn)

    def _comp_peer_allowed(self) -> bool:
        """ COMP: may the peer switch compression on (global ft_cfg, per station UserDB comp_peer) """
        return station_allows(getattr(self, 'user_db_ent', None))

    def _comp_busy(self) -> bool:
        """ COMP: a pipe, a BBS forward or a file transfer runs: no peer request is read from its data """
        return (getattr(self, 'pipe', None) is not None or getattr(self, 'bbs_connection', None) is not None or
                getattr(self, 'ft_obj', None) is not None)

    def _comp_notice(self, text: str):
        logger.info(f"Conn {getattr(self, 'uid', '?')}: {text}")
        self.send_sys_Msg_to_gui(text)

    # ========= RX
    # ====== sequence numbers (modulo 8 or 128)
    def seq_inc(self, n: int) -> int:
        return (int(n) + 1) % self.modulo

    def seq_dist(self, a: int, b: int) -> int:
        """ steps from a forward to b, 0 .. modulo-1 """
        return (int(b) - int(a)) % self.modulo

    def eax_cfg(self) -> dict:
        """ EAX.25 port keys, checked (ax25/ax25_l3/eax_config.py) """
        return normalize_eax_cfg(getattr(self, '_port_cfg', None))

    def eax_mode(self) -> str:
        """ 'off' | 'accept' | 'try' | 'only' (port key parm_eax_mode, N14 default 'accept') """
        return self.eax_cfg()['parm_eax_mode']

    def _eax_maxframe(self) -> int:
        """ the EAX window; DX mode (E8): at most the overlay's eax_maxframe, decided when the link came (X6) """
        return self._dx_cap(self.eax_cfg()['parm_eax_maxframe'], self.__dict__.get('_dx_eax_cap'))

    def set_modulo(self, modulo: int):
        """ SABME/UA -> 128, SABM -> 8. A change of the modulus is a link (re)set: V(S), V(R) from 0, frames in
            flight dropped (their N(S) mean nothing in the other modulus). The window follows: MaxFrame (<= 7)
            at 8, parm_eax_maxframe at 128; the auto MaxFrame starts again from there. """
        modulo = 128 if modulo == 128 else 8
        if modulo == self.modulo:
            return
        if modulo == 128:
            self._k_mod8 = self.parm_MaxFrame
            self.parm_MaxFrame = self._eax_maxframe()
        else:
            self.parm_MaxFrame = getattr(self, '_k_mod8', self.parm_MaxFrame)
        self._MaxFrameCFG = 0
        self._autoMaxFrameScore = 0
        self.modulo = modulo
        self.__dict__.pop('_reseq', None)
        self.__dict__.pop('_k_peer', None)     # an XID of the old link does not count for the new one
        self.vs = self.vr = 0
        self._nr = -1
        if self.tx_buf_unACK:
            logger.info(f"Conn {self.uid}: modulo {modulo}, {len(self.tx_buf_unACK)} unacknowledged frames dropped")
        self.tx_buf_unACK = {}

    def set_modulo_from_ua(self):
        """ S2: the UA answers what we sent last, SABME (modulo 128) or SABM (8) """
        if self._eax_sent:
            eax_peer_set(self.to_call_str, True, time.time())
        elif self._eax_fallen:
            eax_peer_set(self.to_call_str, False, time.time())     # SABME unanswered, SABM taken: 2.0
        if self.__dict__.pop('_xid_first_silent', False):
            # our XID before the connect went unanswered, the connect did not: the station is there and takes no
            # XID (TNN 1.79) - none to it again
            xid_refused_set(self.to_call_str, time.time())
        self.set_modulo(128 if self._eax_sent else 8)

    def _eax_call_mode(self, cfg: dict) -> str:
        mode = cfg['parm_eax_mode']
        if mode == 'accept' and self.eax_request:
            return 'try'
        return mode

    def _eax_wanted(self) -> bool:
        """ P3d: connect (or reset the link) with SABME? """
        cfg = self.eax_cfg()
        mode = self._eax_call_mode(cfg)
        if mode == 'off' or self._eax_fallen:
            return False
        if self.modulo == 128 or mode == 'only':
            return True                         # link reset of an EAX link; or EAX only
        if mode != 'try':
            return False
        if eax_peer(self.to_call_str, time.time()) is False:
            return False                        # known 2.0 station: no detour
        if self._eax_tries >= cfg['parm_eax_fallback_tries']:
            self.eax_fall_back('timeout')
            return False
        return True

    def send_connect(self):
        """ Connect request / link reset: SABME or SABM by eax_mode (P3d) """
        if self._eax_wanted():
            self.send_SABME()
        else:
            self.send_SABM()

    def eax_fall_back(self, reason: str) -> bool:
        """ 'try' (N14): SABME refused (DM, FRMR) or not answered ('timeout') -> SABM from now on.
            False if there is nothing to fall back from (we sent SABM, mode not 'try', link reset of an
            EAX link, DM fallback switched off). """
        if not self._eax_sent or self._eax_fallen:
            return False
        cfg = self.eax_cfg()
        if self._eax_call_mode(cfg) != 'try' or self.modulo == 128:
            return False
        if reason == 'DM' and not cfg['parm_eax_dm_fallback']:
            return False
        self._eax_fallen = True
        self._eax_sent = False
        if reason != 'timeout':
            eax_peer_set(self.to_call_str, False, time.time())     # silence may just be a closed link
        logger.info(f"Conn {self.uid}: EAX.25 to {self.to_call_str}: {reason}, falling back to SABM")
        return True

    def k_max(self) -> int:
        """ frames in flight at most: the configured MaxFrame, clamped to the modulus (L5: a MaxFrame > 7
            on a modulo-8 link would reuse N(S) values that are still unacknowledged). Modulo 128 on radio
            also by air time (PLAN 3.1.3, P-4): a block of k frames takes at most parm_eax_burst_max_s. """
        cap = K_MAX_MOD128 if self.modulo == 128 else K_MAX_MOD8
        k = max(1, min(int(self.parm_MaxFrame), cap))
        if self.__dict__.get('_peer_reset_slow'):
            return 1                    # R53 careful restart after a peer reset: one I frame with P until acked
        k_peer = self.__dict__.get('_k_peer')
        if k_peer:
            k = min(k, k_peer)          # receive window the peer gave in XID (P4)
        if self._eax_on_air():
            k = min(k, self._k_air())
        return k

    # ====== XID (AX.25 2.2 4.3.3.7, PLAN_PROTOKOLL P4)
    XID_N1_RX = 256         # longest I field we take (octets); PoPT has no smaller limit

    def handle_XID(self, cmd: bool, pf: bool):
        """ XID on an established link: take the peer's values, answer a command with ours (P-5: always).
            A field that does not parse is ignored (DEBUG; FRMR is abolished in 2.2).
            Only on modulo-128 links (R22a): a modulo-8 link (AX.25 2.0 peer) ignores XID as before, its values
            (N2, window, N1) stay. """
        if self.modulo != 128:
            logger.debug(f"Conn {self.uid}: XID on a modulo-8 link ignored")
            return
        peer = decode_xid_info(bytes(self._frame_payload))
        if peer is None:
            logger.debug(f"Conn {self.uid}: XID with unreadable parameter field ignored")
            return
        self._xid_apply(peer)
        if cmd:
            self.send_XID(cmd=False, pf=pf)

    def handle_XID_setup(self, pf: bool) -> bool:
        """ XID command before the link (S1, KOORDINATION B5): answer with our values and keep the peer's for the
            link. The state table only calls this when the port takes 2.2 (eax_mode not 'off'). Our values are for
            the modulus the peer offers (128 or 8; the link's modulus is set later by SABME/SABM).
            False: the field does not parse (the state table answers DM). """
        peer = decode_xid_info(bytes(self._frame_payload))
        if peer is None:
            logger.debug(f"Conn {self.uid}: XID before the link with unreadable parameter field")
            return False
        modulo = 128 if peer.get('modulo') == 128 else 8
        self._xid_setup = (modulo, dict(peer))
        # this S1 object ends after the answer; the link object of the SABME takes them (xid_setup_apply)
        xid_setup_keep(getattr(self, 'port_id', None), str(self.to_call_str), self._xid_setup, time.time())
        self.send_XID(cmd=False, pf=pf, modulo=modulo)
        logger.debug(f"Conn {self.uid}: XID before the link from {self.to_call_str} answered (modulo {modulo})")
        return True

    def xid_setup_answer_due(self) -> bool:
        """ B5 throttle: at most one answer (XID or DM) to an XID before the link per station and
            parm_eax_xid_answer_s; without it a peer that asks every 5 s and never calls gets 720 answers an hour """
        due = xid_answer_due(getattr(self, 'port_id', None), str(self.to_call_str), time.time(),
                             float(self.eax_cfg()['parm_eax_xid_answer_s']))
        if not due:
            logger.debug(f"Conn {self.uid}: XID before the link from {self.to_call_str} not answered again yet "
                         f"(parm_eax_xid_answer_s)")
        return due

    def xid_setup_apply(self):
        """ link up after an XID before it: its values count for a modulo-128 link; a modulo-8 link keeps its
            2.0 values as with an XID on the link (R22a) """
        pre = self.__dict__.pop('_xid_setup', None)
        kept = xid_setup_take(getattr(self, 'port_id', None), str(self.to_call_str), time.time())
        pre = pre or kept           # B5: the answering side's values came on an earlier link object
        if pre is not None and pre[0] == 128 and self.modulo == 128:
            self._xid_apply(pre[1])

    def _xid_apply(self, peer: dict):
        """ negotiation (2.2 4.3.3.7): our TX window <= the peer's RX window, our I field <= its N1, N2 the
            greater but never above the port's parm_N2 (R22a); T1 stays ours (PoPT computes it); no SREJ offered, so REJ stays """
        self.xid_peer = dict(peer)
        k_rx = peer.get('k_rx')
        if k_rx:
            self._k_peer = int(k_rx)
        n1_rx = peer.get('n1_rx')
        if n1_rx:
            self.parm_PacLen = max(1, min(int(self.parm_PacLen), int(n1_rx)))
        n2 = peer.get('n2')
        if n2:
            # R22a: never above the port's N2 (a peer must not keep a dead link alive longer than the sysop set)
            port_n2 = int(self._port_cfg.get('parm_N2', 20) or 20)
            self.parm_N2 = min(max(int(self.parm_N2), int(n2)), port_n2)
        logger.info(f"Conn {self.uid}: XID from {self.to_call_str}: k {self.k_max()}, "
                    f"N1 {self.parm_PacLen}, N2 {self.parm_N2}")

    # P4b, KOORDINATION>AX25-50: own XID command BEFORE the first SABME (AX.25 2.2 order), never on an
    # established link. Before (r41): XID after the UA - TNN 1.79 took it as a U frame with an I field, went into its
    # frame reject state, the user's first input was lost and the link was reset (user report 22.12.).
    # TM201 = T1 of the connect, NM201 tries (at most N2); FRMR, DM or no answer: connect without, and that
    # station gets no XID again (eax_config.xid_refused, EAX_PEER_TTL_S)
    XID_NM201 = 3

    def _xid_first_wanted(self) -> bool:
        """ an XID before this connect: parm_eax_xid on, the connect goes with SABME (eax_mode 'try'/'only' or a
            request), not a link reset, the station did not refuse XID """
        if getattr(self, '_own_link_reset', False) is True or self.modulo == 128:
            return False
        if not self.eax_cfg()['parm_eax_xid'] or xid_refused(self.to_call_str, time.time()):
            return False
        return self._eax_wanted()

    def xid_first_t1(self) -> bool:
        """ S2, T1 (also the first one that starts the connect): True - our XID went (again), T1 runs;
            False - no XID (any more), the state table sends SABME/SABM """
        state = self.__dict__.get('_xid_first')
        if state is None:
            state = self._xid_first = 'open' if self._xid_first_wanted() else 'done'
            self._xid_first_tries = 0
        if state != 'open':
            return False
        if self._xid_first_tries >= max(1, min(self.XID_NM201, int(self.parm_N2))):
            self._xid_first = 'done'
            self._xid_first_silent = True       # remembered when the connect is answered (set_modulo_from_ua)
            logger.info(f"Conn {self.uid}: no XID answer from {self.to_call_str}, connecting without")
            return False
        self._xid_first_tries += 1
        self.send_XID(cmd=True, pf=True, modulo=128)
        return True

    def xid_first_answer(self) -> bool:
        """ S2: XID response to our XID before the connect. Its values count for the link (xid_setup_apply after
            the UA, modulo 128 only); a peer that offers modulo 8 gets SABM ('try'). False: no XID of ours open """
        if self.__dict__.get('_xid_first') != 'open':
            return False
        self._xid_first = 'done'
        peer = decode_xid_info(bytes(self._frame_payload))
        if peer is None:
            logger.info(f"Conn {self.uid}: XID answer from {self.to_call_str} does not parse, connecting without")
            return True
        if peer.get('modulo') == 8 and self._eax_call_mode(self.eax_cfg()) == 'try':
            self._eax_fallen = True
            eax_peer_set(self.to_call_str, False, time.time())
        self._xid_setup = (8 if peer.get('modulo') == 8 else 128, dict(peer))
        logger.info(f"Conn {self.uid}: XID answer from {self.to_call_str} before the link (modulo "
                    f"{self._xid_setup[0]})")
        return True

    def xid_first_refused(self, flag: str) -> bool:
        """ S2: DM or FRMR while our XID before the connect is open - the station takes no XID ('XID not
            supported', no error, AX.25 2.2): connect without, no XID to it again. False: no XID of ours open """
        if self.__dict__.get('_xid_first') != 'open':
            return False
        self._xid_first = 'done'
        xid_refused_set(self.to_call_str, time.time())
        logger.info(f"Conn {self.uid}: XID refused by {self.to_call_str} ({flag}) before the link, connecting "
                    f"without, no XID to it again")
        return True

    # FRMR again and again after our link resets (live TEST03 22.12.: ~1 reset per second until the path was cut).
    # AX-FRMR1 (Testwache): counted are link resets with no progress in between (as NR_ERROR_RESETS_MAX), not FRMR
    # per minute - on a busy channel a reset cycle took over 20 s and 47 resets ran before a 60 s window caught it.
    # Progress = one of our frames acknowledged or an I frame of the peer taken. Port key parm_frmr_resets_max.
    FRMR_RESETS_MAX = 3

    def frmr_resets_max(self) -> int:
        try:
            from ax25.ax25_ports.port_limits import PORT_LIMITS
            low, high = PORT_LIMITS['parm_frmr_resets_max']
            return min(high, max(low, int((self._port_cfg or {}).get('parm_frmr_resets_max', self.FRMR_RESETS_MAX))))
        except (TypeError, ValueError, AttributeError, KeyError):
            return self.FRMR_RESETS_MAX

    def frmr_reset_loop(self) -> bool:
        """ FRMR on an established link: True - already parm_frmr_resets_max link resets after FRMR with no
            progress in between, give the link up """
        resets = self.__dict__.get('_frmr_no_progress', 0)
        limit = self.frmr_resets_max()
        if resets < limit:
            self._frmr_no_progress = resets + 1
            return False
        logger.warning(f"Conn {self.uid}: FRMR from {self.to_call_str} again after {resets} link resets without "
                       f"progress, link given up (DISC)")
        return True

    def link_reset_own(self, frmr_info=None, why: str = ''):
        """ FRMR from the peer on an established link: reset the link with SABM(E) instead of DISC (AX.25 2.0
            2.4.4.3 and 2.2 SDL 'FRMR received' in connected/timer recovery: establish data link; TNN answers
            SABM(E) in its frame reject state with UA, 'LINK RESET from', the session stays). The modulus stays;
            unacknowledged frames go out again from N(S) 0 after the UA (as link_reset_by_peer); the session is
            not set up again (no accept, no C text): S2 knows it by _own_link_reset.
            frmr_info: decoded FRMR field for the log line; None: the one handle_rx kept (_rx_frmr_info)
            why: the reason for the log line instead of the FRMR (an invalid N(R), see _nr_error) """
        if frmr_info is None:
            frmr_info = self.__dict__.get('_rx_frmr_info')
        unacked = list(self.tx_buf_unACK.values())
        self.tx_buf_2send = [f for f in self.tx_buf_2send if f.ctl_byte.flag not in ('I', 'XID')]
        for frame in reversed(unacked):
            self._tx_buf_l3.appendleft((int(frame.pid_byte.hex), bytes(frame.payload)))
        for ns in list(self.tx_buf_unACK):
            self._karn_discard(ns)
        self.tx_buf_unACK = {}
        self.vs = self.vr = 0
        self._nr = -1
        self._nr_bad = None                 # a fresh count after the reset (PLAN-PROTOKOLL>AX25-13 KANN 3)
        self._sabm_pending = None           # R53-REP-6: our own reset decides it (no second, wrong reset later)
        self.__dict__.pop('_reseq', None)
        self.__dict__.pop('_k_peer', None)
        self.REJ_is_set = False
        self.n2 = 0
        self.tx_buf_ctl = []
        self._own_link_reset = True
        why = why or ((describe_frmr(frmr_info) if frmr_info else 'FRMR') + ' from')
        logger.warning(f"Conn {self.uid}: {why} {self.to_call_str}, link reset"
                       + (f", {len(unacked)} unacknowledged frames go out again" if unacked else ''))
        self.send_connect()
        self.set_T1()

    def own_link_reset_done(self):
        """ S2: UA to our link reset (link_reset_own): V(S) = V(R) = 0 already, no XID, back to the session """
        self._own_link_reset = False
        self.n2 = 0
        self.set_T1(stop=True)
        self.set_T3()
        logger.info(f"Conn {self.uid}: link to {self.to_call_str} reset (modulo {self.modulo})")
        if getattr(self, 'l3_link', None) is not None:
            self._l3_link_reset_event()     # as a reset by the peer (TNN: L2MLREST like L2MLRESF, reset_peer)

    def _xid_info(self, modulo=None) -> bytes:
        modulo = modulo or self.modulo
        try:
            t1_ms = int(max(float(self._get_rtt()) * 3, self._t1_min_s() * 1000))
        except Exception:       # noqa: values for the air, never break the RX path
            t1_ms = T1_MIN_MS_DEFAULT
        return encode_xid_info(half_duplex=not self._port_cfg.get('parm_full_duplex', False), rej=True,
                               srej=False, modulo=modulo, n1_rx=max(int(self.parm_PacLen), self.XID_N1_RX),
                               k_rx=K_MAX_MOD128 if modulo == 128 else K_MAX_MOD8,
                               t1_ms=max(0, min(t1_ms, 0xFFFF)), n2=max(0, min(int(self.parm_N2), 0xFF)))

    def send_XID(self, cmd: bool, pf: bool, modulo=None):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.cmd = bool(cmd)
        new_axFrame.ctl_byte.pf = bool(pf)
        new_axFrame.ctl_byte.XIDcByte()
        new_axFrame.payload = self._xid_info(modulo)
        if cmd:
            self.tx_buf_2send.append(new_axFrame)
        else:
            self.tx_buf_ctl.append(new_axFrame)

    def _fec_extra_s(self, nbytes: int) -> float:
        """ R82: s Dire Wolf's FX.25 adds to one frame of nbytes on this link's port (0.0 without, on any fault) """
        from ax25.ax25_ports.port_group import port_tx_fec     # lazy: the ax25_ports package imports us
        fec = port_tx_fec(getattr(self, 'own_port', None))
        if not fec:
            return 0.0
        from core.ext_process.fec_airtime import extra_s
        return extra_s(nbytes, self._parm_baud, fec)

    def _eax_on_air(self) -> bool:
        """ modulo-128 link on a radio port (AXIP: air time means nothing, k_cfg rules) """
        return self.modulo == 128 and not self._is_axip_link()

    def _i_frame_bytes(self) -> int:
        """ one full I frame at modulo 128: address 14 + 7 per digi, 2 control octets, PID, PacLen """
        return 17 + 7 * len(self.via_calls) + int(self.parm_PacLen)

    def _airtime(self, nbytes: int, txd: bool = False) -> float:
        """ s on air of one frame of nbytes, with Dire Wolf's FX.25 of the port (R82, own_port.tx_fec(): None,
            'off' and 'unknown' add nothing) """
        from ax25.ax25_ports.port_group import estimate_airtime, port_tx_fec     # lazy: ax25_ports imports us
        fec = port_tx_fec(getattr(self, 'own_port', None))
        if not txd:
            return estimate_airtime(nbytes, self._parm_baud, fec=fec)
        return estimate_airtime(nbytes, self._parm_baud, self._parm_Kiss_TXD * 10, self._parm_Kiss_Tail * 10,
                                fec=fec)

    def _k_air(self) -> int:
        """ k_eff = floor(burst_max_s / air time of one full I frame), at least 1 (1200 Bd PacLen 160: 7) """
        burst = self.eax_cfg()['parm_eax_burst_max_s']
        return max(1, int(burst // self._airtime(self._i_frame_bytes())))

    def _t1_block_s(self) -> float:
        """ PLAN 3.1.3: T1 >= our block of unacknowledged frames + the answer (RR) + 2 TXD + reserve (T2 of
            the peer, estimated with ours); otherwise T1 runs out in the middle of our own block """
        frames = max(1, len(self.tx_buf_unACK))
        return (self._airtime(frames * self._i_frame_bytes(), txd=True)
                + self._airtime(17 + 7 * len(self.via_calls), txd=True)
                + float(self._parm_T2))

    def _t1_guard_mod8(self) -> bool:
        """ PRIO 198 (doc/protokolle/AX25_POLL_BURST_SCHUTZ.md): the burst guard also on a modulo 8 link - half
            duplex radio (_t2_radio: not AXIP, not full duplex, not KISS F-duplex) with keying (Kiss TXD > 0), no TX
            confirmation running on the
            port (its tracker moves T1 to our end of transmission), and this T1 start follows new I frames (not a
            poll in timer recovery) """
        if not self.tx_buf_unACK or getattr(self, 'modulo', 8) == 128 or not getattr(self, '_port_cfg', None):
            return False
        if not self._t2_radio() or float(getattr(self, '_parm_Kiss_TXD', 0) or 0) <= 0:
            return False            # Kiss TXD 0: no keying (cable, pty, fast link), as the R50 T2 reserve
        if getattr(getattr(self, 'own_port', None), '_txc', None) is not None:
            return False
        anchor = self.__dict__.get('_t1_anchor')
        return anchor is not None and getattr(getattr(anchor, 'ctl_byte', None), 'flag', None) == 'I'

    def _t1_guard_s(self) -> float:
        """ PRIO 198: our own T2 wait still to run (the port hands our frames only after t2, ax25Port
            _tx_connection_buf; T1 starts when they are queued) + our unacknowledged block on air + peer TXD (at
            least PEER_TXD_MIN_S) + the peer's T2 (ours, at least PEER_T2_S) + its RR without TXD """
        frames = max(1, len(self.tx_buf_unACK))
        peer_txd = max(float(self._parm_Kiss_TXD) / 100, PEER_TXD_MIN_S)
        t2_wait = max(0.0, float(getattr(self, 't2', 0) or 0) - time.time())
        return (t2_wait
                + frames * self._airtime(self._i_frame_bytes())          # each frame with its flags (+4 octets)
                + self._airtime(0, txd=True) - self._airtime(0)          # our TXD + tail once for the block
                + peer_txd
                + max(float(self._parm_T2), PEER_T2_S)
                + self._airtime(17 + 7 * len(self.via_calls)))

    def _frame_for_modulo(self, ax25_frame):
        """ The port decodes every frame modulo 8 (it does not know the connection yet). On a modulo-128
            link the I and S frames have two control octets: decode them again with the modulus of the link
            (PLAN_PROTOKOLL 3.1.4, two-stage decoder). None = the bytes do not fit modulo 128. """
        if self.modulo != 128 or getattr(ax25_frame, 'modulo', 8) == 128:
            return ax25_frame
        if ax25_frame.ctl_byte.flag not in _IS_FLAGS:
            return ax25_frame           # U frames have one control octet at modulo 128 too
        raw = bytes(ax25_frame.data_bytes)
        if mod8_i_frame_on_eax(raw, 7 * (2 + len(getattr(ax25_frame, 'via_calls', None) or [])),
                               nr_ok=self._nr_acks_sent):
            return MOD8_I_ON_EAX
        frame = AX25Frame()
        try:
            frame.decode_ax25frame(raw, modulo=128)
        except AX25DecodingERROR as ex:
            logger.debug(f"Conn {self.uid}: modulo-128 decoding failed: {ex}")
            return None
        frame.axip_add = getattr(ax25_frame, 'axip_add', ('', 0))
        frame.axip_i_taken = getattr(ax25_frame, 'axip_i_taken', None)     # R43 AX25-52 duplicate filter
        for attr in ('group_rx', 'rx_time'):
            if hasattr(ax25_frame, attr):
                setattr(frame, attr, getattr(ax25_frame, attr))
        return frame

    def handle_rx(self, ax25_frame):
        """
        self.zustand_exec.state_rx_handle >
        self.zustand_exec._rx_I           >
        self.prozess_I_frame              >
        self._recv_data
        """
        # any frame of the peer: polls and repeats keep a slow link alive (FT). Counted before the checks on
        # purpose: a frame with a wrong N(R) or a broken modulo-128 one still shows that the peer lives (R42 c1:
        # link reset, not give up); AX.25 has no authentication, a forged valid RR would count the same (Security N1)
        self.rx_frame_count += 1
        if ax25_frame.ctl_byte.flag == 'I':
            self._peer_i_at = time.time()       # RNR courtesy: the peer is active (AX25_RNR_HOEFLICHKEIT 3.3 step 5)
        if getattr(self, 'modulo', 8) == 128:
            ax25_frame = self._frame_for_modulo(ax25_frame)
            if ax25_frame is None:
                return
            if ax25_frame is MOD8_I_ON_EAX:
                self._answer_mod8_poll()
                return
            if ax25_frame.ctl_byte.flag == 'SABM':
                self.set_modulo(8)      # SABM sets the link up (again) modulo 8, also after EAX
        self._rx_frmr_info = (getattr(ax25_frame, 'frmr_info', None)
                              if ax25_frame.ctl_byte.flag == 'FRMR' else None)
        if self.__dict__.get('_sabm_pending') is not None:
            AX25Conn._sabm_pending_rx(self, ax25_frame)     # R53 2a: a real reset of the peer shows now
        if AX25Conn._nr_error(self, ax25_frame):      # unbound: stand-in conns of tests
            return
        AX25Conn._pp_rx(self, ax25_frame)            # unbound like _nr_error: stand-in conns of tests
        self._nr = int(ax25_frame.ctl_byte.nr)
        self._ns = int(ax25_frame.ctl_byte.ns)
        self._frame_payload = bytearray(ax25_frame.payload)
        self._rx_pid = int(ax25_frame.pid_byte.hex)
        # R43 AX25-52: an AXIP port hangs a callback on the frame; called once the frame is taken as new (V(R) moves)
        self._rx_i_taken = getattr(ax25_frame, 'axip_i_taken', None)
        if ax25_frame.ctl_byte.flag in ('SABM', 'SABME'):
            self._sabm_repeat = AX25Conn._sabm_is_repeat(self, ax25_frame.ctl_byte.flag)
        # SABM on an established link = link reset by the other side (TNN L2MLRESF)
        l3_reset = (self.l3_link is not None and self.l3_state_id >= 5
                    and ax25_frame.ctl_byte.flag in ('SABM', 'SABME')
                    and not self.__dict__.get('_sabm_repeat'))
        if ax25_frame.ctl_byte.flag in ('DISC', 'DM') and self.l3_state_id >= 5 and \
                not self.__dict__.get('l2_end_cause'):
            # NETROM-105: why the link ended, for the routing log ("down" without a reason before)
            self.l2_end_cause = f'{ax25_frame.ctl_byte.flag} from neighbour'
        self._l3_state_exec.state_rx_handle(ax25_frame=ax25_frame)
        if ax25_frame.ctl_byte.flag in ('SABM', 'SABME'):
            AX25Conn._axip_sabm_taken(self, ax25_frame)     # unbound: stand-in conns of tests
        self.set_T3()
        if l3_reset and self.l3_state_id >= 5:
            self._l3_link_reset_event()

    def _add_rx_raw(self, data):
        """ received QSO text for the PMS forward start (AutoConnTask), only the newest RX_RAW_MAX bytes """
        buf = self.rx_buf_rawData
        if not isinstance(buf, bytearray):
            buf = bytearray(buf or b'')
        buf += data
        over = len(buf) - RX_RAW_MAX
        if over > 0:
            del buf[:over]
        self.rx_buf_rawData = buf

    def _nr_acks_sent(self, nr: int) -> bool:
        """ nr is a valid N(R) of this link: V(S) or one of our unacknowledged frames (as _nr_error) """
        unack = getattr(self, 'tx_buf_unACK', None)
        vs = getattr(self, 'vs', None)
        if unack is None or vs is None:
            return True                     # a stand-in without the send state (tests): no second sign
        return nr == int(vs) or nr in unack

    # ====== peer parameters, measured passively (AX25_GEGENSTATION_PARAMETER.md, ax25_l3/peer_params.py)
    def _pp_meter(self):
        """ the LinkMeter of this link, made once the link is up; None for a digi pass and before the link """
        meter = getattr(self, '__dict__', {}).get('_peer_meter')
        if meter is not None or getattr(self, 'digi_call', '') or getattr(self, 'is_digi', False):
            return meter
        try:
            if self.l3_state_id < 5:
                return None
            if self.__dict__.get('_peer_meter_off') or not peer_params.enabled():
                self._peer_meter_off = True         # switch off (spec 5): this link is not measured, asked once
                return None
            port = self.own_port
            meter = peer_params.LinkMeter(self.to_call_str, self.port_id, direct=not self.via_calls,
                                          radio=port_kind(self._port_cfg) == 'radio', modulo=self.modulo,
                                          heard=lambda: getattr(port, 'heard_seq', 0))
        except Exception as ex:     # noqa: stand-in conns of tests, a link without its fields: no measuring
            logger.debug(f"peer params meter: {ex!r}")
            return None
        self._peer_meter = meter
        return meter

    def _pp_rx(self, ax25_frame):
        """ a frame of the peer for this link (after the N(R) check, before the state handles it) """
        meter = AX25Conn._pp_meter(self)
        if meter is None:
            return
        try:
            ctl = ax25_frame.ctl_byte
            flag = ctl.flag
            meter.modulo = self.modulo
            meter.rx(flag, bool(ctl.cmd), bool(ctl.pf), ns=int(ctl.ns) if flag == 'I' else None,
                     nr=int(ctl.nr) if flag in ('I', 'RR', 'RNR', 'REJ') else None,
                     info=bytes(ax25_frame.payload) if flag == 'I' else b'', vr=int(self.vr),
                     dama=getattr(ax25_frame, 'dama_hint', None), ours_open=bool(self.tx_buf_unACK),
                     busy=bool(self.is_RNR))
        except Exception as ex:     # noqa: never into the RX path
            logger.debug(f"Conn {self.uid}: peer params rx: {ex!r}")
            return
        if meter.due():
            AX25Conn._pp_flush(self)

    def _pp_tx(self, frame):
        meter = getattr(self, '__dict__', {}).get('_peer_meter')
        if meter is None:
            return
        try:
            ctl = frame.ctl_byte
            flag = ctl.flag
            meter.tx(flag, bool(ctl.cmd), bool(ctl.pf), ns=int(ctl.ns) if flag == 'I' else None,
                     nr=int(ctl.nr) if flag in ('I', 'RR', 'RNR', 'REJ') else None, frame=frame)
        except Exception as ex:     # noqa: never into the TX path
            logger.debug(f"Conn {self.uid}: peer params tx: {ex!r}")

    def _pp_flush(self, final=False):
        """ hand the measured record to the core (outbox; written there with put_link, never here) """
        meter = getattr(self, '__dict__', {}).get('_peer_meter')
        if meter is None:
            return
        try:
            peer_params.submit(meter.take(final=final, xid=getattr(self, 'xid_peer', None)))
        except Exception as ex:     # noqa: never stop the link end
            logger.debug(f"Conn {self.uid}: peer params: {ex!r}")

    def _answer_mod8_poll(self):
        """ spec L10: a modulo-8 I frame on our modulo-128 link (TNN 1.79 timer recovery poll, mod8_i_frame_on_eax).
            Its N(S), N(R) and P bit cannot be read safely, so its data is not taken and its N(R) acknowledges
            nothing. It is a poll: answered with REJ V(R) and F = 1 (AX.25 2.2: an I frame with P out of sequence ->
            REJ response with F). The peer leaves its timer recovery and sends again from V(R), modulo 128. Before,
            PoPT read it modulo 128 (wrong N(S) and N(R)) and answered REJ without F: TNN polled again every T1 and
            never sent the frame again, the link hung until TNN gave up (live TEST02 23.12., finding M1). """
        if self.l3_state_id < 5:
            return
        n = self.__dict__.get('_mod8_polls', 0) + 1
        self._mod8_polls = n
        log = logger.info if n == 1 else logger.debug
        log(f"Conn {self.uid}: modulo-8 I frame from {self.to_call_str} on a modulo-128 link (poll), "
            f"answered with REJ {self.vr} F")
        if self.diag is not None:
            self.diag.event('mod8_poll_rx', vr=int(self.vr), vs=int(self.vs), n=n)
        self.send_REJ(pf_bit=True, cmd_bit=False)

    def _nr_error(self, ax25_frame) -> bool:
        """ N(R) error recovery (AX.25 2.2 SDL 'N(R) error recovery': establish data link; Linux
            ax25_std_nr_error_recovery; TNN 1.79 answers FRMR Z and the peer resets). On an established link an N(R)
            must lie in V(A)..V(S): it may only acknowledge frames we sent. Live corpus (KOORDINATION B3): the peer
            counted a repeated I frame twice and acknowledged one frame we never sent. Before, PoPT ignored such an
            N(R) (delUNACK found nothing): with a peer that keeps doing it the link went round in circles (REJ,
            repeat, poll) without progress or end. Now: link reset as after a FRMR from the peer (link_reset_own:
            SABM(E), the unacknowledged frames go out again, the session stays). A peer that does it again and again
            with no frame acknowledged in between (NR_ERROR_RESETS_MAX) gets DISC instead of an endless round of
            resets. True = handled, frame dropped.
            Not on the first such frame: a late copy (SDR member of a port group, frames held in a busy TNC, a
            second digi path) carries an N(R) from the last round, which looks the same modulo 8. A reset there
            costs data (tests/test_ax25_portgroup_sim S4/S8). So the N(R) error needs NR_ERROR_IN_ROW frames in a
            row over NR_ERROR_HOLD_S with no valid N(R) in between; before that such an N(R) is ignored as before.
            Late copies come in short bursts between fresh frames; a broken peer repeats its N(R) poll after
            poll. """
        ctl = ax25_frame.ctl_byte
        # SREJ not: its N(R) names one frame to repeat and acknowledges nothing without F (resend_SREJ ignores
        # an unknown one, P4c)
        if ctl.flag not in ('I', 'RR', 'RNR', 'REJ') or self.l3_state_id < 5:
            return False
        if getattr(self, 'tx_buf_unACK', None) is None or getattr(self, 'vs', None) is None:
            return False                    # a stand-in without the send state (tests)
        nr = int(ctl.nr)
        unsent = AX25Conn._acks_unsent(self, nr)
        if not unsent and (nr < 0 or nr == int(self.vs) or nr in self.tx_buf_unACK):
            self._nr_bad = None
            return False
        now = time.time()
        first, count = self.__dict__.get('_nr_bad') or (now, 0)
        self._nr_bad = first, count + 1
        if count + 1 < NR_ERROR_IN_ROW or now - first < NR_ERROR_HOLD_S:
            # maybe a late copy: ignored as before. R42: one that would acknowledge a frame not sent yet is
            # dropped (it must not acknowledge anything)
            return unsent
        self._nr_bad = None
        va = next(iter(self.tx_buf_unACK), self.vs)
        what = f'invalid N(R) {nr} in {ctl.flag} (V(A) {va}, V(S) {self.vs}) from'
        self._nr_err_resets = self.__dict__.get('_nr_err_resets', 0) + 1
        if self._nr_err_resets > NR_ERROR_RESETS_MAX:
            logger.warning(f"Conn {self.uid}: {what} {self.to_call_str} after {NR_ERROR_RESETS_MAX} link resets "
                           f"without progress, disconnecting")
            self.l2_end_reason = 'failed'
            self.l2_end_cause = 'invalid N(R), resets without progress'
            self._l3_state_exec._change_state(2)
            self.conn_disco()               # state 2: DISC now, the link ends
            return True
        self.link_reset_own(why=what)
        self._l3_state_exec._change_state(2)
        return True

    def _acks_unsent(self, nr) -> bool:
        """ R42 (decision DEV-Plan-Protokoll AX25-28): would N(R) acknowledge an I frame that has not gone out yet?
            AX.25 2.2: N(R) is valid only in V(A)..V(S), V(S) counting the frames sent. PoPT counts V(S) when it
            builds a frame, so an N(R) over frames still waiting in tx_buf_2send looked valid - a REJ from the last
            round of the sequence numbers (modulo 8, a late copy) acknowledged five frames that never went out,
            the data came twice after the later reset (test_proto_ax25_disturb, case 2). Such an N(R) is an
            invalid one (_nr_error). A frame counts as sent once it left tx_buf_2send (to the port). """
        unack = getattr(self, 'tx_buf_unACK', None)
        queued = getattr(self, 'tx_buf_2send', None)
        if not unack or not queued or nr is None or nr < 0:
            return False
        waiting = {id(frame) for frame in queued}
        for ns, pac in unack.items():           # sending order from V(A)
            if ns == nr:
                return False                    # frames from N(R) on are not acknowledged
            if id(pac) in waiting and getattr(pac, '_never_sent', False):
                return True
        return False

    def process_I_frame(self):
        self._t2_learn_check()
        self._t2_gap_check()
        # every I frame (also a repeat) starts T2 again: on a shared channel more of the peer's burst may follow
        # (tests/test_ax25_portgroup_sim: without it the answer hits the burst). A poll is answered without
        # T2 all the same (_final_now, TESTBBS N1)
        self.set_T2()
        if self.diag is not None:
            ok = self._ns == self.vr
            if not ok:
                self.diag.event('seq_err', ns=int(self._ns), vr=int(self.vr))
            self.diag.event('i_rx', ns=int(self._ns), nr=int(self._nr),
                            pf=bool(getattr(self._l3_state_exec, '_pf', False)), len=len(self._frame_payload),
                            accepted=ok)
        if self._ns == self.vr:
            if self._port_cfg.get('parm_T2_learn', False):
                self.__dict__.setdefault('_t2_rx_first', {})[self._ns] = time.monotonic()
            self.vr = self.seq_inc(self.vr)
            self._frmr_no_progress = 0      # progress: an I frame of the peer taken (frmr_reset_loop)
            taken = self.__dict__.pop('_rx_i_taken', None)
            if taken is not None:
                taken(self._axip_copy_dropped)  # AXIP duplicate filter: only frames L2 took (PP AX25-58)
            self._process_recv_data(bytearray(self._frame_payload))
            self._frame_payload = bytearray()
            if self.modulo == 128:
                self._reseq_drain()
            self.delUNACK()  # ACKs verarbeiten
            return True
        if self.modulo == 128:
            self._reseq_store()
        # Duplikat oder außerhalb Fenster → stillschweigend ignorieren (modulo 128: ahead in the window is kept)
        # R41b (AX-S3, AX.25 2.0 2.3.5.2 / 2.2): the data is dropped, its N(R) still acknowledges our frames. An
        # old copy carries an N(R) at or before V(A): delUNACK finds nothing to drop
        self.delUNACK()
        return False

    def _axip_copy_dropped(self, ax25_frame) -> bool:
        """ R43 AX25-52: the AXIP port found a copy of a frame this link took. True = drop it: only a copy the link
        would take as new now (N(S) = V(R)) is dangerous; any other the link ignores itself (out of sequence), so it
        passes. A dropped one may have been real new data with the same bytes (modulo 8, zero blocks): in S5 the link
        answers with REJ, so the peer repeats at once instead of after T1 (PP AX25-58) """
        # no exception after our own REJ (AX-DUPE4, KOORDINATION>AX25-58): a late copy with N(S) = V(R) in S6 is the
        # very danger, Testwache 13/24 runs wrong data with it
        if getattr(self._l3_state_exec, 'stat_index', 0) < 5 or getattr(self, 'closed', False):
            return False
        frame = self._frame_for_modulo(ax25_frame)
        if frame is None or frame.ctl_byte.flag != 'I' or int(frame.ctl_byte.ns) != int(self.vr):
            return False
        handler = getattr(self._l3_state_exec, 'axip_copy_dropped', None)
        if handler is not None and not getattr(self, 'REJ_is_set', False):
            handler()
        return True

    def _axip_sabm_taken(self, ax25_frame):
        """ R43 AX-DUPE2 (Testwache): a SABM(E) that set the link up (or reset it) is remembered by the AXIP port;
        a late copy of it while the link runs would reset it again and bring old data twice """
        taken = getattr(ax25_frame, 'axip_i_taken', None)
        if taken is not None and getattr(self._l3_state_exec, 'stat_index', 0) >= 5:
            taken(self._axip_sabm_copy)

    def _axip_sabm_copy(self, _ax25_frame) -> bool:
        """ True = drop the SABM copy: the link it set up still runs. A real reset by the peer within the window
        loses its first SABM; the peer repeats it after T1 and that one passes (one copy per entry) """
        return getattr(self._l3_state_exec, 'stat_index', 0) >= 5 and not getattr(self, 'closed', False)

    def _t2_learn_check(self):
        """ PRIO 50 F2 (port switch parm_T2_learn, off by default): the peer repeats an I frame we took while
        our ack for it still waits for T2 - its T1 is shorter than our T2 (AX.25 2.2: T2 < T1 of the peer). T2 of
        this link drops to half the repeat interval (at least T2_LEARN_MIN_S), never rises again; one INFO per
        link. Only our own answer time changes. A 1200 Bd peer with a long T1 never repeats that early. """
        if not self._port_cfg.get('parm_T2_learn', False) or self.t2 <= time.time():
            return
        first = self.__dict__.get('_t2_rx_first', {}).get(self._ns)
        if first is None or self._ns == self.vr:
            return
        interval = time.monotonic() - first
        if not 0 < interval < float(self._parm_T2):
            return                              # an old entry (one sequence round ago) or no early repeat
        learned = max(T2_LEARN_MIN_S, interval / 2)
        if learned >= float(self._parm_T2):
            return
        old = float(self._parm_T2)
        self._t2_learned = learned
        self._parm_T2 = learned
        if self.diag is not None:
            self.diag.event('t2_learn', t2_ms=round(learned * 1000), old_ms=round(old * 1000))
        if not self.__dict__.get('_t2_learn_logged'):
            self._t2_learn_logged = True
            logger.info(f"Conn {self.uid}: peer repeats I frames after {interval * 1000:.0f} ms, before our T2 "
                        f"{old * 1000:.0f} ms ran out: T2 of this link now {learned * 1000:.0f} ms (parm_T2_learn)")

    # ====== Resequencing (PLAN_PROTOKOLL P3g, PE1CHL; modulo 128 only, P-6)
    def _reseq_store(self):
        """ An I frame ahead of V(R) within the window is kept; the REJ still goes out (the state machine
            sends it), and when the missing frame arrives the kept ones are delivered with it - the peer
            then only repeats what was really lost. Behind V(R) (duplicate) nothing changes. """
        dist = self.seq_dist(self.vr, self._ns)
        if not 0 < dist < K_MAX_MOD128 + 1:
            return
        reseq = self.__dict__.setdefault('_reseq', {})
        for ns in [ns for ns in reseq if not 0 < self.seq_dist(self.vr, ns) < K_MAX_MOD128 + 1]:
            del reseq[ns]
        if self._ns not in reseq:
            reseq[self._ns] = (int(self._rx_pid), bytes(self._frame_payload))
        self._frame_payload = bytearray()
        self.delUNACK()     # its N(R) acknowledges our frames all the same

    def _reseq_drain(self):
        reseq = self.__dict__.get('_reseq')
        while reseq and self.vr in reseq:
            pid, payload = reseq.pop(self.vr)
            self.vr = self.seq_inc(self.vr)
            self._rx_pid = pid
            self._process_recv_data(bytearray(payload))
            self.reseq_count = getattr(self, 'reseq_count', 0) + 1

    def _process_recv_data(self, data: bytearray):
        """ Called fm self.process_I_frame() """
        # Statistic
        self.rx_byte_count += len(data)
        self.rx_pack_count += 1
        """ App binding (TNC2 emulator): data only to the app - before autorouting, no FT detection, no PRP,
            no CLI (review R19f TNC-S1: PID 0xCF of a bound link must not hand it to the routing engine) """
        if self.app_bind is not None:
            self._app_bind_rx(data)
            return
        pid = int(self._rx_pid)
        if pid == PID_SEGMENT and getattr(self, 'l3_link', None) is None and \
                getattr(self, 'is_incoming_conn', False) and not getattr(self, 'is_link', False):
            # NETROM-104 (KOORDINATION): a PID 0x08 segment (TNN pid8frag) on a connection without routing link is
            # never user input. Put together, a whole NET/ROM / FlexNet frame is decided like one sent in one piece
            pid8 = getattr(self, '_l3_pid8', None)
            if pid8 is None:                    # stand-in connections of simulations
                pid8 = self._l3_pid8 = Pid8Reassembler()
            frame = pid8.rx(bytes(data))
            if frame is None:
                return
            pid, data = int(frame[0]), bytes(frame[1])
        if self.__dict__.get('_lp_first_until') is not None and self._lp_first_i(pid, data):
            return      # PRIO 112: a link probe (answered, the connection stays quiet) or a link request
        if self.__dict__.get('_lp_quiet_until') is not None:
            return      # after the probe ACK: no CLI, further input is dropped
        if self.__dict__.get('_ctext_hold_until') is not None:
            self._ctext_first_i(pid)        # U-6: the first I-frame decides about the held text
            if self.__dict__.get('_ctext_hold_until') is not None:
                return      # PID 0x08 (L3 segment) while held: no user input, not to the CLI (SOLL 1b)
        """ Routing Interlink (NET/ROM, INP, FlexNet) """
        if self.l3_link is None and self.is_incoming_conn and pid in (0xCF, 0xCE):
            if self._claim_auto_link(pid, bytes(data)) is False:
                return      # refused by autorouting: NET/ROM binary data never goes to the CLI
        if self.l3_link is not None:
            self._l3_rx(pid, bytes(data))
            return
        """ Link/Node-DIGI """
        if self.is_link:
            self.LINK_rx_buff.buffer_write(data)
            self.exec_cli(data)
            return
        if pid != 0xF0 and getattr(self, 'cli_remote', True) and getattr(self, 'pipe', None) is None:
            self._drop_no_text(pid, data)
            return
        """ COMP: unpack, handle //COMP and #HUF# lines (text only; a link/digi passes it on unchanged) """
        triggers = self._rx_triggers_allowed()      # GCV-61: FT headers and COMP requests only where one is expected
        if self.comp is not None and int(self._rx_pid) == 0xF0:
            data = self._comp_rx(data, requests=triggers)
            if not data:
                return
        """ BBS/PMS-FWD """
        if self._bbsFwd_rx(data):
            self._fwd_rx_gap()
            return
        """ FT """
        data = ft_discard_rx(self, data)    # FT-QSO1: block rests of an aborted DIDADIT reception
        if not data:
            self.rx_buf_last_data = bytearray()
            self._fwd_rx_gap()
            return
        if triggers:
            self._ft_check_incoming_ft(data)
        if self._ft_handle_rx(data):
            self.rx_buf_last_data = bytearray()
            self._fwd_rx_gap()
            return
        """ Remote Monitor """
        data = self._prp_rx(data)
        if not data:
            self.rx_buf_last_data = data
            self._fwd_rx_gap()
            return
        self._send_gui_QSO_rx(data)
        """ Station ( RE/DISC/Connect ) Sting Detection """
        self._set_dest_call_fm_data_inp(data)
        """ Save last Frame """
        self.rx_buf_last_data = data
        self._add_rx_raw(data)          # for BBS-FWD-INIT (AutoConnTask)
        """ CLI """
        self.exec_cli(data)
        return

    def _drop_no_text(self, pid: int, data):
        """ NETROM-104 (KOORDINATION, operation 2.127.63): only text (PID 0xF0) is input for the CLI, the BBS and
        file transfers. A neighbour node the autorouting refused (or with routing off) kept sending L3, IP (0xCC)
        or ARP (0xCD) frames on its connection to the node call: they were read as commands, the command log
        counted them as unknown and security warned of probing (cmd_probe). Now dropped, counted per connection,
        one line a minute. The connection stays (a refused neighbour is decided again after a config change). """
        self.rx_no_text_count = getattr(self, 'rx_no_text_count', 0) + 1
        log_throttled(logger, logging.WARNING, ('conn_no_text', str(self.uid), int(pid)),
                      f"Conn {self.uid}: I-frame with PID 0x{int(pid):02X} from {self.to_call_str} is no text, "
                      f"not for the CLI, dropped ({len(data)} bytes, {self.rx_no_text_count} so far)")

    #############################
    # Routing Interlink (NET/ROM, INP, FlexNet)
    def _claim_l3_link(self):
        """ Ask the routing engine whether this incoming connection is a node interlink """
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        if get_engine is None:
            return
        try:
            engine = get_engine()
            if engine is not None:
                self.l3_link = engine.claim_incoming_link(self)
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing claim_incoming_link error: {ex}", exc_info=True)
            self.l3_link = None

    def _claim_auto_link(self, pid: int, data: bytes):
        """ Routing autorouting (TNN L4AUTO): unknown neighbour sends NET/ROM / FlexNet frames.
        Returns the engine (claimed), False (refused, frame is dropped) or None (not routing). """
        get_engine = getattr(self._popt_handler, 'get_routing_engine', None)
        engine = get_engine() if get_engine else None
        claim = getattr(engine, 'claim_auto_link', None)
        if claim is None:
            return None
        try:
            result = claim(self, pid, data)
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing claim_auto_link error: {ex}", exc_info=True)
            return None
        if result:
            self.l3_link = result
            self.hist_claimed()
        return result

    def hist_claimed(self):
        """ PRIO 118b: claimed after the connect - the CONN entry of the history gets the ROUTER icon (once) """
        cm = getattr(getattr(self, '_popt_handler', None), 'connection_manager', None)
        claimed = getattr(cm, 'conn_hist_claimed', None)
        if callable(claimed):
            claimed(self)

    def set_l3_link(self, handler):
        """ Mark (outgoing) connection as node interlink. No CLI is used on it.
            B1 (KOORDINATION): while a routing link we call is being set up, N2 is at most
            engine.link_max_sabm(conn) (DEV-NetRom: 5 SABM per try, 0 = the port's N2). TNN called a dead
            neighbour 93 times an hour; PoPT with N2 20 and the link manager's endless retries about twice as
            often. The port's N2 comes back when the link is up (change_l3_state). """
        self.l3_link = handler
        if handler is None or self.is_incoming_conn or self.l3_state_id not in (1, 2):
            return
        get_engine = getattr(getattr(self, '_popt_handler', None), 'get_routing_engine', None)
        try:
            engine = get_engine() if get_engine else None
            ask = getattr(engine, 'link_max_sabm', None)
            most = max(0, int(ask(self) or 0)) if ask is not None else 0
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing link_max_sabm error: {ex}")
            most = 0
        if 0 < most < int(self.parm_N2):
            self._n2_after_setup = self.parm_N2
            self.parm_N2 = most

    def send_l3_frame(self, payload: bytes, pid: int = 0xCF):
        """ Queue one L3 frame. Each frame is sent as one I-frame with its own PID;
        frames > 256 bytes as PID 0x08 segments (TNN i3tolnk()). """
        if not payload:
            return False
        frames = segment(pid, payload)
        if not frames:
            return False
        self._tx_buf_l3.extend(frames)
        return True

    @property
    def l3_tx_queue_len(self):
        return len(self._tx_buf_l3)

    def _l3_rx(self, pid: int, data: bytes):
        if pid == PID_SEGMENT:
            frame = self._l3_pid8.rx(data)
            if frame is None:
                return
            pid, data = frame
        try:
            self.l3_link.on_l3_frame(self, pid, data)
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing on_l3_frame error: {ex}", exc_info=True)

    def _l3_link_event(self, up: bool):
        handler = self.l3_link
        if handler is None:
            return
        try:
            if up:
                handler.on_l3_link_up(self)
            else:
                handler.on_l3_link_down(self)
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing link event error: {ex}", exc_info=True)

    def _l3_link_reset_event(self):
        handler = getattr(self.l3_link, 'on_l3_link_reset', None)
        if handler is None:
            return
        try:
            handler(self)
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing link reset error: {ex}", exc_info=True)

    #############################
    # I/O Buffer Helper
    def clear_tx_buff(self):
        self.tx_buf_rawData.buffer_clear()
        comp = getattr(self, 'comp', None)
        if comp is not None:
            comp.clear()                # COMP-FILL: carried user text goes with the buffer
        #self._tx_buf_prio_Rest = bytearray()
        #self._tx_buf_prio_Q: list[bytes] = []

    #############################
    # AX25 Frame Buffer Handling
    def delUNACK(self):
        if ((self._nr - 1) % self.modulo) in self.tx_buf_unACK.keys():
            self._del_unACK_buf()
            if not self.tx_buf_unACK:
                if not self._is_resented:
                    self._set_autoMaxFrameScore(True)
                self._is_resented = False
                self.set_T1(stop=True)
                self.set_T2(stop=True)
                return True
            self.set_T1()
        return False

    def _del_unACK_buf(self):
        if self._nr == -1:  # Check if right Packet
            return
        acked = []
        gone = []
        for i in list(self.tx_buf_unACK.keys()):
            if i == self._nr:
                break
            gone.append(self.tx_buf_unACK.pop(i))
            self._nr_err_resets = 0         # progress: an N(R) error before was a single one (_nr_error)
            self._frmr_no_progress = 0      # progress: FRMR resets before were no loop (frmr_reset_loop)
            self._peer_reset_bundles = 0    # R53 progress: peer resets before were no loop (peer_reset_loop)
            self._peer_reset_slow = False   # R53 careful restart over: the normal window again
            # RTT
            self.RTT_Timer.rtt_rx(i)
            acked.append(i)
        if gone and self.tx_buf_2send:
            # a repeat still waiting to go (REJ 0 queued 0..n, then REJ 2 / RR 2 came): acknowledged, it does not go -
            # the peer would see N(S) < V(R), out of sequence, maybe another REJ (PLAN-PROTOKOLL>AX25-35 KANN)
            self.tx_buf_2send = [f for f in self.tx_buf_2send if not any(f is pac for pac in gone)]
        # TX confirmation: one sample per acknowledgement, from the newest frame it covers (AX.25 2.2 takes one
        # round trip per ack; one per frame of a burst weighed the same answer k times, Plan-Protokoll KANN)
        for i in acked:
            self._end_sample(i, sample=i == acked[-1])

    def resend_SREJ(self, pf: bool):
        """ SREJ N(R): repeat only frame N(R). With P/F = 1 it also acknowledges up to N(R) - 1, with 0 nothing
            (AX.25 2.2 4.3.2.4). Only on modulo-128 links (R22a): a modulo-8 link ignores SREJ as before. """
        if self.modulo != 128:
            logger.debug(f"Conn {self.uid}: SREJ on a modulo-8 link ignored")
            return
        self.n2 = 0
        if pf:
            self.delUNACK()
        pac = self.tx_buf_unACK.get(self._nr)
        if pac is None:
            return
        pac.ctl_byte.nr = self.vr
        pac.ctl_byte.pf = False                 # R42: a repeat never carries P (the enquiry is RR P)
        pac.ctl_byte.IcByte()                   # monitor text without P
        if pac not in self.tx_buf_2send:
            pac._never_sent = False             # it went out before (_acks_unsent)
            self.tx_buf_2send.append(pac)
        if self.diag is not None:
            self.diag.event('resend', count=1, ns_from=int(self._nr), ns_to=int(self._nr), why='srej')
        link_timing.of(self).repeats += 1       # P99 (2)
        self._karn_discard(self._nr)            # Karn: no RTT sample from a repeated frame
        self._paclen_auto_repeat((pac,))
        self.set_T1()
        self._is_resented = True

    def resend_unACK_buf(self, max_pac=None):
        if not self.tx_buf_unACK:
            return

        if max_pac is None:
            max_pac = self.parm_MaxFrame

        index_list = list(self.tx_buf_unACK.keys())
        for i in range(min(max_pac, len(index_list))):
            pac = self.tx_buf_unACK[index_list[i]]
            pac.ctl_byte.nr = self.vr
            pac.ctl_byte.pf = False             # R42: a repeat never carries P (the enquiry is RR P)
            pac.ctl_byte.IcByte()               # monitor text without P
            if not any(frame is pac for frame in self.tx_buf_2send):
                pac._never_sent = False         # it went out before (_acks_unsent)
                # AX-D4 (Testwache, R42): a second REJ (or a copy of the first) before we sent: the frames already
                # wait for the repeat - once is enough, not twice in the same burst
                self.tx_buf_2send.append(pac)
            self._karn_discard(index_list[i])   # Karn: no RTT sample from a repeated frame
        link_timing.of(self).repeats += min(max_pac, len(index_list))      # P99 (2)
        self._paclen_auto_repeat([self.tx_buf_unACK[k] for k in index_list[:max_pac]])
        if self.diag is not None:
            count = min(max_pac, len(index_list))
            self.diag.event('resend', count=count, ns_from=int(index_list[0]), ns_to=int(index_list[count - 1]),
                            why=self.__dict__.get('_diag_why', '') or 'other')

        self.set_T1()
        # Auto Max-Frame
        self._set_autoMaxFrameScore(False)
        self._is_resented = True

    #############################
    # GUI I/O
    def _send_gui_QSO_tx(self, data: bytes):
        """ to QSO (TX-Echo)"""
        if self.ft_obj or self.pipe or self.app_bind is not None:
            return
        data = qso_secret.mask_tx(self, data)   # BBS>CORE-27: a secret line the station sends is '***' in the QSO
        boxmail_tap(self, 'TX', data)       # R62b: the core's box mail hub (one flag check while off)
        conv_tap(self, 'TX', data)         # PRIO 113: converse mark of the channel button
        self.rx_tx_buf_guiData.buffer_write(('TX', data, _ch_of(self)))


    def _send_gui_QSO_rx(self, data: bytes):
        """ to QSO (RX Date to QSO)"""
        if self.ft_obj or self.pipe or self.app_bind is not None:
            return
        data = qso_secret.mask(self, data)  # SECURITY-753: a password line the CLI asked for is '***' in the QSO
        boxmail_tap(self, 'RX', data)       # R62b: the core's box mail hub (one flag check while off)
        conv_tap(self, 'RX', data)         # PRIO 113: converse mark of the channel button
        self.rx_tx_buf_guiData.buffer_write(('RX', data, _ch_of(self)))

    def _send_gui_QSO_sysMsg(self, data: str):
        """ Sys Msg to QSO with Timestamp """
        self.rx_tx_buf_guiData.buffer_write(('SYS', data, _ch_of(self)))

    def send_sys_Msg_to_gui(self, data: str):
        """ to QSO Connect Status (Link Setup, Disconnected, ...)"""
        if not data:
            return

        # the one logbook line for connection status messages (connection_manager does not log them again)
        LOG_BOOK.info(fmt_logbook(int(self.ch_index), self.my_call_str, data, self.uid, int(self.port_id)))

        self._send_gui_QSO_sysMsg(data)

    def send_gui_QSO_PRPstatus(self, data: str, tx: bool, no_eol=False):
        """ PRP Status Msg to QSO  """
        if tx:
            tag = TAG_QSO_PRP_STATUS_TX
        else:
            tag = TAG_QSO_PRP_STATUS_RX

        if no_eol:
            data = '\n' + data
        self.rx_tx_buf_guiData.buffer_write((tag, data, _ch_of(self)))

    #############################
    # Crone
    def exec_cron(self):
        """ DefaultStat.cron() """
        self._ctext_hold_cron()
        self._app_bind_tick()
        ###############################################
        """  DIGI / BBS / FT / CLI /LH Funktion """
        self._app_cron()
        self._app_cron_prp()
        """ Zustandstabelle Crone """
        self._l3_state_exec.cron()
        self._courtesy_cron()
        if self.l3_state_id == 0:
            self.conn_cleanup()
            return
        if self.l3_state_id == 1:
            if not self.tx_buf_ctl:
                self.change_l3_state(0)
            return
        if self._await_disco:
            self._wait_for_disco()
            return

    def _app_cron(self):
        if self._link_crone():   # DIGI / LINK Connection / Node Funktion
            return True
        if self._ft_cron():
            return True
        if self._bbsFwd_cron():
            return True
        if self._cron_cli():
            self._prp_cron()
            self._link_holder_cron()
        return True

    def _app_cron_prp(self):
        """ B1 (DEV-PRP): while the connection serves no CLI (link, transfer, forward, pipe) the PRP tasker
        stands, but a remote lock or a loss of rights still ends its subscriptions """
        if prp_may_run(self):
            return
        recheck = getattr(self.__dict__.get('_prp_remote'), 'recheck_rights', None)     # stand-ins without PRP
        if callable(recheck):
            recheck()

    #############################
    # CLI Stuff
    def _new_prp(self):
        """ the PRP instance for the partner called now (to_call_str): at the start, and again when the link went on
            from the node to its next hop (renew_prp, R83-2 D1) """
        if self.is_incoming_conn:
            uid = str(reverse_uid(self.uid))
            remote_uid = str(self.uid)
        else:
            uid = str(self.uid)
            remote_uid = str(reverse_uid(self.uid))
        prp_config = dict(uid=uid, remote_uid=remote_uid, to_call_str=str(self.to_call_str), conn_typ='ax25_l3')
        return PRPremote(self._popt_handler, prp_config, self)

    def _init_cli(self):
        del self.cli
        cli_key = self._stat_cfg.get('stat_parm_cli', getNew_station_cfg().get('stat_parm_cli', CLI_TYP_NO_CLI))
        if self._stat_cfg_borrowed or self.node_onward() or self.box_fwd_onward():
            # connection of a remote user (own call is not a PoPT station): it only links
            # through, the borrowed station CLI would answer the remote side (CLI ping-pong).
            # R49: every onward link the node builds (node_onward), also under a call of our own (sysop)
            # H48-BBS-6: the same for the onward link of the own box's forward over the own node
            cli_key = CLI_TYP_NO_CLI
        self.cli_type = str(cli_key)
        self.cli = CLI_OPT.get(cli_key, NoneCLI)(self)
        """
        cmds = []
        for k, cli in CLI_OPT.items():
            test_cli = cli(self)
            test_cli.init()
            cli_cmds = test_cli.get_cmds()
            for el in cli_cmds:
                if el not in cmds:
                    cmds.append(el)
            logger.debug(f"{k} : {cli_cmds}")

        logger.debug(f"All CLI CMDs : {sorted(cmds)}")
        """

    def _reinit_cli(self):
        if self.cli_type == CLI_TYP_TASK_FWD:
            #self.bbsFwd_init()
            return
        if self.pipe:
            return
        self._init_cli()
        if hasattr(self.user_db_ent, 'sys_pw_autologin') and not self.call_unproven \
                and getattr(self, 'call_by_line', False) is not True:
            # never for a call a node's line gave (fwd_connect; Security MUSS 36, KOORDINATION>AX25-44)
            if self.user_db_ent.sys_pw_autologin :
                self.cli.change_cli_state(state=6)
                return
        self.cli.change_cli_state(state=1)

    def start_cli(self):
        """ Incoming connection accepted (UA sent, S1): identification, C-text and prompt.
            U-6 (KOORDINATION 22.12.): on a port with auto routing the engine may ask to hold them back
            (engine.ctext_hold(conn) seconds, 0 = at once as before), because a node that calls in sends its first
            I-frame with PID 0xCF/0xCE and must not get text (TNN goes first). The first I-frame decides
            (_ctext_first_i): a node gets nothing, a person gets the text and then its input; without an I-frame
            the text goes out when the time is up (_ctext_hold_cron), after a DISC not at all. """
        hold = max(self._ctext_hold_s(), self._lp_hold_s())
        if hold > 0:
            self._ctext_hold_until = time.time() + hold
            return False
        return self.exec_cli()

    def _lp_hold_s(self) -> float:
        """ PRIO 112 (doc/protokolle/linkprobe_lmin.md 3.1): a known measurer's connect holds the C-text; every
            incoming connection opens the window for its first input line (a probe or a link request) for the
            port's hold time. Never raises: 0 = as before. """
        try:
            from core.link_probe import get_link_probe, LinkProbe
            probe = get_link_probe()
            if not probe._plain_ax25(self):
                return 0.0
            window = LinkProbe.port_hold_s(self.port_id)
            if window > 0:
                self._lp_first_until = time.time() + window
            return probe.hold(self)
        except Exception as ex:     # noqa: BLE001 - never breaks a connect
            logger.error(f"Conn {self.uid}: link probe hold error: {ex!r}")
            return 0.0

    def _lp_first_i(self, pid: int, data) -> bool:
        """ the first I-frame of an incoming connection, within its window: True = ours (not to the CLI) """
        until = self.__dict__.pop('_lp_first_until', None)
        if until is None or pid != 0xF0 or time.time() > until:
            return False
        try:
            from core.link_probe import get_link_probe, QUIET_MAX_S
            result = get_link_probe().first_line(self, bytes(data))
        except Exception as ex:     # noqa: BLE001 - the line goes on as before
            logger.error(f"Conn {self.uid}: link probe input error: {ex!r}")
            return False
        if result == 'probe':
            self._ctext_hold_until = None       # no C-text, no prompt, no CLI on this connection
            self._lp_quiet_until = time.time() + QUIET_MAX_S
            return True
        return result == 'req'

    def _ctext_hold_s(self) -> float:
        get_engine = getattr(getattr(self, '_popt_handler', None), 'get_routing_engine', None)
        try:
            engine = get_engine() if get_engine else None
            hold = engine.ctext_hold(self) if engine is not None and hasattr(engine, 'ctext_hold') else 0.0
            return max(0.0, float(hold or 0.0))
        except Exception as ex:
            logger.error(f"Conn {self.uid}: Routing ctext_hold error: {ex}", exc_info=True)
            return 0.0

    def _ctext_first_i(self, pid: int):
        """ first I-frame while the text is held: a node (PID 0xCF/0xCE, claimed or refused) gets no text, a
            person gets it now, before its input. PID 0x08 (segment of an L3 frame, TNN pid8frag) is no user input:
            still held, the next frame or the hold time decides (PLAN-PROTOKOLL>AX25-13 SOLL 1) """
        if pid == 0x08:
            return
        self._ctext_hold_until = None
        if pid not in (0xCF, 0xCE):
            self.exec_cli()

    def _ctext_hold_cron(self):
        quiet = self.__dict__.get('_lp_quiet_until')
        if quiet is not None and time.time() >= quiet and self.l3_state_id >= 5:
            self._lp_quiet_until = float('inf')     # once: the measurer keeps the probe link open, we end it
            self.conn_disco()
        until = self.__dict__.get('_ctext_hold_until')
        if until is None:
            return
        if self.l3_state_id < 5 or self.l3_link is not None:
            self._ctext_hold_until = None       # DISC within the hold time, or claimed: no text
            return
        if time.time() >= until:
            self._ctext_hold_until = None
            self.exec_cli()

    def exec_cli(self, inp=b''):
        """ CLI Processing like sending C-Text ... """
        if self.l3_link is not None:
            return False
        if self.__dict__.get('_lp_quiet_until') is not None:
            return False                        # answered link probe: no CLI (PRIO 112)
        if self.ft_obj:
            return False
        # if self.is_link:
        #     return False
        if self.pipe:
            return False
        if self.app_bind is not None:
            return False
        if not self.cli_remote:
            return False
        self.cli.cli_exec(inp)
        return True

    def prp_active(self) -> bool:
        """ B1 (DEV-PRP): may PRP run on this connection now (prp_may_run) """
        return prp_may_run(self)

    def _cron_cli(self):
        """ CLI Processing like sending C-Text ... """
        if self.__dict__.get('_ctext_hold_until') is not None:
            return False                        # the CLI has not started yet (U-6)
        if self.__dict__.get('_lp_quiet_until') is not None:
            return False                        # answered link probe: no CLI (PRIO 112)
        if self.ft_obj is not None:
            return False
        if self.is_link:
            return False
        if self.pipe is not None:
            return False
        if self.app_bind is not None:
            return False
        if self.l3_link is not None:
            return False
        self.cli.cli_cron()
        return True

    ##########################################################
    # PoPT Remote Protocol (PRP)
    def _prp_rx(self, data: bytes):
        """ Empfangene Daten durch PRP Decoder schieben und Rest zurück """
        # Sende Daten an PRP Decoder und erhalte Rest(nicht PRP Daten)
        rest_data_for_cli  = self._prp_remote.prp_rx(data)

        return rest_data_for_cli

    # == PRP - Remote Monitor I/O- PoPT Remote Protocol (PRP)
    def wants_remote_monitor(self) -> bool:
        """ N174 R2: True while the PRP remote monitor of this connection is on (and PRP may run here, B1) """
        if not prp_may_run(self):
            return False
        wants = getattr(self._prp_remote, 'wants_remote_monitor', None)
        return bool(wants()) if wants is not None else False

    def remote_monitor_update_tx(self, ax25frame_conf: dict):
        """
        Called fm port_handler.update_monitor()
        Sendet ax25-Frames für Remote Monitor an PRP - nicht während Link, FT, Forward oder Pipe (B1)
        """
        if not prp_may_run(self):
            return
        self._prp_remote.remote_monitor_update(ax25frame_conf)

    # == Tasker (loop)
    def _prp_cron(self):
        """ Tasker(loop) für PRP """
        if hasattr(self._prp_remote, 'tasker'):
            self._prp_remote.tasker()
            return True
        return False

    ##########################################################
    # BBS_FWD Stuff
    def bbsFwd_init(self):
        if self.bbs_connection:
            return False
        bbs = self._popt_handler.get_bbs()
        if bbs is None:
            logger.error("PMS: bbs is None")
            return False
        self.bbs_connection = bbs.init_tx_fwd(self)
        if self.bbs_connection is None:
            logger.error("PMS: bbs_connection is None")
            return False
        return True

    def bbsFwd_start_reverse(self):
        if self.cli.stat_identifier is None:
            logger.error("PMS: cli.stat_identifier is None")
            return False
        if self.cli.stat_identifier.typ != 'BBS':
            logger.error("PMS: cli.stat_identifier.typ != 'BBS'")
            return False
        if self.cli.stat_identifier.e:
            logger.error("PMS: cli.stat_identifier.e")
            logger.error(f"{self.cli.stat_identifier.typ}")
            return False
        bbs = self._popt_handler.get_bbs()
        if bbs is None:
            logger.error("PMS: _bbs is None")
            return False
        self.bbs_connection = bbs.init_rev_fwd_conn(self)
        if self.bbs_connection is None:
            logger.error("PMS: bbs_connection is None")
            return False
        # print("Done: bbsFwd_start_reverse")
        return True

    def bbsFwd_start(self):
        """
        if self.cli.stat_identifier is None:
            logger.error("PMS: cli.stat_identifier is None")
            return False
        if self.cli.stat_identifier.typ != 'BBS':
            logger.error("PMS: cli.stat_identifier.typ != 'BBS'")
            return False
        if self.cli.stat_identifier.e:
            logger.error("PMS: cli.stat_identifier.e")
            logger.error(f"{self.cli.stat_identifier.typ}")
            return False
        """
        bbs = self._popt_handler.get_bbs()
        if bbs is None:
            logger.error("BBS: _bbs is None")
            return False
        if self.bbs_connection:
            logger.warning("BBS: bbs_connection not None. Manual Rev FWD Triggered ?")
            return False
        """
        if self.cli_type == "Task: FWD":
            logger.debug("BBS: Task Connection, no FWD Init needed.")
            return False
        """
        self.bbs_connection = bbs.init_fwd_conn(self)
        if self.bbs_connection is None:
            logger.error("BBS: bbs_connection is None")
            return False
        logger.debug("BBS: Done: bbsFwd start")
        return True

    def _bbsFwd_cron(self):
        if self.bbs_connection is None:
            return False
        self.bbs_connection.connection_cron()
        return True

    def _bbsFwd_rx(self, data):
        if self.bbs_connection is None:
            return False
        return self.bbs_connection.connection_rx(data)
        # return True

    def _bbsFwd_disc(self):
        if self.bbs_connection is None:
            return False
        self.bbs_connection.end_conn()
        return True

    #############################
    # Proto PIPE (the endpoint gets the data as app binding)
    def set_pipe(self, pipe_cfg=None):
        self.cli      = NoneCLI(self)
        self.cli_type = CLI_TYP_PIPE
        if not pipe_cfg:
            pipe_cfg = POPT_CFG.get_pipe_CFG().get(f'{self.own_port.port_id}-{self.my_call_str}', getNew_pipe_cfg())
        # S6: the pipe manager (DEV-Core) builds backend, channel and ConnPipeEndpoint and binds it (app binding);
        # PacLen/MaxFrame of the pipe and the DX mode (X11: set_app_bind) are done by the endpoint's attach
        attach = getattr(getattr(self._popt_handler, 'pipe_manager', None), 'attach_to_conn', None)
        if attach is None:
            logger.error(f"Conn {self.uid}: no pipe manager, pipe not set")
            return False
        try:
            return bool(attach(self, pipe_cfg))
        except Exception as ex:
            logger.error(f"Conn {self.uid}: set_pipe failed: {ex!r}", exc_info=True)
            return False

    ##########################################################
    # App binding (TNC2 emulator, DEV-TNC, B-0188/B-0191/B-0198)
    def set_app_bind(self, binder) -> bool:
        """ Exactly one binding: not together with pipe, file transfer or a routing link. """
        if binder is not None and (self.pipe is not None or self.ft_obj is not None
                                   or self.ft_queue or self.l3_link is not None):
            logger.warning(f'Conn {self.uid}: app binding refused (pipe/FT/link active)')
            return False
        if binder is not None:
            self._dx_undo()     # DX mode: the TNC2 emulator is not capped (X11)
        self.app_bind = binder
        return True

    def _app_bind_tick(self):
        """ optional tick(conn) of the app binder in the port thread (pipe endpoint S3: RX rest, RNR, TX) """
        tick = getattr(getattr(self, 'app_bind', None), 'tick', None)
        if tick is None:
            return
        try:
            tick(self)
        except Exception as ex:     # never break the L2 thread
            logger.error(f'Conn {self.uid}: app binding tick failed: {ex!r}')

    def _app_bind_rx(self, data):
        try:
            self.app_bind.on_rx(self, bytes(data))
        except Exception as ex:     # never break the L2 thread
            logger.error(f'Conn {self.uid}: app binding rx failed: {ex!r}')

    def app_params(self, n2=None, maxframe=None, irtt_ms=None, t2_s=None, t3_s=None):
        """ Link parameters set by an app (TNC2 emulator N/O/F/@T2/@T3). """
        if n2 is not None:
            self.parm_N2 = max(1, int(n2))
        if maxframe is not None:
            self.parm_MaxFrame = min(7, max(1, int(maxframe)))
            self.parm_MaxFrameAuto = False
        if irtt_ms is not None:
            self.IRTT = max(50.0, float(irtt_ms))
        if t2_s is not None:
            self._parm_T2 = max(0.0, float(t2_s))
        if t3_s is not None:
            self._parm_T3 = max(1.0, float(t3_s))

    def del_pipe_fm_conn(self):
        """ pipe removed in the settings: the link stays, the CLI comes back (in the port thread) """
        self._port_job(self._del_pipe_now, (), key='del_pipe')

    def _del_pipe_now(self):
        bind = self.app_bind
        if isinstance(bind, ConnPipeEndpoint):
            bind.detach(self, 'pipe removed')
            self._reinit_cli()

    ########################################
    # File Transfer
    def _rx_triggers_allowed(self) -> bool:
        """ GCV-61 (KOORDINATION>PRP-159/160, user rule): a file transfer header (#BIN#/AutoBIN, #DIDADIT#, YAPP
        SI/RI; 7PLUS parts are collected from stored mails, 7plus.md, not here) or a COMP request (//COMP 1,
        #HUF:ON#) of the peer starts something only where one is expected - in the command state of the CLI, or
        while an own command waits for the file (FS PUT / UPLOAD: the upload grant). Never in a mail text,
        Converse, a chat, a game, the lobby or another text state: there it stays text and goes on to the CLI.
        A connection whose peer no CLI serves (the operator's terminal, or an object without a state machine)
        takes them as before. A CLI state that is there but cannot be read counts as not expected (fail closed). """
        cli = getattr(self, 'cli', None)
        name = getattr(cli, 'cli_name', None)
        if name in _TRIGGER_QUIET_CLIS:
            return False                    # Converse, MCast chat, a converse link: every line is chat
        state = getattr(cli, 'state_index', _NO_CLI_STATE)
        if state is _NO_CLI_STATE or isinstance(cli, NoneCLI):
            return True
        try:
            state = int(state)
        except (TypeError, ValueError):
            return False
        if state == _TRIGGER_CLI_STATE:
            return True
        return pending_grant(self) is not None

    def _ft_check_incoming_ft(self, data):
        if self.app_bind is not None:
            return
        if self.ft_obj is None:
            ret = ft_rx_header_lookup(data=data, last_pack=self.rx_buf_last_data)
            if ret:
                self.ft_obj = ret
                self.ft_obj.connection = self

    def _ft_handle_rx(self, data: b''):
        if self.ft_obj is None:
            return False
        return self.ft_obj.ft_rx(data)

    def _ft_cron(self):
        if self._ft_queue_handling():
            # if self._gui is not None:
            #     self._gui.on_channel_status_change()
            return self.ft_obj.ft_crone()
        return False

    def _ft_queue_handling(self):
        if self.app_bind is not None:
            return False                # B-0198: no file transfer while an app owns the data stream
        if self.ft_obj is not None:
            self.ft_obj: FileTransport
            # if self.ft_obj.pause:
            #     return False
            if self.ft_obj.done:
                # print(f"FT Done - rest: {self.ft_obj.ft_rx_buf}")
                # self.rx_buf_rawData += bytes(self.ft_obj.ft_rx_buf)
                self._send_gui_QSO_rx(self.ft_obj.ft_rx_buf)
                self.ft_obj = None
                if self.ft_queue:
                    self.ft_obj = self.ft_queue[0]
                    self.ft_queue = self.ft_queue[1:]
                    return True
                return False
            return True

        if self.ft_queue:
            self.ft_obj = self.ft_queue[0]
            self.ft_queue = self.ft_queue[1:]
            return True
        return False

    def ft_reset_timer(self, conn_uid: str):
        if self.ft_obj is not None:
            #print(f"ft_resetRNR: conn_uid {conn_uid}")
            #print(f"ft_resetRNR: rev conn_uid {reverse_uid(conn_uid)}")
            #print(f"ft_resetRNR: self.uid {self.uid}")
            if conn_uid != self.uid and reverse_uid(conn_uid) != self.uid:
                #print(f"ft_resetRNR:SET! ")
                self.ft_obj.ft_set_wait_timer()

    #######################
    # Link Holder
    def _link_holder_reset(self):
        if self.link_holder_on:
            self.link_holder_timer = time.time() + (self.link_holder_interval * 60)

    def _link_holder_cron(self):
        if self.link_holder_on:
            if self.link_holder_timer < time.time():
                self.link_holder_timer = time.time() + (self.link_holder_interval * 60)
                encoding = conn_encoding(self, 'UTF-8')     # R83-1 B6: the hand choice of the channel first
                self.tx_buf_rawData.buffer_write(self.link_holder_text.encode(encoding, 'ignore'))

    ###############################
    # LINKS Linked/DIGI Connections
    def _link_crone(self):
        if self.is_link and self.LINK_Connection is not None:
            other = self.LINK_Connection
            to_other = self.LINK_rx_buff.buffer_flush()
            to_self = other.LINK_rx_buff.buffer_flush()
            if to_other or to_self:
                # CORE-325: the link of a Telnet user - the station's CP437 / Latin-1 to the UTF-8 client and back
                bridge, self_is_telnet = link_charset(self, other)
                if bridge is not None:
                    # the station's way first: its umlauts of this round decide for the input of the same round
                    if self_is_telnet:
                        to_self = bridge.down(to_self)
                        to_other = bridge.up(to_other)
                    else:
                        to_other = bridge.down(to_other)
                        to_self = bridge.up(to_self)
            other.tx_buf_rawData.buffer_write(to_other)
            self.tx_buf_rawData.buffer_write(to_self)
            return True
        return False

    def new_link_connection(self, conn):
        if conn is None:
            return False
        if conn.uid in self._popt_handler.connection_manager.link_connections.keys():
            conn.change_l3_state(4)
            conn.zustand_exec.tx()
            return False
        if self.is_link_remote:
            self.my_call_str = str(conn.my_call_str)
            if conn.port_id:
                digi_call = f'{conn.my_call}-{conn.port_id}'
            else:
                digi_call = str(conn.my_call_str)
            self.my_call_str = digi_call
            # self.ax25_out_frame.digi_call = str(conn.my_call_str)
            self.digi_call = digi_call
            logger.debug(f"Link connection {conn.uid}: remote link, digi call {digi_call}")
            self._popt_handler.connection_manager.link_connections[str(conn.uid)] = conn, ''
        else:
            logger.debug(f"Link connection {conn.uid}: local link")
            self._popt_handler.connection_manager.link_connections[str(conn.uid)] = conn, conn.my_call_str

        self._comp_end_for_link()
        self.LINK_Connection = conn
        self.is_link = True
        #   self.cli = cli.cliMain.NoneCLI(self)  # Disable CLI
        if (self.node_onward() or self.box_fwd_onward()) and self.__dict__.get('cli_type') != CLI_TYP_NO_CLI:
            # R49 (KOORDINATION, Security SOLL after H48-BBS-6): built under a call of our own (the sysop connects on
            # over the own node, the box's forward), so set_station_cfg found that station and its CLI read every
            # line of the partner (exec_cli of a link): e.g. '//Q' got 'Connect duration' back, a BBS SID went to
            # the BOX CLI as an incoming forward. The user types at the other end of the link.
            logger.info(f"Link connection {self.uid}: onward link of the node, no CLI")
            self._init_cli()
        return True

    def node_onward(self) -> bool:
        """ R49: this connection is an onward link the node built for a user at the other end of the link
            (AX25Port.build_new_connection with link_conn: node CLI 'C', routing connect, NET/ROM L4 -> L2, the
            managed digi): it only links through and never runs a CLI of its own, whatever its call """
        return self.__dict__.get('is_link_remote') is True

    def box_fwd_onward(self) -> bool:
        """ H48-BBS-6: this connection is the onward link that the own node built for the own box's outgoing forward
            (core/routing/local_link.connect_outgoing): linked to a local link target whose wire is the box uplink
            that waits for the onward connect. Object references only, never a call or a text. """
        try:
            link = self.__dict__.get('LINK_Connection')
            if not self.__dict__.get('is_link') or link is None:
                return False
            check = getattr(link, 'is_local_link', None)
            if not callable(check) or check() is not True:
                return False
            uplink = getattr(link, '_wire', None)
            return uplink is not None and getattr(uplink, 'onward_detect', False) is True \
                and getattr(uplink, '_wire', None) is link
        except Exception:      # half built link: no special case, the station CLI stays (as before)
            return False

    def new_digi_connection(self, conn):
        #print(f"Conn newDIGIConn: UID: {conn.uid}")
        logger.debug(f"Conn newDIGIConn: UID: {conn.uid}")
        if conn is None:
            #print("Conn ERROR: newDIGIConn: not conn")
            logger.error("Conn ERROR: newDIGIConn: not conn")
            return False
        if self.uid in list(self._popt_handler.connection_manager.link_connections.keys()):
            self.change_l3_state(4)
            self._l3_state_exec.tx()
            logger.error("Conn ERROR: newDIGIConn: self.uid in self._port_handler.connection_manager.link_connections")
            logger.error(f"{self.uid} - {self._popt_handler.connection_manager.link_connections.keys()}")
            return False
        self.digi_call = str(conn.digi_call)
        self._popt_handler.connection_manager.link_connections[str(self.uid)] = self, str(conn.digi_call)
        # self._port_handler.link_connections[str(reverse_uid(self.uid))] = conn, str(conn.digi_call)

        self.LINK_Connection = conn
        conn.LINK_Connection = self
        self.is_link = True
        ###############################
        # Del Digi Conn
        # self.own_port.delete_digi_conn(conn.uid)
        # conn.own_port.delete_digi_conn(self.uid)


        #   self.cli = cli.cliMain.NoneCLI(self)  # Disable CLI
        # print("new_digi TX CONN ")
        return True

    def link_disco(self, reconnect=True):
        """ This link ends: end or free the linked side. The linked side may be on another port (digi, link
        to another port) or belong to NET/ROM: it is told by jobs done in its own port loop (D6/S7). """
        link = self.LINK_Connection
        if not self.is_link or link is None:
            return
        if link.l3_state_id in [1, 2]:
            # the other side is still being set up: dropped without DISC
            self._end_linked_side(link, 'link ended during setup')
            self.del_link()
            return
        if not self.is_link_remote and l4_uplink_in_setup(link):
            # GCV-50: 'C <node>' over NET/ROM cancelled before its circuit is up (any input, TNN): both sides
            # unlinked at once - its late connect ack, the target's C-text and its end reach the user no more
            self._end_linked_side(link, 'link ended during setup', unlink=True)
            self.del_link()
            return
        if not self.is_link_remote:
            self._end_linked_side(link, 'link ended')
            return
        self._popt_handler.connection_manager.del_link(link.uid)
        if self.is_digi:
            self._end_linked_side(link, 'digi link ended', unlink=True)
        elif reconnect:
            # a user connected out of our CLI: back to the CLI of that link
            if getattr(link, 'downlink', False) is True:
                pass        # GCV-51: the downlink's end ends the circuit; the user's node says the reconnect
            elif all((hasattr(link, 'send_sys_Msg_to_gui'), hasattr(link, 'my_call_str'))):
                # TODO ?? Why to LINKCONN GUI ?  CHANNEL ?
                back_to = AX25Conn._reconnect_name(link)      # unbound: stand-ins of tests
                link.send_sys_Msg_to_gui(f'*** Reconnected to {back_to}')
                self.send_to_link(f'\r*** Reconnected to {back_to}\r'.encode('ASCII', 'ignore'))
            self._linked_cli_state(link, 1, prompt=True, unlink=True)
        elif hasattr(link, 'request_unlink'):
            link.request_unlink()
        else:
            link.del_link()

    @staticmethod
    def _reconnect_name(link) -> str:
        """ MX-2 (KOORDINATION: at the node what TNN does): back at the node the user reads ALIAS:NODECALL, as TNN
            (recmsg) and PoPT's L4 path (NetRomL4Session._node_str) say it. Only when the user's station is the
            node call and the routing engine has an alias; otherwise the station call as before. """
        from ax25.ax25_netrom.codec import norm_call
        call = str(link.my_call_str)
        handler = getattr(link, '_popt_handler', None) or getattr(getattr(link, 'own_port', None), 'popt_handler', None)
        try:
            get_engine = getattr(handler, 'get_routing_engine', None)
            engine = get_engine() if get_engine else None
            alias, node = getattr(engine, 'alias', ''), getattr(engine, 'node_call', '')
            # compared as engine.ctext_hold does: upper case, '-0' = no SSID (PLAN-PROTOKOLL>AX25-13 SOLL 2)
            if isinstance(alias, str) and alias and isinstance(node, str) and node and norm_call(node) == norm_call(call):
                return f'{alias}:{node}'
        except Exception as ex:
            logger.error(f"Reconnect to {call}: routing engine error: {ex}")
        return call

    # The linked side is an AX25Conn (jobs in its port loop) or a NET/ROM L4 session (DEV-NetRom D6: its
    # conn_disco is safe from any thread) or a stand-in: without the request_* methods the old direct calls.
    @staticmethod
    def _end_linked_side(link, reason, unlink=False):
        request = getattr(link, 'request_link_disco', None)
        if request is not None:
            request(reason, unlink=unlink)
            return
        if link.l3_state_id in (1, 2) and hasattr(link, 'set_T1'):
            link.set_T1(stop=True)
            link.change_l3_state(0)
        else:
            link.conn_disco()
        if unlink:
            link.del_link()

    @staticmethod
    def _linked_cli_state(link, state, prompt=False, unlink=False):
        request = getattr(link, 'request_cli_state', None)
        if request is not None:
            request(state, prompt=prompt, unlink=unlink)
            return
        if unlink:
            link.del_link()
        link.cli.change_cli_state(state)
        if prompt:
            link.cli.send_prompt()

    # ##############
    # D6 (S7): jobs from other threads. Each one is done in the port loop of this link (port.request_conn_task):
    # at once when the caller is in that thread already or no port loop runs. Thread-safe.
    def _port_job(self, fn, args=(), key=None) -> bool:
        request = getattr(self.own_port, 'request_conn_task', None)
        if request is None:
            # stand-in ports (tests)
            fn(*args)
            return True
        return request(self, fn, args, key)

    def request_link_disco(self, reason='', unlink=False) -> bool:
        """ The linked side (digi, link, L4 circuit) ended: end this link too. Still being set up (state 1, 2):
        dropped without DISC, else DISC after the queued data (once: never the hard end of a second call). """
        return self._port_job(self._link_disco_now, (str(reason), bool(unlink)), key='link_disco')

    def _link_disco_now(self, reason='', unlink=False):
        state = self.l3_state_id
        logger.debug(f"Conn {self.uid}: end, linked side ended ({reason}), state {state}")
        if state in (1, 2):
            self.set_T1(stop=True)
            self.change_l3_state(0)
        elif state and state != 4 and not self._await_disco:
            self.conn_disco()
        if unlink:
            self.del_link()

    def request_conn_disco(self, reason='') -> bool:
        """ DISC after the queued data, in every state (also while being set up); once. """
        return self._port_job(self._conn_disco_now, (str(reason),), key='conn_disco')

    def _conn_disco_now(self, reason=''):
        state = self.l3_state_id
        logger.debug(f"Conn {self.uid}: disconnect ({reason}), state {state}")
        if state and state != 4 and not self._await_disco:
            self.conn_disco()

    def request_cli_state(self, state, text='', prompt=False, unlink=False) -> bool:
        """ CLI of this link to state (e.g. 1 after a link or L4 circuit ended, 5 while linked): in this order
        unlink (del_link), change_cli_state, text, prompt. Dropped when the link is gone. """
        return self._port_job(self._cli_state_now, (int(state), text, bool(prompt), bool(unlink)))

    def _cli_state_now(self, state, text='', prompt=False, unlink=False):
        if not self.l3_state_id:
            logger.debug(f"Conn {self.uid}: CLI state {state} dropped, link gone")
            return
        if unlink:
            self.del_link()
        self.cli.change_cli_state(state)
        if text:
            self.cli.send_output(text)
        if prompt:
            self.cli.send_prompt()

    def request_unlink(self) -> bool:
        return self._port_job(self.del_link, key='unlink')

    def request_rnr(self, on: bool, reason: str = 'app') -> bool:
        """ One busy reason on/off from any thread (AX25_RNR_HOEFLICHKEIT 3.1; 'app' pipe/app binder, 'digi'
            managed digi, 'ft', 'user', 'courtesy'). Per reason the last wish wins; done in the port loop.
            The order is (on, reason); a swapped call request_rnr('user', False) raises TypeError (R52-RNR-1:
            it set the reason 'False' and left the link silent in RNR). """
        _busy_args(reason, on, 'request_rnr(on, reason)')
        wishes = self.__dict__.setdefault('_rnr_wish', {})
        wishes[str(reason)] = bool(on)
        return self._port_job(self._rnr_now, (str(reason),), key='rnr_' + str(reason))

    def rnr_wanted(self, reason: str) -> bool:
        """ the reason is set, or its last request (not done yet) is on """
        wish = self.__dict__.get('_rnr_wish', {}).get(reason)
        return reason in self._reasons() if wish is None else wish

    def _rnr_now(self, reason='app'):
        wish = self.__dict__.get('_rnr_wish', {}).get(reason)
        if wish is not None:
            self.set_busy(reason, wish)

    def send_to_link(self, inp: b''):
        if not all((inp, self.is_link)):
            return
        self.LINK_Connection.tx_buf_rawData.buffer_write(inp)

    def del_link(self):
        """ Called in State.link_cleanup() """
        if self.LINK_Connection is not None:
            # print(f'LINK CLEANUP link_connections K : {self._port_handler.link_connections.keys()}')
            self.LINK_Connection = None
            self.is_link = False
        self._popt_handler.connection_manager.del_link(self.uid)

    def _link_cleanup(self):
        # self.link_disco()
        self.del_link()
        # self._port_handler.del_link(self.uid)

    # ##############
    # DISCO
    def conn_disco(self):
        """ 2'nd time called = HardDisco.
        State 1: the link is already down (the peer sent DISC and got UA, or DM; or it never came up). Like
        AX.25 2.2 (a disconnect request while disconnected sends no frame) and TNN: no own DISC after that. The
        cron takes the connection to state 0 once the UA is out. Before (TESTBBS>AX25-12): the BBS forward end
        called this from end_connection() of the peer's DISC, state 1 -> 4 sent a DISC right after the UA. """
        if self.l3_state_id == 1:
            self._bbsFwd_disc()
            self._await_disco = False
            return
        if self.l3_state_id >= 5 and not self.__dict__.get('l2_end_cause'):
            # NETROM-105: our own end; the routing tells why (l3_disco_why) when it asked for it
            why = self.__dict__.get('l3_disco_why') or ''
            self.l2_end_cause = f'own DISC: {why}' if why else 'own DISC'
        if self.l3_state_id:
            self._bbsFwd_disc()  # TODO return "is_"self.bbs_connection
            if self.l3_state_id in [2, 4] or self._await_disco or not getattr(self, 'tx_buf_unACK', None):
                # R42 (Testwache AX-D1/D2 rest): not with I frames open while the link waits to send them out. A
                # stopped T1 counts as run out in S5: after T2 every open frame went again at once, without REJ or
                # poll (radio model: I frame again 1.3 s after it went). T1 keeps running, its expiry polls
                self.set_T1(stop=True)
            # self.zustand_exec.tx(None)
            if self.l3_state_id in [2, 4] or self._await_disco:
                logger.debug('End Conn')
                self.send_DISC_ctlBuf()
                self._l3_state_exec.S1_end_connection()
            else:
                comp = getattr(self, 'comp', None)     # stubs without the attribute (tests) have no COMP
                if comp is not None:
                    comp.stop(before_disconnect=True)       # //COMP 0 / #HUF:NO# goes out before the DISC
                # PRP: subscriptions served on this link end now, stream data is dropped (it would hold the
                # DISC back as long as the monitor runs); user text still goes out
                self._prp_end_streams()
                if not self.is_tx_buff_empty:
                    self._await_disco = True
                    self._disco_low = self._tx_pending_bytes()
                    self._disco_deadline = time.time() + DISCO_FLUSH_S
                    # logger.debug("DISCO and buff not NULL !!")
                    """
                    print(f"DISCO and buff not NULL !! tx_buf_rawData: {self.tx_buf_rawData}")
                    print(f"DISCO and buff not NULL !! tx_buf_2send: {self.tx_buf_2send}")
                    print(f"DISCO and buff not NULL !! tx_buf_unACK: {self.tx_buf_unACK}")
                    """
                else:
                    self.change_l3_state(4)

    def _wait_for_disco(self):
        if self.is_tx_buff_empty:
            self._await_disco = False
            self.change_l3_state(4)
            return
        deadline = getattr(self, '_disco_deadline', 0.0)
        if not deadline:
            return
        # progress (fewer bytes left than ever before since the wish) starts the time again: a long text on a
        # slow link that runs is not cut; a source that keeps refilling makes no new minimum and is cut
        left, low = self._tx_pending_bytes(), getattr(self, '_disco_low', None)
        if left is not None and (low is None or left < low):
            self._disco_low = left
            self._disco_deadline = time.time() + DISCO_FLUSH_S
            return
        if time.time() >= deadline:
            logger.warning(f"{self.uid}: disconnect requested, no progress for {DISCO_FLUSH_S:.0f} s, "
                           f"{left if left is not None else '?'} bytes unsent - DISC")
            self._await_disco = False
            self.change_l3_state(4)

    def _tx_pending_bytes(self):
        """ Bytes still to send: raw CLI buffer, PRP buffers, L3 frames, unacknowledged I frames.
        None if it cannot be read (then the time from the disconnect wish applies, no progress counted). """
        try:
            left = self.tx_buf_rawData.length
            left += sum(len(data) for _pid, data in self._tx_buf_l3)
            left += sum(len(frame.payload) for frame in self.tx_buf_unACK.values())
            prp = getattr(self._prp_remote, 'tx_pending_bytes', None)
            if callable(prp):
                left += int(prp())
            comp = getattr(self, 'comp', None)
            if comp is not None:
                left += comp.pending_bytes()    # COMP-FILL: carried user text and control lines
            return left
        except (AttributeError, TypeError, ValueError) as ex:
            log_throttled(logger, logging.WARNING, f'disco_pending:{self.uid}',
                          f"{self.uid}: bytes left to send unreadable: {ex!r}")
            return None

    def _prp_end_streams(self):
        """ conn_disco: end PRP streams (remote monitor, log stream); a failure must not stop the disconnect """
        end = getattr(getattr(self, '_prp_remote', None), 'end_streams', None)
        if not callable(end):
            return
        try:
            end()
        except Exception as ex:
            log_throttled(logger, logging.WARNING, f'prp_end_streams:{self.uid}',
                          f"{self.uid}: ending PRP streams failed: {ex!r}")

    def conn_cleanup(self):
        # logger.debug(f"conn_cleanup: {self.uid}\n"
        #       f"state: {self.l3_state_id}\n")
        # self.bbsFwd_disc()
        self.cli.cli_conn_cleanup()
        if self.tx_buf_ctl:
            #logger.debug(f'NO CLeanup: {self.uid}: tx_buf_ctl')
            return
        if not self.rx_tx_buf_guiData.is_empty and not getattr(self, 'cleanup_force', False):
            #logger.debug(f'NO CLeanup: {self.uid}: rx_tx_buf_guiData')
            return
        if self.__dict__.get('_cleaned_up'):
            return      # done once already (B-0430: S0 and the port cron in the same round gave two log lines)
        self._cleaned_up = True
        if getattr(self, 'cleanup_force', False) is True and not self.rx_tx_buf_guiData.is_empty:
            drain_left_qso(self)        # GCV-104: nobody reads a removed object
        AX25Conn._pp_flush(self, final=True)
        self._link_cleanup()
        self._bbsFwd_disc()
        self._l3_link_event(up=False)
        prp_close = getattr(getattr(self, '_prp_remote', None), 'close', None)
        if callable(prp_close):
            try:
                prp_close()     # PRP log stream leaves the log hub (F3)
            except Exception as ex:
                logger.error(f"conn_cleanup {self.uid}: PRP close failed: {ex!r}", exc_info=True)
        self.own_port.del_connections(conn=self)
        self._popt_handler.connection_manager.end_connection(self)   # once per link (_cleaned_up)
        # TODO def is_conn_cleanup(self) -> return"

    def release_setup_held(self):
        """ the link is up (S2 accept): the held text goes out now, as if given right after the UA """
        held, self._setup_held = self.__dict__.get('_setup_held') or [], []
        for data, gui_echo, use_prp, from_cli in held:
            self.send_data(data, gui_echo=gui_echo, use_prp=use_prp, from_cli=from_cli)

    def end_connection(self, reconn=True):
        logger.debug(f"end_connection: {self.uid}")
        self._link_ended = True     # GCV-81: a SABM from now on is a new connection (AX25Port._ended_link_gone)
        _drop_setup_held(self)      # GCV-53: no link, the held text never goes (and was never shown as sent)
        boxmail_link_end(self)              # GCV-59: the box mail hub closes the channel (one flag check while off)
        self._bbsFwd_disc()
        self.ft_discard = None
        try:
            ft_link_end(self)   # the transfer and the queue end (history, FT log, UDB gate), ft_obj None
        except Exception as ex:
            # never costs the end of the link (Core R67): link_disco, T1 and vr/vs below must run
            logger.error(f"end_connection {self.uid}: ending the file transfer failed: {ex!r}", exc_info=True)
            self.ft_obj = None
            self.ft_queue = []
        self.link_disco(reconnect=reconn)
        self.set_T1()
        self.vr  = 0
        self.vs  = 0
        self._nr = -1

    """
    def reset_conn(self):
        # TODO .. Not Used anymore .. Delete ..
        # self._del_pipe()
        self._bbsFwd_disc()
        self.ft_queue = []
        if self.ft_obj:
            self.ft_obj.ft_abort()
        self.ft_obj = None
        # self.link_disco(reconnect=reconn)
        self.set_T1()
        self.vr = 0
        self.vs = 0
        self._port_handler.reset_connection(connection=self) # TODO .. Not Used anymore .. Delete ..
    """
    """
    def is_disco(self):
        if self.l3_state_id in [0, 1]:
            return True
        return False
    """

    def is_incoming_connection(self):
        return True if self.l3_state_id == 1 else False

    ######################################################################
    # Timer usw
    # RNR: busy reasons (doc/protokolle/AX25_RNR_HOEFLICHKEIT.md 3.1, R43). Several parts of PoPT make the link
    # busy (pipe/app, managed digi, file transfer, GUI button, channel courtesy). Before R43 they all switched one
    # flag and the last call won: one part ending released another that was still full. Now RNR goes out when the
    # first reason is set and RR when the last one goes; adding or removing one while others are set sends nothing.
    def _reasons(self) -> set:
        reasons = self.__dict__.get('_busy_reasons')
        if reasons is None:
            reasons = self._busy_reasons = set()
        return reasons

    def busy_reasons(self) -> tuple:
        """ the busy reasons that are set, in the order of rnr_courtesy.REASONS """
        reasons = self._reasons()
        return tuple(r for r in REASONS if r in reasons) + tuple(sorted(r for r in reasons if r not in REASONS))

    def set_busy(self, reason: str, on: bool):
        """ one busy reason on/off, in the port loop of this link. Called from another thread while the port loop
            runs, it goes there as a port job (request_rnr; spec 3.1, R52 decision 3): the set of reasons and the
            S frame buffer are only changed in the port thread """
        _busy_args(reason, on, 'set_busy(reason, on)')
        if self._busy_elsewhere():
            self.request_rnr(on, reason)
            return
        reasons = self._reasons()
        if on:
            if reason in reasons:
                return
            reasons.add(reason)
            if not self.is_RNR:
                self._rnr_enter()
            if reason == 'courtesy':
                self._courtesy_t3(True)
            logger.debug(f"Conn {getattr(self, 'uid', '')}: busy ({', '.join(self.busy_reasons())})")
            return
        if reason not in reasons:
            return
        reasons.discard(reason)
        if not reasons and self.is_RNR:
            self._rnr_leave()
        if reason == 'courtesy':
            self._courtesy_t3(False)
        logger.debug(f"Conn {getattr(self, 'uid', '')}: busy reason {reason} gone"
                     f"{' (' + ', '.join(self.busy_reasons()) + ' left)' if reasons else ', ready'}")

    def _courtesy_t3(self, on: bool):
        """ spec 3.4a: the reason 'courtesy' came (stretch a running T3) or went (a running T3 from now with the own
            value). T3 not running (T1 runs instead) stays so. """
        if not self.t3:
            return
        if on:
            self._courtesy_t3_stretch()
        else:
            self.t3 = float(self._parm_T3 + time.time())

    def _courtesy_t3_stretch(self):
        """ T3_eff = max(own T3, max_s + rr_min_s); a running T3 is never shortened. R52 decision 1: no peer T3 from
            the stored estimate (it would need a DB read in the port thread; max_s + rr_min_s covers the period) """
        cfg = self.courtesy_cfg()
        eff = max(float(self._parm_T3), float(cfg['rnr_courtesy_max_s'] + cfg['rnr_courtesy_rr_min_s']))
        self.t3 = max(float(self.t3 or 0), time.time() + eff)

    def _busy_elsewhere(self) -> bool:
        """ the port loop of this link runs in another thread than the caller """
        port = getattr(self, 'own_port', None)
        thread_of = getattr(port, '_port_thread', None)
        if thread_of is None or not getattr(port, '_loop_is_running', False):
            return False
        thread = thread_of()
        return thread is not None and thread is not threading.current_thread()

    def clear_busy(self):
        """ R52 decision 2 (spec 3.5): the link left information transfer (DISC, DM, N2, own link reset): every
            busy reason goes, nothing is sent; the courtesy timer stops. A source that is still busy sets its
            reason again on the next link (pipe, digi, file transfer ask again when they fill up) """
        timer = self.__dict__.get('_courtesy')
        if timer is not None:
            timer.drop(time.time())
        self.__dict__.pop('_rnr_wish', None)
        reasons = self._reasons()
        if reasons:
            logger.debug(f"Conn {getattr(self, 'uid', '')}: busy reasons dropped ({', '.join(self.busy_reasons())}),"
                         f" link left information transfer")
            reasons.clear()
        self.is_RNR = False

    def set_RNR(self):
        """ old callers (GUI button, file transfer until it moves to 'ft'): the reason 'user' """
        self.set_busy('user', True)

    def unset_RNR(self):
        self.set_busy('user', False)

    def _rnr_enter(self):
        """ first busy reason: RNR. Our own I frames still outstanding keep their T1 running (spec 3.4, 2.0
            2.4.4.1: a busy station may still send I frames): before R43 T1 was stopped and an outstanding frame
            waited for T3. Without outstanding frames T1 stops and T3 runs, as before. """
        if not self.is_RNR:
            self.send_RNR(pf_bit=self._final_pending())
            if not self.tx_buf_unACK:
                self.set_T1(stop=True)
                self.set_T3()
            self.is_RNR = True

            new_state = {
                5: 8,
                6: 14,
                7: 11,
                9: 10,
                12: 13,
                15: 16
            }.get(self.l3_state_id, None)
            if new_state:
                self.change_l3_state(new_state)

    def _final_pending(self) -> bool:
        """ R52-RNR-2: an S frame response with F (answer to a poll) still waits in tx_buf_ctl. The RNR/RR of a
            busy change replaces it and must keep the F, or the poll goes unanswered (spec 3.4, 2.2) """
        return any(not frame.ctl_byte.cmd and frame.ctl_byte.pf and frame.ctl_byte.flag in ('RR', 'RNR', 'REJ')
                   for frame in self.tx_buf_ctl)

    def _rnr_leave(self):
        """ last busy reason gone: RR. A running T1 of outstanding frames is not restarted (spec 3.4) """
        if self.is_RNR:
            self.is_RNR = False
            self.send_RR(pf_bit=self._final_pending())
            if not (self.tx_buf_unACK and self.t1):
                self.set_T1()
            # self.set_T3(stop=True)

            new_state = {
                8: 5,
                10: 9,
                11: 7,
                13: 12,
                14: 6,
                16: 15
            }.get(self.l3_state_id, None)
            if new_state:
                self.change_l3_state(new_state)

    # RNR channel courtesy (AX25_RNR_HOEFLICHKEIT, R43): foreign traffic on the port holds the peer with the busy
    # reason 'courtesy'. The port calls courtesy_heard for every counting frame (rnr_courtesy.counts_for).
    def set_courtesy(self, on=None, **overrides):
        """ per link (GUI switch, DX mode, PRP admin fetch): on True/False, None = the port's setting;
            overrides: settings of spec 5.7 by name (rnr_courtesy_hold_s=...), they win over the port's """
        self._courtesy_link_on = None if on is None else bool(on)
        self._courtesy_over = {k: v for k, v in overrides.items() if k in COURTESY_INT or k in COURTESY_BOOL}
        if not self.courtesy_active():
            self._courtesy_end(send=True)

    def courtesy_cfg(self) -> dict:
        return courtesy_cfg(getattr(self, '_port_cfg', None), self.__dict__.get('_courtesy_over'))

    def courtesy_active(self) -> bool:
        """ the courtesy may act on this link (spec 5.1): switched on (the link's own setting, else the port's;
            NET/ROM interlinks only with their own), and a shared half duplex radio channel without DAMA """
        cfg = self.courtesy_cfg()
        link_on = self.__dict__.get('_courtesy_link_on')
        if link_on is None:
            on = cfg['rnr_courtesy'] and getattr(self, 'l3_link', None) is None
        else:
            on = link_on
        if not on or cfg['rnr_courtesy_max_s'] <= 0:
            return False
        port = getattr(self, 'own_port', None)
        if str(getattr(port, 'port_typ', '') or '').upper() in NO_COURTESY_PORT_TYPES:
            return False
        port_cfg = getattr(self, '_port_cfg', None) or {}
        if port_cfg.get('parm_kiss_F_Duplex') or port_cfg.get('parm_full_duplex'):
            return False
        return getattr(port, '_dama', None) is None and getattr(port, '_dama_m', None) is None

    def _courtesy_timer(self) -> Courtesy:
        timer = self.__dict__.get('_courtesy')
        if timer is None:
            timer = self._courtesy = Courtesy()
        return timer

    def courtesy_heard(self, now=None) -> bool:
        """ a counting foreign frame on our port (port thread): start or restart the hold (spec 3.3) """
        if self.l3_state_id not in STATES or not self.courtesy_active():
            return False
        now = time.time() if now is None else now
        cfg = self.courtesy_cfg()
        active = now - self.__dict__.get('_peer_i_at', 0.0) <= cfg['rnr_courtesy_active_s']
        timer = self._courtesy_timer()
        what = timer.heard(now, cfg, active)
        if what == 'start':
            self.set_busy('courtesy', True)
            text = (f"Conn {self.uid}: RNR courtesy, foreign traffic on the channel: peer held "
                    f"{cfg['rnr_courtesy_hold_s']} s (at most {cfg['rnr_courtesy_max_s']} s)")
            if timer.told:
                logger.debug(text)
            else:
                timer.told = True
                logger.info(text + ' - first time on this link')
        return bool(what)

    def courtesy_stats(self) -> dict:
        """ counters (spec 7): holding, time_s in courtesy RNR, starts, max_ends (upper limit reached) """
        return self._courtesy_timer().stats(time.time())

    def _courtesy_cron(self):
        timer = self.__dict__.get('_courtesy')
        if timer is None or not timer.holding:
            return
        if self.l3_state_id not in STATES:
            self._courtesy_end(send=False)          # link ends or resets: nothing for the courtesy (spec 3.5)
            return
        if not self.courtesy_active():
            self._courtesy_end(send=True)           # switched off: the peer may go on
            return
        cfg = self.courtesy_cfg()
        what = timer.tick(time.time(), cfg)
        if not what:
            return
        self.set_busy('courtesy', False)
        if what == 'max':
            logger.info(f"Conn {self.uid}: RNR courtesy reached its upper limit {cfg['rnr_courtesy_max_s']} s, "
                        f"no courtesy for {cfg['rnr_courtesy_rr_min_s']} s")
        else:
            logger.debug(f"Conn {self.uid}: RNR courtesy ends, channel quiet")

    def _courtesy_end(self, send: bool):
        """ the courtesy stops now. send: RR when it was the last reason (switched off); else only the reason
            goes (link reset by the peer, link end: no RR for the courtesy, spec 3.5) """
        timer = self.__dict__.get('_courtesy')
        if timer is not None:
            timer.drop(time.time())
        if send:
            self.set_busy('courtesy', False)
            return
        reasons = self._reasons()
        if 'courtesy' in reasons:
            reasons.discard('courtesy')
            self.is_RNR = bool(reasons)
            self._courtesy_t3(False)

    # ====== Mr.T
    def set_T1(self, stop=False):
        self._t1_hold_since = None
        self._t1_hold_last = None
        self._dcd_hold_since = None
        if stop:
            self.n2 = 0
            self.t1 = 0
            self._t1_anchor = None
            return
        # self.calc_irtt()
        n2   = int(self.n2)
        srtt = float(self._get_rtt())
        # T1 = 3 x SRTT, never below the port's lower limit (R41); from the 4th try on it grows with N2 as before
        base = max((srtt * 3) / 1000, self._t1_min_s())
        if n2 > 3:
            dur = base * (n2 + 4) / 3
        else:
            dur = base
        # R42 c2: the growth stops at parm_T1_max, never below the base (a slow link keeps its answer time); then the
        # random part, then the EAX block
        dur = min(dur, max(self._t1_max_s(), base))
        # AX-HT1 (R42, decision DEV-Plan-Protokoll): every T1 start; on top of the floor (the factor is >= 1, the
        # floor still holds); the EAX block below and the TX confirmation (_t1_dur) take the same value; RTT and Karn
        # are not touched
        self._t1_jit = 1.0 + self._t1_jitter_draw()
        dur *= self._t1_jit
        self.t1 = float(dur + time.time())
        self._t1_dur = self.t1 - time.time()
        self._t1_anchor = self._last_t1_frame()
        if self.tx_buf_unACK and self._eax_on_air():
            self.t1 = max(self.t1, time.time() + self._t1_block_s())
        elif self._t1_guard_mod8():
            self.t1 = max(self.t1, time.time() + self._t1_guard_s())     # PRIO 198 burst guard
        if self.diag is not None:
            self.diag.event('t1_set', t1_s=round(self.t1 - time.time(), 3), srtt=round(srtt), irtt=round(self.IRTT),
                            n2=n2, unack=len(self.tx_buf_unACK),
                            eax_block=bool(self.tx_buf_unACK and self._eax_on_air()))
        """
        if self.t1 > 0:
            print('t1 > {}'.format(self.t1 - time.time()))
        """

    # ====== TX confirmation (R41 stage 1, doc/protokolle/TX_BESTAETIGUNG.md sections 4/5)
    def t1_hold(self) -> bool:
        """ T1 ran out (DefaultStat.cron, before _t1_fail). Section 5 rule 6 (decision DEV-Plan-Protokoll 22.12.):
            while the T1 anchor - the frame that started T1 last - still waits at the TNC (port.is_frame_pending,
            pull), T1 is set again TX_HOLD_STEP_S later and nothing else happens (no RC + 1, no poll, no state
            change; n2, RTT and Karn untouched). True: held, the state's _t1_fail is not called.
            Today's behaviour (False) without anchor or tx_frame_id, outside the data phase, when the port has no
            is_frame_pending or answers False/None (on the air, confirmed, 'none', tracker off - the port has a
            tracker only with parm_tx_confirm 'ptt': new KISS ports have it since R42, older configs 'off'), and
            after TX_HOLD_MAX_S per T1 start.
            Total cap (PLAN-PROTOKOLL>AX25-37 b, R42): the time held is summed per link since the last progress - any
            frame of the peer for this link (rx_frame_count; an acknowledgement moving V(A) comes in such a frame).
            From parm_T1_hold_total (port, factory TX_HOLD_TOTAL_S; 0 = no total cap) on nothing is held until the
            next progress: T1 runs, N2 counts. Without it a
            permanent carrier with a silent peer held N2 x TX_HOLD_MAX_S (about 1 h) before the link gave up.
            The 'ptt' / 'gpio' confirmation ends the hold through on_frame_transmitted (T1 from the end of
            transmission). """
        anchor = self._t1_anchor
        if anchor is None or not self.t1 or self.l3_state_id < 5:
            return False
        frame_id = getattr(anchor, 'tx_frame_id', None)
        pending = getattr(self.own_port, 'is_frame_pending', None)
        if frame_id is None or not callable(pending):
            return self._t1_hold_dcd()
        try:
            waiting = pending(frame_id)
        except Exception:       # port thread state, any error there: today's behaviour (T1 runs out)
            return self._t1_hold_dcd()
        if waiting is not True:
            return self._t1_hold_dcd()
        now = time.time()
        rx_count = int(getattr(self, 'rx_frame_count', 0) or 0)
        if rx_count != self._hold_rx_mark:
            # progress since the budget began (the peer was heard): a new budget
            self._hold_rx_mark = rx_count
            self._hold_total_s = 0.0
            self._hold_total_told = False
        since = self._t1_hold_since
        if since is not None:
            if now - since >= TX_HOLD_MAX_S:
                return False
            self._hold_total_s += max(0.0, now - (self._t1_hold_last or since))
        cap = self._t1_hold_total_s()
        if cap > 0 and self._hold_total_s >= cap:
            if not self._hold_total_told:
                self._hold_total_told = True
                logger.info(f"Conn {self.uid}: TX confirmation: T1 held {round(self._hold_total_s)} s without a "
                            f"frame of {self.to_call_str}, T1 runs again (parm_T1_hold_total)")
            return False
        if since is None:
            self._t1_hold_since = since = now
        self._t1_hold_last = now
        self.t1 = now + TX_HOLD_STEP_S
        if self.diag is not None:
            self.diag.event('t1_hold', held_s=round(now - since, 3), frame_id=frame_id)
        return True

    def _t1_hold_dcd(self) -> bool:
        """ Rule 7 (TX_BESTAETIGUNG 5c, P99 B, KOORDINATION 27.12.): T1 ran out, rule 6 did not hold (the anchor is
            on the air or the port does not know). With the port switch parm_T1_hold_dcd and a channel busy with
            another station's carrier for at least DCD_BUSY_MIN_S (port.channel_busy_s(): seconds or None) T1 is
            set again TX_HOLD_STEP_S later - the peer cannot answer through that carrier. As rule 6: no RC + 1, no
            poll, no state change, no frame changes; N2 and the frames stay as they are (TNN behaviour on the air).
            RTT samples of the open frames are dropped (their wait holds busy time). Limits, fixed, independent of
            parm_T1_hold_total: DCD_HOLD_MAX_S per T1 start and DCD_HOLD_TOTAL_S per link since the peer was heard
            last (rx_frame_count); after that T1 runs out as today. No method, no answer, an error: today. """
        cfg = getattr(self, '_port_cfg', None) or {}
        if not cfg.get('parm_T1_hold_dcd'):
            return False
        busy_s = getattr(self.own_port, 'channel_busy_s', None)
        if not callable(busy_s):
            return False
        try:
            busy = busy_s()
        except Exception:       # port thread state: today's behaviour
            return False
        if isinstance(busy, bool) or not isinstance(busy, (int, float)) or not busy >= DCD_BUSY_MIN_S:
            return False
        now = time.time()
        rx_count = int(getattr(self, 'rx_frame_count', 0) or 0)
        if rx_count != self.__dict__.get('_dcd_rx_mark', -1):
            self._dcd_rx_mark = rx_count
            self._dcd_total_s = 0.0
            self._dcd_total_told = False
        since = self._dcd_hold_since
        last = self.__dict__.get('_dcd_hold_last')
        if since is not None:
            if now - since >= DCD_HOLD_MAX_S:
                return False
            self._dcd_total_s += max(0.0, now - (last or since))
        if self._dcd_total_s >= DCD_HOLD_TOTAL_S:
            if not self._dcd_total_told:
                self._dcd_total_told = True
                logger.info(f"Conn {self.uid}: T1 held {round(self._dcd_total_s)} s for a busy channel without a "
                            f"frame of {self.to_call_str}, T1 runs again (rule 7 limit)")
            return False
        if since is None:
            self._dcd_hold_since = since = now
            self._busy_no_sample()
        self._dcd_hold_last = now
        self.t1 = now + TX_HOLD_STEP_S
        if self.diag is not None:
            self.diag.event('t1_hold_dcd', held_s=round(now - since, 3), busy_s=round(float(busy), 3))
        return True

    def _busy_no_sample(self):
        """ rule 7: the wait of the open frames holds time the channel was busy - no RTT sample from them (it would make
            the estimator slow). Not Karn: they were not repeated """
        for ns in list(self.tx_buf_unACK):
            self.RTT_Timer.discard(ns)
        self._poll_no_sample()

    def _last_t1_frame(self):
        """ the frame that starts T1 now: the newest queued I frame or command with P (set_T1 follows its queueing).
            None when nothing of that kind waits (T1 restarted without a frame of its own): no confirmation moves it """
        for frame in reversed(list(self.tx_buf_ctl) + list(self.tx_buf_2send)):
            ctl = frame.ctl_byte
            if ctl.flag == 'I' or (ctl.cmd and ctl.pf):
                return frame
        return None

    def on_frame_transmitted(self, frame_id, t_end, source):
        """ The port: frame frame_id (frame.tx_frame_id, one per write) left the transmitter at t_end (time.time()
            base) - source 'ptt' (Dire Wolf's PTT lines), 'gpio' / 'gpio_poll' (the radio's PTT line on a GPIO
            input, R79 S2; R81: before, those were dropped here) - or no confirmation comes ('none'). Rules of
            section 5, the same for every source of TX_END_SOURCES. 'gpio_poll' (an input without edges, read every
            poptGPIO.gpio_edges.POLL_S = 10 ms) gives its end at most that late: T1 then counts a little later (the
            safe side) and the answer time sample (rule 4, _tx_end_at, the peer meter) is at most that much shorter
            - far below the T1 floor, so it gives the sample like 'gpio' (DEV-Core R81). The port hands t_end on
            the time.time() base for every source (tx_confirm_port._txc_deliver converts the monotonic one once):
            1. 'none' (or any other source): nothing changes, T1 as set from the queueing stays the safety net.
            2. 'ptt' / 'gpio': T1 = t_end + answer time from the end of transmission (start value: the T1 duration
               of now).
            3. only for the frame that started T1 last (I or command with P) and only while T1 runs; a confirmed
               response (RR without P) or an older frame moves nothing. Once per start.
            4. Karn: an I frame sent more than once gives no sample.
            5. never below the port's floor (parm_T1_min, EAX block).
            T1 only moves, it never stops: without a confirmation it runs out as before. """
        if source not in TX_END_SOURCES or t_end is None:
            return
        try:
            t_end = float(t_end)
        except (TypeError, ValueError):
            return
        meter = getattr(self, '__dict__', {}).get('_peer_meter')
        if meter is not None:
            try:
                meter.tx_end(frame_id, t_end)
            except Exception as ex:     # noqa: peer params never into the TX confirmation
                logger.debug(f"peer params tx_end: {ex!r}")
        # no end time while our poll is open (S7, S11-S13): its acknowledgement is the final and holds the wait for
        # T1 (_poll_no_sample; a 'ptt' report that comes after the poll would bring it back, Plan-Protokoll NIT)
        if self.l3_state_id not in POLL_OPEN_STATES:
            for ns, pac in self.tx_buf_unACK.items():
                if getattr(pac, 'tx_frame_id', None) == frame_id:
                    if ns not in self._karn_ns():
                        self._tx_end_at()[ns] = t_end
                    break
        anchor = self._t1_anchor
        if anchor is None or not self.t1 or getattr(anchor, 'tx_frame_id', None) != frame_id:
            return
        self._t1_anchor = None
        old = self.t1
        self.t1 = float(t_end + self._t1_from_end_s())
        if self.tx_buf_unACK and self._eax_on_air():
            self.t1 = max(self.t1, time.time() + self._t1_block_s())
        if self.diag is not None:
            self.diag.event('t1_confirm', moved_s=round(self.t1 - old, 3), t1_s=round(self.t1 - time.time(), 3),
                            srtt_end=None if self._srtt_end is None else round(self._srtt_end, 3))

    def _t1_from_end_s(self) -> float:
        """ T1 counted from the end of our transmission: 3 x the smoothed answer time, the retry growth of set_T1, never
            below the floor; before the first sample the duration set_T1 computed (the estimate of today). The random
            part of this T1 start (AX-HT1) also with a sample: the same factor set_T1 drew (spec finding S5,
            TX_BESTAETIGUNG rule 2): without it two hidden stations with 'ptt' counted the same T1 from their end of
            transmission again """
        floor = self._t1_min_s()
        if self._srtt_end is None:
            return max(float(self._t1_dur), floor)
        base = max(3 * self._srtt_end, floor)
        n2 = int(self.n2)
        grown = base * (n2 + 4) / 3 if n2 > 3 else base
        dur = min(grown, max(self._t1_max_s(), base))       # R42 c2: the same limit as set_T1
        return dur * max(1.0, float(self._t1_jit))

    def _tx_end_at(self) -> dict:
        return self.__dict__.setdefault('_tx_end', {})       # N(S) -> confirmed end of transmission (time.time())

    def _karn_ns(self) -> set:
        return self.__dict__.setdefault('_karn_end', set())  # N(S) sent more than once: no sample

    def _karn_discard(self, ns):
        """ Karn: frame ns goes out again (or the link resets): no RTT sample from it, also none from its end """
        self.RTT_Timer.discard(ns)
        self._tx_end_at().pop(ns, None)
        self._karn_ns().add(ns)

    def _poll_no_sample(self):
        """ we poll (command with P): an acknowledgement that comes after it measures our wait for T1, not the
            answer time - no sample from the frames open now (AX.25 2.2 'select T1 value': SRT only with RC = 0;
            Plan-Protokoll SOLL to the TX confirmation). Unlike Karn the frames are not marked: they were not
            repeated """
        ends = self.__dict__.get('_tx_end')
        if ends:
            for ns in list(self.tx_buf_unACK):
                ends.pop(ns, None)

    def _end_sample(self, ns, sample=True):
        """ frame ns is acknowledged now: a sample of the answer time from its end of transmission (sample False:
            only forget it) """
        karn = self.__dict__.get('_karn_end')
        if karn:
            karn.discard(ns)
        ends = self.__dict__.get('_tx_end')
        if not ends:
            return
        t_end = ends.pop(ns, None)
        if t_end is None or not sample:
            return
        sample = time.time() - t_end
        if sample < 0:
            return
        self._srtt_end = sample if self._srtt_end is None else (7 * self._srtt_end + sample) / 8
        link_timing.of(self).answer(sample)     # P99 (2): the same samples, for the timing advice

    def _t1_jitter_draw(self) -> float:
        """ AX-HT1: random part of T1, 0 .. parm_T1_jitter. Deterministic per link (seeded from the call pair, which
            differs between the two ends), so that simulations and tests repeat; links without __init__ (tests)
            read _port_cfg """
        jitter = self.__dict__.get('_parm_T1_jitter')
        if jitter is None:
            jitter = t1_jitter(getattr(self, '_port_cfg', None))
        if jitter <= 0:
            return 0.0
        rng = self.__dict__.get('_t1_rng')
        if rng is None:
            seed = zlib.crc32(f"{getattr(self, 'my_call_str', '')}>{getattr(self, 'to_call_str', '')}".encode())
            rng = self.__dict__['_t1_rng'] = random.Random(seed)
        return rng.uniform(0.0, jitter)

    def _t1_max_s(self) -> float:
        """ upper limit of the grown T1 in s (parm_T1_max of the port; links made without __init__: from _port_cfg) """
        value = self.__dict__.get('_parm_T1_max')
        if value is None:
            value = t1_max_s(getattr(self, '_port_cfg', None))
        return float(value)

    def _t1_hold_total_s(self) -> float:
        """ total cap of the T1 hold in s (parm_T1_hold_total; links made without __init__: from _port_cfg); 0 = off """
        value = self.__dict__.get('_parm_T1_hold_total')
        if value is None:
            value = t1_hold_total_s(getattr(self, '_port_cfg', None))
        return float(value)

    def _t1_min_s(self) -> float:
        """ lower limit of T1 in s (parm_T1_min of the port; links made without __init__, e.g. tests: from _port_cfg) """
        value = self.__dict__.get('_parm_T1_min')
        if value is None:
            value = t1_min_s(getattr(self, '_port_cfg', None))
        return float(value)

    # T2
    def set_T2auto(self, t2_auto=True):
        self._port_cfg['parm_T2_auto'] = bool(t2_auto)
        self.calc_irtt()

    def set_T2var(self, t2: int):
        self._port_cfg['parm_T2'] = min(max(int(t2), 10), 5000)
        self.calc_irtt()

    def set_T2(self, stop=False, link_remote=False):
        """
        if self._port_cfg.get('parm_full_duplex', False):
            self.t2 = 0
            return
        """
        if stop:
            self.t2 = 0
            return
        self.t2 = float(self._parm_T2 + time.time())
        if self.is_link and not link_remote:
            if self.own_port == self.LINK_Connection.own_port:
                self.LINK_Connection.set_T2(link_remote=True)

    # T3
    def set_T3(self, stop=False):
        if stop:
            self.t3 = 0
        elif 'courtesy' in self.__dict__.get('_busy_reasons', ()):
            self._courtesy_t3_stretch()             # spec 3.4a: no own T3 poll within a courtesy period
        else:
            self.t3 = float(self._parm_T3 + time.time())

    # ====== N2 Fail-Handling
    def handle_link_lost(self):
        """ R42 c1 (decision DEV-Plan-Protokoll AX25-28): N2 polls in timer recovery and not one frame of the peer
            since the recovery began - it is gone. Give up as up to R41: one DISC, a message to the user and the
            link; no link reset with another N2 round of SABM (doubled the time, DEV-Converse: 500 s instead of
            250 s). """
        self.l2_end_reason = 'failed'
        self.l2_end_cause = f'no answer to {int(self.n2)} polls'
        text = f'\n*** Link to {self.to_call_str} lost (no answer to {int(self.n2)} polls) > Port {self.own_port.port_id}\n'
        logger.info(f"Conn {self.uid}: no frame of {self.to_call_str} during timer recovery, {int(self.n2)} polls - "
                    f"link given up (DISC)")
        self.send_to_link(text.encode('ASCII', 'ignore'))
        self.send_sys_Msg_to_gui(text)
        self.send_DISC_ctlBuf()

    def handle_N2_fail(self):
        self.l2_end_reason = 'failed'
        if self.__dict__.get('_own_link_reset'):
            # GCV-49: our link reset (SABM after FRMR / N(R) error) of an established link got no answer - the
            # link is lost, it was no connect ('*** Failed to connect to' is the connect way's text, handbook)
            self.l2_end_cause = f'link reset not answered ({int(self.n2)} SABM)'
            text = f'\n*** Link to {self.to_call_str} lost (link reset not answered) > Port {self.own_port.port_id}\n'
            logger.info(f"Conn {self.uid}: link reset not answered by {self.to_call_str} - link lost (DISC)")
            self.send_to_link(text.encode('ASCII', 'ignore'))
            self.send_sys_Msg_to_gui(text)
            self.send_DISC_ctlBuf()
            return
        to_qso_win = f'\n*** Failed to connect to {self.to_call_str} > ' \
                     f'Port {self.own_port.port_id}\n'
        user_db_ent = self._userDB.get_entry(self.to_call_str, add_new=False)
        if user_db_ent:
            if user_db_ent.Name:
                to_qso_win = f'*** Failed to connect to {self.to_call_str} - ' \
                             f'({user_db_ent.Name}) > Port {self.own_port.port_id}'
        self.send_to_link(to_qso_win.encode('ASCII', 'ignore'))
        self.send_sys_Msg_to_gui(to_qso_win)
        self.send_DISC_ctlBuf()

    # ====== RTT Calc
    def _get_rtt(self):
        auto = False  # TODO
        self.calc_irtt()
        if auto:
            return self.RTT_Timer.get_rtt_avrg() * 1000
        if self._is_axip_link():
            # AXIP: the air-time formula knows nothing of the network and the peer's T2;
            # take the measured round trip when it is longer (radio ports: unchanged)
            try:
                measured = float(self.RTT_Timer.get_rtt_avrg()) * 1000
            except Exception:
                measured = 0.0
            return max(self.IRTT, min(measured, AXIP_SRTT_MAX))
        return self.IRTT

    def _is_axip_link(self) -> bool:
        return getattr(getattr(self, 'own_port', None), 'port_typ', '') == 'AXIP'

    # ====== T2 automatic (R50, KOORDINATION>AX25-78, foreign_protocols_ax25.md L11)
    def _t2_radio(self) -> bool:
        """ the R50 T2 applies: a half duplex radio port (cfg.port_kind 'radio': KISS, 6PACK, kernel, AGWPE ...).
            Not AXIP, not the ports without air (INTERN, TELNET, TNC emulator ...; R50-T2-2) and not a radio port
            type set to 'ip' (a node link over IP), not full duplex: there the formula of round 49 stays """
        if self._is_axip_link() or port_kind(self._port_cfg) != 'radio':
            return False
        return not (self._port_cfg.get('parm_full_duplex', False) or self._port_cfg.get('parm_kiss_F_Duplex', 0))

    def _t2_full_frame_air(self) -> float:
        """ s on air of one full I frame of the peer (PacLen + address field + control + PID), bit stuffing included """
        return self._airtime(int(self.parm_PacLen) + 16 + 7 * len(self.via_calls))

    def _t2_calc(self) -> float:
        """ s: full frame + latency + reserve for a peer that keys each frame anew (TXD, tail, one slot; our own
            values stand for the peer's), the reserve at most T2_RESERVE_MAX_S so our answer stays within the
            peer's T1 (3 s at 1200 Bd: 2.22 s + RR). No reserve with Kiss TXD 0 (no keying: cable, pty, fast
            link), no slot with persistence 255 (sends at once) """
        from ax25.ax25_ports.port_limits import KISS_DEFAULTS
        cfg = self._port_cfg
        try:
            txd = float(self._parm_Kiss_TXD)
            reserve = 0.0
            if txd > 0:
                reserve = txd + float(self._parm_Kiss_Tail)
                if int(cfg.get('parm_kiss_Pers', KISS_DEFAULTS['parm_kiss_Pers'])) < 255:
                    reserve += float(cfg.get('parm_kiss_Slot', KISS_DEFAULTS['parm_kiss_Slot']))
            reserve /= 100
        except (TypeError, ValueError):
            reserve = T2_RESERVE_MAX_S
        return self._t2_full_frame_air() + T2_LATENCY_S + min(max(reserve, 0.0), T2_RESERVE_MAX_S)

    def _t2_cap(self) -> float:
        """ s, upper limit of a measured T2: full frame + T2_CAP_ADD_S, but our answer (T2 + latency + RR on air)
            at least T2_LATENCY_S before a peer T1 of T2_PEER_T1_S (R50-T2-1); never below stage 1 (PacLen 256 at 1200 Bd: stage 1 alone
            is over that limit and stays) """
        rr_on_air = self._airtime(17 + 7 * len(self.via_calls), txd=True)
        answer_cap = T2_PEER_T1_S - 2 * T2_LATENCY_S - rr_on_air      # latency + the same again as margin (< 3 s)
        return max(self._t2_calc(), min(self._t2_full_frame_air() + T2_CAP_ADD_S, answer_cap))

    def t2_note_tx(self):
        """ the port handed frames of this link to the device (ax25Port._tx_connection_buf): our answer is out """
        self._t2_tx_mark = time.time()      # the clock of the AX.25 timers (t2), as the sims set it

    def _t2_gap_check(self):
        """ R50 stage 2 (L11): an in-sequence I frame of the peer (no P, nothing else of the peer since the last
            one) that comes after we handed our answer, but too early to be a reaction to it (sooner than its own
            air time + our TXD), belongs to the same burst: T2 ran out inside it. T2 of the link rises to
            T2_GAP_FACTOR x gap + T2_LATENCY_S, at most _t2_cap(); never above a learned T2.
            Called in process_I_frame before V(R) moves; it also notes this frame for the next check. """
        now = time.time()
        prev = self.__dict__.get('_t2_prev_i')
        rx_count = int(getattr(self, 'rx_frame_count', 0) or 0)
        pf = bool(getattr(self._l3_state_exec, '_pf', False))
        in_seq = self._ns == self.vr
        self._t2_prev_i = (now, int(self._ns), rx_count) if in_seq and not pf else None
        if prev is None or not in_seq or pf:
            return
        if not self._port_cfg.get('parm_T2_auto', True) or not self._t2_radio():
            return
        if getattr(self._l3_state_exec, 'stat_index', 0) < 5:
            return
        prev_t, prev_ns, prev_count = prev
        if self.seq_inc(prev_ns) != self._ns or rx_count != prev_count + 1:
            return                              # another frame of the peer in between (RR, REJ, repeat ...)
        tx_mark = self.__dict__.get('_t2_tx_mark')
        if tx_mark is None or tx_mark <= prev_t:
            return                              # we sent nothing since the previous frame: T2 was long enough
        air = self._airtime(len(self._frame_payload) + 16 + 7 * len(self.via_calls))
        if now - tx_mark >= air + float(self._parm_Kiss_TXD) / 100:
            return                              # may be the peer's reaction to our answer
        gap = now - prev_t
        cap = self._t2_cap()
        measured = min(cap, gap * T2_GAP_FACTOR + T2_LATENCY_S)
        if measured <= float(self.__dict__.get('_t2_measured') or 0.0) or measured <= float(self._parm_T2):
            return
        old = float(self._parm_T2)
        self._t2_measured = measured
        self.calc_irtt()
        if float(self._parm_T2) <= old:
            return                              # a learned T2 is the upper limit (L11)
        if self.diag is not None:
            self.diag.event('t2_gap', gap_ms=round(gap * 1000), t2_ms=round(float(self._parm_T2) * 1000),
                            old_ms=round(old * 1000))
        if not self.__dict__.get('_t2_gap_logged'):
            self._t2_gap_logged = True
            logger.info(f"Conn {self.uid}: {self.to_call_str} sent the next frame of its burst {gap * 1000:.0f} ms "
                        f"after the previous one, our T2 {old * 1000:.0f} ms had run out: T2 of this link now "
                        f"{float(self._parm_T2) * 1000:.0f} ms")

    def calc_irtt(self):
        header_len      = 16 + len(self.via_calls) * 7
        init_t2: float  = (((self.parm_PacLen + header_len) * 8) / self._parm_baud) * 1000
        # R82: Dire Wolf's FX.25 of the full frame (DEV-Core: only this; RTT samples, peer_params and the TX
        # confirmation measure and stay untouched)
        init_t2 += self._fec_extra_s(int(self.parm_PacLen) + header_len) * 1000
        #pac_len         = 256
        #init_t2: float  = (((pac_len + header_len) * 8) / self._parm_baud) * 1000
        irit = (init_t2 +
                #self._parm_TXD + # Pseudo TXD
                (self._parm_Kiss_TXD * 10) +
                (self._parm_Kiss_Tail * 10)
                )
        if self._port_cfg.get('parm_T2_auto', True):
            self._parm_T2   = float(irit / 1000)
            if self._is_axip_link():
                # AXIP: no shared channel to wait for; a long T2 only delays every ack
                # (live test 2026-12-20: 1200 Bd default -> 1.1-1.6 s, the peer repeated each frame)
                self._parm_T2 = min(self._parm_T2, AXIP_T2_AUTO_MAX)
            elif self._t2_radio():
                # R50 (L11): with reserve; a measured gap of the peer's burst may raise it (_t2_gap_check)
                self._parm_T2 = max(self._t2_calc(), float(self.__dict__.get('_t2_measured') or 0.0))
        else:
            self._parm_T2   = float(self._port_cfg.get('parm_T2', 2888)) / 1000
        learned = self.__dict__.get('_t2_learned')
        if learned is not None:
            self._parm_T2 = min(self._parm_T2, learned)      # PRIO 50 F2: a new calculation keeps what was learned

        if self.via_calls:
            hops = (len(self.via_calls) + 1) * 2
            self.IRTT: float = max((irit * hops), 50)  # TODO seems not right!!!!!!!!!!!!!!!!!!!!
        else:
            self.IRTT: float = max((irit * 2), 50)     # TODO seems not right!!!!!!!!!!!!!!!!!!!!
        if self._is_axip_link():
            # AXIP: T1 = 3 x IRTT >= 1.5 s (live test: IRTT 50 ms -> T1 150 ms -> every frame sent 6x)
            self.IRTT = max(self.IRTT, AXIP_IRTT_MIN)

        # print(f"IRIT    : {self.IRTT}")
        # print(f"parm_T2 : {self._parm_T2}")
        """
        self.IRTT = max(self.IRTT, 10)  # TODO seems not right!!!!!!!!!!!!!!!!!!!!
        self.IRTT       = irit * 2
        """

        # print('parm_T2: {}'.format(self.parm_T2))
        # print('IRTT: {}'.format(self.IRTT))

    # ====== Auto Max Frame
    def _set_autoMaxFrameScore(self, in_decrement: bool):
        """
        :param in_decrement: True = increment, False = decrement
        :return:
        """
        if not self.parm_MaxFrameAuto:
            return
        if not self._MaxFrameCFG:
            self._MaxFrameCFG = int(self.parm_MaxFrame)
        if in_decrement:
             self._autoMaxFrameScore += 1
             #logger.debug(f"autoMaxFrameScore increment: {self._autoMaxFrameScore}")
        else:
             self._autoMaxFrameScore -= 1
             #logger.debug(f"autoMaxFrameScore decrement: {self._autoMaxFrameScore}")

        if self._autoMaxFrameScore < 0:
            self._autoMaxFrameScore = 0
            self.parm_MaxFrame = max(1,
                                     (self.parm_MaxFrame - 1)
                                     )
            return
        if self._autoMaxFrameScore > 1:
            self._autoMaxFrameScore = 0
            self.parm_MaxFrame = min(self._MaxFrameCFG,
                                     (self.parm_MaxFrame + 1)
                                     )
            return

    ##################################
    # Build AX25 Frames
    # ====== AX25 Max Pac
    def build_I_fm_raw_buf(self):
        """ Modulo 8: new I frames only when everything is acknowledged (as before). Modulo 128: sliding window
            (PLAN 3.1.3, P-7), refilled up to k_max() as soon as part of it is acknowledged. """
        if not self._is_tx_buffer():
            return
        if self.tx_buf_unACK and self.modulo != 128:
            if self.diag is not None:
                self.diag.event('win_full', unack=len(self.tx_buf_unACK), k=self.k_max())
            return
        while (len(self.tx_buf_unACK) < self.k_max() and
               self._is_tx_buffer()):
            self._send_I(False)
        if self.diag is not None and self._is_tx_buffer():
            self.diag.event('win_full', unack=len(self.tx_buf_unACK), k=self.k_max())     # diag keeps the edge

    # ====== AX25 Frames
    def _get_new_ax25frame(self):
        frame = AX25Frame(dict(
            uid=str(self.uid),
            from_call_str=str(self.my_call_str_add),
            to_call_str=str(self.to_call_str_add),
            via_calls=list(self.via_calls),
            axip_add=tuple(self.axip_add),
            digi_call=str(self.digi_call)
        ))
        frame.modulo = self.modulo      # 128: I/S frames with two control octets, source SSID bit 0x40 cleared
        return frame

    def _send_I(self, pf_bit=False):
        """
        :param pf_bit: bool
        True if RX a REJ Packet
        """
        #####################################################################
        # AX25Frame Init                        #
        new_axFrame = self._get_new_ax25frame() # Get preseted AX25Frame
        if self.__dict__.get('_peer_reset_slow') and not self._dama_slave_now():
            pf_bit = True                       # R53 careful restart: the peer answers with F, we learn it hears us
        new_axFrame.ctl_byte.pf = bool(pf_bit)  # Poll/Final Bit / True if REJ is received
        new_axFrame.ctl_byte.nr = self.vr       # Receive PAC Counter OBJ (keeping vr updated)
        new_axFrame.ctl_byte.ns = int(self.vs)  # Send PAC Counter
        new_axFrame.ctl_byte.IcByte()           # Set C-Byte
        #####################################################################
        # PAYLOAD !!                            #
        # L3 frame (pid, payload) and its PID are taken together in one step.
        try:
            l3_pid, data = self._tx_buf_l3.popleft()
            new_axFrame.pid_byte.decode(int(l3_pid))
        except IndexError:
            new_axFrame.pid_byte.text()             # Set PID-Byte to TEXT
            data = self._get_payload_fm_tx_buffer() # Get Data fm TX-Buffer / PRP-Buffer / PRP-Prio-Buffer
        #####################################################################
        # Put Payload into ax25 Frame           #
        new_axFrame.payload = bytes(data)       # Put payload into AX25-Frame
        data_len            = len(data)         # Keep data length for RTT
        #####################################################################
        new_axFrame._never_sent = True                # until it leaves tx_buf_2send (_acks_unsent, R42)
        self.tx_buf_unACK[int(self.vs)] = new_axFrame # Keep Packet until ACK/RR
        self.tx_buf_2send.append(new_axFrame)         # ax25 Frame Buffer
        if self.diag is not None:
            self.diag.event('i_tx', ns=int(self.vs), nr=int(self.vr), pf=bool(pf_bit), len=int(data_len),
                            pid=int(new_axFrame.pid_byte.hex))
        #####################################################################
        # RTT                                                       #
        self.RTT_Timer.set_rtt_timer(int(self.vs), int(data_len))   #
        #####################################################################
        # !!! COUNT VS !!!                    # AX25 L3 Flow-CTRL
        self.vs = self.seq_inc(self.vs)       # Increment V(S) modulo 8 / 128
        self.set_T1()                         # Re/Set T1
        #####################################################################
        # Statistics                          #
        self.tx_byte_count += int(data_len)   # Byte Counter
        self.tx_pack_count += 1               # Packet Counter
        link_timing.of(self).i_sent += 1      # P99 (2): read by the timing advice (DEV-Direwolf)

    def send_UA(self, pf=True):
        """ UA with F = P of the SABM/SABME/DISC it answers (AX.25 2.2; before always F = 1, R41) """
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.UAcByte()
        new_axFrame.ctl_byte.pf = bool(pf)
        new_axFrame.ctl_byte.mon_str = 'UA' + bl2str(bool(pf))    # monitor/log: UAcByte() set 'UA+'
        self.tx_buf_ctl.append(new_axFrame)
        self.set_T3()

    def send_DM(self):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.DMcByte()
        self.tx_buf_ctl.append(new_axFrame)

    def send_DISC(self):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.DISCcByte()
        self.tx_buf_2send.append(new_axFrame)

    def send_DISC_ctlBuf(self):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.DISCcByte()
        self.tx_buf_ctl.append(new_axFrame)

    def send_SABM(self):
        self._eax_sent = False
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.SABMcByte()
        self.tx_buf_2send.append(new_axFrame)

    def send_SABME(self):
        """ EAX.25 connect request (modulo 128); a UA to it sets the link to 128 (S2) """
        self._eax_sent = True
        self._eax_tries += 1
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.SABMEcByte()
        self.tx_buf_2send.append(new_axFrame)

    _NR_AT_TX = {'I': 'IcByte', 'RR': 'RRcByte', 'RNR': 'RNRcByte', 'REJ': 'REJcByte'}

    def nr_at_tx(self, frame):
        """ N(R) of an I, RR, RNR or REJ frame = V(R) when it goes out (AX.25 2.0 2.3.2.1.2 / 2.2 4.2.4.4: V(R) at
            the time of transmission). The frame is built earlier: _send_I fills the window at once, the port sends
            after T2 and its TX turn; frames that came in meanwhile raised V(R). Before (live test TEST03 22.12.,
            AX25-50 probe): RR26, then I frames with N(R) 24 in the same burst - N(R) went back below the RR, TNN
            1.79 (modulo 128) answered 'Z: invalid N(R)' with FRMR, after each link reset again (loop). Never SREJ:
            its N(R) names the missing frame. Called by the port right before encoding. """
        ctl = frame.ctl_byte
        name = self._NR_AT_TX.get(ctl.flag)
        if name is not None and ctl.nr != self.vr:
            ctl.nr = self.vr
            getattr(ctl, name)()                # monitor text; the octets come from enc_cbyte when encoding
        AX25Conn._pp_tx(self, frame)            # peer parameters: the frame goes out now (unbound: stand-ins)

    def send_RR(self, pf_bit=False, cmd_bit=False):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.cmd = bool(cmd_bit)  # Command / Respond Bit
        new_axFrame.ctl_byte.pf = bool(pf_bit)  # Poll/Final Bit / True if REJ is received
        new_axFrame.ctl_byte.nr = self.vr  # Receive PAC Counter
        new_axFrame.ctl_byte.RRcByte()
        self._timing_rr(pf_bit, cmd_bit)
        if cmd_bit and pf_bit:
            self._poll_no_sample()
        if not self.REJ_is_set:
            self.tx_buf_ctl = [new_axFrame]
        elif pf_bit and not self._final_on_pending_rej(cmd_bit):
            self.tx_buf_ctl.append(new_axFrame)
        self._final_now(pf_bit, cmd_bit)

    def _timing_rr(self, pf_bit, cmd_bit):
        """ P99 (2), read only: an RR/RNR of ours - in a foreign carrier? a poll because T1 ran out (_t1_firing,
            set by the state table around the T1 expiry)? """
        timing = link_timing.of(self)
        timing.rr_sent(getattr(self, 'own_port', None))
        if pf_bit and cmd_bit and self.__dict__.get('_t1_firing'):
            timing.polls_t1 += 1

    def _final_on_pending_rej(self, cmd_bit) -> bool:
        """ A poll while our REJ still waits for T2: the REJ answers it with F (AX.25 2.2: RR, RNR or REJ response).
            Before, the RR F was dropped for the REJ (without F) and the poll went unanswered until the peer polled
            again or gave up (KOORDINATION finding 4, 3 h corpus: TNN's RR P in the replay). """
        for frame in self.tx_buf_ctl:
            if frame.ctl_byte.flag == 'REJ':
                frame.ctl_byte.pf = True
                frame.ctl_byte.cmd = bool(cmd_bit)
                frame.ctl_byte.nr = self.vr
                frame.ctl_byte.REJcByte()
                return True
        return False

    def send_REJ(self, pf_bit=False, cmd_bit=False):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.cmd = bool(cmd_bit)  # Command / Respond Bit
        new_axFrame.ctl_byte.pf = bool(pf_bit)  # Poll/Final Bit / True if REJ is received
        new_axFrame.ctl_byte.nr = self.vr  # Receive PAC Counter
        new_axFrame.ctl_byte.REJcByte()
        self.tx_buf_ctl = [new_axFrame]
        self.REJ_is_set = True
        if self.diag is not None:
            self.diag.event('rej_tx', nr=int(self.vr), pf=bool(pf_bit), vs=int(self.vs), vr=int(self.vr))
        self._final_now(pf_bit, cmd_bit)

    def send_RNR(self, pf_bit=False, cmd_bit=False):
        new_axFrame = self._get_new_ax25frame()
        new_axFrame.ctl_byte.cmd = bool(cmd_bit)  # Command / Respond Bit
        new_axFrame.ctl_byte.pf = bool(pf_bit)  # Poll/Final Bit / True if REJ is received
        new_axFrame.ctl_byte.nr = self.vr  # Receive PAC Counter
        new_axFrame.ctl_byte.RNRcByte()
        self._timing_rr(pf_bit, cmd_bit)
        if cmd_bit and pf_bit:
            self._poll_no_sample()
        self.tx_buf_ctl = [new_axFrame]
        self._final_now(pf_bit, cmd_bit)
        # ??? if not self.REJ_is_set:
        # self.REJ_is_set = True

    def _sabm_is_repeat(self, flag: str) -> bool:
        """ R53 fix (spec AX25_PEER_RESET.md 2a): True - this SABM(E) comes less than PEER_SABM_REPEAT_S after
            the last SABM(E) of the peer (the same kind) and the link is established: a late copy (AXIP/MCast
            duplicate) or the peer's repeat of it (our UA lost). Both are answered with UA and change nothing:
            - a copy: the peer is in the information transfer state with the numbers since the first SABM; a
              second reset here (V(S) = V(R) = 0, open frames again) puts us out of step with it. Before the
              careful restart the full window went out again with the same N(S) and the peer's old N(R) took
              it by chance; with k = 1 that N(R) lay beyond V(S), the link reset itself and data came twice
              (mcast soak seeds 17/19)
            - a repeat: the peer is still in state 2 and took nothing; our numbers count from that SABM, so it
              fits once the UA arrives
            A third case looks the same: a real reset of the peer (after an N(R) error, FRMR) within 3 s. That one
            is decided by the next frame of the peer (_sabm_repeat_taken, _sabm_pending_rx; R53-REP-1).
            R53-REP-2: a SABM counts as a repeat only up to PEER_RESET_BUNDLE_MAX_S after the last SABM taken as a
            reset - a chain of SABMs less than 3 s apart does not hold the link up for ever (spec 2a, 3.2). """
        now = time.time()
        last = self.__dict__.get('_sabm_rx_last')
        taken = self.__dict__.get('_sabm_taken_at')
        self._sabm_rx_last = (now, flag)
        repeat = (getattr(self, 'l3_state_id', 0) >= 5 and last is not None and last[1] == flag
                  and now - last[0] < PEER_SABM_REPEAT_S
                  and taken is not None and now - taken < PEER_RESET_BUNDLE_MAX_S)
        if not repeat:
            self._sabm_taken_at = now
        return repeat

    def _sabm_repeat_taken(self, modulo: int):
        """ R53-REP-1 (spec 2a): a repeat got UA only. Was it a copy or a real reset of the peer? Both look alike
            until the peer sends again: after a copy it goes on with the old numbers, after a real reset it counts
            from 0 (N(S) 0, N(R) 0). Undecided only where the numbers differ: we took frames of the peer since its
            SABM (V(R) not 0) or it acknowledged frames of ours (V(A) not 0). Otherwise both numberings are the
            same (our open frames start at N(S) 0 either way) and nothing is to be decided. """
        va = next(iter(self.tx_buf_unACK), self.vs)
        if not (self.vr or va):
            return
        self._sabm_pending = dict(t=time.time(), va=int(va), vr=int(self.vr), modulo=modulo)

    def _sabm_pending_rx(self, ax25_frame):
        """ R53-REP-1 (spec 2a): the first frames of the peer after a SABM taken as a repeat with numbers that
            differ (_sabm_repeat_taken). Before the N(R) check:
            - our side (V(A) was not 0): N(R) 0 outside V(A)..V(S) - the peer counts from 0, it reset for real (a
              peer that kept the numbers cannot acknowledge less than V(A)); any other N(R) in V(A)..V(S): a copy
            - its side (V(R) was not 0), from an I frame: N(S) = V(R) - a copy, it goes on; N(S) 0 - a real reset,
              its first frame. A frame of ours numbered from 0 either way (V(A) 0) tells nothing, an S frame tells
              nothing about its side: still undecided
            - N(R) 0 inside V(A)..V(S) (the window runs over 0, open 6, 7, 0): both fit. An I frame N(S) = V(R)
              (not 0) still shows a copy; otherwise a reset (R53-REP-3: taken as an acknowledgement, 6 and 7 were
              lost without a trace)
            A real reset is done now as if the SABM had reset the link (link_reset_by_peer without a second UA),
            then the frame is taken as usual - with V(R) 0 its N(S) 0 fits. In doubt the reset: a copy taken as a
            reset costs a duplicate, a reset taken as a copy loses the frames of the peer without a trace (55 of
            240 blocks, Testwache R53-REP-1). No time limit (R53-REP-4, DEV-Koordination): only a frame of the
            peer decides, also its answer to our T3 poll; a silent peer loses nothing meanwhile. """
        pend = self._sabm_pending
        ctl = ax25_frame.ctl_byte
        if ctl.flag not in ('I', 'RR', 'RNR', 'REJ'):
            return
        if self.l3_state_id < 5:
            self._sabm_pending = None
            return
        nr = int(ctl.nr)
        verdict = None
        ambiguous = False
        if pend['va']:
            va = next(iter(self.tx_buf_unACK), self.vs)
            fits = (nr - va) % self.modulo <= (self.vs - va) % self.modulo
            if not fits:
                verdict = 'reset' if nr == 0 else 'copy'    # another N(R): the usual N(R) error handling
            elif nr != 0:
                verdict = 'copy'
            else:                           # N(R) 0 in a window over 0: fits both (REP-3)
                ambiguous = True
        if verdict is None and pend['vr'] and ctl.flag == 'I':
            ns = int(ctl.ns)
            if ns == self.vr:
                verdict = 'copy'
            elif ns == 0:
                verdict = 'reset'
        if verdict is None and ambiguous:
            verdict = 'reset'               # in doubt the reset: a resend is cheaper than a silent loss
        if verdict is None:
            return
        self._sabm_pending = None
        if verdict == 'copy':
            return
        logger.info(f"Conn {self.uid}: {self.to_call_str}: the SABM shortly after the last one was a real reset "
                    f"(the peer counts from 0 again), link reset now")
        self._sabm_taken_at = pend['t']
        self.link_reset_by_peer(pend['modulo'], ua=False)
        new_state = 8 if self.is_RNR else 5
        if new_state != self.l3_state_id:
            self._l3_state_exec._change_state(new_state)
        if self.l3_link is not None:
            self._l3_link_reset_event()

    def _dama_slave_now(self) -> bool:
        """ R53 (spec AX25_PEER_RESET.md 2.5): the port is a DAMA slave with an active master - no P of ours,
            the master polls """
        master = getattr(getattr(self, 'own_port', None), '_dama_master', None)
        try:
            return callable(master) and master() is not None
        except Exception:                   # a stand-in port of a test
            return False

    def peer_reset_loop(self) -> bool:
        """ R53 (spec AX25_PEER_RESET.md 3): SABM(E) of the peer on an established link. Counts bundles (SABMs
            less than PEER_RESET_BUNDLE_S apart are one, a bundle lasts at most PEER_RESET_BUNDLE_MAX_S from its
            first SABM), only while frames of ours wait (open or still to send: on an idle link a reset costs
            nothing). True: PEER_RESET_BUNDLES_MAX bundles already went by with no
            frame of ours acknowledged - give the link up (DISC) instead of another reset. """
        now = time.time()
        last = self.__dict__.get('_peer_reset_last')
        first = self.__dict__.get('_peer_reset_first')
        new_bundle = (last is None or now - last >= PEER_RESET_BUNDLE_S
                      or first is None or now - first >= PEER_RESET_BUNDLE_MAX_S)
        self._peer_reset_last = now
        if new_bundle:
            self._peer_reset_first = now
        waiting = getattr(self, '_is_tx_buffer', None)
        if not (self.tx_buf_unACK or (callable(waiting) and waiting())):
            return False                    # spec 3.3: on an idle link a reset is no failure, the bundle not counted
        if not new_bundle:
            return False                    # the same attempt of the peer (its T1 repeat)
        bundles = self.__dict__.get('_peer_reset_bundles', 0)
        if bundles < PEER_RESET_BUNDLES_MAX:
            self._peer_reset_bundles = bundles + 1
            return False
        logger.warning(f"Conn {self.uid}: {self.to_call_str}: peer resets without progress "
                       f"({bundles} bundles of SABM, nothing acknowledged), link given up (DISC)")
        self.l2_end_reason = 'failed'
        self.l2_end_cause = 'peer resets without progress'
        return True

    def link_reset_by_peer(self, modulo: int = None, pf=True, ua=True):
        """ SABM/SABME on an established link: the peer (re)starts it. AX.25 2.2 SDL (connected and timer
            recovery): UA, exception conditions cleared (peer busy, REJ sent, acknowledge pending), V(S) = V(R) =
            V(A) = 0, T1 stopped, T3 started. Linux ax25_std_in.c (state 3 and 4): the same, the unacknowledged
            frames are requeued: here too they go out again as new frames from N(S) 0, nothing is lost.
            - One UA however often the SABM comes: S frames still waiting carry the old N(R) and are dropped.
            - modulo: 8 for SABM, 128 for SABME (2.2: the frame sets the modulus of the new link); after the
              requeue, so a modulus change drops nothing.
            - Own busy (is_RNR, e.g. digi or app) is a real condition and stays: RNR right after the UA
              (deviation: 2.2 clears it and lets the next frame set it again; Linux sets it again from the
              receive queue).
            Before (TESTBBS N1): one UA per SABM, counters kept, the stopped T1 (0) counted as run out and
            queued the frame once more per SABM (3 SABM from TNN: 3 UA, greeting I00 3x); S7-S16 only sent UA.
            - ua False: the delayed reset of R53-REP-1 (_sabm_pending_rx), the UA for the SABM went out already
              (one still waiting stays). """
        # RNR courtesy: no RNR after the UA for it, it starts again with the next foreign frame (spec 3.5)
        self._courtesy_end(send=False)
        unacked = list(self.tx_buf_unACK.values())
        self.tx_buf_2send = [f for f in self.tx_buf_2send if f.ctl_byte.flag != 'I']
        for frame in reversed(unacked):
            self._tx_buf_l3.appendleft((int(frame.pid_byte.hex), bytes(frame.payload)))
        for ns in list(self.tx_buf_unACK):
            self._karn_discard(ns)
        self.tx_buf_unACK = {}
        if modulo is not None:
            self.set_modulo(modulo)
        self.vs = self.vr = 0
        self._nr = -1
        self._nr_bad = None                 # a fresh N(R) error count (KANN 3)
        # what the old link left: frames kept out of order (P3g) would be delivered with their old N(S) as
        # new data once V(R) reaches it, an XID window of the old link does not count (P4). set_modulo drops
        # both only on a modulus change, SABME on a modulo-128 link keeps it (review DEV-Plan-Protokoll)
        self.__dict__.pop('_reseq', None)
        self.__dict__.pop('_k_peer', None)
        self.n2 = 0
        self.REJ_is_set = False
        self.set_T1(stop=True)
        # R53 careful restart (spec AX25_PEER_RESET.md 2): k = 1 with P until the first frame is acknowledged; the
        # UA goes out without the full window behind it (1200 Bd: UA + 7 x 256 octets ~ 13 s on air)
        self._peer_reset_slow = True
        if unacked:
            logger.info(f"Conn {self.uid}: link reset by the peer (SABM), {len(unacked)} unacknowledged "
                        f"frames go out again")
        self._sabm_pending = None
        if not ua:
            self.tx_buf_ctl = [f for f in self.tx_buf_ctl if f.ctl_byte.flag == 'UA']
            if self.is_RNR:
                waiting = list(self.tx_buf_ctl)
                self.send_RNR()                 # replaces the buffer: a waiting UA goes first
                self.tx_buf_ctl[:0] = waiting
            return
        self.tx_buf_ctl = []
        self.send_UA(pf)
        if self.is_RNR:
            ua_frame = self.tx_buf_ctl[-1]
            self.send_RNR()                     # replaces the buffer: the UA goes first
            self.tx_buf_ctl.insert(0, ua_frame)

    def _final_now(self, pf_bit, cmd_bit):
        """ A response with F answers a poll: the peer waits for it, it goes out without T2 (AX.25 2.2: a
            poll is answered at the earliest opportunity; TNN does the same). TESTBBS N1. """
        if pf_bit and not cmd_bit:
            self.set_T2(stop=True)

    ######################################
    # New Connection Handling
    def accept_digi_rx(self):
        """ the caller's link of a digi joined, on its service channel: the announcement S1 left out (logbook
        'Connected fm', history, live path). Before, S1 wrote it with channel 1 and the caller's target as own
        call, a channel the digi then took back; the logbook read 'CH 1', the GUI played the connect sound
        (TESTBBS>AX25-13) """
        self._digi_rx = False
        self._set_user_db_ent()
        self._popt_handler.connection_manager.accept_new_connection(self)

    def accept_connection(self):
        self._set_user_db_ent()
        self._popt_handler.connection_manager.accept_new_connection(self)
        self._l3_link_event(up=True)
        if self.LINK_Connection:
            self._linked_cli_state(self.LINK_Connection, 5)     # other port: in its loop (D6)
            logger.debug(f"Conn {self.uid}: accept_digi_connection is LINK")
            if self.is_digi:
                # onward link of a digi (L3 digi, routing digi; set by AX25DigiConnection before the UA): join the
                # caller's side, nothing goes into the caller's stream (TNN via connect: no message). Before it was
                # recognised by digi_cfg of digi_call only: the routing digi (node call) and a digi call with SSID
                # ('MD2DIG-1', digi_cfg under 'MD2DIG') got '*** Connected to' (R37 R2/D1)
                if not self.accept_digi_connection():
                    logger.debug(f"Conn {self.uid}: accept_digi_connection: caller's side not joined yet")
                return
            # only a real AX.25 link can take a digi; an L4/local link (NET/ROM downlink, _DummyPort) gets
            # '*** Connected to' (live 26.12.: AttributeError accept_digi_conn on every RX, downlink never up)
            if _takes_digi(self.LINK_Connection) and POPT_CFG.get_digi_is_enabled(self.digi_call):
                logger.debug(f"Conn {self.uid}: accept_digi_connection")
                if self.accept_digi_connection():
                    logger.debug(f"Conn {self.uid}: accept_digi_connection True")
                    self.is_digi = True
                    return

            if getattr(self.LINK_Connection, 'downlink', False) is True:
                # GCV-51: the L/L+ downlink of a NET/ROM circuit says no line of its own - the node where the
                # user typed 'C <dest>' says '*** Connected to' once the circuit is up (its connect ack follows
                # this UA: DownlinkCLI state 5); before, the user read the line twice
                return
            self.send_to_link(
                f'\r*** Connected to {self.to_call_str}\r'.encode('ASCII', 'ignore')
            )

    def accept_digi_connection(self):
        logger.debug(f'DIGI Conn accept..  {self.uid}  ?')
        if not self.LINK_Connection:
            logger.debug(f'DIGI Conn accept: No LINK_Connection {self.uid}')
            logger.debug(f'DIGI Conn accept: No LINK_Connection {self.LINK_Connection}')

            return False
        digi_uid = str(self.LINK_Connection.uid)
        digi_uid = reverse_uid(digi_uid)
        link_conn_port = self.LINK_Connection.own_port
        if not _takes_digi(self.LINK_Connection):     # fail-closed: no AX.25 port behind the link (L4 session)
            logger.debug(f'DIGI Conn accept: link of {self.uid} has no AX.25 port')
            return False
        request = getattr(link_conn_port, 'request_conn_task', None)
        if request is None or link_conn_port is self.own_port:
            return bool(link_conn_port.accept_digi_conn(digi_uid))
        # D6: the digi is on the caller's port and joins the caller's side in that port's loop. True: handed
        # over (a digi that is gone by then only logs it)
        result = []
        request(self.LINK_Connection, lambda: result.append(link_conn_port.accept_digi_conn(digi_uid)),
                key='digi_accept')
        return result[0] if result else True

    def insert_new_connection(self):
        """ Insert connection for handling """
        is_service = self._is_service_connection
        self._popt_handler.connection_manager.insert_new_connection_PH(new_conn=self, is_service=is_service)

    # ======= Interconnect Lookup
    def expect_onward_connect(self, target: str):
        """ a node command that connects onward without 'C' in it (a bare alias of a connect script): the node's
            next 'connected to' line counts (fwd_connect, KOORDINATION>AX25-34). C/CONNECT lines are noted by
            send_data itself. """
        if not self.is_incoming_conn and target:
            fwd_state(self).expect_target(target, time.time(), explicit=True)

    @property
    def call_unproven(self) -> bool:
        """ the remote call is a node's word only (fwd_connect): taken from the answer to a typed alias, or from a
            'reconnected to' line, or any call taken from a node's line (call_by_line). CLI rights, user DB type and SYS
            auto login treat it as unproven (DEV-CLI) """
        # KOORDINATION 26.12. (RECHTE-96): any call a node's line gave (call_by_line), also an exact typed one - only
        # the node is proven, who is behind it is its word. call_by_alias stays the hop state (hop_is_node, fwd.hops).
        # call_by_line holds for the whole connection, also after a 'reconnected to' back to the start hop (fail safe)
        return (getattr(self, 'call_by_alias', False) is True or getattr(self, 'call_by_reconnect', False) is True
                or getattr(self, 'call_by_line', False) is True)

    def _fwd_rx_gap(self):
        """ link data that did not pass _set_dest_call_fm_data_inp (file transfer, PRP, BBS forward): the line in
            work of the onward connect detection is no line start any more (Security SOLL 2) """
        if not self.is_incoming_conn:
            fwd_state(self).rx_gap()

    def _set_dest_call_fm_data_inp(self, raw_data: b''):
        return onward_rx(self, raw_data)

    ##############################################
    # Gettaa
    @property
    def _is_service_connection(self):
        if self.l3_link is not None:
            return True
        if self.app_bind is not None or self.cli_type == CLI_TYP_TNC:
            return True
        return self.cli.service_cli

    @property
    def stat_cfg_borrowed(self) -> bool:
        """ True: own call has no station config, the one of the linked station is used """
        return self._stat_cfg_borrowed

    @property
    def get_stat_cfg(self):
        return dict(self._stat_cfg)

    @property
    def get_port_cfg(self):
        return dict(self._port_cfg)

    @property
    def get_param_T2(self):
        """ called fm GUI """
        return float(self._parm_T2)

    @property
    def get_PacLen(self):
        return self.parm_PacLen

    @property
    def get_MaxPac(self):
        return self.parm_MaxFrame

    @property
    def prp(self):
        return self._prp_remote

    def is_prp_opt_id_in_tx_buff(self, opt_id: int):
        return self._prp_remote.is_prp_opt_id_in_tx_buff(opt_id)

    def _init_address(self, ax25_conf: dict, rx: bool):
        """ Address part of __init__: calls, path, uid from the first frame (rx: frame of the remote) """
        self.axip_add = tuple(ax25_conf.get('axip_add', ()))
        if rx:
            self._incoming_conn     = True
            self.uid                = str(reverse_uid(ax25_conf.get('uid', '')))  # Unique ID for Connection
            self.to_call_str_add    = str(ax25_conf.get('from_call_str', ''))
            self.to_call_str        = str(ax25_conf.get('from_call_str', ''))
            self.my_call_str_add    = str(ax25_conf.get('to_call_str', ''))
            self.my_call_str        = str(ax25_conf.get('to_call_str', ''))
            self.my_call            = str(ax25_conf.get('to_call', ''))
            self.via_calls          = list(ax25_conf.get('via_calls_str', []))
            self.via_calls.reverse()
            self._requested_call    = None
        else:
            self._incoming_conn     = False
            self.uid                = str(ax25_conf.get('uid', ''))  # Unique ID for Connection
            self.to_call_str_add    = str(ax25_conf.get('to_call_str', ''))
            self.to_call_str        = str(ax25_conf.get('to_call_str', ''))
            self.my_call_str_add    = str(ax25_conf.get('from_call_str', ''))
            self.my_call_str        = str(ax25_conf.get('from_call_str', ''))
            self.my_call            = str(ax25_conf.get('from_call', ''))
            self.via_calls          = list(ax25_conf.get('via_calls_str', []))
            # the destination our side chose (C command, connect mask, link, program), fixed here
            self._requested_call    = str(ax25_conf.get('to_call_str', ''))

    @property
    def requested_call(self):
        """
        Destination our side asked for when it built this connection (C command, connect mask, link,
        program; with a digi path the destination after the digis); None on an incoming connection. A node's '*** connected to X' line changes to_call_str,
        never this. The CLI compares both (is_requested_call) before it acts on the new call.
        """
        return getattr(self, '_requested_call', None)

    def is_requested_call(self, call: str = None) -> bool:
        """ call (default: the current remote call to_call_str) is the destination we asked for.
        Case and an SSID -0 do not count. Always False on an incoming connection. """
        requested = _norm_call(self.requested_call)
        if not requested:
            return False
        return _norm_call(self.to_call_str if call is None else call) == requested

    @property
    def is_incoming_conn(self):
        return bool(self._incoming_conn)

    # ========= I/O Buffers
    @property
    def get_tx_buff_len(self):
        return self.tx_buf_rawData.length

    @property
    def get_unACK_buff_len(self):
        return len(self.tx_buf_unACK)

    @property
    def get_tx_buff(self):
        return self.tx_buf_rawData.buffer_get

    @property
    def is_tx_buff_empty(self):
        """ nothing to send now and nothing unacknowledged (S6/S10/digi: 'no I frame with N(R) comes': send RR).
            User text that COMP holds back does not count here, see has_tx_data. """
        return not self.tx_buf_unACK and not self._is_tx_buffer()

    @property
    def has_tx_data(self) -> bool:
        """ anything still to send, also user text that COMP holds back (TOP waits for #HUF:1#). For ways that end
            the connection themselves; conn_disco / request_conn_disco give the switch up and send it first. """
        return not self.is_tx_buff_empty or self._comp_held()

    def _comp_held(self) -> bool:
        """ COMP holds user text back (_is_tx_buffer says 'nothing to send now') """
        if self.comp is None or not self.comp.holding():
            return False
        return bool(self._prp_remote.is_tx_buffer() or not self.tx_buf_rawData.is_empty)

