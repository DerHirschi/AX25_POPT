"""
PRIO 176 class MASKED (SECURITY>TESTWACHE-1, SECURITY>KOORDINATION-751, KOORDINATION>TESTWACHE-131): wanted masks of
the remote side - secrets and addresses as '***' or empty, local_only refusals - are neither a difference nor an
entry of the shrinking exception lists (the ratchet must never push a mask out: a leak that looks green).

MASKED only for the places listed here; a change of these lists needs a reading by DEV-Security. A mask outside the
lists is a difference. User decision 29.12. (KOORDINATION>SECURITY-198): the comparison logs in as admin - an
admin sees addresses plain like the local window (with and without TLS), so no address is a wanted mask here; only the
places listed below are. Positive check: where a listed place shows the plain local value on the remote side, the
test is red (LEAK), even though both sides are equal then.

    WINDOW_MASKS  (window key, path fragment of snap.snapshot)   -> reason
    QUERY_MASKS   query name                                      -> reason (its answer masked as a whole or in part)
"""
MASK_TEXTS = ('***', '')        # what a masked value looks like on the remote side

WINDOW_MASKS = {
    # filled only from Security's reading (SECURITY>TESTWACHE-1): a listed path is a single masked field, a plain
    # value there is a LEAK - whole window parts belong in cases.ALLOWED (local-only hints), not here
    # P172 (GUI>GUI-2-53, to be read by DEV-Security): the core redacts every secret field, an empty one too (the
    # answer must not tell whether a password is set, leaks.redact) - remote '***' where the local page shows ''
    ('settings:db_settings', '.!notebook.!frame.!frame6.!entry'): 'DB password: the core gives *** (set or empty)',
}
QUERY_MASKS = {
    # SECURITY>BBS-105 (read by Security for NETX): addresses and host names of a report as '***' over the network
    'netrep.get': 'via / bbs of the report masked over the network (SECURITY>BBS-105)',
}


def _plain(value) -> bool:
    return value not in MASK_TEXTS and '***' not in str(value)


def window_verdict(key: str, path: str, local, remote) -> str:
    """ 'masked' (a listed place, remote masked), 'leak' (a listed place, remote shows the plain local value),
    '' (not a listed place: the caller decides) """
    if not any(k == key and frag in path for (k, frag) in WINDOW_MASKS):
        return ''
    lv = local[1] if local else None
    rv = remote[1] if remote else None
    if remote is None or not _plain(rv):
        return 'masked'
    if lv == rv and _plain(lv):
        return 'leak'
    return 'masked'


def query_verdict(name: str, local: dict, remote: dict) -> str:
    """ the same for a query answer (iface.record): 'masked', 'leak' or '' """
    if name not in QUERY_MASKS:
        return ''
    if remote.get('ok') and '***' not in remote.get('value', '') and remote.get('value') == local.get('value') \
            and local.get('ok') and local.get('value'):
        return 'leak'
    return 'masked'
