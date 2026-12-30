import logging
import re
from datetime import datetime, timezone

from bbs.bbs_constant import GET_MSG_STRUC, STAMP, MSG_ID, STAMP_BID, STAMP_MSG_NUM, CR, MSG_H_TO, SP, MSG_H_FROM, \
    SOH, NUL, EOT, STX, MSG_XH_INFO, LF, MSG_HEADER_ALL
from bbs.bbs_net_data import parse_r_line, HOPS_MAX as R_HOPS_MAX
from bbs.bbs_subject import reply_subject   # noqa: F401 (PRIO 174: Re^n, the old name)
from bbs.bbs_charset import cut_bytes, subject_to_bytes, SUBJECT_MAX_BIN, prop_addr_ok, prop_bid_ok, BID_MAX
from cfg.constant import BBS_SW_ID, VER, SQL_TIME_FORMAT
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.logger_config import BBS_LOG
from fnc.lzhuf import LZHUF_Comp, LzhufError, MAX_OUT_MAIL, MAX_S_MAIL
from fnc.sql_fnc import convert_sql_list
from fnc.str_fnc import find_eol
from bbs.bbs_path import (parse_path_line, parse_path_timestamp, parse_path_host,   # noqa: F401 (old names)
                          parse_path_bid, parse_path_mid, is_stamp)


class FBB_LZHUF(LZHUF_Comp):
    """ LZHUF with the FBB ring buffer of 2048 bytes (F6FBB lzhuf.c: N 2048).
        fnc.lzhuf uses 4096 (Okumura). FBB decodes positions modulo 2048, so a match further back
        than 2047 bytes comes out wrong at the partner: binary mails > ~2 kB were damaged silently
        (FBB test 2026-12-19). Output of this encoder is also read right by the 4096 decoder. """
    N        = 2048
    NODE_NIL = N
    TB_SIZE  = N + LZHUF_Comp.F - 1


def generate_sid(features=("F", "M", "H")):
    """
    EXAMPLE: [ZFJ - 2.3 - H$]
    """
    # Format the FEATURE_LIST
    formatted_feature_list = "".join(features)
    # Generate the SID
    sid = f"[{BBS_SW_ID}-{VER}-{formatted_feature_list}$]"

    return sid


def parse_fs_line(fs_line: str) -> list:
    """
    B0.7/F5: split the answers of an FS line into tokens. '!offset'/'Aoffset' is one token
    ('!', offset); a char by char loop gave every digit its own BID before.
    Returns [(code, offset), ...], offset only for '!'.
    """
    body = fs_line.strip()
    if body[:2].upper() == 'FS':
        body = body[2:]
    ret = []
    for m in re.finditer(r'([!A])(\d*)|([^\s])', body):
        if m.group(1):
            ret.append(('!', int(m.group(2) or 0)))
        else:
            ret.append((m.group(3), 0))
    return ret


def fs_answer(answers: str, b1: bool) -> str:
    """
    B5/O2: without negotiated B1 the FS line may only hold '+', '-', '='.
    'H' (hold) is answered '+': the mail is received and held locally, the partner sees nothing.
    'R' (reject) and 'E' (error) become '-'.
    """
    if b1:
        return answers
    return ''.join({'H': '+', 'R': '-', 'E': '-'}.get(c, c) for c in answers)


def build_fwd_proposal(typ: str, from_call: str, to_bbs: str, to_bbs_call: str, to_call: str, bid: str, size) -> str:
    """
    Proposal body without the FA/FB prefix: 'P FROM @BBS TO BID SIZE'.
    O1: '@BBS' is always the full (hierarchical) address as stored, like fbb does
    ('P MD1ABC MD2BBS.#SAW.SAA.DEU.EU MD2XYZ 123_MD1BBS 456'); the bare call is only the fallback.
    """
    return f"{typ} {from_call} {(to_bbs or '').strip() or to_bbs_call} {to_call} {bid} {size}"


def _is_head_line(line: bytes) -> bool:
    """ RFC-822 like header line of a forwarded mail (From:, To  :, X-Info: ...). """
    low = line.lower()
    for head in MSG_HEADER_ALL:
        if low.startswith(head.lower()):
            return True
    return low.startswith(b'x-') and b':' in low[:40] and b' ' not in low[:low.find(b':')]


