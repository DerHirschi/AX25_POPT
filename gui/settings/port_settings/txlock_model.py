"""
R83 N2 (P182 A): the dialog "TX lock ..." of the Dire Wolf port settings - Tk-free model (B-0049).

The core's answer of ext.txlock ({'rules', 'ports', 'active', 'state'}) becomes the form; the form becomes the rules
for ext.txlock_set. The limits are those of cfg/txlock_cfg (one source, the core's tx_lock takes them too).
Errors are (string key, args).

    form = form_of(answer)          {'rules': [rule form], 'ports': [(id, label)], 'active', 'state'}
    rule form                       {'on', 'ports': [ids], 'events', 'direction', 'first', 'hold_ms', 'max_ms'}
                                    hold_ms / max_ms as text (entry fields); first: the port with right of way
    errors(form)                    [] or [(key, args)]
    rules_of_form(form)             the rules ext.txlock_set takes (one_way: first is ports[0])
"""
import cfg.txlock_cfg as tl          # the limits (pure, IMPORT_PURE): the core checks the rules again

EVENTS = tl.EVENTS                  # 'tx', 'rx', 'both'
DIRECTIONS = tl.DIRECTIONS          # 'mutual', 'one_way'
EVENT_KEYS = {'tx': 'dw_tl_ev_tx', 'rx': 'dw_tl_ev_rx', 'both': 'dw_tl_ev_both'}
DIRECTION_KEYS = {'mutual': 'dw_tl_dir_mutual', 'one_way': 'dw_tl_dir_one_way'}
RULES_MAX = tl.RULES_MAX
PORTS_MIN, PORTS_MAX = 2, tl.PORTS_PER_RULE_MAX
HOLD_RANGE = (0, tl.HOLD_MS_MAX)
MAX_RANGE = tl.MAX_MS_RANGE


def port_label(port: dict) -> str:
    name = str(port.get('name', '') or '').strip()
    return f"{port.get('id')} {name}".strip()


def new_rule_form(port_ids=()) -> dict:
    ports = list(port_ids)[:PORTS_MIN]
    return {'on': True, 'ports': ports, 'events': 'tx', 'direction': 'mutual', 'first': ports[0] if ports else None,
            'hold_ms': str(tl.HOLD_MS), 'max_ms': str(tl.MAX_MS)}


def rule_form(rule: dict) -> dict:
    ports = [p for p in (rule.get('ports') or []) if isinstance(p, int) and not isinstance(p, bool)]
    return {'on': bool(rule.get('on', True)), 'ports': ports,
            'events': rule.get('events') if rule.get('events') in EVENTS else 'tx',
            'direction': rule.get('direction') if rule.get('direction') in DIRECTIONS else 'mutual',
            'first': ports[0] if ports else None,
            'hold_ms': str(rule.get('hold_ms', tl.HOLD_MS)), 'max_ms': str(rule.get('max_ms', tl.MAX_MS))}


def form_of(answer) -> dict:
    answer = answer if isinstance(answer, dict) else {}
    ports = [p for p in (answer.get('ports') or []) if isinstance(p, dict) and isinstance(p.get('id'), int)]
    return {'rules': [rule_form(r) for r in (answer.get('rules') or []) if isinstance(r, dict)][:RULES_MAX],
            'ports': [(p['id'], port_label(p)) for p in ports],
            'active': bool(answer.get('active')), 'state': dict(answer.get('state') or {})}


def _int_in(text, lo, hi):
    try:
        value = int(str(text).strip())
    except (TypeError, ValueError):
        return None
    return value if lo <= value <= hi else None


def errors(form: dict) -> list:
    out = []
    rules = form.get('rules') or []
    if len(rules) > RULES_MAX:
        out.append(('dw_tl_max_rules', (RULES_MAX,)))
    for n, rule in enumerate(rules[:RULES_MAX], 1):
        if not PORTS_MIN <= len(rule.get('ports') or []) <= PORTS_MAX:
            out.append(('dw_tl_err_ports', (n,)))
        if _int_in(rule.get('hold_ms'), *HOLD_RANGE) is None:
            out.append(('dw_tl_err_num', (n, rule.get('hold_ms'), f'{HOLD_RANGE[0]}–{HOLD_RANGE[1]}')))
        if _int_in(rule.get('max_ms'), *MAX_RANGE) is None:
            out.append(('dw_tl_err_num', (n, rule.get('max_ms'), f'{MAX_RANGE[0]}–{MAX_RANGE[1]}')))
    return out


def rules_of_form(form: dict) -> list:
    """ the rules for ext.txlock_set (errors(form) empty first); one_way: the port with right of way first """
    out = []
    for rule in (form.get('rules') or [])[:RULES_MAX]:
        ports = list(rule.get('ports') or [])
        if rule.get('direction') == 'one_way' and rule.get('first') in ports:
            ports.remove(rule['first'])
            ports.insert(0, rule['first'])
        out.append({'ports': ports, 'events': rule.get('events', 'tx'), 'direction': rule.get('direction', 'mutual'),
                    'hold_ms': _int_in(rule.get('hold_ms'), *HOLD_RANGE),
                    'max_ms': _int_in(rule.get('max_ms'), *MAX_RANGE), 'on': bool(rule.get('on', True))})
    return out


def summary(get, rule: dict, n: int) -> str:
    """ one line of the rule list: '1 ● 1 ↔ 2 · the other transmitting'; off: '1 ○ 1 ↔ 2 · rule off';
        one_way: '1 → 2, 3' """
    ports = list(rule.get('ports') or [])
    if rule.get('direction') == 'one_way' and rule.get('first') in ports:
        rest = [p for p in ports if p != rule['first']]
        way = f"{rule['first']} → {', '.join(map(str, rest))}"
    else:
        way = ' ↔ '.join(map(str, ports)) or '–'
    if not rule.get('on', True):
        return f"{n} ○ {way} · {get('dw_tl_off')}"        # off: as text too, not only the sign (GUI-2 rule)
    return f"{n} ● {way} · {get(EVENT_KEYS.get(rule.get('events'), 'dw_tl_ev_tx'))}"


def state_text(get, form: dict) -> tuple:
    """ (tag, text) of the lock as the core says it: 'off' or 'up' with the number of rules switched on """
    on = sum(1 for r in form.get('rules') or [] if r.get('on', True))
    if not form.get('active') or not on:
        return 'off', get('dw_tl_state_off')
    return 'up', get('dw_tl_state_on').format(on)


def port_state_text(get, form: dict, port: int) -> str:
    """ 'locked by port 2' / 'free' of one port (the core's tx_lock state), '' while the lock is off """
    st = (form.get('state') or {}).get(port) or (form.get('state') or {}).get(str(port))
    if not form.get('active') or not isinstance(st, dict) or not st.get('rules'):
        return ''
    by = [b[0] for b in st.get('by') or [] if isinstance(b, (list, tuple)) and b]
    return get('dw_tl_locked').format(', '.join(map(str, by))) if st.get('locked') and by else get('dw_tl_free')


def locked_text(get, form: dict) -> str:
    """ 'locked now: 1, 3' - the ports the core holds back at this moment (one short line), '' when none is """
    if not form.get('active'):
        return ''
    ids = [pid for pid, _label in form.get('ports') or []
           if port_state_text(get, form, pid) and port_state_text(get, form, pid) != get('dw_tl_free')]
    return get('dw_tl_locked_now').format(', '.join(map(str, ids))) if ids else ''
