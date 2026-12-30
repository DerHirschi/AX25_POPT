""" PRIO 185 / plan BBS B (SWAP, like FBB's swap.sys): rules that rewrite the address of a mail - "if type / from /
to / @BBS match, then replace to and / or @BBS". S1: the rule, its check and apply_swap - pure, no database, no
BBS object. Where it is hooked in (receive before the reject check, _parse_msg, local mails) is S2.

Rule (getNew_BBS_SWAP_cfg, list swap_tab in the BBS config, the first matching rule wins):
    msg_typ     'P' / 'B' / '' (both)
    from_call   sender or the sender's BBS                       pattern
    to_call     receiver                                         pattern
    via         recipient BBS (the whole hierarchical address)   pattern
    new_to      the new receiver, '' = unchanged
    new_via     the new recipient BBS, '' = unchanged
    transit     True: also for mails only passing through (not for us) - plan B-F1 (default: yes, per rule)
A pattern is empty (matches all), a word, or a word with one '*' at its end (prefix, plan B-F2); '*' alone or
anywhere else makes the rule invalid. A rule without new_to and new_via, or with a condition on nothing at all,
is invalid. Invalid rules never apply (check_swap_rule names why).

The BID and the R: lines never change; a mail is swapped at most once (the caller keeps 'swapped'); a result equal
to the original is no swap. Tk-free, no logging of mail content.
"""
import re

SWAP_TYPES = ('', 'P', 'B')
# receiver: a call or a distribution (FBB: up to 6 signs, '#' for some regional lists); BBS: hierarchical address
_TO_RX = re.compile(r'[A-Z0-9#_\-]{1,8}')
_VIA_RX = re.compile(r'[A-Z0-9#_\-]{1,9}(?:\.[A-Z0-9#_\-]{1,9}){0,7}')
_PATTERN_RX = {'to': re.compile(r'[A-Z0-9#_\-]{1,8}\*?'),
               'via': re.compile(r'[A-Z0-9#_\-]{1,9}(?:\.[A-Z0-9#_\-]{1,9}){0,7}\*?|[A-Z0-9#_\-.]{1,40}\*'),
               'from': re.compile(r'[A-Z0-9#_\-]{1,9}(?:\.[A-Z0-9#_\-]{1,9}){0,7}\*?|[A-Z0-9#_\-.]{1,40}\*')}
SWAP_RULES_MAX = 100
SWAPPED_INFO = 'swapped by'         # X-Info note of S2: "swapped by <call>"


def getNew_BBS_SWAP_cfg() -> dict:
    return dict(
        msg_typ='',
        from_call='',
        to_call='',
        via='',
        new_to='',
        new_via='',
        transit=True,
    )


def _norm(value) -> str:
    return str(value or '').strip().upper()


def _pattern_ok(value: str, kind: str) -> bool:
    return not value or bool(_PATTERN_RX[kind].fullmatch(value))


def _has_control(value) -> bool:
    return any(ord(ch) < 32 or ord(ch) == 127 for ch in str(value or ''))


def check_swap_rule(rule) -> str:
    """ '' if the rule can apply, else the key of the first fault (bbs_err_swap_*). A control sign anywhere (also
        a CR/LF at the end, that _norm would cut) makes it invalid: never a second header line (SECURITY>BBS-144) """
    if not isinstance(rule, dict):
        return 'bbs_err_swap_rule'
    if any(_has_control(rule.get(f)) for f in ('msg_typ', 'from_call', 'to_call', 'via', 'new_to', 'new_via')):
        return 'bbs_err_swap_control'
    if _norm(rule.get('msg_typ')) not in SWAP_TYPES:
        return 'bbs_err_swap_typ'
    for field, kind in (('from_call', 'from'), ('to_call', 'to'), ('via', 'via')):
        if not _pattern_ok(_norm(rule.get(field)), kind):
            return 'bbs_err_swap_pattern'
    new_to, new_via = _norm(rule.get('new_to')), _norm(rule.get('new_via'))
    if not new_to and not new_via:
        return 'bbs_err_swap_nothing'
    if new_to and not _TO_RX.fullmatch(new_to):
        return 'bbs_err_swap_new_to'
    if new_via and not _VIA_RX.fullmatch(new_via):
        return 'bbs_err_swap_new_via'
    if not any(_norm(rule.get(f)) for f in ('from_call', 'to_call', 'via')):
        return 'bbs_err_swap_all'           # a rule on every mail: never (it would rewrite the whole traffic)
    return ''


def check_swap_tab(tab) -> list:
    """ [(index, key)] of the invalid rules; a tab that is no list or too long: [(-1, key)] """
    if tab in (None, ''):
        return []
    if not isinstance(tab, list):
        return [(-1, 'bbs_err_swap_tab')]
    if len(tab) > SWAP_RULES_MAX:
        return [(-1, 'bbs_err_swap_many')]
    return [(i, key) for i, key in ((i, check_swap_rule(r)) for i, r in enumerate(tab)) if key]


def _match(pattern: str, value: str) -> bool:
    if not pattern:
        return True
    if pattern.endswith('*'):
        return value.startswith(pattern[:-1])
    return value == pattern


def _via_match(pattern: str, via: str) -> bool:
    """ the recipient BBS: the whole address, or (pattern without a dot) only its first part - '@MD2BBS' and
        '@MD2BBS.#SAA.DEU.EU' both match 'MD2BBS' """
    if _match(pattern, via):
        return True
    return '.' not in pattern and _match(pattern, via.split('.')[0])


def find_swap_rule(fields: dict, tab, transit: bool = False):
    """ -> (index, rule) of the first valid rule that matches, else (None, None). fields: message_type, sender,
        sender_bbs, receiver, recipient_bbs (as in the forward proposal and the stored mail) """
    if not isinstance(tab, list):
        return None, None
    typ = _norm(fields.get('message_type'))
    sender, sender_bbs = _norm(fields.get('sender')), _norm(fields.get('sender_bbs'))
    receiver, via = _norm(fields.get('receiver')), _norm(fields.get('recipient_bbs'))
    for index, rule in enumerate(tab[:SWAP_RULES_MAX]):
        if check_swap_rule(rule):
            continue
        if transit and not rule.get('transit', True):
            continue
        r_typ = _norm(rule.get('msg_typ'))
        if r_typ and r_typ != typ:
            continue
        r_from = _norm(rule.get('from_call'))
        if r_from and not (_match(r_from, sender) or _via_match(r_from, sender_bbs)):
            continue
        if not _match(_norm(rule.get('to_call')), receiver):
            continue
        if not _via_match(_norm(rule.get('via')), via):
            continue
        return index, rule
    return None, None


def apply_swap(fields: dict, tab, transit: bool = False):
    """ -> (new fields, index of the rule) or (fields unchanged, None). Only receiver and recipient_bbs change -
        never the BID, the sender or anything else. A mail already swapped (fields['swapped']) is not swapped
        again; a result equal to the original is no swap """
    if not isinstance(fields, dict) or fields.get('swapped'):
        return fields, None
    index, rule = find_swap_rule(fields, tab, transit)
    if rule is None:
        return fields, None
    new = dict(fields)
    new_to, new_via = _norm(rule.get('new_to')), _norm(rule.get('new_via'))
    if new_to:
        new['receiver'] = new_to
    if new_via:
        new['recipient_bbs'] = new_via
    if (_norm(new.get('receiver')), _norm(new.get('recipient_bbs'))) == (
            _norm(fields.get('receiver')), _norm(fields.get('recipient_bbs'))):
        return fields, None
    new['swapped'] = True
    return new, index
