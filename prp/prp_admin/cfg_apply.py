# prp/prp_admin/cfg_apply.py
"""
PRIO 17 P2: a config change by remote admin must really reach the running program - live, or the
answer says honestly that it needs a restart. Tk-free.

Before, SET_CONFIG only stored the section (POPT_CFG.set_CFG_by_key) and saved the file: no apply hook,
the normalising setters were skipped, and for mcast_cfg/mh_cfg the next autosave wrote the old runtime
copy back (the change was lost). Here, per top level key:
  write_section(): the same setter the local settings / config import use (cfg/cfg_transfer._write_section)
  apply_section(): the same hook the local settings call after saving -> APPLY_* + note
Table and reasons: DEV-PRP/berichte/P2_UEBERNAHME_TABELLE.md.
"""
import contextlib
import copy
import threading
from collections import OrderedDict

from cfg.logger_config import PRP_ADMIN_LOG
from cfg.schema import RUNTIME_SECTIONS

logger = PRP_ADMIN_LOG

APPLY_LIVE      = 'live'              # running program uses the new value now
APPLY_NEW_CONN  = 'new_connections'   # used by new connections, open ones keep theirs
APPLY_RESTART   = 'restart'           # stored, effective after a PoPT restart
APPLY_GUI       = 'gui_restart'       # stored, the GUI shows it after its restart

# Not writable remotely: state of the program and runtime data (written back by the program itself).
# RUNTIME_KEYS is the one table of import, PRP and web, cfg/schema RUNTIME_SECTIONS (CONFIG>PRP-12; since R83
# KOORDINATION no own list here: it lacked cfg_steps_done, popt_ver and txlock_cfg). STATE_KEYS: the ones of them
# that are program state, only for the refusal text.
STATE_KEYS   = frozenset({'first_setup', 'cfg_schema', 'cli_rights', 'cfg_steps_done', 'popt_ver'})
RUNTIME_KEYS = RUNTIME_SECTIONS
# Runtime sub keys inside config sections: always the local values (as in the config import)
RUNTIME_SUBKEYS = {
    'aprs_ais':      ('be_tracer_traced_packets', 'be_tracer_alarm_hist', 'aprs_msg_pool', 'aprs_msg_ack_c'),
    'gui_main_parm': ('gui_parm_connect_history', 'gui_parm_connect_favs'),     # PRIO 142
    'mh_cfg':        ('dx_alarm_hist', 'dx_alarm_perma_hist', 'last_alive'),
    'bbs_main':      ('pn_route_change_noted', 'pn_route_change_day'),   # bbs_forward.md 3.16 (R68): what the BBS told, its own state
}

# Live because the program reads them on every use (P2 table)
# (routing, stat_cfgs, security, web ... are not writable remotely: prpAdminMod_config)
_LIVE_KEYS = frozenset({'prp_cfg', 'digi_cfg', 'block_list', 'cli_alias', 'unit_cfg', '1wire_cfg'})


def refused_reason(top_key: str):
    if top_key in STATE_KEYS:
        return f"'{top_key}' is program state, not writable remotely"
    if top_key in RUNTIME_KEYS:
        return f"'{top_key}' is runtime data, not writable remotely"
    return None


# ---------------------------------------------------------------------------
# Paths and keys

def set_path(node, parts, value):
    """ Copy of node with value at parts (list of str). Lists/tuples by index (no silent replacing of
    the element as before), missing dict levels are created. KeyError/ValueError on a bad path. """
    if not parts:
        return value
    key, rest = parts[0], parts[1:]
    if isinstance(node, (list, tuple)):
        idx = int(key)                                   # ValueError: not an index
        if not -len(node) <= idx < len(node):
            raise KeyError(f"index {idx} out of range")
        items = list(node)
        items[idx] = set_path(items[idx], rest, value)
        return tuple(items) if isinstance(node, tuple) else items
    if node is None:
        node = {}
    if not isinstance(node, dict):
        raise KeyError(f"'{key}': not a section")
    k = key
    if k not in node and key.lstrip('-').isdigit():
        k = int(key)                                     # port ids, channels, f-text slots
    new = copy.copy(node)
    new[k] = set_path(node.get(k), rest, value)
    return new


def restore_int_keys(new, current):
    """ JSON knows only text keys: where the local section uses int keys (ports, groups, channels,
    f-texts, block list), turn digit keys of the remote value back into int """
    if isinstance(new, dict):
        cur = current if isinstance(current, dict) else {}
        use_int = any(isinstance(k, int) and not isinstance(k, bool) for k in cur)
        out = OrderedDict() if isinstance(new, OrderedDict) else {}
        for k, v in new.items():
            nk = int(k) if use_int and isinstance(k, str) and k.lstrip('-').isdigit() else k
            out[nk] = restore_int_keys(v, cur.get(nk))
        return out
    if isinstance(new, list) and isinstance(current, (list, tuple)):
        return [restore_int_keys(v, current[i] if i < len(current) else None) for i, v in enumerate(new)]
    return new


