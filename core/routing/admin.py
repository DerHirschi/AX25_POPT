# Contains parts adapted from TheNetNode-CB (licence ALAS, NORD><LINK); see THIRD_PARTY.md.
"""
Configuration changes from the node CLI (TNN sysop commands LINKS +/-,
PARMS, L4PARMS, ROUTES <call> QUAL=/CONSTATUS=) and the PoPT extension
command ROUTING.

Persistent changes go into the routing config (POPT_CFG 'routing'), are
saved to disk and applied by the routing worker thread (engine
reload_config(), like the GUI does). Runtime-only changes (THENET link
quality) are posted to the worker thread. Nothing here touches the routing
tables of the worker thread directly.
"""
from __future__ import annotations
import copy
import threading

from ax25.ax25_netrom.codec import norm_call
from core.routing.config import LINK_TYPES, ROUTE_QUALITY_RANGE, normalize_link, norm_alias
from core.routing.constants import PARAM_LIMITS, INP
from core.routing.config_saver import ConfigSaver
from cfg.logger_config import logger

# TNN PARMS numbers (TNN manual (P)ARMS) of the parameters PoPT implements.
PARMS_TAB = (
    (2, 'L3-MaxTime', 'l3_max_time'),
    (10, 'TestSSID', 'test_ssid'),
    (12, 'AutoIPR', 'autoipr'),
    (13, 'Timeout', 'timeout'),
    (17, 'Min-Quality', 'min_quality'),
    (18, 'L3-MaxLT', 'l3_max_lt'),
    (19, 'Infocast', 'infocast'),
    (20, 'Broadcast', 'broadcast'),
    (21, 'Lifetime', 'lifetime'),
    (22, 'T-Window', 't_window'),
    (23, 'L4-Bsytim', 'l4_bsytim'),
    (24, 'L4-Retrans', 'l4_retrans'),
    (25, 'L4-Acktim', 'l4_acktim'),
)
# THENETMOD L4PARMS, numbers as TNN shows them (L4PAR on the console).
L4PARMS_TAB = (
    (1, 'Min-Quality', 'min_quality'),
    (4, 'Broadcast', 'broadcast'),
    (5, 'L4-Busytim', 'l4_bsytim'),
    (6, 'L4-Timeout', 'l4_timeout'),
)


class AdminError(Exception):
    pass


class AdminValidationError(AdminError):
    """apply_config(): the draft has errors (list of config_check.Problem)."""
    def __init__(self, problems):
        super().__init__('invalid configuration')
        self.problems = list(problems)


def find_param(table, token: str):
    """getparnum(): number or (abbreviated) parameter name -> table row."""
    token = str(token or '').strip()
    if not token:
        return None
    if token.isdigit():
        num = int(token)
        for row in table:
            if row[0] == num:
                return row
        return None
    token = token.upper()
    for row in table:
        if row[1].upper().startswith(token):
            return row
    return None


