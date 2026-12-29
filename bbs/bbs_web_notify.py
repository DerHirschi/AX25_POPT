"""
System PN to the owner of a BBS-Web account (DEV-Web B-0230, notify hook of web/register.py).

Events: web_activated, web_pw_reset, web_pw_changed; info: time, ip, via (all optional).
The PN goes over the BBS and may be read on the air: the IP is shortened (last IPv4 byte, IPv6
after the first 3 groups), enough for the owner to notice a stranger, not a full address.
Pure module: no Tk, no core, no database.
"""
import ipaddress

EVENTS = ('web_activated', 'web_pw_reset', 'web_pw_changed', 'telnet_pw_reset', 'telnet_pw_changed')    # telnet: PRIO 175

_TEXT = {
    'de': {
        'subject': 'BBS-Web: {what}',
        'web_activated': 'Web-Zugang für {call} aktiviert',
        'web_pw_reset': 'Web-Passwort für {call} neu gesetzt',
        'web_pw_changed': 'Web-Passwort für {call} geändert',
        'telnet_pw_reset': 'Telnet-Passwort für {call} neu gesetzt',
        'telnet_pw_changed': 'Telnet-Passwort für {call} geändert',
        'when': 'Zeit:  {}',
        'ip': 'IP:    {}',
        'via': 'Weg:   {}',
        'warn': 'Warst du das nicht? Bitte sofort an den Sysop wenden.',
    },
    'en': {
        'subject': 'BBS web: {what}',
        'web_activated': 'web access for {call} activated',
        'web_pw_reset': 'web password for {call} set again',
        'web_pw_changed': 'web password for {call} changed',
        'telnet_pw_reset': 'telnet password for {call} set again',
        'telnet_pw_changed': 'telnet password for {call} changed',
        'when': 'Time:  {}',
        'ip': 'IP:    {}',
        'via': 'Way:   {}',
        'warn': 'Was this not you? Please contact the sysop at once.',
    },
    'nl': {
        'subject': 'BBS-web: {what}',
        'web_activated': 'webtoegang voor {call} geactiveerd',
        'web_pw_reset': 'webwachtwoord voor {call} opnieuw ingesteld',
        'web_pw_changed': 'webwachtwoord voor {call} gewijzigd',
        'telnet_pw_reset': 'telnetwachtwoord voor {call} opnieuw ingesteld',
        'telnet_pw_changed': 'telnetwachtwoord voor {call} gewijzigd',
        'when': 'Tijd:  {}',
        'ip': 'IP:    {}',
        'via': 'Weg:   {}',
        'warn': 'Was jij dit niet? Neem direct contact op met de sysop.',
    },
}

# CLI/UserDB language index (cfg.constant.LANG_IND) -> text table
LANG_BY_INDEX = {0: 'de', 1: 'en', 2: 'nl'}


def mask_ip(ip) -> str:
    """ '198.51.100.23' -> '198.51.100.x', IPv6 -> first 3 groups + ':x', other text -> ''. """
    try:
        addr = ipaddress.ip_address(str(ip or '').strip())
    except ValueError:
        return ''
    if addr.version == 4:
        return '.'.join(str(addr).split('.')[:3]) + '.x'
    return ':'.join(addr.exploded.split(':')[:3]) + ':x'


def _clean(value, max_len=40) -> str:
    """ One line of plain text (no CR/LF from outside into the mail). """
    text = ' '.join(str(value or '').split())
    return ''.join(char for char in text if char.isprintable())[:max_len]


def build_pn(event: str, call: str, info=None, lang='en'):
    """ -> (subject, body) or None for an unknown event. """
    if event not in EVENTS:
        return None
    table = _TEXT.get(str(lang or 'en').lower()[:2], _TEXT['en'])
    info = info if isinstance(info, dict) else {}
    call = _clean(call, 12).upper()
    what = table[event].format(call=call)
    lines = [what[0].upper() + what[1:] + '.', '']
    when, ip, via = _clean(info.get('time')), mask_ip(info.get('ip')), _clean(info.get('via'))
    if when:
        lines.append(table['when'].format(when))
    if ip:
        lines.append(table['ip'].format(ip))
    if via:
        lines.append(table['via'].format(via))
    lines += ['', table['warn'], '']
    return table['subject'].format(what=what), '\r'.join(lines)
