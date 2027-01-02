import logging
import re
import threading
import time

from bbs.bbs_cfg_check import state_timeout_minutes
from bbs.bbs_constant import FWD_RESP_REJ, FWD_RESP_LATER, FWD_RESP_OK, FWD_RESP_ERR, FWD_ERR_OFFSET, \
    FWD_ERR, FWD_REJ, FWD_HLD, FWD_LATER, FWD_N_OK, FWD_OK, CR, MSG_H_FROM, MSG_H_TO, STAMP, MSG_HEADER_ALL, \
    FWD_RESP_HLD, FWD_RESP_N_OK, EOT, SOH, LF, STX
from bbs.bbs_hold import reason_log, reason_words, rule_reason
from bbs.bbs_charset import subject_from_bytes
from bbs.bbs_rx_error_store import save_rx_error
from bbs.bbs_service_mail import service_kind
from bbs.bbs_sysop_text import spn
from bbs.bbs_fnc import parse_forward_header, parse_fwd_paths, parse_path_line, decode_bin_mail, generate_sid, \
    split_fwd_message, prefer_head_value, fs_answer, parse_fs_line, is_stamp
from bbs import bbs_fwd_pw
from bbs import bbs_fwd_w0rli as w0rli
from cli.cliStationIdent import get_station_id_obj
from cli.cli_main import login_pw as lp
from core.security import conn_ip, get_security
from fnc.str_fnc import find_eol
from fnc.line_end import to_cr
from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger, BBS_LOG
from cfg.popt_config import POPT_CFG


_EOL_RE = re.compile(rb'\r\n|\n\r|\r|\n')     # CR LF and LF CR one line end each (zeilenende.md)
# End of a text mail (BBS_Specification: EOMA = ^Z EOL, EOMB = EOL "/EX" EOL). '/EX' only as a line of its own:
# '... http://a/ex' + CR must not end the mail (review R22d S1, data loss). The earliest end counts.
_EOM_RE = re.compile(rb'\x1a(?:\r\n|\n\r|\r|\n)|(?:^|(?<=[\r\n]))/ex(?:\r\n|\n\r|\r|\n)', re.IGNORECASE)

_OTHER_SEND_RE = re.compile(r'^S[A-Z]\s', re.IGNORECASE)

# review BBS-23: force_end() runs in another thread than the port loop; only one may close
_CLOSE_LOCK = threading.Lock()



def _head_log_value(key, val) -> bool:
    """ Log a proposal header field? Not empty ones, and not the size '0' of a W0RLI SP/SB line (it carries
        no size; the size of the received text is taken later, F-R1). """
    if not val:
        return False
    return not (key == 'message_size' and str(val).strip() == '0')

def split_next_mail(buf: bytes, bin_mode=False):
    """ Next complete mail from the received bytes: (mail, rest); (b'', buf) if none is complete yet.
        Text: up to ^Z / '/EX' (not included). Binary (FBB B/B1/B2): SOH header, STX blocks, EOT + checksum.
        Shared by the forward session and the passive forward (PRIO 57). Without memory: MailSplitter for a
        buffer that grows (R72). """
    return MailSplitter().split(buf, bin_mode=bin_mode)


# SECURITY>BBS-82 (F7 SOLL 1): the size a partner proposes is its own word - a proposal past this is refused, and
# what a mail may grow to is bounded by it whatever the proposal says (active and passive forward)
RX_ABS_MAX = 2 * 1024 * 1024


def rx_size(prop: dict) -> int:
    """ the proposed size as int: 0 without one (W0RLI), -1 when it is not a number of ASCII digits only
        (SECURITY>BBS-83: int() took '+1', '1_000' and other scripts' digits) """
    text = str((prop or {}).get('message_size', 0) or 0).strip()
    if not (text.isascii() and text.isdigit()):
        return -1
    return int(text)


_EOM_BACK = 6       # '\r' (lookbehind) + '/ex\r\n': a text end that began before the new bytes is found again


class MailSplitter:
    """ R72 hunt (DEV-BBS): split_next_mail scanned the whole buffer again on every call - the session calls it on
        each turn of the port loop while a mail comes in, the passive forward on each I frame. For a long mail
        (7PLUS bulletins in text mode) that grew with the square: 128 KiB 2 s, 1 MiB about 2 minutes of the port
        thread. It remembers the bytes it saw and how far they were read; when the next buffer only adds bytes at
        the end (buf.startswith(seen), exact), it reads on from there. Any other buffer (cut at the front, a new
        mail, the other mode) is read from the start, as before. """

    def __init__(self):
        self._seen = b''
        self._bin = None
        self._pos = 0           # text: bytes searched; binary: offset of the next block (0: header not read)

    def reset(self):
        self._seen, self._bin, self._pos = b'', None, 0

    def split(self, buf: bytes, bin_mode=False):
        buf = bytes(buf or b'')
        bin_mode = bool(bin_mode)
        resume = bool(self._seen) and self._bin is bin_mode and buf.startswith(self._seen)
        pos = self._pos if resume else 0
        self.reset()
        if not buf:
            return b'', buf
        if not bin_mode:
            # Text mode: ^Z EOL anywhere, '/EX' EOL only as a line of its own (R22d S1)
            match = _EOM_RE.search(buf, max(0, pos - _EOM_BACK))
            if match is None:
                self._seen, self._bin, self._pos = buf, False, len(buf)
                return b'', buf
            return bytes(buf[:match.start()]), bytes(buf[match.end():])
        mail, rest, pos = _split_bin(buf, pos)
        if not mail and pos:
            self._seen, self._bin, self._pos = rest, True, pos
        return mail, rest


def _split_bin(buf: bytes, pos: int = 0):
    """ FBB binary: (mail, rest, 0) when complete; (b'', buf, pos) with pos the next block to read (0: from the
        start) when not yet """
    if not pos:
        if SOH not in buf:
            logger.debug("no SOH")
            return b'', buf, 0
        start_idx = buf.index(SOH)
        if start_idx > 0:
            buf = buf[start_idx:]
        # Header lesen
        if len(buf) < 2:
            logger.debug("Mindestens SOH + Länge benötigt")
            return b'', buf, 0  # Mindestens SOH + Länge benötigt
        header_end = 2 + buf[1]
        if len(buf) < header_end:
            logger.debug("Nicht genug Daten für Header")
            return b'', buf, 0  # Nicht genug Daten für Header
        pos = header_end

    # Datenblöcke verarbeiten
    while pos < len(buf):
        if buf[pos] == EOT:
            if pos + 1 >= len(buf):
                logger.debug("Keine Prüfsumme")
                return b'', buf, pos  # Keine Prüfsumme
            # Vollständige Nachricht gefunden
            end_idx = pos + 2  # EOT + Prüfsumme
            return bytes(buf[:end_idx]), bytes(buf[end_idx:]), 0
        if buf[pos] != STX:
            # Ungültiger Blockstart, warte auf mehr Daten oder Fehler
            logger.debug("Ungültiger Blockstart, warte auf mehr Daten oder Fehler")
            return b'', buf, 0
        if pos + 1 >= len(buf):
            return b'', buf, pos  # Keine Blockgröße
        block_size = buf[pos + 1] or 256  # 0 bedeutet 256 Bytes gemäß Protokoll
        if pos + 2 + block_size > len(buf):
            return b'', buf, pos  # Nicht genug Daten für Block
        pos += 2 + block_size

    # Kein EOT gefunden, warte auf mehr Daten
    return b'', buf, pos


def parse_rx_mail(headers: dict, msg: bytes, log_tag: str):
    """ Text of a received mail -> fields of its proposal headers[<first BID>] (sender/receiver, BBS,
        msg, header, raw, path, fwd_path, time, subject, bid). Changes headers in place.
        Shared by the forward session and the passive forward (PRIO 57), no DB, no UserDB.
        Returns (bid, path_data, from_address, body). """
    # TODO: Again ..
    logTag  = log_tag + f"MSG-Parser> "
    logger.debug(f"msg: {msg}")
    # Find EOL Syntax
    eol = find_eol(msg)
    # BID und Binärmodus bestimmen
    bid = list(headers.keys())[0]
    bin_mode = headers.get(bid, {}).get('bin_mode', False)
    if bin_mode:
        subject = headers.get(bid, {}).get('subject', b'')
        msg = subject + eol + msg
    # F1: line based split like fbb, the raw text is kept (B2)
    raw_msg     = msg
    # GCV-68 (BBS-311): CR LF, LF CR and a lone LF are one line end each (fnc.line_end) - find_eol knows no LF CR,
    # a CR split left the LF in front of every next line (stored as an empty line); a mixed text split at one EOL
    msg, eol    = to_cr(msg), b'\r'
    parts       = split_fwd_message(msg, eol)
    lines       = [parts['subject']]
    h1_lines    = [parts['subject']] + parts['stamps']
    h2_lines    = parts['head_lines']
    header      = parts['header']
    msg         = parts['body']
    subject     = subject_from_bytes(parts['subject'])     # B0.11: lossless
    raw_stamps  = parts['stamps']
    logger.debug("#########################################")
    logger.debug(f"h1_lines : {h1_lines}")
    logger.debug(f"h2_lines : {h2_lines}")
    logger.debug(f"header   : {header}")
    logger.debug(f"msg      : {msg}")
    logger.debug(f"subject  : {subject}")
    logger.debug(f"raw_stamps : {raw_stamps}")
    logger.debug("#########################################")
    ####################################
    # Stamps   > R:
    bid         = ''
    bid_found   = False
    bid_found_e = False
    path        = []
    path_data   = []

    for stamp_line in list(raw_stamps):
        stamp_bid = ''
        if not stamp_line:
            BBS_LOG.debug(logTag + f"Empty Stamp-Line: {raw_stamps}")
            raw_stamps = raw_stamps[1:]
            continue
        if not is_stamp(stamp_line):
            BBS_LOG.debug(logTag + f"No Flag found in Stamp-Line: {stamp_line}")
            tr = False
            for msg_h in MSG_HEADER_ALL:
                if stamp_line.startswith(msg_h):
                    BBS_LOG.info(logTag + f"Header Flag found in Stamp-Line: {stamp_line}")
                    header      = lines[0]
                    h2_lines    = raw_stamps
                    BBS_LOG.debug(logTag + f"New Header  : {header}")
                    BBS_LOG.debug(logTag + f"New h2_lines: {h2_lines}")
                    tr = True
                    break
            if tr:
                break
            raw_stamps = raw_stamps[1:]
            continue

        raw_stamps = raw_stamps[1:]
        stamp_data = parse_path_line(stamp_line)
        if not stamp_data:
            BBS_LOG.warning(logTag + f"No StampData - Stamp-Line: {stamp_line}")
            continue
        path_data.append(stamp_data)
        path_line   = stamp_data.get('path_str', '')
        tmp_bid     = stamp_data.get('bid', '')
        # BBS-18: an R: line without number/'$:' (e.g. WinBox) is valid and carries no BID
        if tmp_bid:
            stamp_bid = str(tmp_bid).strip()
        # R63 (live log 25.12.): the BID of an R: line without '$:' is built from that hop's own number ('#:' or
        # 'nr@BBS'), so it differs from hop to hop - normal, not a warning. Before, two WARNING lines printed the
        # same value twice ('<bid> != <bid>': the new one against itself). Now: the BID found against this one.
        if bid != stamp_bid and bid and stamp_bid:
            BBS_LOG.debug(logTag + f"Stamp BID {stamp_bid!r} differs from the BID found {bid!r}")
            if bid in headers and stamp_bid in headers:
                # R67 log levels (B3): the partner's header, not our fault; R83-1 C1 (KOORDINATION>CORE-358): INFO,
                # PoPT handles it now (the proposal's BID counts, the other one marks the mail as known)
                BBS_LOG.info(logTag + f"Two BIDs found in MSG Header: bid: {bid} - stamp_bid: {stamp_bid}")
                BBS_LOG.debug(logTag + f"Path-Line: {path_line}")
                BBS_LOG.debug(logTag + f"MSG: {msg}")
                bid_found_e = True

        if stamp_bid == list(headers.keys())[0] and not bid_found:
            BBS_LOG.info(logTag + f"BID found in MSG Header: {stamp_bid}")
            BBS_LOG.debug(logTag + f"Path-Line: {path_line}")
            bid         = str(stamp_bid)
            bid_found   = True
        # Path

        if not path_line:
            BBS_LOG.warning(logTag + f"No path_line in StampData - StampData: {stamp_data}")
            continue
        path.append(path_line)

    ####################################
    # Header 2 > From:/To:
    from_address, to_address = '', ''
    for h2_line in h2_lines:
        if all((from_address, to_address)):
            break
        for h_from in MSG_H_FROM:
            if h2_line.startswith(h_from):
                from_address = h2_line.replace(h_from, b'')
                from_address = from_address.decode('ASCII', 'ignore')
                continue
        for h_to in MSG_H_TO:
            if h2_line.startswith(h_to):
                to_address = h2_line.replace(h_to, b'')
                to_address = to_address.decode('ASCII', 'ignore')
                continue

    if not all((from_address, to_address)):
        # BBS-106 / R63: some box programs send no From:/To: - the proposal's fields are used, the mail is stored
        BBS_LOG.info(logTag + f"From:/To: not found {(from_address, to_address)}, using the proposal")

    ####################################
    # BID Checks
    if bid_found_e:
        BBS_LOG.info(logTag + "BID parsing Error")         # R83-1 C1: INFO, see 'Two BIDs found'
        BBS_LOG.info(logTag + f"Unsure BID: {bid}")
        bid = list(headers.keys())[0]
        BBS_LOG.info(logTag + f"Fallback to next BID in FWD-Header: {bid} ")

    if not bid_found:
        # BBS-22: R: lines without '$:' (OpenBCM, WinBox) are valid, the proposal carries the BID
        bid = list(headers.keys())[0]
        BBS_LOG.debug(logTag + f"No BID in Stamps, using BID of the proposal: {bid}")

    if bid not in headers.keys():
        BBS_LOG.warning(logTag + f"Header BID not Found: {bid}")
        bid = list(headers.keys())[0]
        BBS_LOG.info(logTag + f"Fallback to next BID in FWD-Header: {bid} ")

    from_address = from_address.split(' ')
    while '' in from_address:
        from_address.remove('')
    from_address = ''.join(from_address[:3]).replace(' ', '')
    to_address = to_address.split(' ')
    while '' in to_address:
        to_address.remove('')
    to_address   = ''.join(to_address[:3]).replace(' ', '')

    # R63: no '@' (or none at all, see above) is not an error: the proposal fills in. Two '@' kept the old
    # ValueError path and its warning; split at the first one now, the rest belongs to the BBS part.
    sender_call, _at, sender_bbs = from_address.partition('@')
    receiver_call, _at, receiver_bbs = to_address.partition('@')
    for name, value in (('From:', from_address), ('To:', to_address)):
        if value and '@' not in value:
            BBS_LOG.debug(logTag + f"{name} {value!r} without @BBS, using the proposal's")

    # B0.13: From:/To: win over the (maybe cut) proposal fields
    for key, head_val in (('sender', sender_call), ('receiver', receiver_call)):
        prop_val = headers[bid][key]
        new_val  = prefer_head_value(head_val, prop_val)
        if head_val and new_val != head_val.upper():
            BBS_LOG.info(logTag + f"{key}: From:/To: {head_val} != proposal {prop_val}, using proposal")
        if key == 'sender':
            sender_call = new_val
        else:
            receiver_call = new_val
    if not '.' in sender_bbs and '.' in headers[bid]['sender_bbs']:
        sender_bbs = headers[bid]['sender_bbs']
    if not '.' in sender_bbs and path_data:
        # B0.13: origin BBS from the lowest R: line
        sender_bbs = path_data[-1].get('bbs_address', '') or sender_bbs
    if not sender_bbs:
        # KOORDINATION>BBS-106: no From: line and no R: line - the BBS of the proposal's BID, never empty
        sender_bbs = headers[bid]['sender_bbs']
    if headers[bid].get('swapped'):
        # PRIO 185: a SWAP rule rewrote the proposal - its address counts, not the To: line of the old one
        receiver_call, receiver_bbs = headers[bid]['receiver'], headers[bid]['recipient_bbs']
    else:
        receiver_bbs = proposal_bbs(receiver_bbs, headers[bid]['recipient_bbs'], logTag)

    headers[bid]['sender_bbs']    = sender_bbs
    headers[bid]['recipient_bbs'] = receiver_bbs
    headers[bid]['sender']        = sender_call
    headers[bid]['receiver']      = receiver_call

    headers[bid]['msg']           = msg.replace(eol, LF)
    headers[bid]['header']        = header.replace(eol, LF)
    # F-R1: W0RLI/MBL (SP/SB) carries no size, the proposal header has '0'. The DB refuses a mail
    # without size, after 'OK' was sent: the mail would be lost. Take the received text then.
    try:
        size_ok = int(headers[bid].get('message_size', 0) or 0) > 0
    except (TypeError, ValueError):
        size_ok = False
    if not size_ok:
        headers[bid]['message_size'] = max(1, len(headers[bid]['msg']))
    # B2/C1: raw text and text offset, stored once the DB has the columns (B1)
    headers[bid]['raw']           = raw_msg
    headers[bid]['body_offset']   = parts['body_offset']
    headers[bid]['path']          = path
    headers[bid]['fwd_path']      = parse_fwd_paths(path) # TODO: get Time from Header timecode
    # 'R:230513/2210z @:CB0ESN.#E.W.DLNET.DEU.EU [E|JO31MK] obcm1.07b5 LT:007'
    if path_data:
        headers[bid]['time']          = path_data[-1].get('time_stamp', '')
    else:
        headers[bid]['time']          = ''
    headers[bid]['subject']       = subject
    headers[bid]['bid']           = bid
    headers[bid]['other_bids']    = other_bids(bid, path_data)
    return bid, path_data, from_address, msg


