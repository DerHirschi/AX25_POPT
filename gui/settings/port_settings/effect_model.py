"""
KOORDINATION>GUI-249 (2): what saving the port settings did, one line per port - from the answer of port.apply_cfg
(PRIO 157, DEV-Core: 'effect' none | live | new_conn | restart and 'keys' {class: [keys]}). Replaces the old note
port_disco2 that came only when a restart disconnected stations.

- One message after the last port's answer, and only when a port did not take everything live (new_conn or
  restart): a plain "taken over" on every OK would be noise; those ports are named in the same message then.
- A port without 'effect' (an older core) is read from its result (reinit / reinit_needed = restart, live, none).
- Keys are shown as the config names (at most KEYS_MAX, then "…"): the sysop sees which change waits.
The same answer reaches the remote GUI (port.apply_cfg is a job with result), so the window shows it there too.
Tk-free (Python >= 3.8).
"""
NONE, LIVE, NEW_CONN, RESTART = 'none', 'live', 'new_conn', 'restart'
EFFECTS = (NONE, LIVE, NEW_CONN, RESTART)
KEYS_MAX = 4
RESULT_EFFECT = {'reinit': RESTART, 'reinit_needed': RESTART, 'live': LIVE, 'none': NONE}
TEXT_KEY = {LIVE: 'pset_eff_live', NEW_CONN: 'pset_eff_new_conn', RESTART: 'pset_eff_restart'}


def effect_of(answer) -> str:
    """ the effect of one port.apply_cfg answer ({result, connections, effect, keys}); '' when unknown """
    answer = answer if isinstance(answer, dict) else {}
    effect = answer.get('effect')
    if effect in EFFECTS:
        return effect
    return RESULT_EFFECT.get(answer.get('result'), '')


def keys_text(answer, effect: str) -> str:
    """ the changed keys of the effect's class, 'a, b, c, d …' """
    keys = (answer.get('keys') or {}).get(effect) if isinstance(answer, dict) else None
    keys = [str(k) for k in keys] if isinstance(keys, (list, tuple)) else []
    text = ', '.join(keys[:KEYS_MAX])
    return text + (' …' if len(keys) > KEYS_MAX else '')


def line(port_id: int, answer, tr) -> str:
    """ one port's line ('' when nothing changed or unknown); tr(key) -> text """
    effect = effect_of(answer)
    if effect not in TEXT_KEY:
        return ''
    text = tr(TEXT_KEY[effect]).format(port_id)
    keys = keys_text(answer, effect) if effect != LIVE else ''
    if keys:
        text += f' ({keys})'
    conns = answer.get('connections') if isinstance(answer, dict) else 0
    if effect == RESTART and answer.get('result') == 'reinit' and isinstance(conns, int) and conns > 0:
        text += ' ' + tr('pset_eff_disco').format(conns)
    return text


def worth_a_message(answers) -> bool:
    """ answers: [(port_id, answer)] - True when a port did not take everything live """
    return any(effect_of(a) in (NEW_CONN, RESTART) for _p, a in answers)


def message(answers, tr) -> str:
    """ the lines of every changed port, in the order of the answers; '' when no message is worth it """
    if not worth_a_message(answers):
        return ''
    return '\n'.join(filter(None, (line(p, a, tr) for p, a in answers)))