def title_extra_at(lines) -> bool:
    """ PRIO 177 F1 (bbs_forward.md 3.4): line 1 is one title extra line before the R: lines - not blank, no R:
        line, and line 2 is a readable R: line (an @ with a call: never a text line that only starts with R:).
        lines: the lines of a mail (bytes or str), line 0 the title """
    if len(lines) < 3:
        return False
    return bool(lines[1].strip()) and not is_stamp(lines[1]) and is_stamp(lines[2]) \
        and parse_r_line(lines[2]) is not None


def split_fwd_message(msg: bytes, eol: bytes) -> dict:
    """
    F1: split a received mail line by line like fbb does (FBB-Referenz F.3), nothing is lost:
      line 0           title
      line 1           one title extra line (a title of some box programs on two lines, PRIO 177 F1): only when it
                       is not blank, no R: line and line 2 is an R: line; it stays in the header (title_extra)
      R: lines         blank lines between R: lines are skipped (LZH path of fbb)
      head block       optional From:/To:/X-... lines after 0..1 blank lines (OpenBCM: direct, fbb: one blank)
      text             after the blank line that ends the head block; without head block after the
                       blank line that follows the R: lines; further leading blank lines are cut.
    Returns subject, stamps, head_lines, header (everything before the text, without trailing
    blank lines), body and
    body_offset (byte offset of the text in msg). msg itself stays the raw text.
    """
    lines = msg.split(eol)
    n     = len(lines)
    i     = 1
    title_extra = b''
    if title_extra_at(lines):
        title_extra = lines[1]
        i = 2
    stamps = []
    while i < n:
        line = lines[i]
        if is_stamp(line):
            stamps.append(line)
            i += 1
            continue
        if not line.strip():
            j = i
            while j < n and not lines[j].strip():
                j += 1
            if j < n and is_stamp(lines[j]):
                i = j
                continue
        break

    head_lines = []
    j = i
    if j < n and not lines[j].strip():
        j += 1
    if j < n and _is_head_line(lines[j]):
        while j < n and _is_head_line(lines[j]):
            head_lines.append(lines[j])
            j += 1
        body_start = j
    else:
        body_start = i
    while body_start < n and not lines[body_start].strip():
        body_start += 1
    head_end = body_start
    while head_end > 1 and not lines[head_end - 1].strip():
        head_end -= 1
    # no trailing blank lines: on forward the header is rebuilt as header + blank line + text
    header      = eol.join(lines[:head_end])
    body        = eol.join(lines[body_start:])
    body_offset = len(msg) - len(body)
    return dict(
        subject     = lines[0] if lines else b'',
        title_extra = title_extra,
        stamps      = stamps,
        head_lines  = head_lines,
        header      = header,
        body        = body,
        body_offset = body_offset,
    )


def prefer_head_value(head_value: str, proposal_value: str) -> str:
    """
    B0.13: From:/To: carry the full call/topic, OpenBCM cuts the proposal to 6 characters
    (CALLINFO -> CALLIN). Use the head value if the proposal value is its prefix, else the proposal.
    """
    head_value     = (head_value or '').strip().upper().split('-')[0]
    proposal_value = (proposal_value or '').strip().upper()
    if not head_value:
        return proposal_value
    if not proposal_value or head_value.startswith(proposal_value):
        return head_value
    return proposal_value


def _bad_header(text: str, header):
    # R67 log levels (B1): a broken FB/FA line comes from the partner - a WARNING, throttled per cause
    log_throttled(logger, logging.WARNING, ('bbs_fnc', 'fwd_header', text), f"{text}: {str(header)[:80]!r}")


def _bad_bin(text: str):
    # R67 log levels (B5): damaged binary data of the partner (or the radio) - a WARNING, throttled per cause
    log_throttled(BBS_LOG, logging.WARNING, ('bbs_fnc', 'bin_mail', text.split(':')[0]), 'decode_bin_mail()> ' + text)