def other_bids(bid: str, path_data) -> list:
    """ R83-1 C1 (user, live 31.12.): explicit '$:' BIDs of the R: lines other than the BID of the mail - a box
        gave the mail a BID of its own on the way, the mail is known by both. The BID of the proposal (FA/FB) is
        the one that counts; the others only mark the mail as known. A BID built from a hop's own number (line
        without '$:', R63) is no such BID. Upper case, each once. """
    own, ret = str(bid or '').strip().upper(), []
    for entry in path_data or ():
        flagged = str((entry or {}).get('flagged_bid', '') or '').strip().upper()
        if flagged and flagged != own and flagged not in ret:
            ret.append(flagged)
    return ret


def known_other_bid(bbs, msg: dict) -> str:
    """ R83-1 C1: the first other BID of the mail (other_bids) the box knows already, '' if none: then the mail is
        here by that BID (stored, forwarded, or own) - a second copy would be stored twice and offered again,
        a forward circle """
    for other in (msg or {}).get('other_bids', ()) or ():
        try:
            if bbs.is_bid_in_db(other) == FWD_RESP_N_OK:
                return other
        except Exception:       # noqa: BLE001 - no DB: the mail is stored as before
            logger.exception(f'BID check {other}')
            return ''
    return ''


def note_other_bids(bbs, msg: dict):
    """ R83-1 C1: the other BIDs of a stored mail stay known (PRIO 58a table): an offer of the same mail by one
        of them gets '-' """
    note = getattr(bbs, 'note_rx_bid', None)
    if not callable(note):
        return
    for other in (msg or {}).get('other_bids', ()) or ():
        note(other)


def proposal_bbs(head_bbs: str, prop_bbs: str, log_tag: str = '') -> str:
    """ KOORDINATION>BBS-106: the @BBS of the mail. The FB/FA proposal decides routing and forward: a To: line
        without @BBS (WP updates, some box programs send no From:/To: at all) takes the proposal's - before, a
        bulletin to 'WP@EU' was stored as 'WP@' and counted as local, so never forwarded. A To: @BBS that
        extends the proposal's (the full H address of a cut one) is kept; any other differing one gives way to
        the proposal, logged. """
    head = (head_bbs or '').strip().upper()
    prop = (prop_bbs or '').strip().upper()
    if not prop or head == prop:
        return head or prop
    if not head:
        BBS_LOG.info(log_tag + f"No @BBS in To:, using the proposal's: {prop}")
        return prop
    if head.startswith(prop + '.'):
        return head
    # K2 (KOORDINATION>BBS-284): the specified way (3.4), a partner's head - INFO, not WARNING (38 x in the corpus)
    BBS_LOG.info(log_tag + f"To: @BBS {head} != proposal {prop}, using the proposal")
    return prop


_SID_B1_RE = re.compile(r'B[1-4]')


def sid_has_b1(stat_id) -> bool:
    """ The SID announces B1 (resume): 'B1'..'B4' in the flags after the last '-', as OpenBCM tests it.
        A '1' of 'D1' (block CRC) does not count. """
    flags = str(getattr(stat_id, 'id_str', '') or '').strip('[]').rsplit('-', 1)[-1]
    return bool(_SID_B1_RE.search(flags))


