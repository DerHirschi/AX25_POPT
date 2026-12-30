""" PRIO 185 SWAP S3: the model of the dialog 'SWAP rules ...' (pure, Tk-free). The rules of swap_tab as rows,
a form <-> rule, the check of bbs/bbs_swap (one checker), add / set / delete / move on a copy of the list. The
dialog writes the list into the config of the settings window only on OK and only if it changed (K1); the window
saves it over bbs.cfg_apply (bbs_cfg_check, audit bbs_swap.audit). """
import bbs.bbs_swap as sw

COLUMNS = ('nr', 'typ', 'from', 'to', 'via', 'new_to', 'new_via', 'transit')
FIELDS = ('msg_typ', 'from_call', 'to_call', 'via', 'new_to', 'new_via', 'transit')
TEXT_FIELDS = ('from_call', 'to_call', 'via', 'new_to', 'new_via')
FIELD_MAX = 40


def rules_of(cfg) -> list:
    """ a copy of the rules (dicts with every field) of the config; an odd entry is kept as it is (shown, and the
        check names it) """
    tab = (cfg or {}).get('swap_tab', []) if isinstance(cfg, dict) else []
    if not isinstance(tab, list):
        return []
    ret = []
    for rule in tab:
        if isinstance(rule, dict):
            new = sw.getNew_BBS_SWAP_cfg()
            new.update(rule)
            ret.append(new)
        else:
            ret.append(rule)
    return ret


def row(index: int, rule, both: str, yes: str, no: str) -> tuple:
    """ the values of one list row (both: the text for 'P and B', yes / no: the transit column) """
    if not isinstance(rule, dict):
        return (str(index + 1), '?', '', '', '', '', '', '')
    typ = str(rule.get('msg_typ') or '').upper() or both
    return (str(index + 1), typ, rule.get('from_call', ''), rule.get('to_call', ''), rule.get('via', ''),
            rule.get('new_to', ''), rule.get('new_via', ''), yes if rule.get('transit', True) else no)


def form_of(rule) -> dict:
    rule = rule if isinstance(rule, dict) else {}
    form = {key: str(rule.get(key, '') or '') for key in TEXT_FIELDS}
    form['msg_typ'] = str(rule.get('msg_typ', '') or '').upper()
    form['transit'] = bool(rule.get('transit', True))
    return form


def rule_of(form: dict) -> dict:
    """ the form -> a rule (upper case, outer spaces cut; a control sign stays, so that the check refuses it) """
    rule = sw.getNew_BBS_SWAP_cfg()
    for key in TEXT_FIELDS:
        rule[key] = str(form.get(key, '') or '').strip(' ').upper()[:FIELD_MAX + 1]
    typ = str(form.get('msg_typ', '') or '').strip().upper()
    rule['msg_typ'] = typ if typ in sw.SWAP_TYPES else typ[:2]
    rule['transit'] = bool(form.get('transit', True))
    return rule


def check(rule) -> str:
    """ '' or the text key of the first fault (bbs_err_swap_*) """
    for key in TEXT_FIELDS:
        if len(str((rule or {}).get(key, '') or '')) > FIELD_MAX:
            return 'bbs_err_swap_long'
    return sw.check_swap_rule(rule)


def add(rules: list, rule: dict) -> tuple:
    """ -> (rules, error key, index of the new rule) """
    err = check(rule)
    if err:
        return rules, err, None
    if len(rules) >= sw.SWAP_RULES_MAX:
        return rules, 'bbs_err_swap_many', None
    if rule in rules:
        return rules, '', rules.index(rule)
    return rules + [rule], '', len(rules)


def put(rules: list, index, rule: dict) -> tuple:
    """ -> (rules, error key): rule replaces the one at index """
    if not isinstance(index, int) or not 0 <= index < len(rules):
        return rules, 'bbs_err_swap_none'
    err = check(rule)
    if err:
        return rules, err
    new = list(rules)
    new[index] = rule
    return new, ''


def delete(rules: list, index) -> list:
    if not isinstance(index, int) or not 0 <= index < len(rules):
        return rules
    return rules[:index] + rules[index + 1:]


def move(rules: list, index, step: int) -> tuple:
    """ -> (rules, new index): the order counts (the first matching rule wins) """
    if not isinstance(index, int) or not 0 <= index < len(rules):
        return rules, index
    to = index + step
    if not 0 <= to < len(rules):
        return rules, index
    new = list(rules)
    new[index], new[to] = new[to], new[index]
    return new, to


def changed(cfg, rules: list) -> bool:
    return rules_of(cfg) != rules


def write(cfg: dict, rules: list) -> bool:
    """ K1: writes swap_tab only if the list changed; True if written """
    if not isinstance(cfg, dict) or not changed(cfg, rules):
        return False
    cfg['swap_tab'] = [dict(r) for r in rules if isinstance(r, dict)]
    return True