def parse_forward_header(header):
    # FB P MD2BBS MD2SAW MD2SAW 18243-MD2BBS 502
    # FB P MD2BBS MD2SAW MD2SAW 18245-MD2BBS 502
    # FB P MD2BBS MD2SAW MD2SAW 18248-MD2BBS 502
    # FB B DBO527 SAW    STATUS 4CWDBO527004 109836
    # FB B MD2SAW SAW    TEST   11139-MD2BBS 5
    # FA B DX0SAW EU     MH     61157_DX0SAW 8082 365 < WB / WinBOX
    hdr = header.split()
    bin_mode = False
    if len(hdr) < 7:
        # B0.12/F9: a short line must give None, not an IndexError for the whole block
        _bad_header("Header len < 7", header)
        return None
    if len(hdr) > 8:
        _bad_header("Header len > 8", header)
        return None
    if hdr[0] not in ['FB', 'FA']:
        _bad_header("Header Start not FA or FB", header)
        return None
    if hdr[1] not in ['P', 'B']:
        _bad_header("Header Msg-Typ not P or B", header)
        return None
    if not all(prop_addr_ok(field) for field in hdr[2:5]):
        _bad_header("Header address field refused", header)
        return None
    if not prop_bid_ok(hdr[5]):
        _bad_header("Header BID refused", header)           # SECURITY>BBS-17: no control byte, at most 12
        return None
    if not (hdr[6].isascii() and hdr[6].isdigit()) or len(hdr[6]) > 9:     # BBS-83: no '²', no Arabic digits
        _bad_header("Header size not a number", header)
        return None
    if hdr[0] == 'FA':
        bin_mode = True

    if '-' in hdr[5]:
        tmp = hdr[5].split('-')
    elif '_' in hdr[5]:
        tmp = hdr[5].split('_')
    else:
        tmp = hdr[5]
    mid = ''
    if all((not tmp, not hdr[5])):
        return None
    if tmp:
        mid = tmp[0]
    recipient = ''
    if len(tmp) == 2:
        recipient = tmp[1]
    msg_struc = GET_MSG_STRUC()
    msg_struc.update({
        "message_type":     hdr[1],
        "sender":           hdr[2],
        "recipient_bbs":    hdr[3],
        "receiver":         hdr[4],
        "mid":              mid,
        "bid_mid":          hdr[5],
        "sender_bbs":       recipient,
        "message_size":     hdr[6],
        "bin_mode":         bin_mode
    })
    return msg_struc



_EX_LINE_RE = re.compile(rb'(^|\r\n|\r|\n)(/ex)', re.IGNORECASE)


def guard_text_eom(content: bytes) -> bytes:
    """ F-R2: text forward (FB without B, W0RLI/MBL). FBB and OpenBCM end a mail at every line that starts
        with '/EX' (any case), BPQ at a line '/EX', and FBB at a ^Z. Such text lines would cut the mail at
        the partner and the rest is read as protocol (FBB: '*** Protocol error', disconnect). FBB, OpenBCM
        and BPQ never store such a line (their input ends there), so they never need this. We keep the text:
        a blank before '/EX' at the line start, a ^Z in the text is dropped. Binary forward is not affected. """
    if not content:
        return content
    return _EX_LINE_RE.sub(lambda m: m.group(1) + b' ' + m.group(2), content.replace(b'\x1a', b''))


def display_body(header, msg, subject=None) -> bytes:
    """ U5 (a), display only, the DB stays as it is: mails stored before F1 (3b290bd8) without a blank line
        after the R: lines have their whole text in 'header' and an empty 'msg'. Then the text is the header
        without title, R: lines, From:/To: block and leading blank lines (split like F1), lines ended by CR.
        A mail with text is returned unchanged. Line 0 counts as the title only if it is not an R: line and,
        when the subject is given, equals it. """
    msg = _as_bytes(msg)
    if msg.strip():
        return msg
    header = _as_bytes(header).replace(CR + LF, CR).replace(LF, CR)
    if not header.strip():
        return msg
    lines = header.split(CR)
    title = _as_bytes(subject).strip() if subject is not None else None
    if is_stamp(lines[0]) or (title is not None and lines[0].strip() != title):
        header = CR + header                # no title line: an empty one keeps the text
    return split_fwd_message(header, CR)['body'].rstrip(CR)


def _as_bytes(value) -> bytes:
    if value is None:
        return b''
    if isinstance(value, (bytes, bytearray)):
        return bytes(value)
    return str(value).encode('latin-1', 'replace')


def crlf_lines(content: bytes) -> bytes:
    """ TESTBBS #8: every line ending CR LF, for the content of a binary (FA) mail. FBB keeps its messages
        with CR LF and turns a bare CR into CR LF itself; OpenBCM reads the unpacked mail with fgets, so a line
        ends only at LF: text lines with a bare CR (as typed in the box) ran into one long line, cut in fixed
        pieces, and only the rest after the last CR of each piece was stored (mail mangled, no error). """
    return content.replace(CR + LF, CR).replace(LF, CR).replace(CR, CR + LF)