class RoutingAdmin:
    def __init__(self, engine):
        self.e = engine
        self._lock = threading.Lock()       # serialises read-modify-write of the routing config
        self.saver = ConfigSaver()          # file write for changes made in the routing worker

    RELOAD_WAIT = 2.0                       # s: CLI/GUI wait until the worker has the new config

    # ---- config helpers ------------------------------------------------
    @staticmethod
    def _cfg():
        from cfg.popt_config import POPT_CFG
        return POPT_CFG

    @staticmethod
    def check_new_errors(before: dict, after: dict, own_calls=None):
        """CLI changes: the same checks as the GUI (config_check.validate). Only errors the
        change introduces are refused, existing ones do not block other changes."""
        from core.routing.config_check import validate, ERROR
        from fnc.str_fnc import get_strTab
        old = {(p.where, p.key) for p in validate(before, own_calls=own_calls) if p.level == ERROR}
        new = [p for p in validate(after, own_calls=own_calls) if p.level == ERROR and (p.where, p.key) not in old]
        if new:
            # CLI answers are English (TNN style): column 1 of the string table
            raise AdminError('; '.join(f'{p.where}: {p.text(lambda k: get_strTab(k, 1, warning=False))}'
                                       for p in new))

    def _own_calls(self):
        """All own calls for validate(); None (only the node call is checked) if the config is not there."""
        try:
            from core.routing.config import get_own_calls
            return get_own_calls(self._cfg())
        except Exception:
            return None     # config not readable: validate() still checks the node call

    def _save(self, popt_cfg):
        """Write the main config. In the routing worker (CLI over NET/ROM) the write goes to the
        saver thread, so the worker does not stand still; elsewhere it is written at once and
        an error is reported to the caller."""
        if threading.current_thread() is getattr(self.e, '_thread', None):
            self.saver.request(popt_cfg)
            return
        try:
            popt_cfg.save_MAIN_CFG_to_file()
        except Exception as ex:
            raise AdminError(f'config not saved: {ex}')

    def _change(self, fnc):
        """Read config, let `fnc` modify it, check, save + reload. Returns fnc's result."""
        with self._lock:
            popt_cfg = self._cfg()
            routing = popt_cfg.get_routing_cfg()
            before = copy.deepcopy(routing)
            result = fnc(routing)
            self.check_new_errors(before, routing, own_calls=self._own_calls())
            popt_cfg.set_routing_cfg(routing)
            self._save(popt_cfg)
            _note_stability_writer(self.e, routing)      # once saved (CORE-60)
        self.e.reload_config(wait=self.RELOAD_WAIT)
        return result

    # ---- whole draft (GUI) ------------------------------------------------------
    def apply_config(self, draft: dict, base: dict | None = None, ports=None, node_stations=None) -> dict:
        """GUI 'save and apply': validate the draft, store it (one save, one reload).
        The GUI input wins: changes made meanwhile (CLI) are overwritten; they are
        returned in 'overwritten' (paths that differ between `base`, the config the
        GUI started from, and the stored config) so the GUI can show them.
        Raises AdminValidationError when the draft has errors."""
        from core.routing.config import normalize_routing_cfg
        from core.routing.config_check import validate, has_errors, diff_configs, merge_configs
        problems = validate(draft, ports=ports, node_stations=node_stations,
                            virtual_ports=getattr(self.e, 'virtual_ports', None), own_calls=self._own_calls())
        if has_errors(problems):
            raise AdminValidationError(problems)
        new = normalize_routing_cfg(draft)
        new.pop('migrated_from', None)
        with self._lock:
            popt_cfg = self._cfg()
            stored = popt_cfg.get_routing_cfg()
            overwritten = []
            if base is not None:
                # only what the editor changed replaces the stored config (check / debug
                # settings of other tabs and CLI changes elsewhere stay)
                base = normalize_routing_cfg(base)
                base.pop('migrated_from', None)
                stored_n = normalize_routing_cfg(stored)
                stored_n.pop('migrated_from', None)
                new = normalize_routing_cfg(merge_configs(base, new, stored_n))
                new.pop('migrated_from', None)
                changed = set(diff_configs(stored_n, new))
                overwritten = [p for p in diff_configs(base, stored_n) if p in changed]
            new['cli_rights'] = stored.get('cli_rights', new.get('cli_rights', 0))
            popt_cfg.set_routing_cfg(new)
            self._save(popt_cfg)
            _note_stability_writer(self.e, new)      # once saved (CORE-60)
            result = popt_cfg.get_routing_cfg()
        self.e.reload_config(wait=self.RELOAD_WAIT)
        return dict(cfg=result, warnings=problems, overwritten=overwritten)

    # ---- facade helpers (core/routing/routing_ui_port.py, NETROM-121) -------------------------
    def station_calls(self) -> list:
        """The calls of the PoPT stations (the window's choice of the own call), [] without a config."""
        try:
            return sorted(str(call) for call in dict(self._cfg().get_stat_CFGs() or {}))
        except Exception:   # noqa: BLE001 - no station config yet (start, tests): no choice
            return []

    def l4_own_calls(self) -> dict:
        """PRIO 165: the calls an operator may open an L4 circuit from (user call of the circuit; the origin node
        stays this node): the station configs, the station calls of the ports, the node call and the BBS sysop
        call; only valid AX.25 calls. {'calls': sorted list, 'node': node call or '', 'sysop': sysop call or ''}.
        The same list is the check of routing.l4_connect (a call not in it is refused). A part that cannot be read
        adds nothing."""
        from ax25.ax25_netrom.codec import is_valid_call
        cfg = self._cfg()
        found = set(self.station_calls())
        try:
            found.update(str(call) for call in (cfg.get_all_stationCalls() or []))
        except Exception:   # noqa: BLE001 - no port config yet (start, tests): the other calls still count
            pass
        node = norm_call(getattr(self.e, 'node_call', '') or '')
        sysop = ''
        try:
            from cfg.notify_cfg import sysop_of
            sysop = norm_call(sysop_of(cfg.get_BBS_cfg()))
        except Exception:   # noqa: BLE001 - no BBS config: no sysop call to offer
            sysop = ''
        found.update((node, sysop))
        calls = sorted({norm_call(call) for call in found if is_valid_call(norm_call(call))})
        return {'calls': calls, 'node': node if node in calls else '', 'sysop': sysop if sysop in calls else ''}

    def port_choices(self) -> dict:
        """{port_id: (name, type)} of the ports that can carry routing (virtual ports left out)."""
        from core.routing.port_model import routing_ports, running_ports
        popt = getattr(self.e, 'popt', None)
        return routing_ports(self._cfg().get_port_CFGs(), running_ports(popt) if popt is not None else None)

    def apply_config_checked(self, draft: dict, base: dict | None = None) -> dict:
        """apply_config with the ports and node stations of this PoPT (the window no longer reads them)."""
        from core.routing.config import get_node_stations
        return self.apply_config(draft, base, set(self.port_choices()), get_node_stations(self._cfg()))

    def audit_set(self, values: dict) -> dict:
        """Route audit thresholds (NETROM-92, config 'route_audit_cfg'): stored with the hidden suggestions kept,
        written to the file; the caller hands them to a running audit engine."""
        from core.route_audit.engine import CFG_LOCK
        with self._lock, CFG_LOCK:
            popt_cfg = self._cfg()
            value = _audit_merge(popt_cfg, values)
            self._save(popt_cfg)
        return dict(value)

    # ---- routing on/off ------------------------------------------------
    def share_allow(self, text: str, allow: bool) -> str:
        """NETROM-107 (KOORDINATION 23.12.): allow several nodes behind an AXIP address (bridge) or take it back.
        Returns the normalized 'ip:port'."""
        from core.routing.config import AXIP_SHARE_ALLOW_MAX, norm_share_addr
        addr = norm_share_addr(text)
        if not addr:
            raise AdminError('Syntax: <ip:port>, e.g. 192.0.2.1:10093')

        def fnc(routing):
            share = routing.setdefault('axip_share', {})
            entries = [a for a in (norm_share_addr(x) for x in share.get('allow', []) or []) if a]
            if allow and addr not in entries:
                if len(entries) >= AXIP_SHARE_ALLOW_MAX:
                    raise AdminError(f'At most {AXIP_SHARE_ALLOW_MAX} addresses.')
                entries.append(addr)
            elif not allow and addr in entries:
                entries.remove(addr)
            share['allow'] = entries
        self._change(fnc)
        return addr

    def flap_damp_set(self, **values) -> dict:
        """NETROM-110: routing['flap_damp'] (on, flaps, window, factor, factor_max, step); saved and applied."""
        from core.routing.config import FLAP_DAMP_LIMITS, FLAP_DAMP_SWITCHES, normalize_flap_damp_cfg

        def fnc(routing):
            damp = normalize_flap_damp_cfg(routing.get('flap_damp', {}))
            for key, value in values.items():
                if key in FLAP_DAMP_LIMITS or key in FLAP_DAMP_SWITCHES:
                    damp[key] = value
            routing['flap_damp'] = normalize_flap_damp_cfg(damp)
            return dict(routing['flap_damp'])
        return self._change(fnc)

    def set_enabled(self, enabled: bool):
        def fnc(routing):
            routing['enabled'] = bool(enabled)
        self._change(fnc)

    # ---- LINKS +/- -----------------------------------------------------
    def link_add(self, typ: str, port_id: int, alias: str, call: str, digis: list, info: str = '') -> str:
        """TNN register_neigb(): new link or update of the existing one (same call + port)."""
        typ = str(typ).upper()
        if typ not in LINK_TYPES:
            raise AdminError('Invalid link type.')
        if self.e.popt is not None and not self._port_exists(port_id):
            raise AdminError('Invalid Port!')
        entry = normalize_link(dict(call=call, alias=alias, typ=typ, port_id=port_id, digis=digis, info=info))
        if entry is None:
            raise AdminError('Invalid callsign.')

        def fnc(routing):
            for link in routing.setdefault('links', []):
                if link.get('call') == entry['call'] and int(link.get('port_id', 0)) == entry['port_id']:
                    for key in ('alias', 'typ', 'digis'):
                        link[key] = entry[key]
                    if info:
                        link['info'] = entry['info']
                    return 'Link is updated.'
            routing['links'].append(entry)
            return 'Link is registered.'
        return self._change(fnc)

    def link_delete(self, port_id: int, call: str) -> bool:
        """TNN unregister_neigb()."""
        call = norm_call(call)

        def fnc(routing):
            links = routing.get('links', [])
            keep = [lk for lk in links if not (lk.get('call') == call and int(lk.get('port_id', 0)) == int(port_id))]
            routing['links'] = keep
            return len(keep) != len(links)
        return self._change(fnc)

    def link_set(self, call: str, port_id: int | None = None, **values) -> int:
        """PoPT extension: enable/disable a link, set constatus. Returns number of changed links."""
        call = norm_call(call)
        allowed = {'enabled', 'constatus'}

        def fnc(routing):
            count = 0
            for link in routing.get('links', []):
                if link.get('call') != call or (port_id is not None and int(link.get('port_id', 0)) != int(port_id)):
                    continue
                for key, value in values.items():
                    if key in allowed:
                        link[key] = bool(value)
                count += 1
            return count
        return self._change(fnc)

    def link_put(self, link: dict, orig: tuple | None = None) -> str:
        """GUI link dialog: store one complete link; `orig` (call, port_id) is replaced
        when the dialog changed call or port of an existing link."""
        entry = normalize_link(link)
        if entry is None:
            raise AdminError('Invalid callsign.')
        if entry['typ'] not in LINK_TYPES:
            raise AdminError('Invalid link type.')
        if self.e.popt is not None and not self._port_exists(entry['port_id']):
            raise AdminError('Invalid Port!')

        def fnc(routing):
            links = routing.setdefault('links', [])
            drop = {(entry['call'], entry['port_id'])}
            if orig:
                drop.add((norm_call(orig[0]), int(orig[1])))
            existed = any((lk.get('call'), int(lk.get('port_id', 0))) in drop for lk in links)
            links[:] = [lk for lk in links if (lk.get('call'), int(lk.get('port_id', 0))) not in drop]
            links.append(entry)
            return 'Link is updated.' if existed else 'Link is registered.'
        return self._change(fnc)

    def link_update(self, call: str, port_id: int, **values) -> bool:
        """Change single fields of one link (GUI context actions). Unknown keys are ignored,
        the result is normalised like every stored link."""
        call = norm_call(call)
        allowed = {'alias', 'typ', 'digis', 'hidden', 'enabled', 'axip_ip', 'axip_port', 'info', 'constatus',
                   'no_export_via', 'no_transit_with', 'export_self_only',
                   'transit_self_only', 'rx_gate', 'rx_timeout_min', 'bcast_nodes'}

        def fnc(routing):
            for index, link in enumerate(routing.get('links', [])):
                if link.get('call') == call and int(link.get('port_id', 0)) == int(port_id):
                    merged = dict(link, **{k: v for k, v in values.items() if k in allowed})
                    entry = normalize_link(merged)
                    if entry is None:
                        raise AdminError('Invalid callsign.')
                    routing['links'][index] = entry
                    return True
            return False
        return self._change(fnc)

    def _port_exists(self, port_id: int) -> bool:
        # no port list yet (start, simulation): nothing to check against, the link is kept
        ports = getattr(getattr(self.e.popt, 'port_manager', None), 'ax25_ports', None)
        if ports is None:
            return True
        try:
            port = ports.get(int(port_id))
            # virtual ports (Telnet) have no radio: no routing links there
            return port is not None and not getattr(port, 'is_virtual_port', False)
        except Exception as ex:
            # AP-10 B5: a failing lookup must not let a link onto an unknown port (fail closed)
            logger.warning(f'Routing admin: port {port_id!r} lookup failed, link refused: {ex!r}')
            return False

    # ---- parameters ----------------------------------------------------
    def set_param(self, key: str, value: int) -> int:
        low, high = PARAM_LIMITS.get(key, (0, 1 << 30))
        value = int(value)
        if not low <= value <= high:
            return int(self.e.params.get(key, 0))     # TNN ccp_par(): out of range -> unchanged

        def fnc(routing):
            routing.setdefault('params', {})[key] = value
        self._change(fnc)
        return value

    def set_alias(self, alias: str) -> str:
        alias = norm_alias(alias)

        def fnc(routing):
            routing['alias'] = alias
        self._change(fnc)
        return alias

    # ---- ROUTES <call> QUAL= / CONSTATUS= (RoutesL4Para) -----------------
    def peer_l4para(self, call: str, port_id: int, quality: int | None = None, constatus: int | None = None):
        """ROUTES <call> QUAL=/CONSTATUS=: applied at once and stored in the config (TNN keeps
        both in its start file, 'R <call> QUAL=n CONSTATUS=n')."""
        if constatus in (0, 1):
            self.link_set(call, port_id, constatus=bool(constatus))
        if quality is not None:
            low, high = ROUTE_QUALITY_RANGE
            if low <= int(quality) <= high:
                key = norm_call(call)

                def fnc(routing):
                    routing.setdefault('route_quality', {})[key] = int(quality)
                self._change(fnc)
            self.e.post('peer_quality', norm_call(call), int(port_id), int(quality))

    # ---- IP (TNN IPADDR, IPROUTE, ARP, KERNELIF) ---------------------------
    @staticmethod
    def _ip_cfg(routing) -> dict:
        from core.routing.ip.ip_config import getNew_ip_cfg
        return routing.setdefault('ip', getNew_ip_cfg())

    def _change_ip(self, fnc):
        """Like _change(), but only the IP part is applied – at once and in this thread
        (no engine reload: the CLI of an L4 circuit runs in the routing worker itself)."""
        with self._lock:
            popt_cfg = self._cfg()
            routing = popt_cfg.get_routing_cfg()
            before = copy.deepcopy(routing)
            result = fnc(routing)
            self.check_new_errors(before, routing, own_calls=self._own_calls())
            popt_cfg.set_routing_cfg(routing)
            self._save(popt_cfg)
            _note_stability_writer(self.e, routing)      # once saved (CORE-60)
            routing = popt_cfg.get_routing_cfg()
        engine = self.e

        def apply():
            if engine.ip.load_config(routing) and engine.enabled:
                # ccpipa(): tell the INP neighbours about our new IP
                for peer in engine.db.peers:
                    if peer.is_up and peer.typ == INP:
                        engine.l3.send_inp_nodebeacon(peer)
        engine.run_locked(apply, 'admin ip')
        return result

    # ---- route check (Phase 7) ----------------------------------------------------
    def _change_check(self, fnc):
        """Like _change_ip(): only routing['check'] is applied, at once and in this thread."""
        from core.routing.config import normalize_check_cfg
        with self._lock:
            popt_cfg = self._cfg()
            routing = popt_cfg.get_routing_cfg()
            before = copy.deepcopy(routing)
            check = normalize_check_cfg(routing.get('check', {}))
            result = fnc(check)
            routing['check'] = check
            self.check_new_errors(before, routing, own_calls=self._own_calls())
            routing['check'] = normalize_check_cfg(check)
            popt_cfg.set_routing_cfg(routing)
            self._save(popt_cfg)
            _note_stability_writer(self.e, routing)      # once saved (CORE-60)
            check = popt_cfg.get_routing_cfg().get('check', {})
        self.e.run_locked(lambda: self.e.check.configure(check), 'admin check')
        return result

    def check_set(self, **values) -> dict:
        """Switches / limits of the route check (keys of config CHECK_LIMITS/CHECK_SWITCHES, links)."""
        from core.routing.config import CHECK_LIMITS, CHECK_SWITCHES

        def fnc(check):
            for key, value in values.items():
                if key in CHECK_LIMITS or key in CHECK_SWITCHES or key == 'links':
                    check[key] = value
            return dict(check)
        return self._change_check(fnc)

    def check_links(self, calls, add: bool) -> list:
        """check.links (R78 audit A8, CLI ROUTING CHECK LINKS +/-): calls added or taken out in one
        read-modify-write; an empty list means all links. Returns the new list."""
        calls = {norm_call(c) for c in calls or ()} - {''}

        def fnc(check):
            links = set(check.get('links') or ())
            check['links'] = sorted(links | calls if add else links - calls)
            return list(check['links'])
        return self._change_check(fnc)

    # ---- autorouting (core/routing/auto_route.py, TNN L4AUTO) -----------------------
    def auto_set(self, ports: dict | None = None, **values) -> dict:
        """routing['auto']: ports {port_id: mode 0..4} (merged, 0 removes), max_km, unknown,
        max_links, idle_min, lock_export, lock_transit, ctext_hold {port_id: s} (merged, None removes: the
        port decides). Saved and applied at once (config reload: auto links are re-checked)."""
        from core.routing.config import normalize_auto_cfg, AUTO_LIMITS, AUTO_SWITCHES
        for port_id, mode in (ports or {}).items():
            if int(mode) and int(port_id) in getattr(self.e, 'virtual_ports', ()):
                raise AdminError(f'Port {int(port_id)}: virtual port (Telnet), no autorouting')

        def fnc(routing):
            auto = normalize_auto_cfg(routing.get('auto', {}))
            for port_id, mode in (ports or {}).items():
                auto['ports'][int(port_id)] = int(mode)
            for key, value in values.items():
                if key in AUTO_LIMITS or key in AUTO_SWITCHES:
                    auto[key] = value
                elif key == 'ctext_hold' and isinstance(value, dict):
                    for port_id, secs in value.items():
                        if secs is None:
                            auto['ctext_hold'].pop(int(port_id), None)
                        else:
                            auto['ctext_hold'][int(port_id)] = int(secs)
            routing['auto'] = normalize_auto_cfg(auto)
            return dict(routing['auto'])
        return self._change(fnc)

    def auto_enable(self, on: bool, by: str = '') -> bool:
        """Global AutoRoute switch (routing['auto']['enabled'], GUI-103 / CLI ROUTING AUTO ON|OFF).
        Saved; the running engine reads the new state at once, the worker applies it with the next
        config load (auto links removed / refused links decided again). Does not wait for the worker
        (the GUI calls it from the Tk thread). Returns True when the setting changed."""
        from core.routing.config import normalize_auto_cfg
        on = bool(on)
        with self._lock:
            popt_cfg = self._cfg()
            routing = popt_cfg.get_routing_cfg()
            auto = normalize_auto_cfg(routing.get('auto', {}))
            changed = auto['enabled'] != on
            if changed:
                auto['enabled'] = on
                routing['auto'] = auto
                popt_cfg.set_routing_cfg(routing)
                self._save(popt_cfg)
                _note_stability_writer(self.e, routing)      # once saved (CORE-60)
        auto_route = getattr(self.e, 'auto', None)
        if isinstance(getattr(auto_route, 'cfg', None), dict):
            auto_route.cfg = dict(auto_route.cfg, enabled=on)     # one reference swap: any thread reads it
        if changed:
            logger.info(f"Routing: autoroute globally {'on' if on else 'off'}{' by ' + by if by else ''}")
            self.e.reload_config()
        return changed

    # ---- debug log (core/routing/debug_log.py) -----------------------------------
    def debug_set(self, **values) -> dict:
        """routing['debug']: categories (list), frames, frame_calls, anonymize, log_mb, log_files.
        Saved and applied at once (no engine reload, no lock: the debug log has its own)."""
        from core.routing.debug_log import LOG, normalize_debug_cfg
        with self._lock:
            popt_cfg = self._cfg()
            routing = popt_cfg.get_routing_cfg()
            debug = normalize_debug_cfg(routing.get('debug', {}))
            for key, value in values.items():
                if key in debug:
                    debug[key] = value
            routing['debug'] = normalize_debug_cfg(debug)
            popt_cfg.set_routing_cfg(routing)
            self._save(popt_cfg)
            _note_stability_writer(self.e, routing)      # once saved (CORE-60)
            debug = popt_cfg.get_routing_cfg().get('debug', {})
        LOG.configure(debug)
        LOG.get_logger('cfg').info(f'debug settings: {LOG.status()}')
        return dict(debug)

    def check_block(self, dest: str, nbr: str, blocked: bool) -> bool:
        """Manual lock of the way dest via nbr (acts until it is released). False: no change."""
        dest, nbr = norm_call(dest), norm_call(nbr)
        if not dest or not nbr or dest == nbr:
            raise AdminError('Syntax: <destination> <neighbour>')

        def fnc(check):
            pairs = {tuple(p) for p in check.get('blocked', [])}
            before = len(pairs)
            if blocked:
                pairs.add((dest, nbr))
            else:
                pairs.discard((dest, nbr))
            check['blocked'] = [list(p) for p in sorted(pairs)]
            return len(pairs) != before
        return self._change_check(fnc)

    def set_my_ip(self, address: str, bits: int):
        """ccpipa(): own IP and subnet bits ('' / 0.0.0.0 = none)."""
        def fnc(routing):
            ip_cfg = self._ip_cfg(routing)
            ip_cfg['my_ip'] = '' if address in ('', '0.0.0.0') else address
            ip_cfg['my_bits'] = int(bits) if ip_cfg['my_ip'] else 0
        self._change_ip(fnc)

    def ip_route_add(self, dest: str, bits: int, iface, gateway: str = '', metric: int = 0,
                     dynamic: bool = False):
        """IPR <dest>/<bits> + [D] [port|K|NETROM] [gateway] [metric] (dest is already masked)."""
        def fnc(routing):
            routes = self._ip_cfg(routing).setdefault('routes', [])
            routes[:] = [r for r in routes if not (r.get('dest') == dest and int(r.get('bits', 32)) == int(bits))]
            routes.append(dict(dest=dest, bits=int(bits), iface=iface, gateway=gateway, metric=int(metric),
                               dynamic=bool(dynamic)))
        self._change_ip(fnc)

    def ip_route_drop(self, dest: str, bits: int):
        """IPR <dest>/<bits> - : rt_drop(..., FALSE) removes automatic entries too."""
        from core.routing.ip.ip_codec import ip2int

        def fnc(routing):
            routes = self._ip_cfg(routing).setdefault('routes', [])
            routes[:] = [r for r in routes if not (r.get('dest') == dest and int(r.get('bits', 32)) == int(bits))]
        self._change_ip(fnc)
        self.e.run_locked(lambda: self.e.ip.routes.drop(ip2int(dest), int(bits), automatic=False),
                          'admin ip route')

    def arp_add(self, address: str, iface, call: str, digis: list, mode: int = 0, publish: bool = False):
        def fnc(routing):
            entries = self._ip_cfg(routing).setdefault('arp', [])
            entries[:] = [a for a in entries if not (a.get('ip') == address and str(a.get('iface')) == str(iface))]
            entries.append(dict(ip=address, iface=iface, call=norm_call(call), digis=list(digis)[:2],
                                mode=int(mode), publish=bool(publish)))
        self._change_ip(fnc)

    def arp_drop(self, address: str, iface):
        """ARP <ip> - [port]: arp_drop(..., FALSE) removes learned/automatic entries too."""
        from core.routing.ip.ip_codec import ip2int

        def fnc(routing):
            entries = self._ip_cfg(routing).setdefault('arp', [])
            entries[:] = [a for a in entries if not (a.get('ip') == address and str(a.get('iface')) == str(iface))]
        self._change_ip(fnc)
        self.e.run_locked(lambda: self.e.ip.arp.drop(ip2int(address), iface, automatic=False), 'admin arp')

    def kernel_set(self, enabled: bool | None = None, address: str | None = None, bits: int | None = None,
                   dev: str | None = None):
        def fnc(routing):
            kernel = self._ip_cfg(routing).setdefault('kernel', {})
            if enabled is not None:
                kernel['enabled'] = bool(enabled)
            if address is not None:
                kernel['ip'] = address
            if bits is not None:
                kernel['bits'] = int(bits)
            if dev:
                kernel['dev'] = dev
        self._change_ip(fnc)

    def ip_set_server(self, name: str, on: bool | None = None, port: int | None = None, ax25: bool | None = None):
        """ PRIO 105: a server on the NET/ROM IP (ip_config.SERVER_NAMES, telnet.<port id>); never web.gui / web.sys.
        ax25 (FILETRANSFER>CORE-5, F5): also over IP over AX.25 """
        from core.routing.ip.ip_config import server_name_ok
        if not server_name_ok(name):
            raise AdminError(f'unknown server {name}')
        if port is not None and not 0 <= int(port) <= 65535:
            raise AdminError('port: 0..65535')

        def fnc(routing):
            servers = self._ip_cfg(routing).setdefault('servers', {})
            entry = dict(servers.get(name) or {'on': False, 'port': 0})
            if on is not None:
                entry['on'] = bool(on)
            if port is not None:
                entry['port'] = int(port)
            if ax25 is not None:
                entry['ax25'] = bool(ax25)
            servers[name] = entry
        self._change_ip(fnc)

    def ip_set_allowed_nets(self, nets: list):
        """ PRIO 105: senders a server on the NET/ROM IP takes ('a.b.c.d/bits'); empty = my_ip/my_bits """
        from core.routing.ip.ip_config import ALLOWED_NETS_MAX, norm_net
        clean = []
        for text in nets or []:
            net = norm_net(text)
            if not net:
                raise AdminError(f'not a net: {text}')
            if net not in clean:
                clean.append(net)
        if len(clean) > ALLOWED_NETS_MAX:
            raise AdminError(f'at most {ALLOWED_NETS_MAX} nets')

        def fnc(routing):
            self._ip_cfg(routing)['allowed_nets'] = clean
        self._change_ip(fnc)

    def ip_set_port_mode(self, port_id: int, ip: bool | None = None, arp: bool | None = None):
        """TNN IPpar[].ipMode: IP / ARP on an AX.25 port (default on)."""
        def fnc(routing):
            ports = self._ip_cfg(routing).setdefault('ports', {})
            mode = dict(ports.get(int(port_id), ports.get(str(port_id), {'ip': True, 'arp': True})))
            if ip is not None:
                mode['ip'] = bool(ip)
            if arp is not None:
                mode['arp'] = bool(arp)
            ports.pop(str(port_id), None)
            ports[int(port_id)] = mode
        self._change_ip(fnc)

    def ip_set_no_ip_links(self, calls: list):
        def fnc(routing):
            self._ip_cfg(routing)['no_ip_links'] = sorted({norm_call(c) for c in calls if norm_call(c)})
        self._change_ip(fnc)

    def ip_set_limits(self, **limits):
        from core.routing.ip.ip_config import LIMITS_RANGE
        for key, value in limits.items():
            if key not in LIMITS_RANGE:
                raise AdminError(f'unknown limit {key}')
            low, high = LIMITS_RANGE[key]
            if not low <= int(value) <= high:
                raise AdminError(f'{key}: {low}..{high}')

        def fnc(routing):
            self._ip_cfg(routing).setdefault('limits', {}).update({k: int(v) for k, v in limits.items()})
        self._change_ip(fnc)


