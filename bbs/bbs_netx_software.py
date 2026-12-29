"""
Which BBS software speaks NETX (doc/protokolle/bbs_netx.md 2.1 'Other software', KOORDINATION>BBS-265): one fixed
list, so another developer adds his box in one line. NETX goes only to a partner whose last forward SID names a
software of this list at its minimum version or later; every other partner gets plain FBB (WP /U lines only).

To add a software: its name as the SID shows it before the first '-' ([POPTBOX-2.127.99-...] -> 'POPTBOX'; upper
case) and the first version whose reader understands POPT-NETX/1 (3.10). Read the spec first: the reader must take
the block format, the seq and the parts of 3.10 / 3.2.1, else its sysop gets mails it keeps unread.

The SID is the partner's own word (bbs_partner_sid): a hint for what to send, never a right (SECURITY>BBS-94 SOLL 2).
"""
from bbs.bbs_partner_sid import POPT_SOFTWARE, version_tuple

NETX_SOFTWARE = {
    POPT_SOFTWARE: (2, 127, 99),        # PoPT: the first version with the NETX reader (R82)
}


def netx_capable(software, version) -> bool:
    """ software (the SID name) at version (text or tuple) speaks NETX """
    need = NETX_SOFTWARE.get(str(software or '').strip().upper())
    if need is None:
        return False
    have = version if isinstance(version, tuple) else version_tuple(version)
    return bool(have) and have >= need


def partner_capable(sid, call) -> bool:
    """ the partner's last SID (bbs_partner_sid.PartnerSid) names a NETX software; no SID yet: False """
    entry = sid.get(call) if sid is not None else {}
    return netx_capable(entry.get('software'), entry.get('version'))