def keep_runtime_subkeys(top_key: str, new, current):
    if isinstance(new, dict) and isinstance(current, dict):
        for sub in RUNTIME_SUBKEYS.get(top_key, ()):
            if sub in current:
                new[sub] = copy.deepcopy(current[sub])
            else:
                new.pop(sub, None)
    return new


# ---------------------------------------------------------------------------
# Write and apply

def write_section(cfg, top_key: str, value):
    """ Stores a whole section through its own setter (normalising where the setter does). """
    if top_key == 'port_cfgs':
        for port_id, conf in value.items():
            cfg.set_port_CFG_fm_id(int(port_id), conf)
    elif top_key == 'block_list':
        # port ids are int (ax25Port/security look up by int); JSON brings text, an empty list gives no hint
        out = {}
        for port_id, calls in value.items():
            try:
                out[int(port_id)] = dict(calls)
            except (TypeError, ValueError):
                continue
        cfg.set_block_list(out)
    elif top_key == 'log_cfg':
        cfg.set_logging_cfg(value)           # applies file sizes too
    elif top_key == 'rx_echo_cfg':
        cfg.set_rx_echo_cfg(value)
    elif top_key == 'converse':
        cfg.set_converse_cfg(value)
    elif top_key == 'cli_alias':
        cfg.set_cli_alias_cfg(value)
    else:
        cfg.set_CFG_by_key(top_key, value)


def _service(core, name):
    if core is None:
        return None
    attr = getattr(core, name, None)
    if attr is None:
        return None
    try:
        return attr() if callable(attr) else attr
    except (AttributeError, TypeError):
        return None


def live_section(core, top_key: str, cfg):
    """ -> the section as the running program has it, for reading and as the base of a change.
    MULTICAST>PRP-1: the MCast server keeps its own copy (B9) and writes it back only on exit or when
    saved in the MCast tab. A change based on POPT_CFG's copy, followed by the hook (reinit_mcast_cfgs
    reloads from POPT_CFG), dropped every member, channel move and address set since then. """
    if top_key == 'mcast_cfg':
        server = _service(core, 'get_mcast_server')
        get = getattr(server, 'get_mcast_cfgs', None) if server is not None else None
        if callable(get):
            try:
                live = get()
            except Exception as e:      # never block the remote admin: fall back to the stored copy
                logger.warning(f"PRP-Admin: MCast server state not readable ({type(e).__name__}), "
                               f"using the stored config")
            else:
                if isinstance(live, dict):
                    return live
    return cfg.get_CFG_by_key(top_key)


def section_lock(core, top_key: str):
    """ -> context manager held over read -> change -> store -> apply hook of a remote SET.
    mcast_cfg: the MCast server's state lock (ax25Multicast.cfg_lock). Without it a member registering
    between live_section() and the reinit of the hook was lost (KOORDINATION R27, race). Everything else,
    and a server without the lock: no lock (contextlib.nullcontext). """
    if top_key == 'mcast_cfg':
        server = _service(core, 'get_mcast_server')
        get_lock = getattr(server, 'cfg_lock', None) if server is not None else None
        if callable(get_lock):
            try:
                lock = get_lock()
            except Exception as e:      # never block the remote admin
                logger.warning(f"PRP-Admin: MCast server lock not available ({type(e).__name__})")
            else:
                if hasattr(lock, '__enter__') and hasattr(lock, '__exit__'):
                    return lock
    return contextlib.nullcontext()


def _call_hook(name, fnc, in_thread=False):
    """ -> True if started/ran without error """
    if in_thread:
        threading.Thread(target=_call_hook, args=(name, fnc), name=f'PRP-Admin-Apply-{name}', daemon=True).start()
        return True
    try:
        fnc()
        return True
    except Exception as ex:          # a failing hook must not stop the port thread; it is reported
        logger.error(f"AdminConfig: apply '{name}' failed: {ex!r}", exc_info=True)
        return False


def _base_call(call) -> str:
    return str(call or '').strip().upper().split('-')[0]


def own_calls(cfg) -> set:
    """ base calls of this station: station configs, station calls of the ports, node call """
    calls = set()
    for getter, pick in (('get_stat_CFG_keys', lambda v: v), ('get_all_stationCalls', lambda v: v),
                         ('get_routing_cfg', lambda v: [(v or {}).get('node_call', '')])):
        try:
            calls.update(_base_call(c) for c in pick(getattr(cfg, getter)()) or ())
        except (AttributeError, TypeError):
            pass
    calls.discard('')
    return calls