def join_fwd_header_text(header: bytes, text: bytes) -> bytes:
    """ Header lines + exactly one blank line + text, like FBB (F-A, FBB test 2026-12-20).
        The stored header may or may not end with CR LF. """
    return header.rstrip(CR + LF) + CR + LF + CR + LF + text


def fallback_bid(mid, bbs_call: str) -> str:
    """ BID when the BID table gives none: the old form <MID 6 digits><call> while it fits into 12. Beyond that
        '' (DB>BBS-14/15): any other form could equal an old decimal BID or one of the BID table somewhere in the
        net, and a BID must be unique. Without a BID the mail is not forwarded (bbs_insert_msg_to_fwd refuses). """
    call = str(bbs_call or '').upper()
    num = str(mid).rjust(6, '0')
    if len(num) + len(call) <= BID_MAX:
        return num + call
    BBS_LOG.error(f"No BID for MID {mid}: BID table gave none and the old form is longer than {BID_MAX}; "
                  f"the mail is not forwarded")
    return ''


def _plain(line) -> str:
    """ an R: line for a comparison: ASCII only - a way stored before K1 (ASCII, KOORDINATION>BBS-284) still
        matches its header line """
    if isinstance(line, str):
        line = line.encode('latin-1', 'replace')
    return bytes(line).decode('ASCII', 'ignore').strip()


def build_msg_header(msg_struc: dict, fwd_bbs_address: str, new_bid=None):
    """ new_bid(mid) -> own BID from the BID table (PRIO 58a); '' or None: the old decimal form """
    #print(f"build_fwd_msg_header - BID: {msg_struc.get('bid_mid', '')}")
    #print(msg_struc)
    bbs_address              = fwd_bbs_address
    bbs_call                 = bbs_address.split('.')[0]
    bid                      = msg_struc.get('bid_mid', '')
    msg_struc['tx-time']     = datetime.now().strftime(SQL_TIME_FORMAT)
    #utc                      = datetime.strptime(msg_struc['utctime'], SQL_TIME_FORMAT)
    subject                  = msg_struc.get('subject', '')
    old_header               = msg_struc.get('header', b'')
    x_info                   = msg_struc.get('x_info', '')
    old_path                 = msg_struc.get('path', "")
    from_call                = msg_struc.get('sender', "")
    from_bbs                 = msg_struc.get('sender_bbs', "")
    to_call                  = msg_struc.get('receiver', "")
    to_bbs                   = msg_struc.get('recipient_bbs', "")

    from_address    = f"{from_call}@{from_bbs}"
    to_address      = f"{to_call}@{to_bbs}"
    if type(old_path) == str:
        old_path             = convert_sql_list(old_path)
    if not bid:
        bid = new_bid(msg_struc['mid']) if new_bid is not None else ''
        msg_struc['bid_mid'] = bid or fallback_bid(msg_struc['mid'], bbs_call)
        BBS_LOG.debug(f"No BID.. New BID: {msg_struc['bid_mid']}")

    utc = datetime.now(timezone.utc)
    # msg_struc['utctime'] = _utc.strftime(SQL_TIME_FORMAT)
    # R:231101/0101Z @:MD2BBS.#SAW.SAA.DEU.EU #:18445 [Salzwedel] $:18445-MD2BBS
    # R:231101/0520z @:MD2SAW.#SAW.SAA.DEU.EU #:000003 $:000003MD2SAW

    stamp = (f"R:{str(utc.year)[2:].rjust(2, '0')}"
               f'{str(utc.month).rjust(2, "0")}'
               f'{str(utc.day).rjust(2, "0")}/'
               f'{str(utc.hour).rjust(2, "0")}'
               f'{str(utc.minute).rjust(2, "0")}Z '
               f'@:{bbs_address} '  
               f'#:{str(msg_struc["mid"]).rjust(6, "0")} '
               f'$:{msg_struc["bid_mid"]}')
    # msg_struc['header'] = old_header + header.encode('ASCII', 'ignore') + b'\r'
    received_top = next((str(line).strip() for line in old_path if line), '')   # F1: the top R: line it came with
    old_path = [stamp] + old_path
    """
    new_header = (header_lines[0] +
                  eol +
                  stamp.encode('ASCII', 'ignore') +
                  eol +
                  eol.join(header_lines[1:]))
    """
    if not old_header:
        new_header = subject_to_bytes(subject) + CR + LF
        for line in old_path:
            if not line:
                continue
            new_header += line.encode('latin-1', 'replace') + CR + LF      # K1: as received
        new_header += CR + LF
        new_header += MSG_H_FROM[0] + SP + from_address.encode('ASCII', 'ignore') + CR + LF
        new_header += MSG_H_TO[1]   + SP + to_address.encode('ASCII', 'ignore') + CR + LF
        if x_info:
            enc_x_info = x_info.encode('ASCII', 'ignore')
            new_header += MSG_XH_INFO + SP + enc_x_info + CR + LF
        #new_header += CR + LF
        logger.debug(f"new_header 1> : {new_header}")

    else:

        logger.debug(f"Old Header : {old_header}")
        eol = find_eol(old_header)
        old_header = old_header.replace(eol, CR + LF)
        eol = CR + LF
        header_lines = old_header.split(eol)
        logger.debug(f"header_lines : {header_lines}")
        logger.debug(f"eol : {eol}")
        # PRIO 177 F1: a title extra line stays right under the title, the own R: line comes after it - the next
        # box reads the R: block as before (title, extra line, R: lines). SECURITY>BBS-113 SOLL: only for a mail
        # that came with that R: block (line 2 is the top R: line of its stored way), never guessed from a header
        # of a mail written here (a quoted R: line in line 2 would become a way)
        top = 2 if title_extra_at(header_lines) and received_top \
            and _plain(header_lines[2]) == _plain(received_top) else 1
        new_header = b''.join([line + eol for line in header_lines[:top]])
        new_header += stamp.encode('ASCII', 'ignore') + eol
        new_header += b''.join([line + eol for line in header_lines[top:]])
        #new_header += CR + LF
        logger.debug(f"New Header : {new_header}")


    msg_struc['path']   = old_path
    msg_struc['header'] = new_header

    logger.debug("build_fwd_msg_header ---RES------")
    logger.debug(f"Old Header : {old_header}")
    logger.debug(f"New Header : {new_header}")

    return msg_struc

