"""
PRIO 176 class MASKED (SECURITY>TESTWACHE-1, SECURITY>KOORDINATION-751, KOORDINATION>TESTWACHE-131): wanted masks of
the remote side - secrets and addresses as '***' or empty, local_only refusals - are neither a difference nor an
entry of the shrinking exception lists (the ratchet must never push a mask out: a leak that looks green).

MASKED only for the places listed here; a change of these lists needs a reading by DEV-Security. A mask outside the
lists is a difference. Positive check: where a listed place shows the plain local value on the remote side, the
test is red (LEAK), even though both sides are equal then.

    WINDOW_MASKS  (window key, path fragment of snap.snapshot)   -> reason
    ADDRESS_WINDOWS  window key -> reason: every place of the window whose local value holds an IP address
                  (R80, SECURITY>KOORDINATION-770: the security area over the remote GUI, core/security/net_mask.py)
                  must show it masked on the remote side ('***' or a token '***#...' in its place, the rest of the
                  text equal); the plain address there is a LEAK - also when both sides are equal
    QUERY_MASKS   query name                                      -> reason (its answer masked as a whole or in part)
"""
import re

MASK_TEXTS = ('***', '')        # what a masked value looks like on the remote side

WINDOW_MASKS = {
    # filled only from Security's reading (SECURITY>TESTWACHE-1): a listed path is a single masked field, a plain
    # value there is a LEAK - whole window parts belong in cases.ALLOWED (local-only hints), not here
    # P172 (GUI>GUI-2-53, to be read by DEV-Security): the core redacts every secret field, an empty one too (the
    # answer must not tell whether a password is set, leaks.redact) - remote '***' where the local page shows ''
    ('settings:db_settings', '.!notebook.!frame.!frame6.!entry'): 'DB password: the core gives *** (set or empty)',
}
QUERY_MASKS = {
    # KOORDINATION>BBS-230 (read: SECURITY>BBS-118): remote no absolute import folder - folder '', the fixed relative
    # folder in 'shown', remote True; the last import as locally
    'bbs.import_state': 'no import folder of the PoPT computer over the network (KOORDINATION>BBS-230)',
    # SECURITY>BBS-105 (read by Security for NETX): addresses and host names of a report as '***' over the network
    'netrep.get': 'via / bbs of the report masked over the network without standing (SECURITY>BBS-105)',
    # KOORDINATION>BBS-226 (Security 770, Security reading pending): the bind address of each mail server '***'
    'bbs.mailsrv_state': 'bind of the mail servers masked over the network without standing (KOORDINATION>BBS-226)',
}
# host masking R83 point 6 (524991df1, released): these answers are plain for a remote admin with standing (TLS or
# loopback, net_mask.plain_ok) as locally - a mask there is a difference; without standing ('***') as before
QUERY_PLAIN_WITH_STANDING = {'netrep.get', 'bbs.mailsrv_state'}


def standing(role: str = '', clear_net: bool = False) -> bool:
    """ does the remote GUI of the comparison have standing (secret_gate.standing): admin (the pair's default role)
        on loopback - the listener without clear_net; the comparison has no TLS listener """
    return (role or 'admin') == 'admin' and not clear_net
# Security's reading of P176 R79 (SECURITY>KOORDINATION-770, KOORDINATION go R80): no plain text without P137
# (secrets_plain on a safe transport, step-up) - the comparison logs in without it. Only for a station run as
# clear_net (GC_CLEAR_NET, N199 without TLS outside loopback): on loopback the addresses are plain by rule (R80 run)
ADDRESS_WINDOWS = {
    'menu:security': 'R80 SECURITY-770: bans, events, audit, notices, whitelist, trusted proxies, protect list - '
                     'addresses as tokens over the net',
    'menu:block_list': 'R80 SECURITY-770: the calls tab of the security window (same window, same masks)',
}
# an IPv4 address (with a /prefix) or an IPv6 address in a text - a candidate; net_mask checks the same with ipaddress
_ADDR = re.compile(r'(?<![\d.])\d{1,3}(?:\.\d{1,3}){3}(?:/\d{1,3})?(?![\d.])'
                   r'|(?<![0-9a-f:])(?=[0-9a-f:]*:[0-9a-f]*:)[0-9a-f:]{2,39}(?:/\d{1,3})?(?![0-9a-z:])', re.I)
