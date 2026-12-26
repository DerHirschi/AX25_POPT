"""
N131 M4 (DEV-Plan-Wizard/berichte/SKIZZE_GUI_MODULE.md 4): what keeps running in the core while its GUI module is
hidden - for the sign ⧉ of the alarm bar (DEV-GUI) and the window 'Modules …'. Tk-free and pure: it only reads
what the GUI shows already (the alarm bar's icons and the planner table sched.plan); the core gets nothing new and
nothing is switched. Bell, popups and sounds always stay on (their icons are 'term', never hidden).

activity(icon_states, plan_entries, cfg) -> [(module, text_key, args)] in MODULES order, only hidden modules.
  icon_states   {icon id: (on, alarm)} of the alarm bar (icon_states_of(status_frame))
  plan_entries  the 'entries' of sched.plan (or None: unknown, nothing said)
  cfg           gui_cfg_modules
Text keys: cfg/string_tab_modules.py (11 languages).
"""
from gui import gui_modules as gm

# alarm bar icon -> (text when on, text when its alarm blinks); '' = nothing to say for that state
ICON_ACTIVITY = {
    'new_mail':      ('', 'act_new_mail'),
    'bbs_fwd':       ('act_bbs_fwd', 'act_bbs_fwd'),
    'new_aprs_mail': ('', 'act_aprs_mail'),
    'tracer':        ('act_tracer', 'act_tracer'),
    'rx_echo':       ('act_rx_echo', 'act_rx_echo'),
    'router':        ('act_router', 'act_router'),
    'security':      ('act_security', 'act_security'),
    'remote_lock':   ('act_remote_lock', 'act_remote_lock'),
    'web':           ('act_web', 'act_web'),
}
# planner kinds that send (schedule/planner.py KIND_BEACON, KIND_APRS, KIND_FWD, KIND_MAIL; kept equal by a test)
SENDING_KINDS = frozenset({'BEACON', 'APRS-BEACON', 'FWD', 'MAIL'})
PLAN_MODULE = 'auto'
PLAN_KEY = 'act_plan_tx'


def icon_states_of(status_frame, names=None) -> dict:
    """ {icon: (on, alarm)} from the alarm bar's StatusFrame (get_icon_state / get_icon_alarm_state); an icon it
    does not know is left out """
    out = {}
    for name in (names if names is not None else ICON_ACTIVITY):
        try:
            on = status_frame.get_icon_state(name)
            alarm = status_frame.get_icon_alarm_state(name)
        except Exception:           # a bar being rebuilt: nothing said for this icon
            continue
        if on is None and alarm is None:
            continue
        out[name] = (bool(on), bool(alarm))
    return out


def sending_jobs(plan_entries) -> int:
    """ enabled planner entries of a sending kind (suspended ones do not count) """
    n = 0
    for entry in plan_entries or ():
        if not isinstance(entry, dict) or entry.get('kind') not in SENDING_KINDS or not entry.get('enabled'):
            continue
        if entry.get('suspended_until'):
            continue
        n += 1
    return n


def activity(icon_states, plan_entries, cfg) -> list:
    """ [(module, text_key, args)]: what runs in the core for the hidden modules, in MODULES order """
    off = set(gm.MODULE_IDS) - set(gm.modules_on(cfg))
    if not off:
        return []
    found = []
    for icon, (on_key, alarm_key) in ICON_ACTIVITY.items():
        module = gm.module_of('alarm', icon)
        if module not in off:
            continue
        on, alarm = (icon_states or {}).get(icon, (False, False))
        key = alarm_key if alarm else (on_key if on else '')
        if key and (module, key, ()) not in found:
            found.append((module, key, ()))
    if PLAN_MODULE in off and plan_entries is not None:
        n = sending_jobs(plan_entries)
        if n:
            found.append((PLAN_MODULE, PLAN_KEY, (n,)))
    order = {mid: i for i, mid in enumerate(gm.MODULE_IDS)}
    return sorted(found, key=lambda item: order.get(item[0], 99))


def modules_active(items) -> list:
    """ the modules of activity()'s list, once each, in order (the number on the sign ⧉) """
    out = []
    for module, _key, _args in items:
        if module not in out:
            out.append(module)
    return out