def _block_own_calls(value, cfg) -> list:
    """ KOORDINATION>PRP-25: calls of ours that the new block list blocks (and the stored one does not) """
    if cfg is None or not isinstance(value, dict):
        return []
    own = own_calls(cfg)
    try:
        stored = cfg.get_block_list() or {}
    except AttributeError:
        stored = {}
    hit = []
    for port_id, calls in value.items():
        if not isinstance(calls, dict):
            continue
        old = stored.get(port_id, stored.get(str(port_id), {})) or {}
        try:
            old = {_base_call(c): s for c, s in old.items()}
        except AttributeError:
            old = {}
        for call, state in calls.items():
            base = _base_call(call)
            if base in own and state and old.get(base) != state:
                hit.append(base)
    return sorted(set(hit))


def check_section(core, top_key: str, value, cfg=None):
    """ -> None or error text, before anything is stored. Sections whose service checks the values
    itself are checked here, so an invalid remote value changes nothing. """
    if top_key == 'block_list':
        hit = _block_own_calls(value, cfg)
        if hit:
            return f"block_list: own station calls cannot be blocked remotely ({', '.join(hit)})"
    if top_key == 'pipe_cfgs':
        from core.pipe.paths import area_refusal
        reason = area_refusal(value)
        if reason:
            return f'pipe_cfgs: {reason}'
    from cfg.dir_rule import DIR_FIELDS, area_refusal as dir_refusal
    if top_key in DIR_FIELDS:           # R83: rx_dir / backup_dir never inside the PoPT folder or data/
        if cfg is None:
            from cfg.popt_config import POPT_CFG as cfg
        reason = dir_refusal(top_key, value, cfg.get_CFG_by_key(top_key))
        if reason:
            return f'{top_key}: {reason}'
    if top_key == 'mh_cfg':
        mh = _service(core, 'get_MH')
        if mh is not None and hasattr(mh, 'set_alarm_cfg'):
            # checks and takes over the alarm values at once (its own autosave keeps them from now on)
            if not mh.set_alarm_cfg(dict(value)):
                return 'mh_cfg: invalid alarm settings (distances/days >= 0, ports 0..9)'
    return None


def apply_section(core, top_key: str, cfg):
    """ Runs the apply hook of top_key with the stored config -> (APPLY_*, note) """
    if top_key in _LIVE_KEYS:
        return APPLY_LIVE, ''
    if top_key == 'pipe_cfgs':
        return APPLY_NEW_CONN, 'open connections keep their settings'
    if top_key == 'port_cfgs':
        # apply_port_cfg (DEV-Core) and the protection of the access port (P3) come together
        return APPLY_RESTART, 'port settings take effect after a restart of the port or of PoPT'
    if top_key == 'dualPort_cfg':
        return APPLY_RESTART, 'port groups take effect after a restart of PoPT'
    if top_key == 'gui_main_parm':
        return APPLY_GUI, 'texts, locator and QTH at once; GUI options after a restart of the GUI'
    if top_key == 'log_cfg':
        return APPLY_LIVE, 'log retention after a restart'

    hooks = {
        'beacon_tasks': ('beacon', lambda: core.reinit_beacon_task(), False, None),
        'aprs_ais':     ('aprs', lambda: _service(core, 'get_aprs_ais').reinit(), True, 'get_aprs_ais'),
        'aprs_digi':    ('aprs', lambda: _service(core, 'get_aprs_ais').reinit(), True, 'get_aprs_ais'),
        'aprs_igate':   ('aprs', lambda: _service(core, 'get_aprs_ais').reinit(), True, 'get_aprs_ais'),
        'bbs_main':     ('bbs', lambda: _service(core, 'get_bbs').set_pms_cfg(), False, 'get_bbs'),
        'converse':     ('converse', lambda: _service(core, 'get_loConverse').reload_cfg(), False, 'get_loConverse'),
        # gpio_cfg: local only (cfg/schema LOCAL_ONLY_SECTIONS, SECURITY-58 L3), no remote hook
        'mcast_cfg':    ('mcast', lambda: _service(core, 'get_mcast_server').reinit_mcast_cfgs(), False,
                         'get_mcast_server'),
        'mh_cfg':       ('mh', lambda: None, False, 'get_MH'),     # taken over in check_section
        'rx_echo_cfg':  ('rx_echo', lambda: _apply_rx_echo(core, cfg), False, 'port_manager'),
    }
    hook = hooks.get(top_key)
    if hook is None:
        return APPLY_RESTART, 'no live apply known for this section'
    name, fnc, in_thread, needs = hook
    if core is None or (needs and _service(core, needs) is None) or \
            (top_key == 'beacon_tasks' and not hasattr(core, 'reinit_beacon_task')):
        return APPLY_RESTART, f'{name} not running here, takes effect at the next start'
    if not _call_hook(name, fnc, in_thread):
        return APPLY_RESTART, f'{name}: apply failed (see log), takes effect at the next start'
    if top_key == 'bbs_main':
        return APPLY_LIVE, 'the BBS takes it over as soon as no forward connection is running'
    return APPLY_LIVE, ''


def _apply_rx_echo(core, cfg):
    from cfg.rx_echo_cfg import apply_links
    pm = _service(core, 'port_manager')
    apply_links(pm.rx_echo, cfg.get_rx_echo_links())