def r_hops(path_list, limit=None) -> list:
    """ R: lines of a mail (newest first) -> [(call, address, ts|None)] newest first. One parser for the way table
        and the path check (JAGD_R_ZEILEN_R79, KOORDINATION>BBS-202, bbs_forward.md 3.15): only lines that start
        with R: (any case), the first field with '@' (never an '@' in a comment), upper case, no hop without a
        call, a box that stamps twice in a row once (bbs_net_data.parse_r_line). limit: at most so many hops
        (None: all - the path check must see every box). """
    hops = []
    for line in list(path_list or ()):
        hop = parse_r_line(line)
        if hop is None or (hops and hops[-1][0] == hop[0]):
            continue
        hops.append(hop)
        if limit is not None and len(hops) >= limit:
            break
    return hops


def parse_fwd_paths(path_list: list):
    """ For the FWD route table: [(address, ts|None)] newest first, at most HOPS_MAX (bbs_net_data).
        R:231004/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [Salzwedel] $:2620_KE2BBS
        R:231004/1112Z 2620@KE2BBS.#KEH.BAY.DEU.EU BPQK6.0.23
        -> [('MD2BBS.#SAW.SAA.DEU.EU', 1696441140.0), ('KE2BBS.#KEH.BAY.DEU.EU', 1696417920.0)]
        ts: the time of the R: line (UTC epoch, R6: the way's time, not the arrival) """
    return [(address, ts) for _call, address, ts in r_hops(path_list, R_HOPS_MAX)]

def parse_header_timestamp(path_str: str):
    if not is_stamp(path_str):
        logger.debug(f"TS-Parser R not FOUND: {path_str}")
        return ''
    path_str = path_str[2:].split(' ')[0]
    dt_year = str(datetime.now().year)
    return (
        f"{dt_year[:2]}{path_str[:2]}-"
        f"{path_str[2:4]}-"
        f"{path_str[4:6]} "
        f"{path_str[7:9]}:"
        f"{path_str[9:11]}:"
        "00")

def get_pathlist_fm_header(path_header: list):
    """ the calls of every R: line (no limit: a box deep in a long path still counts) """
    return [call for call, _address, _ts in r_hops(path_header)]

def spilt_regio(bbs_address: str):
    temp = bbs_address.split('.')
    ret = []
    for el in temp:
        if el.startswith('#'):
            ret.append(el[1:])
        else:
            ret.append(el)
    return ret[1:]

