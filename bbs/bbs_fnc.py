import logging
import re
from datetime import datetime, timezone

from bbs.bbs_constant import GET_MSG_STRUC, STAMP, MSG_ID, STAMP_BID, STAMP_MSG_NUM, CR, MSG_H_TO, SP, MSG_H_FROM, \
    SOH, NUL, EOT, STX, MSG_XH_INFO, LF, MSG_HEADER_ALL
from bbs.bbs_charset import cut_bytes, subject_to_bytes, SUBJECT_MAX_BIN, prop_addr_ok, prop_bid_ok, BID_MAX
from cfg.constant import BBS_SW_ID, VER, SQL_TIME_FORMAT
from cfg.log_helpers import log_throttled
from cfg.logger_config import logger
from cfg.logger_config import BBS_LOG
from fnc.lzhuf import LZHUF_Comp, LzhufError, MAX_OUT_MAIL, MAX_S_MAIL
from fnc.sql_fnc import convert_sql_list
from fnc.str_fnc import find_eol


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


def reply_subject(subject) -> str:
    """ 'Re: <subject>' without stacking 'Re: Re: ...'. """
    if isinstance(subject, (bytes, bytearray)):
        subject = bytes(subject).decode('latin-1')
    subject = str(subject or '').strip()
    if subject[:3].upper() == 'RE:':
        return subject
    return f"Re: {subject}"


def _is_head_line(line: bytes) -> bool:
    """ RFC-822 like header line of a forwarded mail (From:, To  :, X-Info: ...). """
    low = line.lower()
    for head in MSG_HEADER_ALL:
        if low.startswith(head.lower()):
            return True
    return low.startswith(b'x-') and b':' in low[:40] and b' ' not in low[:low.find(b':')]