def _audit_merge(popt_cfg, values: dict) -> dict:
    """ route_audit_cfg with values put in, the hidden suggestions kept; set in popt_cfg (not written) """
    from cfg.route_audit_cfg import CFG_KEY, normalize_route_audit_cfg
    current = popt_cfg.get_CFG_by_key(CFG_KEY)
    current = dict(current) if isinstance(current, dict) else {}
    value = normalize_route_audit_cfg(dict(current, **values))
    popt_cfg.set_CFG_by_key(CFG_KEY, value)
    return value


def audit_store(values: dict) -> dict:
    """ route audit thresholds without a routing engine (no RoutingAdmin): merged and written at once """
    from cfg.popt_config import POPT_CFG
    from core.route_audit.engine import CFG_LOCK
    with CFG_LOCK:
        value = _audit_merge(POPT_CFG, values)
        try:
            POPT_CFG.save_MAIN_CFG_to_file()
        except Exception as ex:
            raise AdminError(f'config not saved: {ex}')
    return dict(value)


def _note_stability_writer(engine, routing: dict):
    """ PRIO 96 9.4: who writes routing.stability (UI command user, 'console' for a CLI command, else 'system':
    internal or automatic), for its audit entry """
    from core.ui_port.actor import current
    stab = getattr(engine, 'stability', None)
    if stab is not None and hasattr(stab, 'change_by'):
        stab.change_by(current() or 'system', (routing or {}).get('stability', {}))