def h_match(regio_parts, entries):
    """ KOORDINATION>BBS-267 2: the first H-routing entry that matches the hierarchy of an address -> the matched
        text ('HH', or 'ABC.SAA' for a dotted entry), None if none. regio_parts as spilt_regio gives them (no call,
        no '#'). An entry of one part matches that part anywhere (as before); a dotted entry ('#ABC.SAA') matches
        only as one unbroken run of the parts in this order (MD2XXX.#ABC.SAA.DEU.EU yes, MD2XXX.#SAA.ABC.EU no).
        '#' does not matter, on either side. Order as before: the lowest level of the address first. """
    parts = [str(p) for p in (regio_parts or ())]
    wanted = []
    for entry in entries or ():
        run = [e[1:] if e.startswith('#') else e for e in str(entry).split('.')]
        if all(run):
            wanted.append(run)
    for i in range(len(parts)):
        for run in wanted:
            if parts[i:i + len(run)] == run:
                return '.'.join(run)
    return None


def extract_wp_data(wp_data: str):
    """
    TODO: by myself
    By: Grok-3 beta (x.com)
    Extrahiert strukturierte Daten aus WP-Datenbank-Einträgen.
    Args:
        wp_data (str): Roher WP-Datenbank-Text

    Returns:
        List[Dict]: Liste mit extrahierten Einträgen
    """
    # Ergebnis-Liste
    entries = []

    # Regex-Muster für die Hauptbestandteile
    pattern = r"On (\d{6})\s+([A-Z0-9]+)\s+@\s+([A-Z0-9.#]+)\s*(zip\s+(D-\d+|\?)?)?\s*([^@]+)?\Z"
    grid_pattern = r'\[?[A-R]{2}\d{2}[A-X]{0,2}\]?'

    # Zeilen aufteilen und "[ From WP @ MD2BBS ]" ignorieren
    lines = [line.strip() for line in wp_data.split('\r') if line.strip() and not line.startswith('[')]

    for line in lines:
        # print(line)
        match = re.match(pattern, line)
        if match:
            # Extrahierte Gruppen
            date_str, callsign, host, _, zip_code, additional_info = match.groups()

            # Datum parsen (Format: YYMMDD)
            try:
                date = datetime.strptime(date_str, '%y%m%d')
                # Falls Jahr < 2000, nehmen wir an, es ist 20XX statt 19XX
                if date.year < 2000:
                    date = date.replace(year=date.year + 100)
            except ValueError:
                date = None

            # Zusätzliche Informationen aufteilen
            location    = ""
            grid        = ""
            name        = ""

            if additional_info:
                # Grid-Square (JO/JN + 4 Zeichen) suchen
                grid_match = re.search(grid_pattern, additional_info)
                if grid_match:
                    grid = grid_match.group()

                # Restliche Infos aufteilen
                info_parts = additional_info.split()
                remaining_parts = [part for part in info_parts if not part == grid]

                # Name und Location extrahieren
                if remaining_parts:
                    # Letzter Teil könnte der Standort sein
                    location = remaining_parts[-1]
                    # Alles davor könnte der Name sein
                    if len(remaining_parts) > 1:
                        name = " ".join(remaining_parts[:-1])
                    elif len(remaining_parts) == 1 and not grid:
                        name = remaining_parts[0]

            # Strukturierten Eintrag erstellen
            ret = {
                "date":         date,
                "callsign":     callsign,
                "host":         host,
                "zip_code":     zip_code if zip_code else None,
                "name":         name.strip() if name.strip() else None,
                "location":     location.strip() if location.strip() else None,
                "grid":         grid if grid else None
            }
            entries.append(ret)

    return entries