_TOKEN = re.compile(r'\*\*\*(?:#[0-9a-f]{10})?')


def _addresses(value) -> list:
    import ipaddress
    out = []
    for m in _ADDR.finditer(str(value if value is not None else '')):
        text = m.group(0)
        try:
            (ipaddress.ip_network(text, strict=False) if '/' in text else ipaddress.ip_address(text))
        except ValueError:
            continue
        out.append(text)
    return out


_STATIC = []


def static_texts() -> frozenset:
    """ every text of the language tables (cfg/string_tab*.py): a fixed help text with an example address (RFC 5737,
    'Example: 192.0.2.0/24 ...') is no data of the station - TESTWACHE 29.12. (R80 rules tab hint) """
    if not _STATIC:
        import glob
        import importlib
        import os
        root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
        got = set()

        def walk(value):
            if isinstance(value, str):
                got.add(value)
            elif isinstance(value, dict):
                for v in value.values():
                    walk(v)
            elif isinstance(value, (list, tuple)):
                for v in value:
                    walk(v)
        for path in sorted(glob.glob(os.path.join(root, 'cfg', 'string_tab*.py'))):
            try:
                mod = importlib.import_module('cfg.' + os.path.basename(path)[:-3])
            except Exception:       # noqa: BLE001 - a table that does not import adds nothing
                continue
            for name, value in vars(mod).items():
                if not name.startswith('__') and isinstance(value, (dict, list, tuple)):
                    walk(value)
        _STATIC.append(frozenset(got))
    return _STATIC[0]


def _address_verdict(local, remote) -> str:
    """ ADDRESS_WINDOWS: 'masked' / 'leak' / '' for one place (local and remote as [kind, value] or None) """
    lv = local[1] if local else None
    rv = remote[1] if remote else None
    found = _addresses(lv)
    if not found:
        return ''
    if lv == rv and isinstance(lv, str) and lv in static_texts():
        return ''                       # the same fixed text of the language table on both sides
    if rv is None:
        return 'masked'
    if any(a in str(rv) for a in found):
        return 'leak'
    shape = _ADDR.sub('\0', str(lv))
    return 'masked' if _TOKEN.sub('\0', str(rv)) == shape else ''


def _plain(value) -> bool:
    return value not in MASK_TEXTS and '***' not in str(value)


def window_verdict(key: str, path: str, local, remote, clear_net: bool = True) -> str:
    """ 'masked' (a listed place, remote masked), 'leak' (a listed place, remote shows the plain local value),
    '' (not a listed place: the caller decides). clear_net False: the station's listener on loopback - an admin
    gets the addresses plain there by rule (P137, api._transport_plain), ADDRESS_WINDOWS do not apply """
    if key in ADDRESS_WINDOWS and clear_net:
        verdict = _address_verdict(local, remote)
        if verdict:
            return verdict
    if not any(k == key and frag in path for (k, frag) in WINDOW_MASKS):
        return ''
    lv = local[1] if local else None
    rv = remote[1] if remote else None
    if remote is None or not _plain(rv):
        return 'masked'
    if lv == rv and _plain(lv):
        return 'leak'
    return 'masked'


def query_verdict(name: str, local: dict, remote: dict, has_standing: bool = False) -> str:
    """ the same for a query answer (iface.record): 'masked', 'leak' or ''. has_standing: a name of
        QUERY_PLAIN_WITH_STANDING is no mask then - '' (the caller compares; a '***' there is a difference) """
    if name not in QUERY_MASKS or (has_standing and name in QUERY_PLAIN_WITH_STANDING):
        return ''
    if remote.get('ok') and '***' not in remote.get('value', '') and remote.get('value') == local.get('value') \
            and local.get('ok') and local.get('value'):
        return 'leak'
    return 'masked'