class BBSConnection:
    def __init__(self, bbs_obj, ax25_connection, tx=True):
        self._ax25_conn      = ax25_connection
        self._ax25_port_id   = ax25_connection.port_id
        self._bbs            = bbs_obj
        self._db             = bbs_obj.get_db()
        self._userDB         = bbs_obj.get_userDB()
        self.e               = False
        ###########
        ###########
        #self._mybbs_flag     = self._bbs.bbs_id_flag
        #self._my_stat_id     = self._bbs.my_stat_id
        # self._dest_stat_id   = self._ax25_conn.cli.stat_identifier
        self._mybbs_flag     = b''
        self._my_stat_id     = None
        self._dest_stat_id   = None
        ################################
        # self._bbs_fwd_cmd  = self._ax25_conn.cli.stat_identifier.bbs_rev_fwd_cmd
        self._dest_bbs_call  = str(self._ax25_conn.to_call_str).split('-')[0]
        self._tx             = bool(tx)
        self._sid_rest       = ''    # text behind the partner's SID (S&F password challenge/answer)
        # Called side: the S&F password challenge went out with our SID in the BOX CLI (PRIO 19)
        self._pw_check       = None if tx else getattr(getattr(ax25_connection, 'cli', None),
                                                         'fwd_pw_check', None)
        self._feat_flag      = []
        self._handshake      = False
        self._is_bin_mode    = False
        self._logTag         = f"BBS-Conn ({self._dest_bbs_call}): "
        self._conn_to_timer  = time.time()
        self._created        = time.time()
        self._rx_total       = 0     # bytes received in this session (timeout log line, R31)
        self._tx_total       = 0     # bytes sent in this session (58d speed)
        ################################
        self._rx_buff        = b''
        self._splitter       = MailSplitter()     # R72: reads a growing buffer on, not again
        self._fq_wait_from   = None   # BBS-106/110: start of the short wait after our FF (monotonic)
        self._fq_wait_mark   = None   # (partner frames, bytes received) at that start
        self._fq_wait_off    = False  # partner active after our FF: only the long timeout
        self._rx_msg_header  = {}
        self._tx_msg_header  = b''
        self._tx_msg_BIDs    = []
        self._tx_fs_list     = ''    # '++-='
        self._send_next_time = []
        # J3: clean stop at reinit/exit (no new proposals, finish the current block, FQ on our turn)
        self._stop_req       = False
        self._closed         = False
        # W0RLI/MBL forward (KOORDINATION>BBS-39): one mail per exchange
        self._mode           = ''    # 'FBB' / 'W0RLI' after the SID
        self._w_bid          = ''    # mail offered / sent by us, waiting for the answer / the prompt
        self._w_ack          = ''    # 'S+'/'H': ack of _w_bid on the next prompt
        self._w_rev          = False # we are the master and sent 'F>': answer received mails with 'F>'
        self._w_offered      = set() # BIDs offered in this session: never twice (R22d S3)
        self._w_cr_end       = False # last line ended with CR at the end of the buffer (LF may follow)
        BBS_LOG.info(self._logTag + f'New FWD Connection> {self._dest_bbs_call} - TX: {tx}')
        ################################

        ################################
        # the entry of the full call (SSID picks one of several with this base call), as the partner check and the
        # S&F password challenge take it (H48F-BBS-2); a single entry is found by its base call as before
        self._fwd_cfg: dict = self._bbs.get_fwdCfg(str(self._ax25_conn.to_call_str or self._dest_bbs_call))
        if not self._fwd_cfg:
            BBS_LOG.error(f"No fwd_cfg found for {self._dest_bbs_call}")
            logger.error(f"No fwd_cfg found for {self._dest_bbs_call}")
            self.e = True
        ################################
        self._state_tab = {
            0: self._init_rev_fwd,
            1: self._wait_f_prompt,
            2: self._send_fwd_init_cmd,
            3: self._wait_f_new_msg_header,
            4: self._get_msg,
            5: self._wait_f_accept_msg,
            11: self._wait_fq,
            20: self._wait_sw_id,
            21: self.end_conn,
            # W0RLI/MBL
            30: self._w_wait_prompt,
            31: self._w_wait_answer,
            33: self._w_rx_cmd,
            34: self._w_rx_msg,
        }
        ################################
        if not self.e:
            features_flag = w0rli.sid_features(self._bbs.features_flag, self._bbs.get_pms_cfg(), self._fwd_cfg)
            self._mybbs_flag = generate_sid(features_flag)
            self._my_stat_id = get_station_id_obj(str(self._mybbs_flag))
            self._mybbs_flag = self._mybbs_flag.encode('ASCII', 'ignore')
            self._state = 20
            if not tx:
                BBS_LOG.info(self._logTag + f'Incoming Connection> {self._dest_bbs_call}')
                self._handshake = True
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'connect_c', 1)
        else:
            self._state = 21
            self.end_conn()


    def _is_b1_mode(self) -> bool:
        """ B1 (FBB extended, FS with H/R/E/!offset) only if both sides announced it. """
        return 'B' in self._feat_flag and '1' in self._feat_flag

    def _check_feature_flags(self):
        if not self._my_stat_id:
            BBS_LOG.error(f"No own State-ID !!!!")
            return False
        for el in self._dest_stat_id.feat_flag:
            if el in self._my_stat_id.feat_flag:
                self._feat_flag.append(str(el))
        if '1' in self._feat_flag and not all((sid_has_b1(self._dest_stat_id), sid_has_b1(self._my_stat_id))):
            # the SID parser takes any '1' (e.g. 'D1' = block CRC in OpenBCM/WinBox): B1 only from 'B1'..'B4'
            self._feat_flag.remove('1')
        BBS_LOG.info(self._logTag + f'Features> {self._feat_flag}')
        if '$' not in self._feat_flag:
            return False
        if 'B' in self._feat_flag:
            self._is_bin_mode = True
        # self._is_bin_mode = False
        BBS_LOG.info(self._logTag + f'Bin Mode> {self._is_bin_mode}')
        return True

    def connection_cron(self):
        if self._closed:
            return
        if self._stop_req and self._state in (0, 1, 20):
            # Handshake not done yet: nothing in flight, just leave
            BBS_LOG.info(self._logTag + f'Stop requested during handshake (state {self._state})')
            self._close(send_fq=False)
            return
        self._exec_state()
        self._check_conn_timeout()

    ###########################
    # J3: clean stop
    def request_stop(self):
        """ Non blocking. The port loop ends the session on our next turn with FQ. """
        if not self._stop_req:
            BBS_LOG.info(self._logTag + f'Stop requested (state {self._state})')
        self._stop_req = True

    def is_stop_requested(self) -> bool:
        return self._stop_req

    def is_busy_with_msg(self) -> bool:
        """ True while a mail block is in flight (receiving mails or waiting for FS / sending) """
        return self._state in (4, 5, 31, 34) or bool(self._rx_msg_header) or bool(getattr(self, '_w_bid', ''))

    def is_closed(self) -> bool:
        return self._closed

    _rx_total = 0       # class default: sessions built without __init__ (tests, older pickles)
    DEAD_GRACE = 10     # s: the link sets bbs_connection right after bbs_main returned the session

    def is_dead(self, now=None) -> bool:
        """ Closed, or the link no longer runs this session (no cron, no RX will reach it). """
        if self._closed:
            return True
        if (time.time() if now is None else now) - self._created < self.DEAD_GRACE:
            return False
        return getattr(self._ax25_conn, 'bbs_connection', None) is not self

    def abandon(self):
        """ Leave without touching the link (bbs_main removes dead sessions): only release the
            mails reserved for this session. bbs_main removes it from its list. """
        if not self._claim_close():
            return
        self._state = 21
        try:
            self._db.bbs_outMsg_release_wait_by_list(list(self._send_next_time))
        except Exception as ex:
            logger.error(self._logTag + f'release wait: {ex!r}')
        self._send_next_time = []

    def force_end(self):
        """ Deadline reached: end without error count. Unacked out mails stay in the FWD-Q
        (acked only on the partner's next FS/FF), incoming mails not complete are not stored:
        the next run starts clean. """
        if self._closed:
            return
        BBS_LOG.warning(self._logTag + f'Forced end (state {self._state})')
        self._close(send_fq=False)

    def _send_ff_or_quit(self, next_state: int):
        """ Our turn and nothing (more) to propose: FF, or FQ if a stop is requested """
        if self._stop_req:
            BBS_LOG.info(self._logTag + 'Stop requested: sending FQ')
            self._close(send_fq=True)
            return
        self._connection_tx(b'FF\r')
        self._fq_wait_from = None
        self._fq_wait_off = False
        self._state = next_state

    def _claim_close(self) -> bool:
        """ True for exactly one caller: sets _closed under a lock """
        with _CLOSE_LOCK:
            if self._closed:
                return False
            self._closed = True
            return True

    def _close(self, send_fq: bool):
        """ Clean end: no '**', no error count """
        if not self._claim_close():
            return
        if send_fq:
            try:
                self._connection_tx(b'FQ\r')
            except Exception as ex:
                BBS_LOG.warning(self._logTag + f'FQ not sent: {ex}')
        self._state = 21
        self._cleanup_and_disco()

    def _get_lines_fm_rx_buff(self, data, cut_rx_buff=False, whole_line=False):
        """ Lines of the RX buffer up to the one with `data`. whole_line (FBB keywords F> FF FQ FS **): only a
            complete line (ended by CR) that starts with `data` counts, a leading LF (CR LF peer) is dropped.
            Before, 'FF' anywhere matched: a fragmented proposal block with '#FFM' in an address, a call or a BID
            ended the session (finding R42 BBS hunt). """
        if whole_line:
            return self._get_keyword_lines(data, cut_rx_buff)
        if type(data) is str:
            try:
                data = data.encode('ASCII')
            except UnicodeEncodeError:
                logger.debug(self._logTag + "_get_lines_fm_rx_buff: UnicodeEncodeError")
                BBS_LOG.debug(self._logTag + "_get_lines_fm_rx_buff: UnicodeEncodeError")
                return []

        if data in self._rx_buff:
            tmp = self._rx_buff.split(CR)
            ret = []
            cut_index = 0
            for line in list(tmp):
                ret.append(line)
                cut_index += len(line) + len(CR)
                if data in line:
                    break
            # if len(_tmp) > len(_ret):
            if cut_rx_buff:
                self._rx_buff = bytes(self._rx_buff[cut_index:])
            return ret
        return []

    def _get_keyword_lines(self, data, cut_rx_buff: bool) -> list:
        if isinstance(data, str):
            data = data.encode('ASCII', 'ignore')
        if not data or data not in self._rx_buff:
            return []
        lines = self._rx_buff.split(CR)
        cut_index = 0
        for i, line in enumerate(lines[:-1]):           # the last piece has no CR yet: not complete
            cut_index += len(line) + len(CR)
            if line.lstrip(b'\n').lstrip().startswith(data):
                if cut_rx_buff:
                    self._rx_buff = bytes(self._rx_buff[cut_index:])
                return [el.lstrip(b'\n') for el in lines[:i + 1]]
        return []

    def _get_next_mail_fm_rx_buff(self, bin_mode=False):
        """ The next mail from the RX buffer (b'' if none is complete yet), see split_next_mail """
        splitter = getattr(self, '_splitter', None)
        if splitter is None:
            splitter = self._splitter = MailSplitter()
        mail, self._rx_buff = splitter.split(self._rx_buff, bin_mode=bin_mode)
        return mail

    def _connection_tx(self, raw_data: b''):
        logger.debug(f"fwd-conn-TX({self._dest_bbs_call}): State:    {self._state}")
        logger.debug(f"fwd-conn-TX({self._dest_bbs_call}): raw_data: {raw_data}")
        self._ax25_conn.send_data(data=raw_data)
        self._tx_total = getattr(self, "_tx_total", 0) + len(raw_data)
        self._bbs.set_bbs_statistic(self._dest_bbs_call, 'bytes_tx', len(raw_data))
        self._reset_conn_timeout()

    def connection_rx(self, raw_data: b''):
        if raw_data:
            self._reset_conn_timeout()
            self._rx_total += len(raw_data)
        # self._debug_rx_buff += bytes(raw_data)
        logger.debug(f"fwd-conn-RX({self._dest_bbs_call}): State:    {self._state}")
        logger.debug(f"fwd-conn-RX({self._dest_bbs_call}): raw_data: {raw_data}")
        self._rx_buff += bytes(raw_data)
        self._bbs.set_bbs_statistic(self._dest_bbs_call, 'bytes_rx', len(raw_data))
        if self._state == 11:
            return False
        return True

    def end_conn(self):
        # State 21
        if not self._claim_close():
            return

        # the partner may already be gone (DEV-TestBBS 22.12.: OpenBCM ends on EMSGSIZE): a parting line
        # that cannot be sent must not keep the session and its reserved mails from being cleaned up
        try:
            if getattr(self, '_mode', '') == w0rli.MODE_W0RLI and self._state != 20:
                # W0RLI has no abort line: just leave. Mail not acked stays in the queue.
                self._bbs.set_error(self._dest_bbs_call)
            elif self._state in [0, 1, 2, 3, 5, 20]:
                self._bbs.set_error(self._dest_bbs_call)
                self._send_abort()
            elif self._state == 4:
                self._bbs.set_error(self._dest_bbs_call)
                self._send_checksum_error()
            elif self._state == 11:
                """ F*** OpenBCM 1.08-6-g5b69 """
                self._connection_tx(b'FQ\r')
        except Exception as ex:
            BBS_LOG.warning(self._logTag + f'End-Conn: parting line not sent (state {self._state}): {ex!r}')

        self._cleanup_and_disco()

    def _cleanup_and_disco(self):
        logTag = self._logTag + 'End-Conn > '
        BBS_LOG.info(logTag + f'try to remove bbsConn > {self._dest_bbs_call} - State: {self._state}')
        if not self._bbs.end_fwd_conn(self):
            BBS_LOG.error(logTag + f'Error, end_fwd_conn() - {self._dest_bbs_call}')
        self._bbs.set_bbs_timeout(self._dest_bbs_call)
        # self._ax25_conn.cli.change_cli_state(state=1)
        self._ax25_conn.bbs_connection = None
        # Cleanup Wait MSG.
        self._db.bbs_outMsg_release_wait_by_list(list(self._send_next_time))
        self._send_next_time = []
        self._ax25_conn.conn_disco()
        """
        called in self._bbs.end_fwd_conn(self)
        for bid in list(self._rx_msg_header.keys()):
            if not self._bbs.delete_incoming_fwd_bid(bid):
                BBS_LOG.error(logTag + f'Error, delete_incoming_fwd_bid() - {self._dest_bbs_call} - BID: {bid}')
            del self._rx_msg_header[bid]
        """

    def _send_abort(self):
        self._connection_tx(b'**\r')

    def _send_checksum_error(self):
        self._connection_tx(b'*** Checksum error\r')

    def _send_my_bbs_flag(self):
        # print(f"_send_my_bbs_flag: {self._mybbs_flag}")
        self._connection_tx(self._mybbs_flag + self._fwd_pw_answer() + CR)

    ###########################
    # Password protected S&F (OpenBCM Kap. 11.1.3/11.2.3, bbs/bbs_fwd_pw.py). Never log the answer.
    def _fwd_pw_answer(self) -> bytes:
        """ Calling side: ' ' + answer to the partner's challenge behind our SID, or b''. """
        if not self._tx or not self._fwd_cfg:
            return b''
        pw_type, password = bbs_fwd_pw.sf_pw_cfg(self._fwd_cfg, self._userDB, self._dest_bbs_call)
        asked = bbs_fwd_pw.parse_challenge(self._sid_rest)
        if pw_type == lp.PW_TYPE_OFF:
            if asked:
                BBS_LOG.warning(self._logTag + 'Partner asks for a forward password, but S&F password '
                                               'is off for it')
                self._fwd_pw_gui_warn('bbs_sfpw_off', asked[0])
            return b''
        answer = bbs_fwd_pw.make_answer(pw_type, password, self._sid_rest)
        if answer is None:
            if password == bbs_fwd_pw.ERR_NO_PW:
                why = 'no BBS password for the partner in the UserDB'
                if asked:
                    self._fwd_pw_gui_warn('bbs_sfpw_nopw', asked[0])
            elif not asked:
                why = 'the partner asked for none'
            elif asked[0] != pw_type:
                why = f'the partner asks {asked[0]}, set is {pw_type}'
                self._fwd_pw_gui_warn('bbs_sfpw_type', asked[0], pw_type)
            else:
                why = 'position outside the password'
            BBS_LOG.warning(self._logTag + f'No forward password answer ({why})')
            return b''
        BBS_LOG.info(self._logTag + f'Forward password answered ({pw_type})')
        return b' ' + answer.encode('ASCII', 'ignore')

    def _fwd_pw_gui_warn(self, key: str, *args):
        """ R83-1 C4 (KOORDINATION>CORE-346): the partner sent an S&F password challenge and we do not answer it
            (S&F password off or another type, no BBS password) - a line in the monitor of the GUI (local and
            remote: core_api.sysmsg_to_gui), in its language; the forward then ends with the partner's
            '*** pw failure'. Only types and the call, never a password or an answer. A hint: never raises """
        try:
            api = getattr(getattr(self._bbs, '_port_handler', None), 'api', None)
            say = getattr(api, 'sysmsg_to_gui', None)
            if callable(say):
                from fnc.str_fnc import get_strTab
                say(get_strTab(key, POPT_CFG.get_guiCFG_language()).format(self._dest_bbs_call, *args))
        except Exception as ex:     # noqa: BLE001 - the monitor line is a hint only, the log line is written
            log_throttled(BBS_LOG, logging.WARNING, ('fwd_pw_gui_warn', type(ex).__name__),
                          self._logTag + f'Forward password: monitor line not shown ({type(ex).__name__})')

    def _fwd_pw_ok(self) -> bool:
        """ Called side: the partner's answer behind its SID. Fail closed when the S&F password is set
            but no challenge went out. One check per challenge; the security wait counts as well. """
        if self._tx:
            return True
        check = self._pw_check if isinstance(self._pw_check, bbs_fwd_pw.FwdPwCheck) else None
        cfg_type = lp.norm_pw_type((self._fwd_cfg or {}).get(bbs_fwd_pw.SF_PW_FIELD))
        if check is None or not check.active:
            if cfg_type == lp.PW_TYPE_OFF:
                return True
            BBS_LOG.error(self._logTag + f'S&F password {cfg_type} set, but no challenge was sent')
            self._report_fwd_pw('login_fail', cfg_type)
            return False
        try:
            wait = float(getattr(get_security(), 'login_wait', lambda *_: 0.0)('bbs_login',
                                                                                 self._dest_bbs_call) or 0.0)
        except Exception as ex:
            # AP-10 A2: never 'no wait' on an error - refuse this try, the partner tries again later
            BBS_LOG.error(self._logTag + f'Forward password: security wait failed ({type(ex).__name__}), '
                                         f'try refused')
            self._report_fwd_pw('login_fail', check.pw_type)
            return False
        ok = wait <= 0 and check.check(self._sid_rest)
        self._report_fwd_pw('login_ok' if ok else 'login_fail', check.pw_type)
        if ok:
            BBS_LOG.info(self._logTag + f'Forward password ok ({check.pw_type})')
        else:
            BBS_LOG.warning(self._logTag + f'Forward password failed ({check.pw_type}'
                                           f'{", wait running" if wait > 0 else ""})')
        return ok

    def _report_fwd_pw(self, kind: str, pw_type: str):
        try:
            port_id = int(self._ax25_port_id)
        except (TypeError, ValueError):
            port_id = -1
        try:
            get_security().report('bbs_login', conn_ip(self._ax25_conn), kind, port_id=port_id,
                                  call=self._dest_bbs_call, method=f'FWD-{pw_type}')
        except Exception as ex:
            logger.error(self._logTag + f'Security report failed: {ex!r}')

    def _exec_state(self):
        # print(f"BBS-Conn Stat-Exec: {self._state}")
        return self._state_tab[self._state]()

    def _check_conn_timeout(self):
        if not self._fwd_cfg:
            BBS_LOG.error(f"No fwd_cfg found for {self._dest_bbs_call}")
            logger.error(f"No fwd_cfg found for {self._dest_bbs_call}")
            self.end_conn()
            return
        # 0 used to switch the timeout off: a silent partner holding the link blocked the port for good
        # C9 (KOORDINATION>BBS-244): the minutes of this state group (t_o_state), else t_o_dead_conn
        timeout_var = state_timeout_minutes(self._fwd_cfg, self._state) * 60
        self._note_tx_progress()
        if time.time() > timeout_var + self._conn_to_timer:
            text = f"Connection Timeout for {self._dest_bbs_call} after {timeout_var // 60} min: {self._timeout_reason()}"
            BBS_LOG.warning(text)
            logger.debug(text)
            self.end_conn()
            return

    _WAIT_TEXT = {1: 'waiting for the prompt', 2: 'sending', 3: 'waiting for proposals or FF',
                  4: 'receiving a mail', 5: 'waiting for FS', 11: 'sent FF, waiting for FQ'}

    def _timeout_reason(self) -> str:
        """ R31: tell 'the L2 link never came up' from 'link up, but no SID' and from a stall after the SID. """
        l2_state = getattr(self._ax25_conn, 'l3_state_id', None)
        if isinstance(l2_state, int) and l2_state < 5:
            if l2_state == 2:
                return 'no L2 link (connect not answered)'
            return f'no L2 link (L2 state {l2_state})'
        if self._state == 20:
            if not self._rx_total:
                return 'link up, but nothing received (no SID)'
            return f'link up, no SID ({self._rx_total} bytes received, no [..$] line)'
        wait = self._WAIT_TEXT.get(self._state, f'state {self._state}')
        if self._state == 3 and self._tx_fs_list:
            # R42 BBS hunt (TESTBBS>BBS-50 T3a): our mails went out after FS, the partner has not acked them yet
            # ('waiting for proposals' alone pointed to the wrong side when the link broke while sending)
            sent = sum(1 for code in self._tx_fs_list if code == '+')
            pending = self._link_tx_pending()
            if pending:
                wait = f'sending our {sent} mail(s), {pending} bytes still in the link'
            else:
                wait = f'sent our {sent} mail(s), waiting for proposals or FF'
        return f'after the SID, {wait} (state {self._state}, {self._rx_total} bytes received)'

    def _reset_conn_timeout(self):
        self._conn_to_timer = time.time()

    def _link_tx_pending(self):
        """ What we handed to the link and it has not got rid of yet (bytes, or bytes + unACK frames on links
            without _tx_pending_bytes). None if the link does not tell. """
        conn = getattr(self, '_ax25_conn', None)
        if conn is None:
            return None
        try:
            pending = getattr(conn, '_tx_pending_bytes', None)
            if callable(pending):
                return pending()
            tx_len = getattr(conn, 'get_tx_buff_len', None)
            if tx_len is None:
                return None
            return int(tx_len) + int(getattr(conn, 'get_unACK_buff_len', 0) or 0)
        except (AttributeError, TypeError, ValueError):
            return None     # unreadable: the plain RX/TX timer applies

    def _note_tx_progress(self):
        """ BBS-F1: over a slow digi our mails stay in L2 for minutes after the hand-over. While that backlog
            shrinks the partner is alive, the dead-connection timer restarts. A backlog that does not move
            (peer RNR, no acks) still runs into the timeout. """
        pending = self._link_tx_pending()
        last = getattr(self, '_tx_pending_last', None)
        self._tx_pending_last = pending
        if pending is None or last is None:
            return
        if pending < last:
            self._reset_conn_timeout()

    ###########################
    # States
    def _init_rev_fwd(self):
        self._rx_buff = b''
        self._send_my_bbs_flag()
        self._handshake = True
        self._state = 20
        """
        if 'F' in self._feat_flag:
            self._state = 2
        else:
            self._state = 1
        """
        return True

    def _wait_f_prompt(self):
        # 1
        """
        if self._get_lines_fm_rx_buff('>', cut_rx_buff=True):
            self._state = 2
        """
        if self._rx_buff.endswith(b'>\r'):
            self._rx_buff = b''
            self._state   = 2

    def _send_fwd_init_cmd(self):
        # 2
        if not self._handshake:
            if 'F' not in self._feat_flag:
                logger.error(f"Feat-Flag no mode F (F6FBB Batch forwarding protocol): {self._feat_flag}")
                self.e      = True
                self._state = 21
                return

            self._send_my_bbs_flag()
            self._handshake = True

        if self._is_fwd_q():
            tx = self._tx_msg_header + b'F>\r'
            self._connection_tx(tx)
            self._state = 5
        else:
            self._send_ff_or_quit(3)

    def _wait_f_new_msg_header(self):
        # 3
        rx_lines = self._get_lines_fm_rx_buff('F>', cut_rx_buff=True, whole_line=True)
        if rx_lines:
            self._ack_out_msg()
            if self.is_closed():
                return                  # _ack_out_msg ended the session: no proposals taken, no FS sent
            ret = self._parse_header(rx_lines)
            fs_line = fs_answer(ret[0], b1=self._is_b1_mode())
            self._connection_tx(b'FS ' + fs_line.encode('ASCII', 'ignore') + b'\r')
            self._count_opt('mail_rx_no', str(ret[0]).count(FWD_RESP_N_OK))     # own answers: R/E stay apart
            if ret[1]:
                self._state = 4
            else:
                self._state = 2
        elif self._get_lines_fm_rx_buff('FF', cut_rx_buff=True, whole_line=True):
            self._ack_out_msg()
            if self.is_closed():
                return
            if self._is_fwd_q():
                tx = self._tx_msg_header + b'F>\r'
                self._connection_tx(tx)
                self._state = 5
            else:
                # R31 V6: both sides have nothing left. FBB answers the partner's FF with FQ and the
                # station that sends FQ disconnects. Before, PoPT answered FF and waited for an FQ
                # (state 11): one answer more, and a lost frame left the session hanging until the timeout.
                BBS_LOG.info(self._logTag + 'FF received, nothing to send: FQ and disconnect')
                self._close(send_fq=True)
        elif self._get_lines_fm_rx_buff('FQ', cut_rx_buff=False, whole_line=True):
            self._state = 21
            self.end_conn()
        elif self._get_lines_fm_rx_buff('**', cut_rx_buff=False, whole_line=True):
            self.e = True
            self._partner_warn('error_line', f"{self._dest_bbs_call} is sending Error: {bytes(self._rx_buff)[:80]}")
            self._state = 21
            self.end_conn()

    def _is_fwd_q(self):
        if self._stop_req:
            # J3: no new proposals while stopping
            return False
        self._check_msg_to_fwd()
        if self._tx_msg_header:
            return True
        return False

    # R72 (KOORDINATION F7): what a mail may grow to while it comes in - as the passive forward
    RX_SLACK = 4096          # bbs_passive_fwd.MAIL_SLACK
    RX_PLAIN_MAX = 250_000   # bbs_passive_fwd.PLAIN_MAX: a text without a size (W0RLI SEND, size 0)

    def _rx_limit(self, bid=None) -> int:
        size = rx_size(self._rx_msg_header.get(bid)) if bid else 0
        return min(size, RX_ABS_MAX) * 2 + self.RX_SLACK if size > 0 else self.RX_PLAIN_MAX

    def _rx_too_big(self, bid=None) -> bool:
        """ R72 (KOORDINATION F7): the receive buffer of an unfinished mail past _rx_limit - a partner sending without
            an end filled memory, each frame reset the timeout. Abort the session (the mail stays at the partner, it
            got no FS/next proposal for it), a WARNING without the partner's bytes, a sysop PN gated per partner """
        limit = self._rx_limit(bid)
        if len(self._rx_buff) <= limit:
            return False
        proposed = (self._rx_msg_header.get(bid) or {}).get('message_size', 0) if bid else 0
        bid_text = safe_text(str(bid or '-'), 12)
        self._partner_warn('rx_big', f'mail {bid_text} of {self._dest_bbs_call} past {limit} bytes '
                                     f'(proposal {proposed}): session aborted')
        self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_error', 1)
        if hasattr(self._bbs, 'gated_sysop_msg'):
            self._bbs.gated_sysop_msg(self._dest_bbs_call, 'rx_big', spn('bbs_spn_t_rx_big'),
                                      spn('bbs_spn_rx_big', self._dest_bbs_call, bid_text, limit, proposed))
        self._rx_buff = b''
        self.end_conn()
        return True

    def _get_msg(self):
        # 4
        bid        = list(self._rx_msg_header.keys())[0]
        bin_mode   = self._rx_msg_header.get(bid, {}).get('bin_mode', False)
        next_mail  = self._get_next_mail_fm_rx_buff(bin_mode=bin_mode)
        if not next_mail and self._rx_too_big(bid):
            return
        if next_mail:
            if bin_mode:
                result = decode_bin_mail(next_mail)
                if not result:
                    self._partner_warn('bin_decode', f"binary mail {bid} of {self._dest_bbs_call} not decoded")
                    self.end_conn()
                    return
                self._rx_msg_header[bid]['subject'] = result.get('title', b'')
                self._parse_msg_safe(result.get('decompressed', b''))
            else:
                self._parse_msg_safe(next_mail)
        if not self._rx_msg_header:
            #    self._connection_tx(b'FF\r')
            #    self._state = 11
            if self._is_fwd_q():
                tx = self._tx_msg_header + b'F>\r'
                self._connection_tx(tx)
                self._state = 5
            else:
                self._send_ff_or_quit(11)
            #if self._rx_buff:
            #    logger.debug(f"bin: {bin_mode}")
            #    logger.debug(f"rx_buff: {self._rx_buff}")
            #    logger.debug(f"state: {self._state}")
            #    logger.debug(f"next_mail: {next_mail}")

    FWD_OFFSET_MAX = 3      # '!offset' answers for one mail before it is given up ('EO')
    # R83 user finding (bbs_forward.md 3.4.1): '=' (later) or no answer for one mail at one partner, offered every
    # run for days (hundreds of times), never sent. Given up ('EL', sysop PN, 'Offer again' in the queue) after
    # FWD_LATER_MAX_H hours since the first such answer of this run, or after FWD_LATER_MAX_TRY answers in all (the
    # column try, kept over a restart; below 127, the TINYINT of MySQL). A short '=' (partner receives it from
    # another box right now) is over in minutes and never reaches either limit.
    FWD_LATER_MAX_H = 24
    FWD_LATER_MAX_TRY = 120
    FWD_LATER_MIN_TRY = 2   # the hours count only from the second such answer on

    def _offset_given_up(self, bid: str, fwd_id: str) -> bool:
        """ R42 BBS hunt: a partner that asks for a resume although B1 was not negotiated got the whole block back
            as 'later', every session, with no limit: no mail to it went any more. After FWD_OFFSET_MAX such
            answers the mail is given up ('EO', sysop PN, can be sent again by hand); the others go on. """
        try:
            count = int(self._bbs.note_fwd_offset(fwd_id))
        except (AttributeError, TypeError, ValueError):
            return False
        if count < self.FWD_OFFSET_MAX:
            return False
        self._partner_warn('offset', f"{bid}: {self._dest_bbs_call} asked {count}x to resume at an offset, "
                                     f"resume not negotiated: given up (EO)")
        self._bbs.ack_next_fwd_q(fwd_id, 'EO')
        self._bbs.send_sysop_msg(topic=spn('bbs_spn_t_error_mail'),
                                 msg=spn('bbs_spn_offset', bid, fwd_id, self._dest_bbs_call, count))
        return True

    def _later_given_up(self, bid: str, fwd_id: str, why: str) -> bool:
        """ R83 user finding: one more '=' / missing answer for this mail at this partner - True when it is given up
            now ('EL', sysop PN; the caller does not mark it 'SW' then) """
        try:
            count, hours = self._bbs.note_fwd_later(fwd_id)
            count, hours = int(count), float(hours)
        except (AttributeError, TypeError, ValueError):
            return False
        if count < self.FWD_LATER_MAX_TRY and (count < self.FWD_LATER_MIN_TRY or hours < self.FWD_LATER_MAX_H):
            return False
        self._partner_warn('later', f"{bid}: {self._dest_bbs_call} answered {count}x {why} in {hours:.1f} h: "
                                    f"given up (EL)")
        self._bbs.ack_next_fwd_q(fwd_id, 'EL')
        self._bbs.send_sysop_msg(topic=spn('bbs_spn_t_error_mail'),
                                 msg=spn('bbs_spn_later', bid, fwd_id, self._dest_bbs_call, count,
                                         *self._later_run_text(fwd_id, count, hours)))
        return True

    def _later_run_text(self, fwd_id: str, count: int, hours: float) -> tuple:
        """ R83-1 C12: (answers of this run, local time of its first one) for the sysop mail - the count in all
            comes from the column try (kept over months), the hours only from this run: 'since 0 h' with 953 """
        try:
            run, since = self._bbs.fwd_later_run(fwd_id)
            run, since = int(run), float(since)
        except (AttributeError, TypeError, ValueError):
            run, since = 0, 0.0
        if since <= 0:
            run, since = count, time.time() - hours * 3600
        return run, time.strftime('%Y-%m-%d %H:%M', time.localtime(since))

    def _wait_f_accept_msg(self):
        # 5
        """
        + or Y : Yes, message accepted
        - or N : No, message already received
        = or L : Later, already receiving this message
        H : Message is accepted but will be held
        R : Message is rejected
        E : There is an error in the line
        !offset or Aoffset : Yes, message accepted from (Offset)
        """
        rx_bytes = self._get_lines_fm_rx_buff('FS', cut_rx_buff=True, whole_line=True)
        if not rx_bytes:
            return False
        fs_line = ''
        for el in rx_bytes:
            if b'FS' in el:
                fs_line = el.decode('ASCII', 'ignore')
                break
        tokens = parse_fs_line(fs_line)
        self._tx_fs_list = ''.join(code for code, _ in tokens)
        bids = list(self._tx_msg_BIDs)
        # R83 user finding: the answer codes on INFO (no mail content), so a '=' that never ends shows in the log
        BBS_LOG.info(self._logTag + f"FS '{self._tx_fs_list}' for {len(bids)} proposal(s)")
        if len(tokens) != len(bids):
            BBS_LOG.warning(self._logTag + f"FS answers ({len(tokens)}) != proposals ({len(bids)}): {fs_line}")
        if any(code == '!' and offset for code, offset in tokens):
            # B0.7/F5: resume was not negotiated (no B1). Sending any mail of this block would let
            # the partner take it as the rest of the '!' mail: send nothing, retry all next time.
            BBS_LOG.warning(self._logTag + f"FS with offset, resume not supported, ending session: {fs_line}")
            offset_bids = {bids[i] for i, (code, offset) in enumerate(tokens[:len(bids)]) if code == '!' and offset}
            for bid in bids:
                fwd_id = self._get_fwd_id(bid)
                if bid in offset_bids and self._offset_given_up(bid, fwd_id):
                    continue
                self._db.bbs_outMsg_wait_by_FWD_ID(fwd_id)
                # BBS-11: released to 'S=' again when the session ends (like FWD_LATER)
                self._send_next_time.append(fwd_id)
                self._bbs.ack_next_fwd_q(fwd_id, 'SW')
            self._tx_msg_header = b''
            self._state = 21
            self.end_conn()
            return True
        i = 0
        for flag, offset in tokens[:len(bids)]:
            fwd_id = self._get_fwd_id(bids[i])
            if flag == '!' and not offset:
                # '!0' = accepted from the start
                flag = '+'
            if flag in FWD_OK:
                self._tx_out_msg_by_bid(bids[i])
            elif flag in FWD_N_OK:
                # self._db.bbs_act_outMsg_by_FWD_ID(fwd_id, 'S-')
                self._bbs.ack_next_fwd_q(fwd_id, 'S-')
            elif flag in FWD_LATER:
                if self._later_given_up(bids[i], fwd_id, "'='"):
                    i += 1
                    continue
                self._db.bbs_outMsg_wait_by_FWD_ID(fwd_id,)
                self._send_next_time.append(fwd_id)
                self._bbs.ack_next_fwd_q(fwd_id, 'SW')
            elif flag == FWD_HLD:
                self._bbs.send_sysop_msg(topic=spn('bbs_spn_t_held'),
                                         msg=spn('bbs_spn_held', bids[i], fwd_id, self._dest_bbs_call))
                self._tx_out_msg_by_bid(bids[i])
            elif flag == FWD_REJ:
                # T3 (3.8.1): bids[i] is OUR proposal at this position (SECURITY>BBS-116 SOLL 1)
                self._bbs.ack_next_fwd_q(fwd_id, 'R')
                self._bbs.fwd_refused(bids[i], fwd_id, self._dest_bbs_call)
            elif flag == FWD_ERR:
                self._bbs.send_sysop_msg(topic=spn('bbs_spn_t_error_mail'),
                                         msg=spn('bbs_spn_error_by', bids[i], fwd_id, self._dest_bbs_call))
                # self._db.bbs_act_outMsg_by_FWD_ID(fwd_id, 'EE')
                self._bbs.ack_next_fwd_q(fwd_id, 'EE')
            else:
                BBS_LOG.warning(self._logTag + f"Unknown FS answer '{flag}' for {bids[i]}")
                self._bbs.ack_next_fwd_q(fwd_id, 'EE')
            i += 1
            # self._tx_msg_BIDs = self._tx_msg_BIDs[1:]
        for bid in bids[len(tokens):]:
            # review BBS-23: no answer for this proposal, handle like '=' (retry next session)
            fwd_id = self._get_fwd_id(bid)
            if self._later_given_up(bid, fwd_id, 'no answer'):
                continue
            self._db.bbs_outMsg_wait_by_FWD_ID(fwd_id)
            self._send_next_time.append(fwd_id)
            self._bbs.ack_next_fwd_q(fwd_id, 'SW')
        # R42 BBS hunt: one answer per proposal as handled above ('!0' = '+', missing = '='). With the raw FS
        # line a short or long answer made _ack_out_msg end the session at the partner's next F>/FF, and the
        # mails it took were never acked 'S+'.
        codes = ['+' if code == '!' and not offset else code for code, offset in tokens[:len(bids)]]
        self._tx_fs_list = ''.join(codes + [FWD_RESP_LATER] * (len(bids) - len(codes)))
        self._tx_msg_header = b''
        self._state = 3
        return True

    FQ_WAIT_S = 60          # BBS-106: after our FF, this long in the clear case (see _fq_wait_over), then FQ

    def _link_all_acked(self) -> bool:
        """ Our data has left the link and the partner has acknowledged all of it: TX buffer empty, no unACK
            I frame (L2), no unacknowledged frame of the circuit (L4). False if the link does not tell. """
        if self._link_tx_pending() != 0:
            return False
        try:
            return not int(getattr(self._ax25_conn, 'l4_unacked', 0) or 0)
        except (AttributeError, TypeError, ValueError):
            return False

    def _link_rx_frames(self):
        """ Frames of the partner on the link (I, S, U, also RR and polls); None if the link does not tell """
        try:
            count = getattr(self._ax25_conn, 'rx_frame_count', None)
            return None if count is None else int(count)
        except (AttributeError, TypeError, ValueError):
            return None

    def _fq_wait_over(self) -> bool:
        """ KOORDINATION>BBS-106/110: after our FF the partner has the turn (proposals or FQ, bbs_forward.md 2.4).
            Some boxes stay silent there, and the session held the port until the dead-connection timeout.
            The short wait applies only in the clear case (user rule 24.12., radio may answer late): our FF has
            left the link and is acknowledged, and since then the partner sent nothing, not even an RR or a poll.
            Any frame or data after that start ends the short wait for this turn: the long timeout applies. """
        if getattr(self, '_fq_wait_off', False):
            return False
        since = getattr(self, '_fq_wait_from', None)
        if since is None:
            if self._rx_buff or not self._link_all_acked():
                return False
            frames = self._link_rx_frames()
            if frames is None:
                return False
            self._fq_wait_from = time.monotonic()
            self._fq_wait_mark = (frames, self._rx_total)
            return False
        if (self._link_rx_frames(), self._rx_total) != self._fq_wait_mark or self._rx_buff:
            BBS_LOG.debug(self._logTag + 'Partner active after our FF: no short wait, the dead-connection timeout '
                                         'applies')
            self._fq_wait_off = True
            return False
        return time.monotonic() - since >= self.FQ_WAIT_S

    def _wait_fq(self):
        # 11
        if self._get_lines_fm_rx_buff('FF', cut_rx_buff=True, whole_line=True):
            # self._connection_tx(b'FQ\r')
            self.end_conn()
            return
        if self._get_lines_fm_rx_buff('FQ', cut_rx_buff=True, whole_line=True):
            self._state = 21
            self.end_conn()
            return
        if self._get_lines_fm_rx_buff('F>', cut_rx_buff=False, whole_line=True):
            self._state = 3
            return
        if self._get_lines_fm_rx_buff('**', cut_rx_buff=False, whole_line=True):
            self.e = True
            self._partner_warn('error_line', f"{self._dest_bbs_call} is sending Error: {bytes(self._rx_buff)[:80]}")
            self._state = 21
            self.end_conn()
            return
        if self._fq_wait_over():
            BBS_LOG.info(self._logTag + f'Partner silent {self.FQ_WAIT_S} s after our acknowledged FF: '
                                        f'FQ and disconnect')
            self._close(send_fq=True)

    ###########################
    # W0RLI/MBL forward (bbs/bbs_fwd_w0rli.py, KOORDINATION>BBS-39): one mail per exchange
    def _w_next_line(self):
        """ Next complete line of the RX buffer (CR, LF or CR LF ends it) as str, consumed; None: none yet """
        match = _EOL_RE.search(self._rx_buff)
        if match is None:
            return None
        line = bytes(self._rx_buff[:match.start()]).decode('latin-1')
        self._w_cr_end = match.group() == CR and match.end() == len(self._rx_buff)
        self._rx_buff = bytes(self._rx_buff[match.end():])
        return line

    def _w_take_prompt(self, errors: bool):
        """ True: a prompt came (text before it is skipped). None: waiting. False: error line ('***'),
            only after the handshake (a welcome text may have '***' lines).
            Before the handshake (R22d S2) the greeting may have '>' inside ('Hallo -->'): only the last
            complete line of the buffer counts, and a prompt without EOL is not taken. """
        if not self._handshake:
            lines = []
            while True:
                line = self._w_next_line()
                if line is None:
                    break
                lines.append(line)
            while lines and not lines[-1].strip():
                lines.pop()
            if self._rx_buff.strip() or not lines:
                # more greeting is coming (or nothing yet)
                return None
            return True if w0rli.is_prompt(lines[-1]) else None
        while True:
            line = self._w_next_line()
            if line is None:
                tail = self._rx_buff.rstrip(b' ')
                if tail.endswith(b'>') and len(tail) < 256:
                    # prompt without EOL
                    self._rx_buff = b''
                    return True
                return None
            if errors and line.startswith('***'):
                self._partner_warn('error_line', f'W0RLI> partner sends error: {line[:80]}')
                return False
            if w0rli.is_prompt(line):
                return True

    def _w_prompt(self) -> bytes:
        return w0rli.REV_FWD if self._w_rev else w0rli.PROMPT

    def _w_error_end(self):
        self.e = True
        self._state = 21
        self.end_conn()

    def _w_later(self, fwd_id: str):
        """ Retry in the next session (like FBB '=') """
        self._db.bbs_outMsg_wait_by_FWD_ID(fwd_id)
        self._send_next_time.append(fwd_id)
        self._bbs.ack_next_fwd_q(fwd_id, 'SW')

    def _w_wait_prompt(self):
        # 30: our turn to send after the partner's prompt ('>' or the master's 'F>')
        res = self._w_take_prompt(errors=self._handshake)
        if res is None:
            return
        if res is False:
            self._w_error_end()
            return
        if self._w_bid and self._w_ack:
            # the prompt acks the mail we sent
            self._bbs.ack_next_fwd_q(self._get_fwd_id(self._w_bid), self._w_ack)
            self._bbs.ack_fwd_q()
            BBS_LOG.info(self._logTag + f'W0RLI> mail {self._w_bid} sent ({self._w_ack})')
        self._w_bid = ''
        self._w_ack = ''
        if not self._handshake:
            # master: our SID after the slave's (first) prompt. Everything before is greeting (R22d S2).
            self._rx_buff = b''
            self._send_my_bbs_flag()
            self._handshake = True
            return
        self._w_send_next()

    def _w_next_mail(self):
        """ (bid, queue entry) of the next mail for this partner, or None """
        if self._stop_req:
            return None
        _header, bids = self._bbs.get_bbs_next_fwd_header_fm_next_q(self._dest_bbs_call, bin_mode=False, conn=self)
        for bid in bids:
            if bid in self._w_offered:
                # the ack did not take it out of the queue: offering it again would loop on the channel
                BBS_LOG.error(self._logTag + f'W0RLI> {bid} already offered in this session, skipped')
                continue
            entry = self._bbs.get_fwd_q_msg(self._dest_bbs_call, bid)
            if entry:
                return bid, entry
        return None

    def _w_send_next(self):
        """ Our turn: offer the next mail; none: the master offers reverse forward ('F>'), the slave
            (and a stopping session) disconnects. """
        nxt = self._w_next_mail()
        if nxt is None:
            if self._tx and not self._w_rev and not self._stop_req:
                self._w_rev = True
                self._connection_tx(w0rli.REV_FWD)
                self._state = 33
                return
            BBS_LOG.info(self._logTag + 'W0RLI> nothing (more) to send, end')
            self._close(send_fq=False)
            return
        bid, entry = nxt
        self._w_bid = bid
        self._w_offered.add(bid)
        self._w_ack = ''
        cmd = w0rli.build_send_cmd(entry, self._feat_flag)
        BBS_LOG.info(self._logTag + f'W0RLI> {cmd}')
        self._connection_tx(cmd.encode('latin-1', 'replace') + CR)
        self._state = 31

    def _w_wait_answer(self):
        # 31: OK / NO / REJ / LATER / HOLD / ERROR for our SEND_CMD
        line = self._w_next_line()
        while line is not None and (not line.strip() or w0rli.is_prompt(line)):
            # R22d S2: a prompt line is no answer (e.g. the end of the greeting after an early SID)
            line = self._w_next_line()
        if line is None:
            return
        line = line.strip()
        bid = self._w_bid
        fwd_id = self._get_fwd_id(bid)
        if line.startswith('***'):
            self._partner_warn('error_line', f'W0RLI> partner sends error: {line[:80]}')
            self._w_error_end()
            return
        code = w0rli.parse_response(line)
        BBS_LOG.info(self._logTag + f'W0RLI> answer for {bid}: {line[:40]}')
        if code is None:
            BBS_LOG.warning(self._logTag + f'W0RLI> no answer for {bid}, retry next time: {line[:80]}')
            self._w_later(fwd_id)
            self._w_bid = ''
            if w0rli.is_prompt(line):
                self._w_send_next()
                return
            self._close(send_fq=False)
            return
        if code in (FWD_RESP_OK, FWD_RESP_HLD):
            tx_msg = self._bbs.bbs_get_msg2fwd_by_BID(self._dest_bbs_call, bid)
            if tx_msg:
                if code == FWD_RESP_HLD:
                    self._bbs.send_sysop_msg(topic=spn('bbs_spn_t_held'),
                                             msg=spn('bbs_spn_held', bid, fwd_id, self._dest_bbs_call))
                self._connection_tx(tx_msg)
                # Acked only with the next prompt. Link lost before it: the next session offers the mail
                # again, the partner answers NO and it is acked 'S-' (delivered, only the statistic differs).
                self._w_ack = 'S+' if code == FWD_RESP_OK else 'H'
                self._state = 30
                return
            # Accepted, but nothing to send: the partner waits for a mail. Leave, retry later.
            self._partner_warn('no_text', f'W0RLI> no text for {bid}')
            self._w_later(fwd_id)
            self._w_bid = ''
            self._close(send_fq=False)
            return
        if code == FWD_RESP_LATER:
            self._w_later(fwd_id)
        elif code == FWD_RESP_REJ:
            # T3 (3.8.1): the answer to our open line self._w_bid (SECURITY>BBS-116 SOLL 1)
            self._bbs.ack_next_fwd_q(fwd_id, 'R')
            self._bbs.fwd_refused(bid, fwd_id, self._dest_bbs_call)
        elif code == FWD_RESP_ERR:
            self._bbs.send_sysop_msg(topic=spn('bbs_spn_t_error_mail'),
                                     msg=spn('bbs_spn_error_by', bid, fwd_id, self._dest_bbs_call))
            self._bbs.ack_next_fwd_q(fwd_id, 'EE')
        else:
            self._bbs.ack_next_fwd_q(fwd_id, 'S-')
        self._bbs.ack_fwd_q()
        self._w_bid = ''
        self._state = 30

    def _w_rx_cmd(self):
        # 33: we receive: SEND_CMD from the partner ('F>' from the master: our turn to send)
        if self._stop_req:
            BBS_LOG.info(self._logTag + 'W0RLI> stop requested, end')
            self._close(send_fq=False)
            return
        line = self._w_next_line()
        if line is None:
            return
        text = line.strip()
        if not text or text.startswith(';'):
            return
        if not self._tx and w0rli.is_rev_fwd(text):
            self._w_send_next()
            return
        msg = w0rli.parse_send_cmd(text, self._dest_bbs_call)
        if msg is None:
            if self._w_rev:
                # reverse forward ends: the slave has nothing (more)
                BBS_LOG.info(self._logTag + f'W0RLI> reverse forward ended: {text[:40]}')
                self._close(send_fq=False)
                return
            if text.startswith('***'):
                self._partner_warn('error_line', f'W0RLI> partner sends error: {text[:80]}')
                self._w_error_end()
                return
            if _OTHER_SEND_RE.match(text):
                # SA/SX/... (features we do not offer): NO instead of breaking every session (R22d N1)
                BBS_LOG.warning(self._logTag + f'W0RLI> send command not supported, NO: {text[:80]}')
                self._connection_tx(b'NO\r' + self._w_prompt())
                return
            BBS_LOG.warning(self._logTag + f'W0RLI> no send command, end: {text[:80]}')
            self._close(send_fq=False)
            return
        self._release_rx_bids()             # R83 (3): a SEND whose mail never came frees its BID
        self._rx_msg_header = {}
        code = self._check_rx_proposal(msg, self._logTag + 'W0RLI-RX> ', text)
        self._connection_tx(w0rli.answer(code, self._feat_flag))
        if code == FWD_RESP_N_OK:
            self._count_opt('mail_rx_no')
        if code in (FWD_RESP_OK, FWD_RESP_HLD):
            if self._w_cr_end and self._rx_buff.startswith(LF):
                self._rx_buff = self._rx_buff[1:]
            self._state = 34
            return
        self._rx_msg_header = {}
        self._connection_tx(self._w_prompt())

    def _w_rx_msg(self):
        # 34: the mail after our OK, ends with ^Z (or /EX)
        if not self._rx_msg_header:
            self._state = 33
            return
        if self._rx_buff and self._w_cr_end:
            # R22d N2: the LF of the SEND line's CR LF came in the next frame
            if self._rx_buff.startswith(LF):
                self._rx_buff = self._rx_buff[1:]
            self._w_cr_end = False
        mail = self._get_next_mail_fm_rx_buff(bin_mode=False)
        if not mail:
            self._rx_too_big()          # F7: a SEND text has no size
            return
        self._parse_msg_safe(mail)
        self._rx_msg_header = {}
        self._connection_tx(self._w_prompt())
        self._state = 33

    def _wait_sw_id(self):
        #self._get_lines_fm_rx_buff('*** ', cut_rx_buff=True)
        # 20 Handshake
        if not self._find_sw_identifier():
            return
        if not self._check_feature_flags():
            BBS_LOG.error(self._logTag + f'SW-ID not found> {self._dest_bbs_call}')
            self.end_conn()
            # self._state = 21
            return
        try:
            BBS_LOG.info(self._logTag + f'SW-ID found> {self._dest_bbs_call}: {self._dest_stat_id.feat_flag}')
        except Exception as ex:
            BBS_LOG.error(self._logTag + f'SW-ID Error> {ex}')
            self.end_conn()
            # self._state = 21
            return

        self._mode = w0rli.choose_mode(self._feat_flag, self._fwd_cfg)
        if self._mode is None:
            BBS_LOG.error(self._logTag + f"Forward mode FBB set, but the partner has no F: {self._feat_flag}")
            self.e = True
            self.end_conn()
            return
        BBS_LOG.info(self._logTag + f'Forward mode> {self._mode}')
        self._count_opt('sessions_w0rli' if self._mode == w0rli.MODE_W0RLI else 'sessions_fbb')
        if self._mode == w0rli.MODE_W0RLI:
            if self._handshake:
                # Called (slave): abbreviated prompt after the master's SID
                self._connection_tx(w0rli.PROMPT)
                self._state = 33
            else:
                # Calling (master): our SID after the partner's prompt
                self._state = 30
            return
        if self._handshake: # RX
            self._state = 3
            return
        self._state = 1
        self._wait_f_prompt()

        if self._state == 2:
            self._send_fwd_init_cmd()

    #
    def _find_sw_identifier(self):
        inp_lines = bytes(self._rx_buff)
        inp_lines = inp_lines.replace(b'\n', b'\r')
        # R42 BBS hunt: latin-1 (one char per byte); with ASCII/'ignore' every umlaut of the greeting in front
        # of the SID was missing from the cut index below and a piece of the SID line stayed in the buffer
        inp_lines = inp_lines.decode('latin-1')
        inp_lines = inp_lines.split('\r')
        i = 0
        for li in inp_lines:
            i += len(li) + 1
            # '[SID]  7 23 49 87 34' / '[SID] [1234567890]' / '[SID] <answer>' (S&F password): split
            # first, '[SID] [1234567890]' also ends with ']' and would be taken as one SID
            split = bbs_fwd_pw.split_sid_line(li)
            sid_rest = ''
            if split and split[1]:
                temp_stat_identifier = get_station_id_obj(split[0])
                sid_rest = split[1]
            else:
                temp_stat_identifier = get_station_id_obj(li)
            if temp_stat_identifier is not None:
                self._dest_stat_id = temp_stat_identifier
                self._sid_rest = sid_rest
                #logger.debug(f"stat_identifier found!: {temp_stat_identifier}")
                self._set_user_db_software_id()
                self._note_partner_sid()
                if self._dest_stat_id.typ != 'BBS':
                    self._partner_warn('no_bbs', f"{self._dest_bbs_call}: the other station is no BBS "
                                                 f"(SID type {self._dest_stat_id.typ}), forward ended")
                    self.e      = True
                    self._state = 21
                    return False
                self._rx_buff = self._rx_buff[i:]
                if not self._fwd_pw_ok():
                    self._connection_tx(bbs_fwd_pw.FAIL_TEXT)
                    self.e      = True
                    self._state = 21
                    self.end_conn()
                    return False
                return True
        return False

    def _set_user_db_software_id(self):
        userDB_ent = self._userDB.get_entry(self._dest_bbs_call)
        try:
            userDB_ent.software_str = str(self._dest_stat_id.id_str)
            userDB_ent.Software     = str(self._dest_stat_id.software) + '-' + str(self._dest_stat_id.version)
            userDB_ent.TYP          = str(self._dest_stat_id.typ)
        except Exception as ex:
            logger.error(ex)
            BBS_LOG.error(ex)
    ########################################################
    #
    def _get_fwd_id(self, bid: str):
        return bid + '-' + self._dest_bbs_call

    @staticmethod
    def _header_error(inp=None):
        return FWD_RESP_REJ

    @staticmethod
    def _header_reject(inp=None):
        return FWD_RESP_REJ

    ########################################################
    # 5
    def _tx_out_msg_by_bid(self, bid: str):
        tx_msg: bytes = self._bbs.bbs_get_msg2fwd_by_BID(self._dest_bbs_call, bid)
        if not tx_msg:
            return False
        self._connection_tx(tx_msg)
        return True

    def _check_msg_to_fwd(self):
        tmp = self._bbs.get_bbs_next_fwd_header_fm_next_q(self._dest_bbs_call, bin_mode=self._is_bin_mode, conn=self)
        for el in tmp[1]:
            if el in self._tx_msg_BIDs:
                return
        self._tx_msg_header = tmp[0]
        self._tx_msg_BIDs   = tmp[1]
        BBS_LOG.info(self._logTag + f'FWD {self._tx_msg_BIDs} > {self._dest_bbs_call}')
        BBS_LOG.debug(self._logTag + f'FWD-HEADER: {self._tx_msg_header}')

    def _ack_out_msg(self):
        # for bid in _bids:
        if not self._tx_fs_list:
            BBS_LOG.debug(self._logTag + 'No _tx_fs_list on _ack_out_msg call')
            return
        if len(self._tx_fs_list) != len(self._tx_msg_BIDs):
            BBS_LOG.error(self._logTag + '_ack_out_msg: len(self._tx_fs_list) != len(self._tx_msg_BIDs)')
            BBS_LOG.error(self._logTag + f'_ack_out_msg: {len(self._tx_fs_list)} != {len(self._tx_msg_BIDs)}')
            self.end_conn()
            return
        for bid in list(self._tx_msg_BIDs):
            fwd_id  = self._get_fwd_id(bid)
            flag    = self._tx_fs_list[0]
            if flag in FWD_OK:
                self._bbs.ack_next_fwd_q(fwd_id, 'S+')
            elif flag == FWD_HLD:
                self._bbs.ack_next_fwd_q(fwd_id, 'H')

            self._tx_msg_BIDs   = self._tx_msg_BIDs[1:]
            self._tx_fs_list    = self._tx_fs_list[1:]
        self._tx_fs_list = ''
        self._bbs.ack_fwd_q()

    ########################################################
    #
    def _partner_warn(self, cause: str, text: str):
        """ R67 log levels (KOORDINATION go B1-B5): what the partner sends wrong is a WARNING, not our ERROR;
            throttled per partner and cause, so a partner that keeps sending nonsense fills no log """
        log_throttled(BBS_LOG, logging.WARNING, ('bbs_partner_data', str(self._dest_bbs_call), cause),
                      self._logTag + text)

    def _parse_header(self, header_lines):
        logTag = self._logTag + 'RX-Header-Parser> '
        # self._rx_msg_header = self._bbs.get_fwd_headers()
        # R83 user finding (3): a new block while mails of the last one never came (the partner said F> again
        # instead of sending them): their BIDs are free again. Dropped with the header they stayed taken until a
        # restart, and every later offer of that mail, from any partner, got '=' for good.
        self._release_rx_bids()
        self._rx_msg_header = {}
        pn_check = ''
        trigger = False
        for el in header_lines:
            # B0.12: lossless (latin-1); OpenBCM 2.0.0 sent BIDs with bytes > 127, 'ignore' changed the BID
            el = el.decode('latin-1')
            if el[:2] in ['FB', 'FA']:
                msg = parse_forward_header(el)
                if not msg:
                    # Error
                    self._partner_warn('header', f"RX-Header-Parser> Can't parse Header: {el[:80]!r}")
                    BBS_LOG.debug(logTag + f"Header-Lines: {header_lines}")
                    # pn_check += FWD_RESP_ERR
                    self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_error', 1)
                    self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
                    pn_check += FWD_RESP_REJ
                    continue
                code = self._check_rx_proposal(msg, logTag, el)
                pn_check += code
                if code in (FWD_RESP_OK, FWD_RESP_HLD):
                    trigger = True
                continue

        # print(_pn_check)
        # print(f"_msg_header.keys: {self._rx_msg_header.keys()}")
        return pn_check, trigger

    def _check_rx_proposal(self, msg: dict, logTag: str, line='') -> str:
        """ One proposal (FBB FA/FB line or W0RLI SEND_CMD): '+' (stored in _rx_msg_header), 'H' (stored,
            held), '-' (have it), '=' (another session receives it) or 'R'. """
        bid  = str(msg.get('bid_mid', ''))
        hold = False
        # PRIO 185 SWAP: before the reject table, so that reject / hold see the new address (plan BBS B)
        swap = getattr(self._bbs, 'swap_msg', None)
        if callable(swap):
            swap(msg)
        # REJ_Tab
        res_rej_tab = self._bbs.check_reject_tab(msg)
        if res_rej_tab:
            if res_rej_tab == FWD_RESP_HLD:
                BBS_LOG.info(logTag + f"Hold : BID-MID: {bid}")
                hold = True
            else:
                self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
                BBS_LOG.info(logTag + f"Rejected : BID-MID: {bid}")
                self._event('reject', 'proposal refused by the reject table', bid)
                for k, val in msg.items():
                    if _head_log_value(k, val):
                        BBS_LOG.info(logTag + f"{k} : {val}")
                return res_rej_tab
        if not bid:
            self._partner_warn('no_bid', f"RX-Header-Parser> No BID-MID found: Header-Line: {str(line)[:80]!r}")
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_error', 1)
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
            return FWD_RESP_REJ
        db_ret = {
            'P': self._bid_wanted,          # PRIO 121: a held passive copy never refuses the original
            'B': self._bid_wanted,
            'T': self._header_reject,       # NTS
        }.get(msg.get('message_type', ''), self._header_error)(bid)
        if not db_ret:
            BBS_LOG.error(logTag + f"No db_ret: msg: {msg} - Header-Line: {line}")
            BBS_LOG.error(logTag + f"Msg-Typ: {msg.get('message_type', '')}  BID-MID: {bid}")
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_error', 1)
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
            return FWD_RESP_REJ
        if db_ret != FWD_RESP_OK:
            # '-': have it ('R' for NTS)
            return db_ret
        size = rx_size(msg)
        if size < 0 or size > RX_ABS_MAX:
            # SECURITY>BBS-82: refused before anything comes in (the mail stays with the partner as refused by us)
            self._partner_warn('rx_big_prop', f'proposal {safe_text(bid, 12)} of {self._dest_bbs_call}: size '
                                              f'{safe_text(str(msg.get("message_size", "")), 12)} past {RX_ABS_MAX}')
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
            return FWD_RESP_REJ
        if not self._bbs.insert_incoming_fwd_bid(bid):
            # Receiving MSG from another BBS
            BBS_LOG.info(logTag + f"Receiving MSG from another BBS: BID-MID: {bid}")
            for k, val in msg.items():
                BBS_LOG.info(logTag + f"{k} : {val}")
            return FWD_RESP_LATER
        # R83 user finding (3): the BID is taken from here on; the header holds it at once, so the end of the session
        # (end_fwd_conn) or the next block frees it even when the lines below fail
        self._rx_msg_header[str(bid)] = msg
        msg['hold'] = bool(hold)
        if hold:
            msg['hold_reason'] = rule_reason(self._bbs, msg)       # R41: shown to the sysop
            BBS_LOG.info(logTag + f"BID-MID {bid} {reason_log(msg['hold_reason'])}")      # PRIO 119 (a)
            self._event('hold', reason_words(msg['hold_reason']), bid)
        BBS_LOG.info(logTag + f"Add : BID-MID: {bid}")
        for k, val in msg.items():
            if _head_log_value(k, val):
                BBS_LOG.info(logTag + f"  {k} : {val}")
        if hold:
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_hold', 1)
            return FWD_RESP_HLD
        return FWD_RESP_OK

    def _release_rx_bids(self):
        """ R83: the BIDs of the header still open (accepted, never received) are free again for later offers """
        for bid in list(getattr(self, "_rx_msg_header", None) or {}):
            try:
                self._bbs.delete_incoming_fwd_bid(bid)
            except Exception as ex:        # noqa: BLE001 - never stops the session
                logger.error(self._logTag + f'BID release: {ex!r}')

    def _parse_msg_safe(self, msg: bytes):
        """
        B0.3 (F8/F9): an error in one mail must not spoil the session: its BID leaves the
        queue of proposals, so the next mail keeps its own BID.
        BBS-11: the partner already got '+' and will not send it again, so the raw text is
        kept in data/bbs/rx_error/ and the sysop gets a PN. Never dropped silently.
        """
        if not self._rx_msg_header:
            return
        bid = list(self._rx_msg_header.keys())[0]
        try:
            self._parse_msg(msg)
        except Exception as ex:
            logger.exception(self._logTag + f"MSG-Parser> BID {bid}")
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_error', 1)
            self._keep_rx_error(msg, bid, f"parser error: {type(ex).__name__}")
        # _parse_msg removes the BID on success and on DB errors; make sure it is gone
        self._rx_msg_header.pop(bid, None)
        # R42 BBS hunt: free the BID for later offers whatever the result. Kept after a failed store, every later
        # offer of this mail (any partner) got '=' until restart; after a good store the DB check answers '-'.
        self._bbs.delete_incoming_fwd_bid(bid)

    def _keep_rx_error(self, msg: bytes, bid: str, reason: str):
        subject = self._rx_msg_header.get(bid, {}).get('subject', b'') or b''
        if isinstance(subject, str):
            subject = subject.encode('latin-1', 'replace')
        raw = bytes(msg or b'')
        if self._rx_msg_header.get(bid, {}).get('bin_mode', False) and subject and not raw.startswith(subject):
            # binary mails: the title comes from the LZHUF header, keep it with the text
            raw = subject + b'\r' + raw
        file = save_rx_error(raw, bid, self._dest_bbs_call, reason)
        try:
            self._bbs.note_fwd_error(self._dest_bbs_call, f'mail not stored ({reason})')
        except Exception:
            pass
        BBS_LOG.error(self._logTag + f"MSG-Parser> Mail {bid} not stored ({reason}), "
                                     f"raw text kept: {file or 'NOT SAVED'}")
        try:
            # S7 (SECURITY>KOORDINATION-405): at most one PN per partner and hour, the rest counted
            self._bbs.gated_sysop_msg(
                self._dest_bbs_call, 'rx_error', spn('bbs_spn_t_rx_error'),
                spn('bbs_spn_rx_error', self._dest_bbs_call, bid, reason, file or spn('bbs_spn_not_saved')))
        except Exception as ex:
            logger.error(self._logTag + f"MSG-Parser> sysop msg failed: {ex!r}")

    def _parse_msg(self, msg: b''):
        logTag = self._logTag + f"MSG-Parser> "
        bid, path_data, from_address, msg = parse_rx_mail(self._rx_msg_header, msg, self._logTag)
        # R41 (DEV-Koordination): a held mail is held also in PMS mode (forward off): never visible to users
        if self._rx_msg_header[bid]['hold']:
            self._rx_msg_header[bid]['flag']      = 'H'
        elif POPT_CFG.get_BBS_cfg().get('enable_fwd', True):  # PMS Opt
            self._rx_msg_header[bid]['flag']      = '$'
        #########################################
        # Statistics
        try:
            if self._rx_msg_header[bid]['message_type'] == 'P':
                self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_pn_rx', 1)
            elif self._rx_msg_header[bid]['message_type'] == 'B':
                self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_bl_rx', 1)
            if self._rx_msg_header[bid]['hold']:
                self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_hold', 1)
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_bytes_rx', len(msg))
        except Exception as ex:
            BBS_LOG.error(self._logTag + "Error Statistics _parse_msg")
            BBS_LOG.error(ex)
            logger.error(f"Error ({self._dest_bbs_call})")
            logger.error(ex)
        #########################################
        # TODO: make something from path_data
        """
        path_str        = path_str,
        time_stamp      = time_stamp,
        bid             = bid,
        mid             = mid,
        bbs_call        = bbs_call,
        bbs_address     = bbs_address,
        """
        #########################
        # Debuging
        logger.debug('-----------------------------------------')
        for k, v in self._rx_msg_header[bid].items():
            logger.debug(f"{k}: {v}")
        logger.debug('-----------------------------------------')
        #########################
        # User DB (R42 hunt: side data only, an error here must not lose the mail)
        try:
            for stamp_ent in path_data:
                bbs_address = stamp_ent.get('bbs_address', '')
                if not bbs_address:
                    continue
                self._userDB.set_PRmail_BBS_address(bbs_address)
            self._userDB.set_PRmail_address(from_address)
        except Exception:
            logger.exception(logTag + f"BID {bid}: user DB update failed, the mail is stored anyway")
        #########################
        # R66 hunt (c): known by now (another session, the passive forward, a BID in other case): not stored twice.
        # The proposal check ('+') may be minutes old when the mail is complete.
        if self._bid_wanted(bid) == FWD_RESP_N_OK:
            BBS_LOG.warning(logTag + f"BID {bid}: known meanwhile, the copy of {self._dest_bbs_call} is not stored")
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
            del self._rx_msg_header[bid]
            return
        # R83-1 C1: the same mail under another BID of its R: lines is here already - not stored twice, not offered
        # on again (forward circle); its BID is known from now on, so the next offer by it gets '-'
        known = known_other_bid(self._bbs, self._rx_msg_header[bid])
        if known:
            BBS_LOG.info(logTag + f"BID {bid}: same mail as the known BID {known} (R: lines), "
                                     f"the copy of {self._dest_bbs_call} is not stored")
            self._bbs.set_bbs_statistic(self._dest_bbs_call, 'mail_rx_rej', 1)
            note_other_bids(self._bbs, {'other_bids': [bid]})
            del self._rx_msg_header[bid]
            return
        #########################
        # NETX S1 (bbs_netx.md 3.9.1): a PN to NETX@ / WP@ the own box goes to the service intake, never into
        # the mail tables; its BID is known like any received mail (a second offer gets '-')
        if self._take_service_mail(bid, logTag):
            del self._rx_msg_header[bid]
            return
        #########################
        # SQL
        self._own_box_learns_nothing(bid, logTag)
        copy_id = self._passive_copy(bid)           # PRIO 121: before the original is in
        res = self._db.bbs_insert_msg_fm_fwd(dict(self._rx_msg_header[bid]))
        if res:
            self._replace_passive(bid, copy_id, logTag)
            self._after_rx_stored(bid, path_data, logTag)
            self._note_wp_bulletin(bid)
            self._note_status_bulletin(bid)
            self._note_back_route(bid)
            self._note_noroute(bid)
        # self._bbs.new_msg_alarm[str(self._rx_msg_header[_k]['typ'])] = True
        if not res:
            BBS_LOG.error(logTag + f"Nachricht BID: {bid} fm {from_address} konnte nicht in die DB geschrieben werden.")
            # BBS-11: '+' was sent, the partner will not send it again: keep the raw text
            self._keep_rx_error(self._rx_msg_header[bid].get('raw', b''), bid, 'DB insert failed')
            del self._rx_msg_header[bid]
            return

        # self._bbs.handle_incoming_fwd(self._rx_msg_header[k]['bid_mid'])
        try:
            self._bbs.get_port_handler().api.set_pmsMailAlarm(True)
        except Exception:
            logger.exception(logTag + f"BID {bid}: mail alarm failed, the mail is stored")
        del self._rx_msg_header[bid]

    def _note_partner_sid(self):
        """ NETX S1: the SID of the partner (PoPT or not, version) for NETX / WP out; never stops the session """
        note = getattr(getattr(self, '_bbs', None), 'note_partner_sid', None)
        if not callable(note) or getattr(self, '_dest_stat_id', None) is None:
            return
        try:
            note(self._dest_bbs_call, getattr(self._dest_stat_id, 'software', ''),
                 getattr(self._dest_stat_id, 'version', ''))
        except Exception:
            logger.exception(self._logTag + 'partner SID not noted')

    def _note_wp_bulletin(self, bid):
        """ NETX T1 (bbs_netx.md 3.9.2): a stored bulletin to WP from this partner is read at rank B (never
            answered, it stays a normal bulletin); a held one (flag H) is not read """
        msg = self._rx_msg_header[bid]
        if str(msg.get('message_type', '')).upper() != 'B' or str(msg.get('flag', '')).upper() == 'H':
            return
        if str(msg.get('receiver', '') or '').strip().upper().split('-')[0] != 'WP':
            return
        note = getattr(getattr(self, '_bbs', None), 'note_wp_bulletin', None)
        if not callable(note):
            return
        try:
            note(msg, self._dest_bbs_call)
        except Exception:
            logger.exception(self._logTag + f'WP bulletin {bid}: not read, the bulletin is stored')

    def _note_noroute(self, bid):
        """ PRIO 154 T6 (bbs_forward.md 3.8.2): a stored PN of this session is queued for the "no route" reader
            (BBS cron); never read here, never stops the session """
        note = getattr(getattr(self, '_bbs', None), 'note_noroute', None)
        if not callable(note):
            return
        try:
            note(self._rx_msg_header[bid], self._dest_bbs_call)
        except Exception:
            logger.exception(self._logTag + f'no route reader {bid}: not queued, the mail is stored')

    def _note_back_route(self, bid):
        """ PRIO 154 T2 (bbs_forward.md 3.26): a stored PN of this session teaches the back route to its origin
            (the partner is this session's call, never a call of the mail) """
        note = getattr(getattr(self, '_bbs', None), 'note_back_route', None)
        if not callable(note):
            return
        try:
            note(self._rx_msg_header[bid], self._dest_bbs_call)
        except Exception:
            logger.exception(self._logTag + f'back route {bid}: not learned, the mail is stored')

    def _note_status_bulletin(self, bid):
        """ NETX S2 (bbs_netx.md 3.3): a stored POPT-STATUS bulletin of this partner goes to the report reader
            (a copy into its queue; read in the BBS cron step, not here) """
        note = getattr(getattr(self, '_bbs', None), 'note_status_bulletin', None)
        if not callable(note):
            return
        try:
            note(self._rx_msg_header[bid], self._dest_bbs_call)
        except Exception:
            logger.exception(self._logTag + f'status report {bid}: not read, the bulletin is stored')

    def _take_service_mail(self, bid, logTag: str) -> bool:
        """ True: a service mail (NETX / WP to the own box), handed to the intake and not to be stored """
        get = getattr(getattr(self, '_bbs', None), 'get_service_mail', None)
        service = get() if callable(get) else None
        if service is None:
            return False
        msg = self._rx_msg_header[bid]
        try:
            own = str((self._bbs.get_pms_cfg() or {}).get('user', '') or '')
        except Exception:       # noqa: BLE001 - no own call known: no service mail, the mail is stored
            own = ''
        kind = service_kind(msg, own)
        if not kind:
            return False
        if service.take(msg, kind, self._dest_bbs_call):
            note = getattr(self._bbs, 'note_rx_bid', None)
            if callable(note):
                note(bid)
        else:
            BBS_LOG.error(logTag + f"{kind} mail {bid}: not kept in the service folder")
            self._keep_rx_error(msg.get('raw', b''), bid, 'service intake failed')
        return True

    def _own_box_learns_nothing(self, bid, logTag: str):
        """ KOORDINATION>BBS-202: a mail whose R: lines hold the own box went round (a loop): no way is learned from
            it - the own box is never a node, never a destBBS and never goes into the user DB """
        msg = self._rx_msg_header[bid]
        try:
            own = str((self._bbs.get_pms_cfg() or {}).get('user', '') or '').upper().split('-')[0]
        except Exception:       # noqa: BLE001 - no own call known: nothing to compare, the way is learned
            return
        if not own or not isinstance(own, str):
            return
        if any(str(hop[0] if isinstance(hop, (tuple, list)) else hop).upper().split('.')[0].split('-')[0] == own
               for hop in msg.get('fwd_path') or ()):
            msg['fwd_path'] = []
            BBS_LOG.info(logTag + f"BID {bid}: the own box is in its R: lines, no forward way learned")

    def _count_opt(self, stat_key: str, val: int = 1):
        """ counting patch: optional statistic keys, never breaks the session """
        if val <= 0 or not hasattr(self._bbs, 'count_opt_statistic'):
            return
        try:
            self._bbs.count_opt_statistic(self._dest_bbs_call, stat_key, val)
        except Exception:
            logger.exception(self._logTag + f'statistic {stat_key}')

    def _bid_wanted(self, bid):
        """ PRIO 121 (live log 28.12.): the proposal check of the regular forward. As is_bid_in_db, but a BID known
            only by a held passive copy is wanted ('+'): before, that copy refused the original as a duplicate and
            the partner took the '-' for delivered - the original never came. The passive forward keeps
            is_bid_in_db (bbs_forward.md 3.6). """
        ret = self._bbs.is_bid_in_db(bid)
        if ret != FWD_RESP_N_OK or not self._passive_copy(bid):
            return ret
        BBS_LOG.info(self._logTag + f"BID {bid}: only a held passive copy here, the original is taken and replaces it")
        return FWD_RESP_OK

    def _passive_copy(self, bid) -> int:
        """ MSGID of a held passive copy (BBS.passive_held_copy), 0 if none; only a real MSGID counts (a fake BBS
            of the tests answers something else) """
        held = getattr(self._bbs, 'passive_held_copy', None)
        msg_id = held(bid) if callable(held) else 0
        return msg_id if type(msg_id) is int and msg_id > 0 else 0

    def _replace_passive(self, bid, copy_id: int, logTag: str):
        replace = getattr(self._bbs, 'replace_passive_copy', None)
        if not copy_id or not callable(replace):
            return
        try:
            replace(bid, copy_id, logTag)
        except Exception:       # noqa: BLE001 - the original is stored, the copy only stays held
            logger.exception(logTag + f"BID {bid}: passive copy not replaced")

    def _event(self, kind: str, text: str, bid: str = ''):
        """ PRIO 119 (b): one entry of the BBS event log (BBS.note_event), never raises """
        note = getattr(self._bbs, 'note_event', None)
        if not callable(note):
            return
        try:
            note(kind, self._dest_bbs_call, text, bid)
        except Exception as ex:     # noqa: BLE001 - the event log never stops a session
            logger.debug(self._logTag + f"event: {ex!r}")

    def _after_rx_stored(self, bid: str, path_data, logTag: str):
        """ R42 hunt (review 4): the mail is in the DB. An error in these side notes was caught by _parse_msg_safe
            as a parser error: counted mail_rx_error, raw text kept in rx_error and a sysop PN for a good mail. """
        try:
            if hasattr(self._bbs, 'note_rx_bid'):
                self._bbs.note_rx_bid(bid)      # PRIO 58a: the BID stays known after the mail is gone
                note_other_bids(self._bbs, self._rx_msg_header.get(bid, {}))    # R83-1 C1
            if hasattr(self._bbs, 'note_rx_mail'):
                self._bbs.note_rx_mail(self._rx_msg_header.get(bid, {}))    # PRIO 88: 7plus parts (only looks)
            if hasattr(self._bbs, 'note_rx_footer'):
                # PRIO 90: the footer hint, only of the authenticated partner that is the mail's sender BBS
                self._bbs.note_rx_footer(self._rx_msg_header.get(bid, {}), self._dest_bbs_call)
            if hasattr(self._bbs, 'note_rx_path'):
                # PRIO 58c: network data (edges, way to us) from the R: lines
                self._bbs.note_rx_path([e.get('path_str', '') for e in path_data or ()], self._dest_bbs_call,
                                       self._rx_msg_header.get(bid, {}).get('message_type', ''))
        except Exception:
            logger.exception(logTag + f"BID {bid}: stored, but the BID/path notes failed")

    ########################################################
    #
    def get_fwd_header(self):
        return dict(self._rx_msg_header)

    def get_dest_bbs_call(self):
        return str(self._dest_bbs_call)

    def get_port_id(self):
        return int(self._ax25_port_id)