##################################################
# Decoding Bin Mail
def decode_fa_header(data: bytearray) -> dict:
    """ By Grok3-Beta (AI by X.com)"""
    logTag = "decode_fa_header()> "
    pos = 0

    if pos >= len(data) or data[pos] != SOH:
        raise ValueError("Ungültiger Header: <SOH> erwartet")
    pos += 1

    if pos >= len(data):
        raise ValueError("Unerwartetes Ende vor Header-Länge")
    header_length = data[pos]
    pos += 1

    if header_length < 3:
        raise ValueError(f"Ungültige Header-Länge: {header_length}")
    if pos + header_length > len(data):
        raise ValueError("Unerwartetes Ende im Header-Bereich")

    header_data = data[pos:pos + header_length]
    pos += header_length

    nul_positions = [i for i, byte in enumerate(header_data) if byte == NUL]
    if len(nul_positions) != 2:
        raise ValueError("Ungültiger Header: Genau zwei <NUL> erwartet")

    title_end = nul_positions[0]
    offset_start = nul_positions[0] + 1
    offset_end = nul_positions[1]

    title = header_data[:title_end]
    offset = int(header_data[offset_start:offset_end].decode('ascii'))

    compressed_data = bytearray()
    checksum = 0
    block_count = 0
    received_checksum = 0

    while pos < len(data):
        if data[pos] == EOT:
            pos += 1
            if pos >= len(data):
                raise ValueError("Unerwartetes Ende vor Prüfsumme")
            received_checksum = data[pos]
            break
        elif data[pos] != STX:
            raise ValueError(f"Ungültiger Blockstart: <STX> erwartet, erhalten {data[pos]:02x}")

        pos += 1
        if pos >= len(data):
            raise ValueError("Unerwartetes Ende vor Blockgröße")

        block_size = data[pos]
        if block_size == 0:
            block_size = 256
        pos += 1

        if pos + block_size > len(data):
            raise ValueError(f"Blockgröße {block_size} überschreitet Datenlänge bei Position {pos} und kein <EOT> gefunden")

        block_data = data[pos:pos + block_size]
        compressed_data.extend(block_data)
        for byte in block_data:
            checksum = (checksum + byte) & 0xFF
        pos += len(block_data)
        block_count += 1

    if (checksum + received_checksum) & 0xFF != 0:
        raise ValueError(f"Checksum-Fehler: Berechnet {checksum:02x}, Empfangen {received_checksum:02x}")

    result = {
        'title': title,
        'offset': offset,
        'compressed_data': compressed_data,
        'checksum': received_checksum
    }

    BBS_LOG.info(logTag + f"Header erfolgreich dekodiert:")
    BBS_LOG.info(logTag + f"  Titel: {title}")
    BBS_LOG.info(logTag + f"  Offset: {offset}")
    BBS_LOG.info(logTag + f"  Datenblöcke: {block_count}")
    BBS_LOG.info(logTag + f"  Gesamtdatengröße: {len(compressed_data)} Bytes")
    BBS_LOG.info(logTag + f"  Prüfsumme: {received_checksum:02x} (verifiziert)")

    return result


def decode_bin_mail(data: b''):
    """ By Grok3-Beta (AI by X.com) """
    logTag = "decode_bin_mail()> "
    BBS_LOG.info(logTag + f"Decoding binary mail: {len(data)} bytes, data: {data[:50].hex()}...")
    try:
        # Header dekodieren
        result = decode_fa_header(data)
    except ValueError as e:
        _bad_bin(f"FA header not decoded: {e}")
        return {}
    except Exception as e:
        BBS_LOG.error(logTag + f"Unbekannter Fehler: {e}")
        return {}

    if not result.get('compressed_data', b''):
        _bad_bin(f"no compressed data: {str(result)[:80]}")
        return {}
    lzhuf = LZHUF_Comp()
    compressed             = result.get('compressed_data', b'')
    try:
        decompressed       = lzhuf.decode(compressed, max_out=MAX_OUT_MAIL, max_s=MAX_S_MAIL)
    except LzhufError as e:
        # the length head of the partner is only a claim (TESTWACHE LZHUF bomb): refuse the mail
        _bad_bin(f"LZHUF refused: {e}")
        return {}
    except (IndexError, ValueError) as e:
        _bad_bin(f"LZHUF data damaged: {e!r}")
        return {}
    result['decompressed'] = decompressed

    compressed_size        = len(compressed)
    decompressed_size      = len(decompressed)
    compression_ratio      = decompressed_size / compressed_size
    BBS_LOG.info(logTag + f"Komprimierte:   {compressed_size} Bytes")
    BBS_LOG.info(logTag + f"Dekomprimierte: {decompressed_size} Bytes")
    BBS_LOG.info(logTag + f"Rate:           {compression_ratio:.2f}:1")
    return result

##################################################
# Encoding Bin Mail
def calculate_checksum(data):
    """
    By Grok3-Beta (AI by X.com)
    Berechnet die Checksumme als two's complement der Summe aller Datenbytes modulo 256.
    """
    total    = sum(data) & 0xFF  # Summe modulo 256
    checksum = (-total) & 0xFF  # Two's complement
    return checksum


