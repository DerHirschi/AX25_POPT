"""
R: line parser of the forward header (moved from bbs/bbs_fnc.py, R62 BBS-146): pure, so the message center GUI
imports it without the BBS runtime (S2 IMPORT_PURE). bbs.bbs_fnc keeps the old names (the same objects).
"""
import logging
from datetime import datetime

from bbs.bbs_constant import STAMP, MSG_ID, STAMP_BID, STAMP_MSG_NUM

# the PoPT logger by name: no cfg.logger_config import, the module stays pure (S2 IMPORT_PURE)
logger = logging.getLogger('PoPT')


def is_stamp(line) -> bool:
    """ an R: line, in any case (spec bbs_forward 3.15.1; KOORDINATION>BBS-285 K3: 'r:' of some boxes) """
    head = line[:2]
    if isinstance(head, (bytes, bytearray)):
        return bytes(head).upper() == STAMP
    return str(head).upper() == STAMP.decode()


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
    if not is_stamp(path_line):
        return {}
    # K1 (KOORDINATION>BBS-284): the line as received, byte for byte (latin-1 is lossless) - it goes on in the
    # forward and to the stored way; the BID, number and host parts below are read as before
    path_str    = path_line.decode('latin-1')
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
        flagged_bid     = flagged_bid,      # R83-1 C1: the explicit '$:' BID only ('' without one)
    )


def parse_path_timestamp(path_line: bytes):
    if not is_stamp(path_line):
        return ""
    path_line   = path_line[2:]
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
    # KOORDINATION>BBS-287: latin-1 like the BID of a proposal (bbs_charset.prop_bid_ok: printable latin-1 travels in
    # the net, FBB takes it) - ASCII with ignore cut a sign out and gave another BID than the proposal's
    bid = path_line.split(STAMP_BID)[-1].decode('latin-1')
    return ''.join(c for c in bid if c.isprintable()).strip()    # R63: no control character in a BID


def parse_path_mid(path_line: bytes):
    if not STAMP_MSG_NUM in path_line:
        return ''
    mid = path_line.split(STAMP_MSG_NUM)[-1].decode('ASCII', 'ignore')
    return mid
