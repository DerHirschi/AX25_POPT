"""
Which BBS software speaks NETX (doc/protokolle/bbs_netx.md 2.1 'Other software', KOORDINATION>BBS-265): one fixed
list, so another developer adds his box in one line. NETX goes only to a partner whose last forward SID names a
software of this list at its minimum version or later; every other partner gets plain FBB (WP /U lines only).

To add a software: its name as the SID shows it before the first '-' ([POPTBOX-2.127.99-...] -> 'POPTBOX'; upper
case) and per feature the first version that reads it: 'netx' - the reader of POPT-NETX/1 (3.10); 'wp' - the reader
of WP lines before the block of part 1 (3.2.3, the joined mail). Read the spec first: the reader must take the block
format, the seq and the parts of 3.10 / 3.2.1, else its sysop gets mails it keeps unread. A software without 'wp'
gets WP and NETX in two mails.

The SID is the partner's own word (bbs_partner_sid): a hint for what to send, never a right (SECURITY>BBS-94 SOLL 2).
"""
from bbs.bbs_partner_sid import POPT_SOFTWARE, version_tuple

NETX_SOFTWARE = {
    POPT_SOFTWARE: {'netx': (2, 127, 99),      # PoPT: the first version with the NETX reader (R82)
                    'wp': (2, 127, 101),       # ... with the reader of the joined WP + NETX mail (3.2.3, R82)
                    'udb': (2, 127, 102)},     # ... with the reader of kind udb (3.7, R83 A6)
}
FEATURES = ('netx', 'wp', 'udb')


def netx_capable(software, version, feature: str = 'netx') -> bool:
    """ software (the SID name) at version (text or tuple) reads feature ('netx', 'wp', 'udb'); a bare tuple
        in the list means 'netx' only """
    need = NETX_SOFTWARE.get(str(software or '').strip().upper())
    if isinstance(need, tuple):
        need = {'netx': need}
    need = need.get(feature) if isinstance(need, dict) else None
    if need is None:
        return False
    have = version if isinstance(version, tuple) else version_tuple(version)
    return bool(have) and have >= need


def partner_capable(sid, call, feature: str = 'netx') -> bool:
    """ the partner's last SID (bbs_partner_sid.PartnerSid) names a software that reads feature; no SID: False """
    entry = sid.get(call) if sid is not None else {}
    return netx_capable(entry.get('software'), entry.get('version'), feature)