def create_bin_mail_header(title, offset="0"):
    """
    By Grok3-Beta (AI by X.com)
    Erstellt den Bin-Mail-Header gemäß FBB-Spezifikation.
    """
    # Titel/Filename auf 80 Bytes begrenzen und in ASCII kodieren
    # O18: title.encode('ascii') raised on umlauts, the mail was never sent
    title_bytes = cut_bytes(subject_to_bytes(title), SUBJECT_MAX_BIN)
    # title_bytes = title[:80]
    # Offset auf 6 Bytes begrenzen und in ASCII kodieren
    offset_bytes = str(offset).encode('ascii')[:6]

    # Header-Länge: Länge von title + <NUL> + offset + <NUL>
    header_length = len(title_bytes) + 1 + len(offset_bytes) + 1

    header = bytearray()
    header.append(SOH)  # <SOH>
    header.append(header_length)  # Länge des Headers (inkl. beider <NUL>)
    header.extend(title_bytes)  # Titel/Filename
    header.append(NUL)  # <NUL>
    header.extend(offset_bytes)  # Offset
    header.append(NUL)  # <NUL>
    return header


def split_into_blocks(compressed_data, max_block_size=256):
    """
    By Grok3-Beta (AI by X.com)
    Teilt die komprimierten Daten in Blöcke mit STX und Größe.
    """
    blocks = bytearray()
    pos = 0
    while pos < len(compressed_data):
        remaining = len(compressed_data) - pos
        block_size = min(max_block_size, remaining)
        blocks.append(STX)  # <STX>
        blocks.append(block_size if block_size < 256 else 0)  # Größe (0 = 256)
        blocks.extend(compressed_data[pos:pos + block_size])
        pos += block_size
    return blocks


def encode_fa_header(mail_content, title, offset="0"):
    """
    By Grok3-Beta (AI by X.com)
    Wandelt eine Mail in Bin-Mail-Format um (FA-Typ).
    """
    logTag = "encode_fa_header()> "
    BBS_LOG.info(logTag + f"Encoding binary mail: {len(mail_content)} bytes, Title: {title}, Offset; {offset} ")
    # 1. Mail-Inhalt als Bytes (ASCII)
    # mail_bytes = mail_content.encode('ascii', errors='ignore')
    #BBS_LOG.debug(logTag + "Komprimierung")
    # 2. Komprimierung mit LZHUF (Platzhalter)
    lzhuf = FBB_LZHUF()
    compressed_data = lzhuf.encode(mail_content)
    #BBS_LOG.debug(logTag + "Header erstellen")
    # 3. Header erstellen
    header = create_bin_mail_header(title, offset)
    #BBS_LOG.debug(logTag + "Daten in Blöcke aufteilen")
    # 4. Daten in Blöcke aufteilen
    blocks = split_into_blocks(compressed_data)

    #BBS_LOG.debug(logTag + "Checksumme")
    # 5. Checksumme über komprimierte Daten berechnen
    checksum = calculate_checksum(compressed_data)

    #BBS_LOG.debug(logTag + "Alles zusammenfügen")
    # 6. Alles zusammenfügen: Header + Blöcke + EOT + Checksum
    bin_mail = bytearray()
    bin_mail.extend(header)
    bin_mail.extend(blocks)
    bin_mail.append(0x04)  # <EOT>
    bin_mail.append(checksum)  # Checksum
    compressed_size   = len(compressed_data)
    decompressed_size = len(mail_content)
    try:
        compression_ratio = decompressed_size / compressed_size
    except ZeroDivisionError:
        compression_ratio = 0
    BBS_LOG.info(logTag + f"  Komprimierte:   {compressed_size} Bytes")
    BBS_LOG.info(logTag + f"  Dekomprimierte: {decompressed_size} Bytes")
    BBS_LOG.info(logTag + f"  Rate:           {compression_ratio:.2f}:1")
    BBS_LOG.info(logTag + f"  Checksum:       HEX {hex(checksum)} / INT {checksum}")
    BBS_LOG.info(logTag + f"  Blöcke:         {-(-len(compressed_data) // 256)}")     # was the byte count
    BBS_LOG.info(logTag + f"  Gesamtlänge:    {len(bin_mail)} Bytes")
    return bin_mail