def split_fwd_message(msg: bytes, eol: bytes) -> dict:
    """
    F1: split a received mail line by line like fbb does (FBB-Referenz F.3), nothing is lost:
      line 0           title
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
    stamps = []
    while i < n:
        line = lines[i]
        if line.startswith(STAMP):
            stamps.append(line)
            i += 1
            continue
        if not line.strip():
            j = i
            while j < n and not lines[j].strip():
                j += 1
            if j < n and lines[j].startswith(STAMP):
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
    log_throttled(logger, logging.ERROR, ('bbs_fnc', 'fwd_header'), f"{text}: {str(header)[:80]!r}")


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
    if not hdr[6].isdigit() or len(hdr[6]) > 9:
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
    if lines[0].startswith(STAMP) or (title is not None and lines[0].strip() != title):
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
            new_header += line.encode('ASCII', 'ignore') + CR + LF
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
        new_header = header_lines[0] + eol
        new_header += stamp.encode('ASCII', 'ignore') + eol
        new_header += b''.join([line + eol for line in header_lines[1:]])
        #new_header += CR + LF
        logger.debug(f"New Header : {new_header}")


    msg_struc['path']   = old_path
    msg_struc['header'] = new_header

    logger.debug("build_fwd_msg_header ---RES------")
    logger.debug(f"Old Header : {old_header}")
    logger.debug(f"New Header : {new_header}")

    return msg_struc

def parse_fwd_paths(path_list: list):
    """
    For FWD Route Tab
    R:231004/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [Salzwedel] $:2620_KE2BBS
    R:231004/1112Z 2620@KE2BBS.#KEH.BAY.DEU.EU BPQK6.0.23
    :return [['MD2BBS.#SAW.SAA.DEU.EU', 'Salzwedel] $:2620_KE2BBS'], ['KE2BBS.#KEH.BAY.DEU.EU', 'KE2BBS.#KEH.BAY.DEU.EU BPQK6.0.23']]
    """
    path = []
    for line in path_list:
        if "R:" in line:
            if "@" in line:
                # print(line + "\n")
                tmp = line.split("@")[-1]
                add = tmp.split(" ")[0].replace(":", "")
                if '[' and ']' in tmp:
                    path.append((add, tmp.split(" [")[-1].split("]")[0]))
                else:
                    path.append((add,))
                """
                path.append([line.split("@")[-1].split(" ")[0].replace(":", ""),
                             line.split("@")[-1].split(" [")[-1]])
                """
    # print(path)
    return path

def parse_path_line(path_line: bytes):
    """
    R:231004/1739Z @:MD2BBS.#SAW.SAA.DEU.EU #:18122 [Salzwedel] $:2620_KE2BBS
    R:231004/1112Z 2620@KE2BBS.#KEH.BAY.DEU.EU BPQK6.0.23

    R:230303/1415Z @:MD2BBS.#SAW.SAA.DEU.EU #:12174 [Salzwedel]         $:14786_GY3SAL
    R:230303/1401z @:VB1BOX.#SAX.DEU.EU                                 $:14786_GY3SAL
    R:230303/1330Z @:NL3VKL.NBO.NLD.EU      #:6636 [Uden]               $:14786_GY3SAL
    R:230303/1327Z @:NL3PRC.NH.NLD.EU       #:4448 [Den Helder JO22JX]  $:14786_GY3SAL
    R:230303/1323Z @:GY1BBS.ZL.NLD.EU       #:328 [ST ANNALAND] FBB7.01.35 alpha   # No BID ???
    """
    if not path_line.startswith(STAMP):
        return {}
    path_str    = path_line.decode('ASCII', 'ignore')
    # R: lines come from foreign boxes in many forms (aligned with several blanks, without '#:' or '$:', cut off):
    # each part is found by its marker, not by its position (KOORDINATION>BBS-80, DEV-GUI E8)
    path_data   = path_line.split()
    host_i      = next((i for i, part in enumerate(path_data[1:], 1) if b'@' in part), None)
    if host_i is None:
        logger.debug(f"parse_path_line: no host in R: line, skipped: {path_str[:80]!r}")
        return {}
    time_stamp                  = parse_path_timestamp(path_data[0])
    bid, bbs_call, bbs_address  = parse_path_host(path_data[host_i])
    mid                         = next((m for m in (parse_path_mid(p) for p in path_data[host_i + 1:]) if m), '')
    flagged_bid                 = next((b for b in (parse_path_bid(p) for p in reversed(path_data[host_i + 1:]))
                                        if b), '')
    if not bid and flagged_bid:
        bid = flagged_bid

    if flagged_bid and bid != flagged_bid:
        # an empty '$:' never replaces the BID of the host part ('2620@MD5BBS...', BPQ form, KOORDINATION>BBS-81)
        logger.debug(f"parse_path_line found two BIDs in Stamp. {path_line}")
        logger.debug(f"flagged_bid != bid. {flagged_bid} != {bid}")
        logger.debug(f"Using $:flagged_bid as bid: {flagged_bid}")
        bid = flagged_bid
    if not bid:
        logger.debug(f"parse_path_line no BID found !. {path_line}")
        if not mid or not bbs_call:
            # BBS-22: valid without number and '$:' (OpenBCM, WinBox), the proposal carries the BID
            logger.debug(f"parse_path_line can't build BID !. {path_line}")
        else:
            bid = MSG_ID(mid, bbs_call)
            logger.debug(f"parse_path_line built BID fm MSG-ID and BBS-CALL: {bid}")

    return dict(
        path_str        = path_str,
        time_stamp      = time_stamp,
        bid             = bid,
        mid             = mid,
        bbs_call        = bbs_call,
        bbs_address     = bbs_address,
    )

def parse_path_timestamp(path_line: bytes):
    if not path_line.startswith(STAMP):
        return ""
    path_line   = path_line.replace(STAMP, b'')
    path_str    = path_line.decode('ASCII', 'ignore')
    dt_year     = str(datetime.now().year)
    return (
        f"{dt_year[:2]}{path_str[:2]}-"
        f"{path_str[2:4]}-"
        f"{path_str[4:6]} "
        f"{path_str[7:9]}:"
        f"{path_str[9:11]}:"
        "00")

def parse_path_host(path_line: bytes):
    path_line = path_line.decode('ASCII', 'ignore')
    if not '@' in path_line:
        return '', '', ''
    bid, bbs_call, bbs_address     = '', '', ''
    tmp     = path_line.split('@')
    if tmp[0]:
        bid = tmp[0]
    bbs_address = tmp[1]
    if bbs_address.startswith(':'):
        bbs_address = bbs_address[1:]
    bbs_call = bbs_address.split('.')[0]
    if bid:
        bid = MSG_ID(bid, bbs_call)

    return bid, bbs_call, bbs_address

def parse_path_bid(path_line: bytes):
    if STAMP_BID not in path_line:
        return ''
    bid = path_line.split(STAMP_BID)[-1].decode('ASCII', 'ignore')
    return bid

def parse_path_mid(path_line: bytes):
    if not STAMP_MSG_NUM in path_line:
        return ''
    mid = path_line.split(STAMP_MSG_NUM)[-1].decode('ASCII', 'ignore')
    return mid

def parse_header_timestamp(path_str: str):
    if path_str[:2] != 'R:':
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
    # print(path_header)
    path_list = parse_fwd_paths(path_header)
    # print(path_list)
    ret = []
    for path in path_list:
        bbs_address = path[0]
        bbs_call    = bbs_address.split('.')[0]
        ret.append(bbs_call)
    return ret

def spilt_regio(bbs_address: str):
    temp = bbs_address.split('.')
    ret = []
    for el in temp:
        if el.startswith('#'):
            ret.append(el[1:])
        else:
            ret.append(el)
    return ret[1:]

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
    pattern = r"On (\d{6})\s+([A-Z0-9]+)\s+@\s+([A-Z0-9.#]+)\s*(zip\s+(D-\d+|\?)?)?\s*([^@]+)?$"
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
        BBS_LOG.error(logTag + f"Fehler beim Dekodieren: {e}")
        return {}
    except Exception as e:
        BBS_LOG.error(logTag + f"Unbekannter Fehler: {e}")
        return {}

    if not result.get('compressed_data', b''):
        BBS_LOG.error(logTag + f"Keine Daten(compressed_data): {result}")
        return {}
    lzhuf = LZHUF_Comp()
    compressed             = result.get('compressed_data', b'')
    try:
        decompressed       = lzhuf.decode(compressed, max_out=MAX_OUT_MAIL, max_s=MAX_S_MAIL)
    except LzhufError as e:
        # the length head of the partner is only a claim (TESTWACHE LZHUF bomb): refuse the mail
        BBS_LOG.error(logTag + f"LZHUF refused: {e}")
        return {}
    except (IndexError, ValueError) as e:
        BBS_LOG.error(logTag + f"LZHUF data damaged: {e!r}")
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
