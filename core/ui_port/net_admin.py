"""
S4 remote admin (SKIZZE_FERN_ADMIN_TRANSPORT §4/§5, N172/N173; SECURITY>CORE-70): what local_only means for a
network client - ONE table in the core.

    refusal(entry, origin, role, args=None, rec=None) -> ''    allowed, else the reason (the caller refuses)
    step_up_need(entry, args, rec) -> '' | 'switch' | 'always'   STEP_UP / STEP_UP_ALWAYS (secret_gate checks it)
    after_dispatch(entry, args, rec)                            notices of §3 (warn) for what a remote admin did

  * viewer and operator over the net: local_only stays shut (the allow-list of 406 is the local_only=False names).
  * admin over the net: local_only is open (N172 "alles steuern"), except
      CORE_ONLY      only at the core's computer (the window in this process)
      REMOTE_SYSTEM  programs, the computer, files of the core's computer: only while the local switch
                     gui.remote_system is on (default off; a read error counts as off)
      ARG_RULES      a rule per name on the checked arguments -> '' | CORE_ONLY_TEXT | REMOTE_SYSTEM_TEXT
  * any error while deciding counts as core_only (fail-closed, SKIZZE §4).
SAFE_REMOTE names local_only entries that look like a file or program command (the guard test,
tests/test_ui_port_net_admin_r69.py, SOLL A) but are none - with the reason.
Change these tables only with DEV-Security.

Tk-free, standard library only (Python >= 3.8).
"""
import collections
import copy
import logging
import threading
from types import SimpleNamespace

from cfg.gpio_fields import GPIO_LINE_FIELDS, GPIO_RELEASE_SWITCHES, gpio_released as _gpio_released
from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger

CORE_ONLY_TEXT = "only at the core's computer"
REMOTE_SYSTEM_TEXT = "needs the switch 'remote system' at the core's computer"
LOCAL_TEXT = 'only from the local user interface'

# whole names that never run for a network client, whatever the role (SKIZZE §4)
CORE_ONLY = frozenset({
    'notify.popup_take',                # takes the popups of the core's window (full addresses): theirs alone
    # PRIO 148: the FTP client's secrets and a file of any path of the core's computer
    'ft.ftp_key_set', 'ft.ftp_key_delete', 'ft.ftp_put_path', 'ft.ftp_peer_set',      # RECHTE>FILETRANSFER-3
})

# shell, computer, files and programs of the core's computer (SKIZZE §2.2 gui.remote_system, N173 F2)
REMOTE_SYSTEM = frozenset({
    'pipe.attach', 'pipe.detach', 'pipe.remove', 'pipe.save',      # the pipe tool starts programs
    'pipe.cfgs',            # holds the program command lines (SECURITY>CORE-160: free only with them '***')
    # R80 (prp.md D.11, PRP_GPIO.md, SECURITY>PRP-97 / KOORDINATION-782/788): the PRP console and remote GPIO
    # through the core while gui.remote_system is on; the step-up per op: _prp_step_up
    'prp.shell_check', 'prp.shell_set', 'prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove',
    'prp.shell_brake_lift', 'prp.shell_client', 'prp.shell_client_send', 'prp.gpio_client', 'prp.gpio_client_send',
    'prp.shell_end',                    # audit B17: ends the running console, reason 'local' (SECURITY>PRP-105)
    'ext.start', 'ext.stop', 'ext.restart', 'ext.release', 'ext.end_leftover',     # external programs
    'ext.dw_conf',                      # reads a direwolf.conf at a path of the core's computer
    'ext.timing_auto_undo',             # writes port timing keys that are remote=False (SECURITY>DIREWOLF-29)
    'ft.send',                          # files of the core's computer (ft.paths: SAFE_REMOTE, SECURITY-783)
    'prp.file_save',                    # writes a downloaded file on the core's computer
    'cfg.import', 'cfg.export',         # a path on the core's computer (the file as content: not built yet)
    'routing.debug_bundle',             # writes a ZIP into the log folder, gives its path
    'station.dump',                     # writes a file, its path in station_dump_done
    'prp.logs_fetch',                   # writes the fetched logs into a folder of the core's computer
    'pacsat.delete_received',           # deletes received files on the core's computer (KOORDINATION, B-0567)
    'pacsat.out_add',                   # copies any file of the core's computer into the out folder (B-0567)
    'gpio.init_pin',                    # a new pin: direction and start value drive hardware (SECURITY-540 SOLL 8)
    # SECURITY>CORE-173 (3): raw access to a device of the core's computer (CORE-72) - a port lent as a raw
    # terminal, its bytes to the TNC (may change the TNC's own settings); send asks nothing more while the
    # step-up window runs; the audit keeps port and length, never the bytes (commands.AUDIT_REDACT)
    'tncterm.attach', 'tncterm.send',
    # GCV-4 (KOORDINATION>CORE-270): opening / closing every port of the station; the release of --start-blocked
    # asks confirm=True besides (actions._port_unblock_all) and is audited as the console's
    'port.unblock_all', 'port.block_all',
})

# local_only entries the guard test would flag (argument path/file/cmd..., or dump/run/file... in the name) that
# touch no file or program of the core's computer - name: reason (SECURITY>CORE-70 SOLL A)
SAFE_REMOTE = {
    # R80 (prp.md D.11): the console settings and the pairs with a key - never a key (key fields masked)
    'prp.shell_state': 'reads the console settings and the running session (peer call, age, idle), never a key '
                       'or a line, starts nothing',
    # R80 (SECURITY>KOORDINATION-783, FILETRANSFER>CORE-10): for a remote admin without switch and step-up
    'ft.paths': 'reads four folder names, no file, no content',
    # R80 (KOORDINATION>CORE-208, SECURITY>CORE-160): the pipe window reads it; starting a pipe stays in
    # REMOTE_SYSTEM, and pipe.cfgs as well (command lines)
    'pipe.of': 'reads own call and port of a channel, starts nothing',
    # KOORDINATION>BBS-230 (P176): reads the last mail import; remote: no absolute folder ('folder' '', the fixed
    # relative folder), opens no file, starts no program
    'bbs.import_state': 'reads the state of the last mail import; remote without the folder of this computer',
    # PRIO 158 (SECURITY>BBS-98): the core checks the key against its own current suggestion, writes only the call
    # window keys of that one configured partner; no file, no program
    'bbs.reach_apply': 'takes the current call window suggestion of one forward partner over',
    'bbs.reach_decline': 'keeps the current call window suggestion of one forward partner quiet',
    # A7 (bbs_housekeeping.md 7, SECURITY>BBS-127/129): no argument; the archive ZIP only in the fixed archive
    # folder of the BBS, no path from the client, no program; deleting for real asks the step-up (STEP_UP_IF)
    'bbs.hk_run_now': 'one housekeeping run of the BBS; no path or program from the client; real deletes: step-up',
    # PRIO 148 (SECURITY>FILETRANSFER-35): the FTP client window
    'ft.ftp_cwd': 'path is a folder on the FTP peer, never one of this computer; Session.cwd refuses CR, LF, NUL '
                  'and more than 500 characters',
    'ft.ftp_send_files': 'only names and sizes in the FT send folder (F11): no content, no other folder, no links '
                         'and dot files, at most 500',
    'security.own_call_known': 'path is an AX.25 digipeater path, no file',
    'security.own_call_known_remove': 'path is an AX.25 digipeater path, no file',
    'station.debug': 'switches the debug log of one station on/off for minutes; writes into the normal log',
    'routing.debug_set': 'the routing debug level; writes into the normal log',
    'routing.debug_mark': 'a mark line in the routing log',
    'routing.debug_status': 'reads the debug state',
    'prp.admin_request': 'acts on the REMOTE station; its run/reboot/shutdown/file sub_ops: ARG_RULES',
    'aprs.msg_reply': 'path is the APRS digipeater path',
    'aprs.bln_tx_start': 'starts sending a bulletin over the air',
    'bbs.attach_files': 'the list of received 7plus files of the box: names below its folder, no path',
    'bbs.msg_all_read': 'folder is a mail folder of the box (in, out ...)',
    'bbs.msg_delete': 'folder is a mail folder of the box (in, out ...)',
    'bbs.fwd_start': 'starts a forward to a partner station',
    'bbs.fwdneg_start': 'starts a forward negotiation test with a partner station',
    # SECURITY>BBS-121: checks itself, opens nothing - only WP requests to a configured partner in the fixed limits
    'bbs.wp_ask_start': 'starts a WP ask run at a configured forward partner (requests by PN, fixed limits)',
    'security.run_checks': 'runs the setup check (reads the configuration)',
    'stats.audit_export_restart': 'restarts the configured audit export; its place is set locally only',
    'tncterm.tap_start': 'a read-only copy of a TNC port in memory',
    'ui.send': 'cmd is the AX.25 command bit',
    'chan.priv_login': 'login_cmd is the text sent over the link to the remote node',
    'dx.start': 'the DX mode on',
    'beacon.files': 'the names inside data/beacon only',
    'beacon.file_preview': 'the start of a file inside data/beacon only (file_preview confines the name)',
    'sys.serial_ports': 'device names only, no access; port.* sets a serial port up from afar anyway',
}

PRP_SYSTEM_SUB_OPS = frozenset({'RUN_COMMAND', 'REBOOT', 'SHUTDOWN', 'FILE_DOWNLOAD', 'FILE_CHUNK_REQ'})
PRP_CORE_ONLY_SUB_OPS = frozenset({'SHELL'})

# step-up (SKIZZE §5; with gui.step_up on, default off): passwords, roles, accounts, security lists, import,
# the openings of the rights, quitting PoPT and everything of REMOTE_SYSTEM
STEP_UP = frozenset({
    'bbs.hk_confirm',       # A7 (SECURITY>BBS-127): ends the dry run - the next runs delete for real
    'userdb.prp_password_set', 'userdb.sys_password_set', 'userdb.mail_pw_set', 'userdb.mail_pw_clear',
    'userdb.telnet_access_set', 'userdb.telnet_password_clear', 'userdb.sysweb_access_set',
    'userdb.sysweb_password_clear', 'userdb.mail_access_set',
    # R80 (SECURITY>KOORDINATION-781, KOORDINATION>CORE-209): the FTP code from afar - make only through the
    # reveal gate (secret_result), delete with its audit; ftp_code_state is free (no secret). make as the
    # passwords ('switch'), not 'always' (that is for F5: another account becomes admin)
    'userdb.ftp_code_make', 'userdb.ftp_code_delete',
    # rights.block_list_set / entry_set / telnet_access_set / cfg glb_rights: only an opening (rights_opening)
    'security.cfg_set', 'security.unban', 'security.port_allow_add', 'security.port_allow_remove',
    'security.port_allow_set', 'security.reset_history', 'security.call_unblock', 'security.login_unlock',
    'security.incoming_set',
    'prp.ui_key_set', 'prp.ui_key_remove', 'udbsync.key_new', 'udbsync.key_set', 'udbsync.key_clear',
    # sends the own address to every sync partner, cannot be taken back (SECURITY>KOORDINATION-727)
    'udbsync.axip_publish_set',
    'core.quit',
    # SECURITY>CORE-173 (setter inventory, CORE-172 MUSS 2): each call may open - no predicate decides it
    'mcast.add_member',                 # a fixed member address: an AXIP endpoint
    'mcast.fetch',                      # stores the running MCast state with the member addresses it holds
    'security.own_call_known',          # the own call / a path exempt from the own call guard
    'converse.console',                 # a free host command line can do all, unban too (audit: arguments '***')
    'ft.private_release',               # a quarantined upload downloadable for the target
    'udbsync.apply',                    # partner data into the User-DB: the sysop's decision
    'udbsync.partner_set',              # a new or enabled trusted sync partner
    # KOORDINATION>CORE-232 (the user's decision 29.12., Security's proposal): releasing an AXIP address lock by
    # hand lets a peer that held it, or a new one, take the AXIP address - each call, as the other 22
    'routing.axip_unlock',
}) | (REMOTE_SYSTEM - frozenset({'port.unblock_all', 'port.block_all'}))
# GCV-4 (KOORDINATION>CORE-270): the two port names of REMOTE_SYSTEM ask no step-up - the user's decision 29.12.
# (no new step-up rules): the switch, confirm=True for --start-blocked, warning and audit instead


# SECURITY>CORE-173 (2): a step-up 'switch' only when the call opens - name: predicate over the checked arguments
# (check_args filled the defaults). A predicate that raises: 'always' (step_up_need is fail-closed). The notice and
# the audit as for every network command.
def _converse_stored(key):
    from cfg.converse_cfg import normalize_converse_cfg
    return normalize_converse_cfg(_stored('converse') or {})[key]


def _guard_looser(args) -> bool:
    """ converse.guard_set: a rate higher or 0 (off), the window shorter, a stored filter gone or changed """
    from cfg.converse_cfg import GUARD_RANGES, normalize_guard
    old = _converse_stored('guard')
    rates, filters = args.get('rates'), args.get('filters')
    if rates is not None:
        new = normalize_guard(dict(old, **rates))
        for key in GUARD_RANGES:
            a, b = old[key], new[key]
            if key == 'rate_window':
                if b < a:
                    return True
            elif a != 0 and (b == 0 or b > a):
                return True
    if filters is not None:
        new = normalize_guard(dict(old, filters=filters))['filters']
        if any(f not in new for f in old['filters']):
            return True
    return False


def _roles_added(args) -> bool:
    """ converse.roles_set: an admin or a channel operator that is not stored yet """
    from cfg.converse_cfg import normalize_admins, normalize_chanops
    admins, chanops = args.get('admins'), args.get('chanops')
    if admins is not None and set(normalize_admins(admins)) - set(_converse_stored('admins')):
        return True
    if chanops is not None:
        old = [(c['call'], c['channel']) for c in _converse_stored('chanops')]
        if any((c['call'], c['channel']) not in old for c in normalize_chanops(chanops)):
            return True
    return False


def _rights_pred(name):
    """ RECHTE>CORE-14 (UserDB.rights_manager, fail-closed there): a core without the function asks each time """
    def pred(args) -> bool:
        from UserDB import rights_manager
        fnc = getattr(rights_manager, name, None)
        if fnc is None:
            return True
        if name == 'level_grants_more':
            return bool(fnc(args['old'], args['new']))
        return bool(fnc(args['level']))
    return pred


def _hk_deletes(_args) -> bool:
    """ A7 bbs.hk_run_now (CORE>BBS-28): the step-up when the run deletes for real - the housekeeping on and its
        dry run over, read from the stored bbs_main; fail closed: any failure asks it """
    try:
        from bbs.bbs_housekeeping import dry_run_over       # lazy: net_admin loads without the BBS
        return bool(dry_run_over((_stored('bbs_main') or {}).get('bbs_hk_cfg') or {}))
    except Exception:       # noqa: BLE001 - fail closed: step-up
        return True


STEP_UP_IF = {
    'bbs.hk_run_now': _hk_deletes,                                 # A7: a run that deletes for real
    'bbs.mailsrv_set_access': lambda a: a['on'] is True,           # a mail login
    'bbs.mailsrv_set_pw': lambda a: bool(a['password']),           # a mail password set
    'chan.priv_login': lambda a: bool(a['sys_pw']),                # the Priv (SYS) password of a station stored
    'converse.admin_needs_sys': lambda a: a['on'] is not True,     # admins without the sysop right
    'converse.ban_set': lambda a: a['on'] is not True,             # a ban lifted
    'converse.guard_set': _guard_looser,
    'converse.roles_set': _roles_added,
    'ft.answer_remember': lambda a: a['choice'] != 'never',        # 'always': onto rx_allow_calls
    'ft.remember_call': lambda a: a['allow'] is not False,         # onto rx_allow_calls
    'udbsync.get_enabled_set': lambda a: a['on'] is True,          # the UDB GET served
    # bbs.netx_set: no step-up (user 29.12., KOORDINATION>BBS-263/266) - a warning in the masks and one audit
    # line per sharing switch on every way instead (bbs/bbs_share_audit.py)
    'wizard.apply': lambda a: a['wizard'] in WIZARD_STEP_UP,       # access: passwords and telnet access
    'rights.level_rename': _rights_pred('level_grants_more'),      # the new level grants a right the old not
    'rights.level_clear': _rights_pred('level_clear_grants_more'),     # a fallback grants more
}

# F5 (N173 'B': another account becomes admin, a password for another admin account - GUI, SYS, PRP, mail, telnet)
# depends on the arguments, not on the name: _account_step_up asks rights_manager.f5_action and answers 'always'
# (RECHTE R71 #4). No command is F5 by its name alone, so this set stays empty on purpose; a name put here asks
# each time.
STEP_UP_ALWAYS = frozenset()

# a notice (warn) at the core's computer each time a remote admin runs it (SKIZZE §3, SECURITY>CORE-70 M4)
NOTICE_ALWAYS = {
    'core.quit': 'remote_quit',
    'core.restart': 'remote_restart',
    'security.cfg_set': 'remote_security_cfg',      # Security off, the protect list ... (one place, all of them)
}


def _remote_lock_rule(args, rec):
    """ the remote lock: on (lock oneself out) from the net, off only at the core """
    return '' if args.get('on') is True else CORE_ONLY_TEXT


def _prp_admin_rule(args, rec):
    sub_op = str(args.get('sub_op', ''))
    if sub_op in PRP_CORE_ONLY_SUB_OPS:
        return CORE_ONLY_TEXT               # PRIO 104 K-7: the console of another station, not from the net (yet)
    return REMOTE_SYSTEM_TEXT if sub_op in PRP_SYSTEM_SUB_OPS else ''


# ---------------------------------------------------------------------------------------------- accounts (DEV-Rechte)
# RECHTE>CORE-9: the GUI role of an account (also the remote GUI's login) and the ways that end "admin effective".
# The state after a command comes from UserDB.rights_manager (gui_admins, gui_admins_after, own_account_hit,
# f5_action, rights_opening;
# DEV-Rechte); a helper missing or failing: core_only for these names (fail-closed)
ACCOUNT_CMDS = frozenset({'userdb.sysweb_access_set', 'userdb.sysweb_password_clear', 'userdb.entry_set',
                          'userdb.entry_delete', 'rights.block_list_set'})
RIGHTS_AREAS = frozenset({'glb_rights', 'right_level_tab'})     # cfg.set: openings of the rights (step-up)


def _rm(helper: str):
    from UserDB import rights_manager
    fnc = getattr(rights_manager, helper, None)
    if not callable(fnc):
        raise LookupError(f'rights_manager.{helper} missing (DEV-Rechte)')
    return fnc


def _base(call) -> str:
    return str(call or '').split('-')[0].strip().upper()


def _account_rule(name):
    def rule(args, rec):
        """ RECHTE>CORE-9 A: no way that leaves no effective admin, and none on one's own account """
        own = _base(getattr(rec, 'account', ''))
        after = _rm('gui_admins_after')(name, args)
        before = _rm('gui_admins')()
        if before and not after:
            return CORE_ONLY_TEXT                       # (1) the last admin
        if _rm('own_account_hit')(name, args, own):
            return CORE_ONLY_TEXT                       # (2) one's own account: role, password, block, delete
        return ''
    return rule


CFG_WRITERS = ('cfg.set', 'cfg.set_many', 'cfg.patch')


def _cfg_items(name, args):
    """ (area, new value) of cfg.set / cfg.set_many / cfg.patch - the value as the core would write it: the redact
    marks '***' of cfg.set / cfg.set_many become the core's values (KOORDINATION>CORE-158: the rules compare the real
    old and new area, a form read redacted and sent back unchanged widens nothing); cfg.patch: its paths set into
    the stored area (a patch that cannot be applied: the stored area - the command refuses it with its reason) """
    if name == 'cfg.patch':
        area = args.get('area')
        stored = _stored(area)
        try:
            from core.ui_port.cfg_port import apply_patch
            return [(area, apply_patch(stored, args.get('changes')))]
        except ValueError:
            return [(area, stored)]
    if name == 'cfg.set':
        pairs = [(args.get('area'), args.get('value'))]
    else:
        pairs = [(item.get('area'), item.get('value')) for item in args.get('items') or () if isinstance(item, dict)]
    return [(area, _unmarked(area, value)) for area, value in pairs]


def _unmarked(area, value):
    """ value with its '***' marks as the core's values (cfg_port._keep_redacted); a mark without a place stays:
    the command refuses it (RedactedLeft) """
    from core.ui_port.cfg_port import RedactedLeft, _keep_redacted
    try:
        return _keep_redacted(value, _stored(area))
    except RedactedLeft:
        return value


# ------------------------------------------------------- facade setters: the cfg.set rules (SECURITY>RECHTE-41)
# A command that writes config areas itself (not cfg.set) names here what it would write: items(args) ->
# [(area, old value, new value)], computed the way the command does. Its areas then get the same checks as
# cfg.set - REMOTE_SYSTEM for a program/file field (FILE_AREAS), step-up and the notice for an endpoint, '***'
# unchanged. A new such command without an entry here bypasses gui.remote_system (S2: sched.set_options wrote
# planner_cfg.cmd_enabled from the net; the Testwache's guard test looks for the next one)
def _planner_items(args):
    from cfg.popt_config import POPT_CFG
    from cfg.planner_cfg import normalize_planner_cfg
    from schedule.plan_view import cfg_with_options
    stored = POPT_CFG.get_planner_cfg() or {}
    options = args['options']
    if not isinstance(options, dict):
        raise TypeError('options: a dict')
    # the old value as the command sees it (a missing key: its default) - a default is no change of the client
    return [('planner_cfg', normalize_planner_cfg(stored), cfg_with_options(stored, options))]


def _mailsrv_items(args):
    """ bbs.mailsrv_apply (DEV-BBS, R71): what apply_form writes; switching off counts as no change there """
    from bbs.mail_server.cfg_apply import mailsrv_items
    return mailsrv_items(args)


def _bbs_cfg_items(args):
    """ bbs.cfg_apply (DEV-BBS, R72): bbs_main as the command writes it - a partner's axip_add, sf_pw_type """
    from bbs.bbs_ui_port_settings import cfg_items
    return cfg_items(args)


def _aprs_items(args):
    """ aprs.settings_save (SECURITY>KOORDINATION-461 S1): aprs_ais gets the changed keys over the stored ones,
    aprs_digi / aprs_igate / aprs_srv are replaced as a whole - the endpoints (aprs_srv on/bind/port/allow/public,
    aprs_ais ais_host) and the secrets then get the notice and the step-up of cfg.set """
    ais = args['ais']
    areas = args.get('areas') or {}
    if not isinstance(ais, dict) or not isinstance(areas, dict):
        raise TypeError('ais, areas: dicts')
    old_ais = _stored('aprs_ais') or {}
    items = [('aprs_ais', old_ais, dict(old_ais, **ais))]
    return items + [(area, _stored(area), value) for area, value in sorted(areas.items())]


def _routing_apply_items(args):
    """ routing.config_apply (SECURITY>CORE-172 MUSS 1, PRP>CORE-17): the routing area as
    core/routing/admin.apply_config stores it - the draft normalized, with a base the three-way merge over the
    STORED area (never the client's base as 'old'), cli_rights kept from the stored area. Then routing_widened,
    the step-up, the notice and the audit of cfg.patch apply. A read error raises: refusal() is fail-closed """
    from core.routing.config import normalize_routing_cfg
    from core.routing.config_check import merge_configs
    draft, base = args['draft'], args.get('base')
    if not isinstance(draft, dict) or not (base is None or isinstance(base, dict)):
        raise TypeError('draft, base: dicts')
    stored = _stored('routing')
    if not isinstance(stored, dict):
        raise TypeError('routing: no stored area')
    new = normalize_routing_cfg(draft)
    new.pop('migrated_from', None)
    if base is not None:
        base_n, stored_n = normalize_routing_cfg(base), normalize_routing_cfg(stored)
        base_n.pop('migrated_from', None)
        stored_n.pop('migrated_from', None)
        new = normalize_routing_cfg(merge_configs(base_n, new, stored_n))
        new.pop('migrated_from', None)
    new['cli_rights'] = stored.get('cli_rights', new.get('cli_rights', 0))
    return [('routing', stored, new)]


class _DryCfg:
    """ the main config for a dry run of a routing setter: the routing area a copy of the stored one, its new value
    kept instead of stored; reads go to POPT_CFG, any other setter or a save refuses (AttributeError) """
    def __init__(self, stored):
        self._stored = copy.deepcopy(stored)
        self.new = None

    def get_routing_cfg(self):
        return copy.deepcopy(self.new if self.new is not None else self._stored)

    def set_routing_cfg(self, value):
        self.new = copy.deepcopy(value)

    @staticmethod
    def save_MAIN_CFG_to_file():
        return None

    def __getattr__(self, name):
        if name.startswith(('set_', 'save', 'del', 'write')):
            raise AttributeError(f'dry run: {name} not allowed')
        from cfg.popt_config import POPT_CFG
        return getattr(POPT_CFG, name)


class _DryEngine:
    """ the routing engine of a dry run: no ports (no port check), no worker, nothing posted or reloaded """
    popt = None
    stability = None
    virtual_ports = ()
    _thread = None

    def __init__(self, admin):
        self.admin = admin

    def post(self, *args, **kwargs):
        return None

    def run_locked(self, fnc, what=''):
        return None

    def reload_config(self, wait=None):
        return None


def _dry_admin(stored):
    from core.routing.admin import RoutingAdmin

    class DryAdmin(RoutingAdmin):
        def _cfg(self):
            return cfg

        def debug_set(self, **values):          # RoutingAdmin.debug_set without LOG.configure (the real log)
            from core.routing.debug_log import normalize_debug_cfg
            routing = cfg.get_routing_cfg()
            debug = normalize_debug_cfg(routing.get('debug', {}))
            debug.update({k: v for k, v in values.items() if k in debug})
            routing['debug'] = normalize_debug_cfg(debug)
            cfg.set_routing_cfg(routing)
            return dict(routing['debug'])

    cfg = _DryCfg(stored)
    admin = DryAdmin.__new__(DryAdmin)
    admin._lock = threading.Lock()
    admin.e = _DryEngine(admin)
    return admin, cfg


def _routing_setter_items(name):
    """ SECURITY>CORE-172 MUSS 2 (KOORDINATION>CORE-225): a routing setter of the facade (routing_ui_port) run dry -
    its own argument checks and core/routing/admin.RoutingAdmin on a copy of the stored routing area - gives the
    area it would store; routing_widened, the step-up, the notice and the audit of cfg.patch then apply. Arguments
    the command refuses: the stored area (it refuses itself, with its reason); any other error raises (refusal()
    is fail-closed) """
    def items(args):
        from core.routing.admin import AdminError
        from core.ui_port.commands import COMMANDS
        from core.ui_port.jobs import JobFailed
        stored = _stored('routing')
        if not isinstance(stored, dict):
            raise TypeError('routing: no stored area')
        admin, cfg = _dry_admin(stored)
        core = SimpleNamespace(get_routing_engine=lambda: admin.e)
        try:
            COMMANDS[name].fnc(core, **dict(args))
        except (ValueError, JobFailed, AdminError):
            return [('routing', stored, stored)]
        return [('routing', stored, cfg.new if cfg.new is not None else stored)]
    return items


# the routing setters that store the routing area (routing_ui_port); routing.audit_set writes route_audit_cfg,
# routing.axip_unlock / disconnect / circuit_disc only the running state (tests/test_net_admin_setters_r80)
ROUTING_SETTERS = ('routing.link_set', 'routing.link_put', 'routing.link_delete', 'routing.check_set',
                   'routing.check_block', 'routing.debug_set', 'routing.flap_damp_set', 'routing.peer_l4para')


FACADE_ITEMS = {
    'routing.config_apply': _routing_apply_items,
    'sched.set_options': _planner_items,
    'bbs.mailsrv_apply': _mailsrv_items,
    'bbs.cfg_apply': _bbs_cfg_items,
    'aprs.settings_save': _aprs_items,
}
FACADE_ITEMS.update({name: _routing_setter_items(name) for name in ROUTING_SETTERS})


# wizard.apply (SECURITY>CORE-173 (4), MUSS): a wizard run from the net goes through the area rules of cfg.set.
# The wizard's own apply runs (core/wizard/wizard_ui_port.dry_run_areas) on a copy of the config without its live
# parts, backup and text files: each wizard takes its offline path that only writes the config; the areas it
# changed are the items. access writes the User-DB itself (passwords, telnet access): no dry run, a step-up each
# time (STEP_UP_IF). Any other wizard: refused (fail-closed). The same list as wizard_ui_port.DRY_WIZARDS (a test).
WIZARD_DRY = frozenset(('aprs', 'beacon', 'bbs', 'fwd', 'converse', 'port', 'netrom', 'node', 'tnn'))
WIZARD_STEP_UP = frozenset(('access',))


def _wizard_items(args):
    wizard, state = args['wizard'], args['state']
    if not isinstance(state, dict):
        raise TypeError('state: a dict')
    if wizard in WIZARD_STEP_UP:
        return []
    if wizard not in WIZARD_DRY:
        raise TypeError(f'wizard {wizard!r}: no area rule from the net')
    # SECURITY>USERDB-22: the one import of core.wizard outside the GUI - its dry run, never access_wizard
    from core.wizard.wizard_ui_port import dry_run_areas
    return [(area, _stored(area), value) for area, value in sorted(dry_run_areas(wizard, state).items())]


FACADE_ITEMS['wizard.apply'] = _wizard_items


# ------------------------------------------------ setter inventory (SECURITY>CORE-172 MUSS 2, KOORDINATION>CORE-225)
# Every command with role admin and local_only - open to a network admin (N172) - that no rule above names
# (CORE_ONLY, REMOTE_SYSTEM, STEP_UP, STEP_UP_IF, STEP_UP_ALWAYS, ARG_RULES with FACADE_ITEMS / CFG_WRITERS; not
# SAFE_REMOTE: it only says 'no file, no program') stands in exactly one of these three, with its reason
# (tests/test_ui_port_net_admin_setter_inventory_r80, Testwache).
# Every network command gets its audit line in commands._audit_net (name, arguments redacted). doc: see
# doc/specs/fern_gui_setter_inventar.md
NOT_A_SETTER = {    # writes no config area: running state, a reload of the stored config, a file of its own data
    'aprs.wx_delete_all': 'deletes the stored WX packets (APRS data, no setting)',
    'aprs.wx_delete_call': 'deletes the stored WX packets of one call',
    'bbs.action': 'forward block / unblock of a partner in memory (the stored partner unchanged)',
    'bbs.fwd_q_delete': 'deletes forward queue entries (BBS data)',
    'bbs.fwd_q_reoffer': 'offers given-up forward queue entries again (BBS data, R83 user finding)',
    'bbs.fwd_queue_load': 'reads the forward queue',
    'bbs.fwd_start': 'starts an outgoing forward connect to a stored partner',
    'bbs.fwdneg_code': 'a one-time code; it reaches the net only through the secret_read gate (421)',
    'bbs.fwdneg_drop': 'drops a forward negotiation draft',
    'bbs.fwdneg_start': 'connects a stored partner for a negotiation; the draft is no partner yet',
    'bbs.mid_set': 'the message number counter of the BBS (range checked)',
    'bbs.msg_delete': 'mails to the trash / DL flag (BBS data)',
    'bbs.msg_dequeue': 'forward entries flagged DL (BBS data)',
    'bbs.msg_flag': 'a mail mark I / A',
    'bbs.msg_release': 'held mails into the forward (the hold log names who; BBS data)',
    'bbs.msg_reroute': 'a forward entry to another partner that accepts it',
    'bbs.msg_restore': 'mails back out of the trash',
    'bbs.msg_set_new': 'a read mark',
    'bbs.port_block_reset': 'the forward rate block of a port (running state)',
    'bbs.reach_decline': 'a declined call window suggestion (91 days)',
    'bbs.statistic_reset': 'forward statistics counters',
    'bbs.suggestion_state': 'the state of a BBS net hint',
    'bbs.timeout_reset': 'the forward timeout of a partner (running state)',
    'bbs.wp_ask_cancel': 'ends the WP ask run of a stored partner (its own state file)',
    'bbs.wp_ask_restart': 'starts the WP ask run of a stored partner again (its own state file, fixed limits)',
    'bbs.wp_ask_start': 'a WP ask run at a stored partner: request PNs in fixed limits (its own state file)',
    'beacon.reinit': 'beacon tasks built again from the stored config',
    'boxmail.delete': 'the local copy of one box mail',
    'cfg.save': 'writes the config in memory to the file - every change came through its own rule',
    'converse.kick': 'logs a user out (running state)',
    'converse.link_disconnect': 'holds a host link (running state, not stored)',
    'converse.link_reconnect': 'releases a held host link of a stored partner',
    'converse.links_restart': 'redials the stored host links',
    'converse.reload': 'reloads the stored converse config',
    'converse.trace_off': 'trace off',
    'core.autosave_reinit': 'the autosave timer from the stored config',
    'core.restart': 'a restart with the stored config; remote: the next start asks the remote login (stricter)',
    'ft.ftp_abort': 'the own FTP client session',
    'ft.ftp_close': 'the own FTP client session',
    'ft.ftp_connect': 'an outgoing FTP session; a password only from a TLS / secure client',
    'ft.ftp_cwd': 'the own FTP client session',
    'ft.ftp_delete': 'deletes an own upload on the remote peer',
    'ft.ftp_get': 'fetches a file into the receive folder',
    'ft.ftp_peer_delete': 'removes a stored FTP peer and its secret (closes; log line)',
    'ft.ftp_put': 'uploads a file of the send folder',
    'ft.history_clear': 'the file transfer history',
    'ft.private_discard': 'deletes a file of a private folder',
    'ft.upload_discard': 'deletes a quarantined upload',
    'gpio.reinit': 'applies the stored pin config',
    'guestbook.add': 'an own entry of the sysop in the CLI guestbook (data, no setting; own calls only; audit line, R82)',
    'guestbook.delete': 'deletes entries of the CLI guestbook (data, no setting; audit line of its own, R82)',
    'guestbook.pin': 'keeps CLI guestbook entries for good or no longer (data, at most 50; audit line, R82)',
    'mcast.del_channel': 'running MCast state',
    'mcast.del_member': 'running MCast state',
    'mcast.move_member': 'running MCast state',
    'mcast.release_fixed': 'running MCast state',
    'mcast.reload': 'reloads the stored MCast config',
    'mh.reset': 'clears MH lists',
    'netinv.reload': 'reloads the stored net inventory config',
    'notify.test': 'sends a test message (rate gap)',
    'pacsat.forget': 'deletes the part file of a key',
    'pacsat.out_remove': 'deletes a file of the PACSAT out folder',
    'pacsat.request_now': 'a request frame (gap and hourly limit)',
    'port.apply_cfg': 'puts the stored port config to work - it came through cfg.set and its rules',
    'port.delete': 'removes a port (closes)',
    'port.reinit': 'restarts a port with its stored config',
    'portgroup.apply': 'puts the stored port groups to work',
    'printer.test_page': 'prints a test page; the device must be below /dev, nothing stored',
    'prp.admin_cancel': 'cancels a running PRP admin request',
    'prp.cache_put': 'the PRP client cache (masked values dropped)',
    'prp.login': 'sends the stored PRP password to the remote station',
    'prp.logout': 'PRP session',
    'prp.logs_answer': 'goes on with a waiting fetch of remote logs',
    'prp.logs_stop': 'stops a fetch of remote logs',
    'prp.rem_mon_wish': 'the remote monitor filter (keys whitelisted)',
    'prp.state_update': 'own / remote PRP states (keys whitelisted)',
    'routeaudit.report_send': 'a report PN to SYSOP@box (rate limited)',
    'routing.circuit_disc': 'disconnects an L4 circuit (running state)',
    'routing.disconnect': 'disconnects a neighbour link (running state)',
    'security.ban': 'a ban added or extended (stricter)',
    'security.ban_note': 'the note of a ban',
    'security.notice_state': 'the state of security notices',
    'security.run_checks': 'runs the setup check',
    'settings.rx_echo_apply': 'puts the stored RX-Echo rules to work - they came through cfg.set and its rules',
    'stat.delete': 'removes a station (closes)',
    'station.debug': 'a debug file of one station for at most 30 minutes',
    'stats.audit_export_restart': 'restarts the export with the stored config',
    'stats.port_reset': 'clears port statistics',
    'tncterm.detach': 'ends a TNC terminal session',
    'tncterm.tap_start': 'a read-only copy of a port\'s data (audited)',
    'tncterm.tap_stop': 'ends a tap',
    'udbsync.discard': 'drops a sync preview',
    'udbsync.fetch': 'fetches a partner\'s data into a preview (nothing applied)',
    'udbsync.offer': 'sends our changes to a stored partner',
    'udbsync.partner_remove': 'removes a sync partner (closes)',
    'web.apply': 'restarts the web areas with the stored config - it came through cfg.set and the web rules',
}
SELF_CHECKED = {    # writes a setting, but nothing it can set opens the station wider (its own checks named) - or a
    # user decision: warning and audit instead of a step-up (named; SECURITY>BBS-137 KANN 1)
    # B39 (SECURITY>BBS-131): the fixed route of the message center
    'bbs.man_route_set': 'the call / BBS rule of one forward partner (routing only, no right, no address; '
                         'bbs_cfg_check)',
    'bbs.man_route_del': 'the call / BBS rule of one forward partner (routing only, no right, no address; '
                         'bbs_cfg_check)',
    # user decision 29.12. (KOORDINATION>BBS-263/266, SECURITY>BBS-136): sharing without a step-up - the mask
    # warns, every change of a sharing switch is audited on every way (bbs/bbs_share_audit.py)
    'bbs.netx_set': 'one NETX / WP sharing switch or timing key in its exact K1 form; netx_udb refused; no step-up '
                    '(user 29.12.), one audit line per change (bbs_share_audit, SECURITY>BBS-136)',
    'bbs.netx_send_now': 'one whole run of the kinds already on, to a configured PoPT partner (NETX_MIN_VER), at '
                         'most one a UTC day per kind; mask_ips drops a run with an IP (SECURITY>BBS-133)',
    'addressbook.add_sender': 'User-DB address book flag (call checked, audited) - no right, no address',
    'addressbook.remove': 'User-DB address book flag off',
    'addressbook.save': 'User-DB address book fields (lengths checked, audited with old / new route)',
    'automation.rules_delete': 'removes a rule (fingerprint, built-in rules refused, audited) - closes',
    'automation.rules_switch_off': 'a rule off (built-in refused, audited) - closes',
    'bbs.reach_apply': 'the call window of a forward partner from the current suggestion (timing only)',
    # BBS-295 (b, KOORDINATION>BBS-HOLD-FREIGABE 31.12.): a remote admin may (N172: warning and audit, no lock)
    'bbs.hold_by_hand': 'mails with an open forward into Hold (their open forward rows removed, each one in the '
                        'hold log and the audit); reversible over the release - no route, no right, no address',
    'dx.set_cfg': 'dx_mode_cfg: display and alarm settings (normalized, clamped) - no endpoint, no right',
    'mh.set_alarm_cfg': 'MH alarm settings (range checked) - no endpoint, no right',
    'routeaudit.hide': 'hides a route audit suggestion for 1..n days (no route changed)',
    'routeaudit.unhide': 'shows a hidden suggestion again',
    'routeaudit.resolve': 'marks a route audit suggestion resolved (no route changed, KOORDINATION>BBS-296)',
    'routeaudit.unresolve': 'takes the mark resolved of a suggestion back',
    'routing.audit_set': 'route_audit_cfg thresholds of suggestions - nothing is applied (Security 29.12.)',
    'security.call_block': 'a call block added (stricter; bounds, audited)',
    'security.fix_hint': 'security on / a key file 0600 (stricter, audited)',
    'security.own_call_known_remove': 'an exemption of the own call guard removed (stricter)',
    'stat.texts_save': 'station text files (names whitelisted, sizes limited)',
    # B22 (KOORDINATION>USERDB-141): only ever off, never on
    'userdb.game_invite_off': 'the game invitation of one User-DB call off (closes; call checked, audited)',
}
KNOWN_GAPS = {      # a setter that can open wider without a step-up - empty before the candidate (ratchet)
}                   # R81: routing.axip_unlock -> STEP_UP (KOORDINATION>CORE-232), none left
# a local switch the net may always turn off (closing frees nothing): area -> keys (KOORDINATION R71, S2)
CLOSE_ALWAYS = {'planner_cfg': frozenset({'cmd_enabled'}),
                'ft_cfg': frozenset({'share_enabled', 'share_upload_enabled', 'share_private_enabled',
                                     'share_yapp_ri', 'pb_tx_enabled', 'pb_req_enabled', 'ftp_anon_enabled',
                                     'ftp_plain_enabled', 'ftp_lan_enabled', 'ftp_dele_enabled'}),
                'converse': frozenset({'host_enabled', 'tcp_listen'})}    # R73 S1: host links / TCP server off


def _items3(name, args) -> list:
    """ (area, old, new) of cfg.set / cfg.set_many (old: the stored area) or of a facade setter """
    if name in FACADE_ITEMS:
        return list(FACADE_ITEMS[name](args))
    return [(area, _stored(area), value) for area, value in _cfg_items(name, args)]


# the counterpart (PRIO 107, WEB>CORE-11 point 4): a switch the net may never turn on - only at the core's computer,
# also with gui.remote_system; turning it off (or leaving it off / on) stays open. area -> keys
OPEN_LOCAL_ONLY = {'mqtt_cfg': frozenset({'enabled', 'commands'}),
                   'prp_cfg': frozenset({'ui_gpio_enabled'})}  # PRIO 106: remote GPIO service (PRP_GPIO.md 5)


# a protection switch (on = stricter) the net turns off only with a step-up and a notice; turning it on stays free.
# area -> keys at any depth (R72, SECURITY>BBS-76: a forward partner over AXIP without address and password)
PROTECT_OFF = {'bbs_main': frozenset({'axip_no_addr_strict'})}


def _protect_walk(keys, old, new, path) -> list:
    """ paths of keys (at any depth) that were True in old and are not True in new (PROTECT_OFF) """
    if not keys or not isinstance(old, dict):
        return []
    new = new if isinstance(new, dict) else {}
    out = []
    for key, before in old.items():
        if key in keys:
            out += [f'{path}.{key}'] if before is True and new.get(key, False) is not True else []
        else:
            out += _protect_walk(keys, before, new.get(key), f'{path}.{key}')
    return out


def _bbs_main_widened(old, new, path) -> list:
    """ bbs_main: its PROTECT_OFF switches and A7 (BBS>CORE-36, SECURITY>BBS-127 SOLL 3) the housekeeping in
        bbs_hk_cfg deleting more (bbs_housekeeping.deletes_more; a key left out keeps the stored value) """
    from bbs.bbs_housekeeping import deletes_more       # lazy: net_admin loads without the BBS
    out = _protect_walk(PROTECT_OFF['bbs_main'], old, new, path)
    old = old if isinstance(old, dict) else {}
    if not isinstance(new, dict):
        return out + [f'{path}.bbs_hk_cfg']
    if 'bbs_hk_cfg' in new:
        out += [f'{path}.bbs_hk_cfg' + ('' if k == 'bbs_hk_cfg' else f'.{k}')
                for k in deletes_more(old.get('bbs_hk_cfg') or {}, new['bbs_hk_cfg'])]
    return out


def _station_info_widened(old, new, path) -> list:
    from cfg.station_info_cfg import widened        # lazy: net_admin loads without the cfg module
    return widened(old, new, path)


# an area with its own rule what opens it wider (P159, SECURITY>KOORDINATION-716 MUSS 2, CORE>WEB-14): area ->
# rule (old, new, path) -> the paths it widens. An area of both (bbs_main): its rule walks PROTECT_OFF itself;
# with the same area for the sub-dicts, the rule runs once on the whole area.
WIDEN_RULES = {'station_info': _station_info_widened, 'bbs_main': _bbs_main_widened}


def _mh_drops(old, new, path) -> list:
    """ mh_cfg (audit B33): parm_rxq_days lower than stored deletes the receive quality of the days beyond it.
        Each value as the MH list reads it (rx_quality.keep_days: out of range is the factory 90); a key left out
        keeps the stored value. -> ['<path>.parm_rxq_days:<old>-><new>'] or []; a non-dict new: [path] """
    from core.ext_process.rx_quality import keep_days       # lazy: net_admin loads without ext_process
    old = old if isinstance(old, dict) else {}
    if not isinstance(new, dict):
        return [path]
    if 'parm_rxq_days' in new:
        before, after = keep_days(old.get('parm_rxq_days')), keep_days(new['parm_rxq_days'])
        if after < before:
            return [f'{path}.parm_rxq_days:{before}->{after}']     # ASCII: Windows console, PN, export
    return []


# B33 (user decision 30.12.: the remote admin may do all a local one may, plus a warning and an audit line - no
# new step-up rule): a change that deletes data. area -> rule (old, new, path) -> ['path:old->new']. Only the notice
# (remote_protection_off) and the audit line with old->new (plain numbers, never a secret); never step_up_need
DATA_DROP_RULES = {'mh_cfg': _mh_drops}


def data_drops(area, old, new, path='') -> list:
    """ DATA_DROP_RULES of area; fail closed for visibility: a rule that fails gives the path (the notice comes) """
    rule = DATA_DROP_RULES.get(area)
    if rule is None:
        return []
    try:
        return [str(d) for d in rule(old, new, path or area)]
    except Exception:       # noqa: BLE001 - in doubt the notice, never a step-up
        return [path or area]


def _widened(area, old, new, path) -> list:
    """ WIDEN_RULES of area: fail closed - an import or a rule that fails counts as a widening """
    try:
        return list(WIDEN_RULES[area](old, new, path))
    except Exception:       # noqa: BLE001 - any failure is a widening (step-up and notice), never a pass
        return [path]


def protection_off(area, old, new, path='') -> list:
    """ paths of PROTECT_OFF keys of area that were True in old and are not True in new: also the key or a dict
        holding it left out (a partner removed or renamed) and a new value of another form (fail-closed);
        an area of WIDEN_RULES: what its rule finds opened wider """
    if area in WIDEN_RULES:
        return _widened(area, old, new, path or area)
    return _protect_walk(PROTECT_OFF.get(area), old, new, path or area)


def opening_local_only(area, old, new) -> list:
    """ the OPEN_LOCAL_ONLY keys of area that new turns on (True now, not True before); an unknown shape: every
    key the area has (fail closed) """
    keys = OPEN_LOCAL_ONLY.get(area)
    if not keys:
        return []
    if not isinstance(new, dict):
        return sorted(keys)
    before = old if isinstance(old, dict) else {}
    # a key left out keeps its stored value; any truthy value counts as on (the area's normalize decides later)
    return sorted(k for k in keys if bool(new.get(k, before.get(k))) and before.get(k) is not True)


# a list of ways out (ports) the net may always shorten - fewer ports frees nothing (SECURITY>FILETRANSFER-30)
CLOSE_SUBSET = {'ft_cfg': frozenset({'pb_tx_ports', 'pb_req_ports', 'ftp_pasv_ports'})}


def _closing(area, key, new, old=None) -> bool:
    """ key of area is a CLOSE_ALWAYS switch and new sets it off, or a CLOSE_SUBSET list and new keeps only
        entries old had """
    if not isinstance(new, dict):
        return False
    if key in CLOSE_ALWAYS.get(area, ()):
        return new.get(key) is False
    if key in CLOSE_SUBSET.get(area, ()) and isinstance(old, dict):
        now, before = new.get(key), old.get(key)
        if isinstance(now, (list, tuple)) and isinstance(before, (list, tuple)):
            return {str(x) for x in now} <= {str(x) for x in before}
    return False


# ------------------------------------------------------------------ cfg.set: fields on this computer (CORE-72)
# cfg/schema LOCAL_FIELDS name a program, file, device or network endpoint of this computer. From the net:
#   FILE_AREAS (program, file, device): only with gui.remote_system (REMOTE_SYSTEM_TEXT) - else the switch were
#     bypassed by writing ext_process.exe and restarting
#   NET_AREAS (network endpoints): admin may (N172), with step-up 'switch' and a notice
# a field of NET_AREAS listed in FILE_FIELDS is a file (TLS certificate and key) and counts as FILE_AREAS
# db_maint_cfg (R83, DEV-Web review): backup_dir is the folder of the DB backup with rotation - a file field
FILE_AREAS = frozenset({'pipe_cfgs', 'ext_process', 'printer_cfg', 'ft_cfg', '1wire_cfg', 'planner_cfg',
                        'beacon_tasks', 'db_maint_cfg'})
# mqtt_cfg (PRIO 107, SECURITY>WEB-53 SOLL 1): broker, port, TLS and login are an endpoint; tls_ca is a file
# converse (R73, SECURITY>KOORDINATION-593 S1): the TCP server of the host links and the partners' addresses
NET_AREAS = frozenset({'aprs_srv', 'bbs_mail_servers', 'mcast_cfg', 'bbs_main', 'aprs_ais', 'db_cfg', 'notify',
                       'mqtt_cfg', 'converse'})
# endpoints net_admin knows beside cfg/schema LOCAL_FIELDS (those also rule the config import; these areas are
# local only there anyway): the database with all user data (backend switches sqlite/mysql) and where alerts go
# (Telegram chats and API, the receivers of a BBS mail, the kind of a target) - SECURITY>KOORDINATION-527 SOLL 3/4
NET_EXTRA_FIELDS = {
    'db_cfg': frozenset({'backend', 'host', 'port', 'name', 'user'}),
    'notify': frozenset({'chat_ids', 'api_url', 'call', 'type'}),
    # the file area (R73, SECURITY>KOORDINATION-593 S2): it opens files of this computer to radio and net users,
    # the upload writes to its disk - like a listener: step-up 'switch' and a notice, off always free
    # PACSAT (SECURITY>FILETRANSFER-30): the server and the requests send on the air by themselves; a new port is a
    # new way out; the YAPP server is a second way to the file area (KANN, for one rule)
    'ft_cfg': frozenset({'share_enabled', 'share_upload_enabled', 'share_private_enabled', 'share_yapp_ri',
                         'pb_tx_enabled', 'pb_tx_ports', 'pb_req_enabled', 'pb_req_ports',
                         # PRIO 145 (B-0578): anonymous FTP reads the file area; a data port opens the router
                         'ftp_anon_enabled', 'ftp_pasv_ports',
                         # F1 / F5 / F6 (B-0580): plain password, the LAN way (switch, address, port), DELE
                         'ftp_plain_enabled', 'ftp_dele_enabled', 'ftp_lan_enabled', 'ftp_lan_bind', 'ftp_lan_port'}),
    # R73 S1 (SECURITY>KOORDINATION-593): host links on, the TCP server (listen, bind, port), a partner's address
    # and port (way 'tcp' or 'accept') and to_radio (lines of an internet partner onto the air). Not LOCAL_FIELDS:
    # the config import has its own protection for converse (cfg_transfer), it stays as it is
    'converse': frozenset({'host_enabled', 'tcp_listen', 'tcp_bind', 'tcp_listen_port', 'addr', 'tcp_port',
                           'to_radio'}),
}
# areas cfg.set never writes from the net, also with remote_system: they have a command of their own with
# step-up and notice (SECURITY>KOORDINATION-527 MUSS 1)
CORE_ONLY_AREAS = {'security': 'security.cfg_set'}
FILE_FIELDS = frozenset({'tls_cert', 'tls_key', 'tls_ca'})
WEB_FILE_FIELDS = frozenset({'tls_cert', 'tls_key'})        # web sys/bbs: PEM files (not in LOCAL_FIELDS)


def _leaves(value, match, path=''):
    """ (path without list positions, repr of the value) of every dict key that match() takes, any depth """
    out = []
    if isinstance(value, dict):
        for key, item in value.items():
            sub = f'{path}.{key}'
            if match(key):
                out.append((sub, repr(item), key))
            else:
                out.extend(_leaves(item, match, sub))
    elif isinstance(value, (list, tuple)):
        for item in value:
            out.extend(_leaves(item, match, f'{path}[]'))
    return out


def _elements(value, path=''):
    """ (path, dict) of every dict inside a list, any depth """
    out = []
    if isinstance(value, dict):
        for key, item in value.items():
            out.extend(_elements(item, f'{path}.{key}'))
    elif isinstance(value, (list, tuple)):
        for item in value:
            if isinstance(item, dict):
                out.append((f'{path}[]', item))
            out.extend(_elements(item, f'{path}[]'))
    return out


def combo_hits(old, new, match) -> list:
    """ CORE-73 KANN 3: a list element of new whose fields (match, '***' left out) no stored element of the same
    place has together - exe of one entry with extra_args of another. The keys of such an element """
    from core.ui_port.leaks import REDACTED
    stored = {}
    for p, item in _elements(old):
        stored.setdefault(p, []).append({k: repr(v) for k, v in item.items() if match(k)})
    hits = []
    for p, item in _elements(new):
        mine = {k: repr(v) for k, v in item.items() if match(k) and v != REDACTED}
        if len(mine) < 2:
            continue                    # one field alone: new_leaves counts it
        if not any(all(other.get(k) == v for k, v in mine.items()) for other in stored.get(p, ())):
            hits.extend(sorted(mine))
    return hits


def new_leaves(old, new, match) -> list:
    """ the keys whose value the client set: in new, not (as often) in old. A value '***' (the redact mark: the
    stored value stays, KOORDINATION>CORE-135) and a field sent back unchanged are no hit; order does not count """
    from collections import Counter
    from core.ui_port.leaks import REDACTED
    before = Counter((p, v) for p, v, _k in _leaves(old, match))
    hits = []
    for p, v, key in _leaves(new, match):
        if v == repr(REDACTED):
            continue
        if before[(p, v)] > 0:
            before[(p, v)] -= 1
        else:
            hits.append(key)
    return hits


def _local_field_match(area):
    from cfg.schema import LOCAL_FIELDS, is_local_field
    fields = tuple(LOCAL_FIELDS.get(area, ())) + tuple(sorted(NET_EXTRA_FIELDS.get(area, ())))
    return lambda key: is_local_field(key, fields)


def _nets_wider(a, b) -> bool:
    """ an entry of b not in a, or a limit emptied (empty = the own net only - still a change: counted) """
    a = [str(x) for x in a] if isinstance(a, (list, tuple)) else []
    b = [str(x) for x in b] if isinstance(b, (list, tuple)) else []
    return bool(set(b) - set(a)) or (bool(a) and not b)


def _ip_part(value) -> dict:
    ip = value.get('ip') if isinstance(value, dict) else None
    return ip if isinstance(ip, dict) else {}


# SECURITY>CORE-129 SOLL 1: every key of routing.ip (ip_config.getNew_ip_cfg) is classed here; an unknown key that
# changes counts as wider (fail-closed, as web). tests/test_ftp_client_port_core5 holds the keys against the lists
ROUTING_IP_HARMLESS = ()            # none: every key of ip opens or moves something
ROUTING_IP_ANY = ('my_ip', 'my_bits', 'kernel')     # any change: the own address / net / host side moves
ROUTING_IP_RULES = ('servers', 'allowed_nets', 'ports', 'no_ip_links', 'limits', 'routes', 'arp')


def _port_way(entry, key) -> bool:
    """ a port's switch as ip_service reads it: a missing entry or key is on """
    return not isinstance(entry, dict) or entry.get(key, True) is not False


def _ports_wider(a, b) -> list:
    a = {str(k): v for k, v in a.items()} if isinstance(a, dict) else {}
    b = {str(k): v for k, v in b.items()} if isinstance(b, dict) else {}
    return [f'ip.ports.{k}.{key}' for k in sorted(set(a) | set(b), key=str) for key in ('ip', 'arp')
            if _port_way(b.get(k), key) and not _port_way(a.get(k), key)]


def _entries_added(a, b) -> bool:
    """ routes / arp: an entry of b not in a (added or changed) - a removal is narrower """
    import json

    def keys(v):
        if not isinstance(v, (list, tuple)):
            return set()
        return {json.dumps(e, sort_keys=True, default=str) for e in v}
    return bool(keys(b) - keys(a)) or (not isinstance(b, (list, tuple)) and b is not None)


def _limits_up(a, b) -> list:
    a = a if isinstance(a, dict) else {}
    b = b if isinstance(b, dict) else {}
    out = []
    for key in sorted(set(a) | set(b), key=str):
        x, y = a.get(key), b.get(key)
        if x != y and (_num(y) is None or _num(x) is None or _num(y) > _num(x)):
            out.append(f'ip.limits.{key}')
    return out


def _servers_wider(a, b) -> list:
    from core.routing.ip.ip_config import ax25_way
    sa = a if isinstance(a, dict) else {}
    sb = b if isinstance(b, dict) else {}
    out = []
    for name in sorted(sb, key=str):
        eb = sb[name] if isinstance(sb[name], dict) else {}
        ea = sa.get(name) if isinstance(sa.get(name), dict) else {}
        if eb.get('on') is True and ea.get('on') is not True:
            out.append(f'ip.servers.{name}.on')
        if ax25_way(name, eb) and not ax25_way(name, ea) and eb.get('on') is True:
            out.append(f'ip.servers.{name}.ax25')
        if eb.get('on') is True and ea.get('on') is True and eb.get('port') != ea.get('port'):
            out.append(f'ip.servers.{name}.port')
    return out


def _ip_widened(old, new) -> list:
    """ SECURITY>CORE-126 SOLL 1 / CORE-129 SOLL 1 (N172): what a routing area new opens on the NET/ROM IP
    (SERVER_NETROM_IP.md) beyond old, fail-closed per key of routing.ip:
      servers       on, its way over IP over AX.25 on (ip_config.ax25_way), the port of a server that is on
      allowed_nets  an entry added or the list emptied (no limit any more)
      ports         ip / arp of a port on (a missing entry is on, as ip_service reads it)
      no_ip_links   an entry removed (a link open for IP again)
      limits        a limit up
      routes, arp   an entry added or changed (a removal is free)
      my_ip, my_bits, kernel  any change
      any other key any change
    Off and narrower: none. ['ip.servers.ftp.ax25', 'ip.kernel', ...] """
    from core.routing.ip.ip_config import normalize_ip_cfg
    if isinstance(new, dict) and 'ip' in new and not isinstance(new.get('ip'), dict):
        return ['ip']                       # no dict: the core's normalizing decides - never unchecked
    raw_a, raw_b = _ip_part(old), _ip_part(new)
    # SECURITY>CORE-131 MUSS 1: cfg.set replaces the whole area and normalize_ip_cfg fills a key left out with
    # its default (no_ip_links [], ports {}, allowed_nets []) - compared as the core will run it. Keys the
    # normalizing does not know are compared raw (fail-closed)
    a, b = normalize_ip_cfg(raw_a), normalize_ip_cfg(raw_b)
    for key in set(raw_a) | set(raw_b):
        if key not in a and key not in b:
            a[key], b[key] = raw_a.get(key), raw_b.get(key)
    out = []
    for key in sorted(set(a) | set(b), key=str):
        if a.get(key) == b.get(key):
            continue
        x, y = a.get(key), b.get(key)
        if key == 'servers':
            out += _servers_wider(x, y)
        elif key == 'allowed_nets':
            if _nets_wider(x, y):
                out.append('ip.allowed_nets')
        elif key == 'ports':
            out += _ports_wider(x, y)
        elif key == 'no_ip_links':
            if not isinstance(y, (list, tuple)) or set(map(str, x if isinstance(x, (list, tuple)) else ())) \
                    - set(map(str, y)):
                out.append('ip.no_ip_links')
        elif key == 'limits':
            out += _limits_up(x, y)
        elif key in ('routes', 'arp'):
            if _entries_added(x, y):
                out.append(f'ip.{key}')
        elif key in ROUTING_IP_HARMLESS:
            continue
        else:                               # ROUTING_IP_ANY and every key not known here (fail-closed)
            out.append(f'ip.{key}')
    return out


# SECURITY>CORE-131 SOLL (KOORDINATION>CORE-162 3): the rest of the routing area from the net, fail-closed as ip and
# web - compared normalized (config.normalize_routing_cfg: a key left out is its default); every key of
# getNew_routing_cfg is classed below, a test holds them; an unknown key that changes counts as wider
ROUTING_HARMLESS = ('version', 'params_rev', 'migrated_from', 'beacon', 'flap_damp')
ROUTING_ANY = ('node_call', 'alias', 'cli_rights')     # any change: who the node is, which CLI rights merge
ROUTING_RULES = ('ip', 'enabled', 'params', 'links', 'local', 'bridge', 'check', 'auto', 'axip_share', 'stability',
                 'debug', 'route_quality', 'reach')
ROUTING_PARAMS_ANY = ('autoipr',)       # IP routes learned from the net; the other params are timing and sizes
# PRP>CORE-11 (DEV-PRP): limits that protect - only the weaker direction counts as wider; 0 of an *_ZERO key is off
# stability (SECURITY>CORE-172, PRP>CORE-18; core/routing/stability.py): demote_hits is the count of suspect
# reports before a neighbour is demoted - higher demotes later. Lower is weaker for: hyst_pct / hyst_min (a smaller
# hysteresis lets a jumping quality through), echo_hold_s / report_min_s (shorter holds, 0 off), demote_factor (a
# demoted neighbour's ways count that many times worse - smaller punishes less, 1 none), release_quiet (minutes
# quiet before a demotion ends - fewer release sooner), min_hop_tt (a way faster than hops x min_hop_tt is suspect -
# smaller suspects less). A key of STABILITY_LIMITS without a direction here counts as wider on any change
PROTECT_UP = {'params': ('l3_max_lt', 'max_nodes', 'l3_max_time'),
              'stability': ('new_dest_max', 'jump_factor', 'demote_hits', 'quarantine_hits'),
              'axip_share': ('anomalies',)}             # higher: weaker
PROTECT_DOWN = {'params': ('min_quality',), 'check': ('max_block', 'backoff_max', 'probation_factor'),
                'stability': ('hyst_pct', 'hyst_min', 'echo_hold_s', 'report_min_s', 'demote_factor',
                              'release_quiet', 'min_hop_tt'),
                'axip_share': ('window',)}              # lower: weaker
PROTECT_ZERO_OFF = ('params.l3_max_time',)              # 0 = no limit
LINK_NARROW = ('enabled', 'info')       # a link changed only in these (off, its text) opens nothing
AUTO_UP = ('max_links',)                # higher: more automatic links
AUTO_ON = ('enabled', 'unknown')        # on: links to more stations
AUTO_OFF = ('lock_export', 'lock_transit')      # off: a lock gone
AUTO_HARMLESS = ('idle_min', 'ctext_hold')
# check.links: which links the route check watches. A link taken out is less control, but opens nothing (no lock is
# lifted - check.blocked is its own rule); SECURITY>CORE-132 KANN: left harmless on purpose
CHECK_HARMLESS = ('links',)
STABILITY_MODE_RANK = {'off': 0, 'observe': 1, 'active': 2}     # lower: less protection
# P181 (PRP-123; proposal DEV-PRP, to be agreed by DEV-Core, read by DEV-Security): routing.reach - lower mode,
# longer proof time, a port switched off, an exempt call added and the probe on (it sends) count as wider
REACH_MODE_RANK = {'off': 0, 'observe': 1, 'soft': 2, 'strict': 3}
REACH_UP = ('lost_min',)                # higher: an old proof counts longer
DEBUG_ON = ('frames',)
DEBUG_OFF = ('anonymize',)              # off: calls in the debug log in clear (privacy)
DEBUG_LISTS = ('categories', 'frame_calls')     # an entry added: more is logged
DEBUG_HARMLESS = ('log_mb', 'log_files', 'status_min')


def _rnorm(value) -> dict:
    from core.routing.config import normalize_routing_cfg
    out = normalize_routing_cfg(value if isinstance(value, dict) else {})
    out.setdefault('cli_rights', 0)         # an empty area comes back as getNew_routing_cfg (without it)
    return out


def _added(a, b) -> bool:
    import json

    def keys(v):
        return {json.dumps(e, sort_keys=True, default=str) for e in v} if isinstance(v, (list, tuple)) else set()
    return bool(keys(b) - keys(a))


def _link_changes(key, a, b, ident) -> list:
    """ links / local: an entry new, or changed beyond LINK_NARROW (enabled only off) - wider; removed: free """
    old = {ident(e): e for e in a if isinstance(e, dict)} if isinstance(a, list) else {}
    out = []
    for e in b if isinstance(b, list) else ():
        if not isinstance(e, dict):
            continue
        k = ident(e)
        before = old.get(k)
        if before is None:
            out.append(f'{key}.{k[0] if isinstance(k, tuple) else k}')
            continue
        moved = {f for f in set(before) | set(e) if before.get(f) != e.get(f)}
        if moved - set(LINK_NARROW) or (e.get('enabled') is True and before.get('enabled') is not True):
            out.append(f'{key}.{k[0] if isinstance(k, tuple) else k}')
    return out


def _protect(sub, a, b) -> list:
    """ PRP>CORE-11: a protecting limit in its weaker direction """
    out = []
    for f in PROTECT_UP.get(sub, ()) + PROTECT_DOWN.get(sub, ()):
        x, y = _num(a.get(f)), _num(b.get(f))
        if x == y:
            continue
        if x is None or y is None:
            out.append(f'{sub}.{f}')
        elif f'{sub}.{f}' in PROTECT_ZERO_OFF and (y == 0 or x == 0):
            if y == 0:
                out.append(f'{sub}.{f}')           # off: no limit any more (0 -> n is narrower)
        elif (y > x) if f in PROTECT_UP.get(sub, ()) else (y < x):
            out.append(f'{sub}.{f}')
    return out


def _route_quality_wider(a, b) -> list:
    """ PRP>CORE-11 A: a smaller quality value is the preferred way (draws traffic; with TB-NR-1 an entry makes
        the N- neighbour reachable from link up on) - an entry new or smaller is wider """
    out = []
    for call in sorted(b, key=str):
        x, y = _num(a.get(call)), _num(b.get(call))
        if x is None or (y is not None and y < x):
            out.append(f'route_quality.{call}')
    return out


def _switches(sub, a, b, on=(), off=(), any_change=()) -> list:
    out = []
    for f in on:
        if b.get(f) is True and a.get(f) is not True:
            out.append(f'{sub}.{f}')
    for f in off:
        if a.get(f) is True and b.get(f) is not True:
            out.append(f'{sub}.{f}')
    for f in any_change:
        if a.get(f) != b.get(f):
            out.append(f'{sub}.{f}')
    return out


def _sub_rest(sub, a, b, known) -> list:
    """ fail-closed: a key of the sub-area no rule knows that changes """
    return [f'{sub}.{f}' for f in sorted(set(a) | set(b), key=str) if f not in known and a.get(f) != b.get(f)]


def _auto_wider(a, b) -> list:
    from core.routing.config import AUTO_LIMITS
    out = _switches('auto', a, b, on=AUTO_ON, off=AUTO_OFF)
    for f in AUTO_UP:
        if (_num(b.get(f)) or 0) > (_num(a.get(f)) or 0):
            out.append(f'auto.{f}')
    ka, kb = _num(a.get('max_km')) or 0, _num(b.get('max_km')) or 0
    if ka != kb and (kb == 0 or (ka and kb > ka)):           # 0 = no distance limit
        out.append('auto.max_km')
    pa = {str(k): _num(v) or 0 for k, v in (a.get('ports') or {}).items()}
    pb = {str(k): _num(v) or 0 for k, v in (b.get('ports') or {}).items()}
    out += [f'auto.ports.{k}' for k in sorted(pb, key=str) if pb[k] > pa.get(k, 0)]
    known = set(AUTO_ON + AUTO_OFF + AUTO_UP + AUTO_HARMLESS + ('max_km', 'ports')) | (set(AUTO_LIMITS) - {'max_km'})
    return out + _sub_rest('auto', a, b, known)


def _check_wider(a, b) -> list:
    from core.routing.config import CHECK_LIMITS, CHECK_SWITCHES
    out = []
    def pairs(v):
        return {tuple(p) for p in v if isinstance(p, (list, tuple))} if isinstance(v, list) else set()
    if pairs(a.get('blocked')) - pairs(b.get('blocked')):
        out.append('check.blocked')                     # a lock removed
    out += _switches('check', a, b, any_change=tuple(CHECK_SWITCHES))  # what the check does or lets through
    out += _protect('check', a, b)
    return out + _sub_rest('check', a, b, set(CHECK_LIMITS) | set(CHECK_SWITCHES) | set(CHECK_HARMLESS) | {'blocked'})


def _axip_share_wider(a, b) -> list:
    from core.routing.config import AXIP_SHARE_LIMITS, AXIP_SHARE_SWITCHES
    out = ['axip_share.allow'] if _added(a.get('allow'), b.get('allow')) else []
    out += _switches('axip_share', a, b, any_change=tuple(AXIP_SHARE_SWITCHES)) + _protect('axip_share', a, b)
    return out + _sub_rest('axip_share', a, b, set(AXIP_SHARE_LIMITS) | set(AXIP_SHARE_SWITCHES) | {'allow'})


def _stability_wider(a, b) -> list:
    """ a trusted call added, the mode lower, a limit in its weaker direction (PROTECT_UP / PROTECT_DOWN); any
    other key that changes (also one of STABILITY_LIMITS without a direction): wider, fail-closed """
    out = ['stability.trusted'] if _added(a.get('trusted'), b.get('trusted')) else []
    rank = STABILITY_MODE_RANK
    if rank.get(b.get('mode'), -1) < rank.get(a.get('mode'), -1):
        out.append('stability.mode')
    # audit B15 quarantine: switched off, or a call taken out of the quarantine by hand, reports more again
    if a.get('quarantine') is True and b.get('quarantine') is not True:
        out.append('stability.quarantine')
    if _added(b.get('quarantine_calls'), a.get('quarantine_calls')):
        out.append('stability.quarantine_calls')
    # B15 7.6: sysop_pn is no step-up (user 29.12., SECURITY>PRP-107: no new step-up rules, warning and audit
    # protect); it stays in 'known' below, else the key were fail-closed wider as unknown
    out += _protect('stability', a, b)
    known = set(PROTECT_UP['stability'] + PROTECT_DOWN['stability']) | {'trusted', 'mode', 'quarantine',
                                                                         'quarantine_calls', 'sysop_pn'}  # B15
    return out + _sub_rest('stability', a, b, known)


def _reach_wider(a, b) -> list:
    """ P181: mode / auto_mode lower, lost_min up, a port off, an exempt call added, probe on; any other key that
    changes: wider (fail-closed). Compared as the core runs them (SECURITY>PRP-104 SOLL 1: lost_min out of range
    becomes the default 90, longer than a small current value) - routing_widened normalizes already, this keeps
    a direct call safe too """
    from core.routing.config import normalize_reach_cfg
    raw_a, raw_b = a, b
    a, b = normalize_reach_cfg(a), normalize_reach_cfg(b)
    out = []
    for f in ('mode', 'auto_mode'):
        if REACH_MODE_RANK.get(b.get(f), -1) < REACH_MODE_RANK.get(a.get(f), -1):
            out.append(f'reach.{f}')
    for f in REACH_UP:
        x, y = _num(a.get(f)), _num(b.get(f))
        if x != y and (x is None or y is None or y > x):
            out.append(f'reach.{f}')
    pa, pb = a.get('ports') or {}, b.get('ports') or {}
    out += [f'reach.ports.{k}' for k in sorted(set(pb) - set(pa), key=str)]
    if _added(a.get('exempt'), b.get('exempt')):
        out.append('reach.exempt')
    if b.get('probe') is True and a.get('probe') is not True:
        out.append('reach.probe')
    known = {'mode', 'auto_mode', 'ports', 'exempt', 'probe'} | set(REACH_UP)
    return out + _sub_rest('reach', raw_a if isinstance(raw_a, dict) else {}, raw_b if isinstance(raw_b, dict) else {},
                           known)


def _debug_wider(a, b) -> list:
    out = _switches('debug', a, b, on=DEBUG_ON, off=DEBUG_OFF)
    out += [f'debug.{f}' for f in DEBUG_LISTS if _added(a.get(f), b.get(f))]
    return out + _sub_rest('debug', a, b, set(DEBUG_ON + DEBUG_OFF + DEBUG_LISTS + DEBUG_HARMLESS))


def _bridge_wider(a, b) -> list:
    out = []
    for src in sorted(b if isinstance(b, dict) else {}, key=str):
        tb = b[src] if isinstance(b[src], dict) else {}
        ta = a.get(src) if isinstance(a.get(src), dict) else {}
        out += [f'bridge.{src}.{dst}' for dst in sorted(tb, key=str) if tb[dst] is True and ta.get(dst) is not True]
    return out


def routing_widened(old, new) -> list:
    """ N172 / SECURITY>CORE-131: what a routing area new opens beyond old, compared as the core will run it
    (normalized; a key left out is its default). routing.ip: _ip_widened. The rest:
      enabled             on
      node_call, alias, cli_rights   any change
      params              autoipr any change; min_quality down, l3_max_lt / max_nodes up, l3_max_time up or 0
                          (PRP>CORE-11; timing harmless)
      links, local        an entry new, or changed beyond its text or switching it off
      bridge              an export on
      check               a lock (blocked) removed, any switch changed, max_block / backoff_max /
                          probation_factor down
      auto                enabled / unknown on, a lock off, max_links up, max_km wider (0 = none), a port's mode up
      axip_share          an allowed address added, any switch changed, anomalies up, window down
      stability           a trusted call added, the mode lower, new_dest_max / jump_factor / demote_hits up,
                          hyst_pct / hyst_min / echo_hold_s / report_min_s / demote_factor / release_quiet /
                          min_hop_tt down (SECURITY>CORE-172); quarantine off, a quarantine call removed,
                          quarantine_hits up (audit B15)
      route_quality       an entry new or smaller (the preferred way, PRP>CORE-11)
      reach               mode / auto_mode lower, lost_min up, a port off, an exempt call added, probe on (P181)
      debug               frames on, anonymize off, a category or frame call added
      beacon, flap_damp, version   harmless
      any other key       any change
    ['ip.kernel', 'links.MD2XXX', 'auto.ports.1', ...] """
    out = _ip_widened(old, new)
    raw_a = old if isinstance(old, dict) else {}
    raw_b = new if isinstance(new, dict) else {}
    try:
        a, b = _rnorm(raw_a), _rnorm(raw_b)
    except Exception:       # noqa: BLE001  not normalizable: never unchecked - the whole area counts as wider
        return out + ['routing']
    for key in set(raw_a) | set(raw_b):
        if key not in a and key not in b:
            a[key], b[key] = raw_a.get(key), raw_b.get(key)
    for key in sorted(set(a) | set(b), key=str):
        x, y = a.get(key), b.get(key)
        if key == 'ip' or x == y or key in ROUTING_HARMLESS:
            continue
        xd, yd = (x if isinstance(x, dict) else {}), (y if isinstance(y, dict) else {})
        if key == 'enabled':
            out += ['enabled'] if y is True and x is not True else []
        elif key == 'params':
            out += _switches('params', xd, yd, any_change=ROUTING_PARAMS_ANY) + _protect('params', xd, yd)
        elif key == 'links':
            out += _link_changes('links', x, y, lambda e: (e.get('call'), e.get('port_id')))
        elif key == 'local':
            out += _link_changes('local', x, y, lambda e: e.get('call'))
        elif key == 'bridge':
            out += _bridge_wider(xd, yd)
        elif key == 'check':
            out += _check_wider(xd, yd)
        elif key == 'auto':
            out += _auto_wider(xd, yd)
        elif key == 'axip_share':
            out += _axip_share_wider(xd, yd)
        elif key == 'stability':
            out += _stability_wider(xd, yd)
        elif key == 'debug':
            out += _debug_wider(xd, yd)
        elif key == 'route_quality':
            out += _route_quality_wider(xd, yd)
        elif key == 'reach':
            out += _reach_wider(xd, yd)
        else:                               # ROUTING_ANY and every key not known here (fail-closed)
            out.append(key)
    return out


# ------------------------------------------------- aprs_digi: what the digipeater sends (APRS>CORE-16, DEV-APRS)
# Every key steers what the digi sends, none is harmless. Wider = the digi may send more afterwards: step-up
# ('switch'), notice and audit like an endpoint; narrower is free. Compared clamped as the core runs them
# (ax25aprs.aprs_digi.dupe_window / max_hops). digi_fillin has a mixed effect together with digi_trace_all
# (fill-in only mode, aprs_digi._process_path): any change of it counts as wider (fail-closed, DEV-APRS).
APRS_DIGI_ON = ('digi_active', 'digi_trace_active', 'digi_trace_all')   # False -> True: wider
APRS_DIGI_ANY = ('digi_fillin',)                                        # any change: wider
APRS_DIGI_HOPS_RANGE = (1, 7)
APRS_DIGI_HOPS_DEFAULT = 2


def _digi_dupe(value) -> int:
    from ax25aprs.aprs_digi import dupe_window
    return dupe_window(value)


def _digi_hops(value) -> int:
    try:
        from ax25aprs.aprs_digi import max_hops
        return max_hops(value)
    except ImportError:     # a core before DEV-APRS' digi_max_hops: the same clamp
        try:
            value = int(value)
        except (TypeError, ValueError):
            return APRS_DIGI_HOPS_DEFAULT
        return max(APRS_DIGI_HOPS_RANGE[0], min(APRS_DIGI_HOPS_RANGE[1], value))


def _digi_full(value) -> dict:
    """ aprs_digi as the digi runs it: a key left out is its default (aprs_digi.AprsDigi reads .get(key, default),
    the defaults of getNew_APRS_DIGI_cfg) - leaving a key out opens nothing unseen and closes nothing """
    from cfg.default_config import getNew_APRS_DIGI_cfg
    full = dict(getNew_APRS_DIGI_cfg(), digi_max_hops=APRS_DIGI_HOPS_DEFAULT)
    full.update(value if isinstance(value, dict) else {})
    return full


def aprs_digi_widened(old, new) -> list:
    """ the keys of aprs_digi with which new lets the digipeater send more than old (old: the core's value);
    an unknown key that changes counts as wider (fail-closed) """
    old, new = _digi_full(old), _digi_full(new)
    out = []
    for key in sorted(set(old) | set(new), key=str):
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        if key in APRS_DIGI_ON:
            wider = bool(b) and not bool(a)             # the digi takes the value as it is (truthy)
        elif key in APRS_DIGI_ANY:
            wider = bool(a) != bool(b)
        elif key == 'digi_ports':
            wider = _list_wider(a, b) and bool(b)       # emptied: no port any more - narrower
        elif key == 'digi_dup_time':
            da, db = _digi_dupe(a), _digi_dupe(b)
            wider = db < da                             # shorter, or 0 = the dupe check off
        elif key == 'digi_max_hops':
            wider = _digi_hops(b) > _digi_hops(a)
        else:
            wider = True
        if wider:
            out.append(key)
    return out


def cfg_hits(area, old, new) -> tuple:
    """ (file fields, endpoint fields) the client changes in area """
    if area == 'routing':
        return [], routing_widened(old, new)
    if area == 'aprs_digi':
        return [], aprs_digi_widened(old, new)
    if area == 'web':           # the TLS files of every listener (web.gui too since CORE-158: no longer core only)
        return new_leaves(old, new, lambda k: k in WEB_FILE_FIELDS), []
    match = _local_field_match(area)
    keys = new_leaves(old, new, match)
    extra = NET_EXTRA_FIELDS.get(area, ())
    if area in FILE_AREAS:
        # an area of both kinds (ft_cfg: rx_dir a path, the share_* switches like a listener): its
        # NET_EXTRA_FIELDS are endpoints - turning a CLOSE_ALWAYS switch off is none
        files = [k for k in keys if k not in extra]
        files += [k for k in combo_hits(old, new, match) if k not in files and k not in extra]
        return files, [k for k in keys if k in extra and not _closing(area, k, new, old)]
    return [k for k in keys if k in FILE_FIELDS], [k for k in keys if k not in FILE_FIELDS]


# ------------------------------------------------- port_cfgs: devices of this computer (SECURITY>KOORDINATION-464)
# Not in LOCAL_FIELDS: parm_PortParm is a device only for some port types ((host, port) of KISSTCP/AXIP is no
# file), and LOCAL_FIELDS would also keep it out of every config import. So a rule of its own here: per port
# the things of this computer it opens - the serial device or kernel interface (DEVICE_PORT_TYPES), the serial
# device of a mesh port, the serial device and PTY link of the TNC2 emulator (set, whatever the transport) and
# the managed instance it starts (parm_ext_instance). A new or other one from the net: REMOTE_SYSTEM. Emptied
# or a port removed frees nothing: always allowed. The DCD/GPIO fields go here too (DEV-Direwolf)
DEVICE_PORT_TYPES = frozenset(('KISSSER', '6PACK', 'AX25KERNEL'))
MESH_PORT_CFG = {'MESHTASTIC': 'parm_meshtastic', 'MESHCORE': 'parm_meshcore'}
PORT_SUB_DEVICES = {'parm_tnc2emu': ('ser_dev', 'pty_link')}


def _port_parm_first(conf):
    parm = conf.get('parm_PortParm')
    if isinstance(parm, (list, tuple)):
        parm = parm[0] if parm else ''
    return str(parm or '').strip()


def port_devices(conf) -> dict:
    """ {field: value} of what one port config opens or starts on this computer (empty values left out) """
    if not isinstance(conf, dict):
        return {}
    from ax25.ax25_ports.mesh.config import CONN_SERIAL, is_serial_device
    out = {}
    typ = str(conf.get('parm_PortTyp') or '').upper()
    first = _port_parm_first(conf)
    mesh = conf.get(MESH_PORT_CFG.get(typ, ''))
    if first and (typ in DEVICE_PORT_TYPES or (typ in MESH_PORT_CFG and (
            is_serial_device(first) or (isinstance(mesh, dict) and mesh.get('conn') == CONN_SERIAL)))):
        out['parm_PortParm'] = first
    for key, subs in PORT_SUB_DEVICES.items():
        sub = conf.get(key)
        for name in subs if isinstance(sub, dict) else ():
            if str(sub.get(name) or '').strip():
                out[f'{key}.{name}'] = str(sub.get(name)).strip()
    if str(conf.get('parm_ext_instance') or '').strip():
        out['parm_ext_instance'] = str(conf.get('parm_ext_instance')).strip()
    from poptGPIO.edge_service import dcd_gpio_cfg      # P99 B: GPIO DCD input; source off / no pin: no device
    if dcd_gpio_cfg(conf):
        out['parm_dcd_gpio_pin'] = str(dcd_gpio_cfg(conf)['pin'])
    from poptGPIO.edge_service import ptt_gpio_cfg      # R79 S2 (SECURITY>DIREWOLF-33 MUSS 1): GPIO PTT input
    if ptt_gpio_cfg(conf):
        out['parm_ptt_gpio_pin'] = str(ptt_gpio_cfg(conf)['pin'])
    return out


def port_device_hits(old, new) -> list:
    """ 'port.field' of every device, interface, PTY or managed instance the client sets new or other in port_cfgs
    (port numbers as str: JSON knows only str keys). '***' kept, the same value again and emptying: no hit """
    from core.ui_port.leaks import REDACTED
    before = {str(k): port_devices(v) for k, v in old.items()} if isinstance(old, dict) else {}
    hits = []
    for port_id, conf in new.items() if isinstance(new, dict) else ():
        was = before.get(str(port_id), {})
        for field, value in sorted(port_devices(conf).items()):
            if value != REDACTED and value != was.get(field):
                hits.append(f'{port_id}.{field}')
    return hits


# ------------------------------------------------- gpio_cfg: pins of this computer (KOORDINATION>CORE-147, R71)
# Pins switch hardware (PTT, relays) and open the remote GPIO (remote_read / remote_set, R72 mqtt_switch). From
# the net every change that opens something needs gui.remote_system (N172/N173: switch, warning, audit, as
# port_devices). Always open: a pin removed, a remote switch turned off (False or left out), remote_max_s or
# remote_pulse_ms lowered (remote_max_s 0 = no limit), a sensor release withdrawn, taken_despite: 'bus'/'alt'/
# 'busy' added or 'unknown' removed (SECURITY>CORE-93/-95: any other change, the key removed or no list =
# opening). The rest - direction, polarity, start value, task, timers, a field left out, a new pin - opens. An
# area value of an unknown shape: opens. R72: what opens the remote GPIO is only for the core's computer
# (gpio_local_only_hits).
GPIO_CLOSE_SWITCHES = GPIO_RELEASE_SWITCHES     # one list with the config import (cfg/gpio_fields.py)
GPIO_LOWER_ONLY = frozenset({'remote_max_s', 'remote_pulse_ms', 'mqtt_max_s'})
# remote_gpio.REMOTE_PIN_DEFAULTS, mqtt_gate.MQTT_PIN_DEFAULTS (SECURITY>CORE-97: mqtt_max_s 0 = not switchable)
GPIO_LIMIT_DEFAULT = {'remote_max_s': 3600, 'remote_pulse_ms': 5000, 'mqtt_max_s': 0}
GPIO_ZERO_UNLIMITED = frozenset({'remote_max_s'})       # 0 = no time limit; remote_pulse_ms/mqtt_max_s 0 = closed
GPIO_SENSORS_KEY = 'remote_sensors'     # {sensor name: True or {'remote_read': True, 'pin': n}} (R72 remote GPIO)
GPIO_GROW_ONLY = frozenset({'taken_despite'})
# KOORDINATION>CORE-258 B (R82): the remote GPIO page writes the name fields with every save; an entry made by the pin
# setup has none - a name field new in the entry with its default (empty) opens nothing. A name that is not empty
# still opens (switch). = remote_gpio.REMOTE_PIN_DEFAULTS / mqtt_gate.MQTT_PIN_DEFAULTS (a test holds it)
GPIO_NEW_DEFAULTS = {'remote_name': '', 'mqtt_name': ''}
GPIO_MARKS_CLOSE = frozenset({'bus', 'alt', 'busy'})    # taken_despite: a pin the remote GPIO never switches
GPIO_MARK_OPENS = 'unknown'     # its state is not readable: the remote GPIO may use it (DEV-Direwolf, SECURITY>CORE-95)


def _gpio_new_default(key, value) -> bool:
    default = GPIO_NEW_DEFAULTS.get(key, _NO_DEFAULT)
    return type(value) is type(default) and value == default


_NO_DEFAULT = object()


def _gpio_field_opens(key, was, now) -> bool:
    if now == was:
        return False
    if key in GPIO_CLOSE_SWITCHES:
        return now is not False
    if key in GPIO_LOWER_ONLY:
        return gpio_limit_raised(key, was, now)
    if key in GPIO_GROW_ONLY:
        if not isinstance(now, list) or not (was is None or isinstance(was, list)):
            return True                 # no list (now or before): opening
        added = list(now)
        was = was or []
        for item in was:
            if item in added:
                added.remove(item)
            elif item != GPIO_MARK_OPENS:
                return True             # 'bus', 'alt', 'busy' (or another mark) gone: opening
        return any(item not in GPIO_MARKS_CLOSE for item in added)     # 'unknown' added opens (CORE-95)
    return True


def _gpio_limit(key, value):
    """ the limit value as a number to compare (0 of remote_max_s: no limit = inf); None: not a valid limit """
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None                     # as remote_gpio/mqtt_gate read them: an int (else: opening, CORE-97)
    if value == 0 and key in GPIO_ZERO_UNLIMITED:
        return float('inf')
    return value


def gpio_limit_raised(key, was, now) -> bool:
    """ now is no lower limit than was (left out: the default; an invalid limit now: raised, before: the
    default) """
    default = GPIO_LIMIT_DEFAULT.get(key, 0)
    after = _gpio_limit(key, default if now is None else now)
    before = _gpio_limit(key, default if was is None else was)
    if after is None:
        return True
    return after > (before if before is not None else _gpio_limit(key, default))


def _sensor_released(entry) -> bool:
    return entry is True or (isinstance(entry, dict) and entry.get('remote_read') is True)


def gpio_sensor_hits(old, new) -> list:
    """ the sensor names of gpio_cfg['remote_sensors'] new releases or changes while released (a removed or
    withdrawn one: none); an unknown shape: the key itself """
    if new is None:
        return []
    if not isinstance(new, dict):
        return [GPIO_SENSORS_KEY]
    before = old if isinstance(old, dict) else {}
    return [f'{GPIO_SENSORS_KEY}.{name}' for name in sorted(new, key=str)
            if _sensor_released(new[name]) and new[name] != before.get(name)]


def gpio_local_only_hits(old, new) -> list:
    """ R72 (KOORDINATION>CORE-147 B, PRP_GPIO.md 5): what of gpio_cfg new opens for the remote GPIO - only at the
    core's computer, also with gui.remote_system: remote_read / remote_set / mqtt_read / mqtt_switch on (any value
    but False; left out = off), remote_max_s / remote_pulse_ms / mqtt_max_s raised (0 of remote_max_s = no limit,
    of the others: closed; SECURITY>CORE-97), taken_despite changed at
    all (SECURITY>CORE-95: the safest form), a sensor released. SECURITY>KOORDINATION-540 SOLL 3: while a pin is
    released (a switch of GPIO_CLOSE_SWITCHES on before or after), any change of its line (GPIO_LINE_FIELDS) moves
    the release to a line never released at the core, or turns an input into a switchable output.
    Closing stays open. Unknown shape: opens """
    if not isinstance(new, dict):
        return ['gpio_cfg']
    before = old if isinstance(old, dict) else {}
    hits = gpio_sensor_hits(before.get(GPIO_SENSORS_KEY), new.get(GPIO_SENSORS_KEY))
    for pin, conf in sorted(new.items(), key=lambda kv: str(kv[0])):
        if pin == GPIO_SENSORS_KEY:
            continue
        was = before.get(pin)
        if not isinstance(conf, dict):
            if conf != was:
                hits.append(str(pin))
            continue
        was = was if isinstance(was, dict) else {}
        for key in sorted(GPIO_CLOSE_SWITCHES):
            if key in conf and conf[key] is not False and conf[key] != was.get(key, False):
                hits.append(f'{pin}.{key}')
        for key in sorted(GPIO_LOWER_ONLY):
            if gpio_limit_raised(key, was.get(key), conf.get(key)):
                hits.append(f'{pin}.{key}')
        for key in sorted(GPIO_GROW_ONLY):
            if conf.get(key, None) != was.get(key, None) or (key in conf) != (key in was):
                hits.append(f'{pin}.{key}')
        if _gpio_released(was) or _gpio_released(conf):         # SOLL 3: the line of a released pin
            hits.extend(f'{pin}.{key}' for key in sorted(GPIO_LINE_FIELDS)
                        if conf.get(key, None) != was.get(key, None) or (key in conf) != (key in was))
    return hits


def gpio_device_hits(old, new) -> list:
    """ 'pin.field' of every change of gpio_cfg that opens something (see above); [] = only closing ones """
    if not isinstance(new, dict):
        return ['gpio_cfg']
    before = old if isinstance(old, dict) else {}
    hits = gpio_sensor_hits(before.get(GPIO_SENSORS_KEY), new.get(GPIO_SENSORS_KEY))
    for pin, conf in sorted(new.items(), key=lambda kv: str(kv[0])):
        if pin == GPIO_SENSORS_KEY:
            continue
        was = before.get(pin)
        if not isinstance(conf, dict):
            if conf != was:
                hits.append(str(pin))
            continue
        was = was if isinstance(was, dict) else {}
        for key in sorted(set(conf) | set(was), key=str):
            if key not in conf:
                if key not in GPIO_CLOSE_SWITCHES:      # a remote switch left out is off; any other field left
                    hits.append(f'{pin}.{key}')         # out falls back to a default (taken_despite: CORE-93)
                continue
            if key not in was and _gpio_new_default(key, conf[key]):
                continue                                # CORE-258 B: a name field new with its empty default
            if _gpio_field_opens(key, was.get(key), conf.get(key)):
                hits.append(f'{pin}.{key}')
    return hits


def onewire_device_hits(old, new) -> list:
    """ 1wire_cfg: the 1-Wire bus of this computer (KOORDINATION>CORE-147): every value set from the net opens;
    a sensor removed: always allowed """
    if not isinstance(new, dict):
        return ['1wire_cfg']

    def leaves(node, path=()):
        if isinstance(node, dict):
            for key, item in node.items():
                yield from leaves(item, path + (str(key),))
        else:
            yield path, repr(node)                  # an emptied dict is no leaf: nothing set

    before = set(leaves(old if isinstance(old, dict) else {}))
    return sorted({'.'.join(p) for p, v in leaves(new) if (p, v) not in before})


# ------------------------------------------- own automation rules: GPIO and radio (SECURITY>KOORDINATION-527 MUSS 2)
# A rule with a GPIO output or radio action switches hardware past the remote GPIO line (no ALT/unknown/collision
# lock) and, with an mqtt trigger, from Home Assistant. From the net a rule that has such an action needs
# gui.remote_system when it is added, changed or switched on; switching off, deleting and a rule without one stay
# free. mqtt_radio_ok (F13, 'MQTT may transmit') is a release: from the net only with gui.remote_system and a
# notice (D13.18, user line N172 "switch + warning + audit, no lock"; before: CORE_ONLY).
AUTOMATION_AREA = 'automation_rules_cfg'
# an allow-list (SECURITY>CORE-100 KANN 1): every other action type - gpio_*, RADIO_ACTIONS, a new or unknown
# one - counts as hardware. dx_mode too, in both directions: ending the DX mode lets beacons, forward and transfers
# on the radio ports run again (SECURITY>CORE-101/-102, decided by KOORDINATION>CORE-149)
AUTOMATION_SOFT_ACTIONS = frozenset({'var', 'sysop_msg', 'mqtt_publish', 'text_variant'})


def _soft_action(act) -> bool:
    return isinstance(act, dict) and act.get('type') in AUTOMATION_SOFT_ACTIONS


def rule_hardware(rule) -> bool:
    """ the rule has an action not in AUTOMATION_SOFT_ACTIONS (GPIO, radio, unknown); an unknown shape: True """
    if not isinstance(rule, dict):
        return True
    actions = rule.get('actions', [])
    if not isinstance(actions, list):
        return True
    return not all(_soft_action(act) for act in actions)


def _without_switch(rule) -> dict:
    return {k: v for k, v in rule.items() if k != 'enabled'} if isinstance(rule, dict) else {}


def rule_change(old, new) -> tuple:
    """ (core_only, remote_system) of a rule old (None: new) -> new from the net """
    was = old if isinstance(old, dict) else None
    if not isinstance(new, dict):
        return True, True
    if mqtt_release_on(was, new):
        return False, True                  # D13.18: the release needs gui.remote_system (was core only)
    if not rule_hardware(new):
        return False, False
    core = False
    closing = (was is not None and isinstance(new, dict) and _without_switch(new) == _without_switch(was)
               and (new.get('enabled') is not True or was.get('enabled') is True))
    return core, not closing


def mqtt_release_on(old, new) -> bool:
    """ D13.18: new switches 'MQTT may transmit' on (or keeps a value old did not have) """
    if not isinstance(new, dict) or not new.get('mqtt_radio_ok'):
        return False
    return not (isinstance(old, dict) and old.get('mqtt_radio_ok') is True and new.get('mqtt_radio_ok') is True)


def _rules_by_id(area_value) -> dict:
    rules = area_value.get('rules') if isinstance(area_value, dict) else None
    return {str(r.get('id')): r for r in rules if isinstance(r, dict)} if isinstance(rules, list) else {}


def automation_cfg_hits(old, new) -> tuple:
    """ ([core_only rule ids], [remote_system rule ids]) of cfg.set automation_rules_cfg; unknown shape: core """
    rules = new.get('rules') if isinstance(new, dict) else None
    if not isinstance(rules, list):
        return ['automation_rules_cfg'], []
    before = _rules_by_id(old)
    core, remote = [], []
    for rule in rules:
        rid = str(rule.get('id')) if isinstance(rule, dict) else '?'
        c, r = rule_change(before.get(rid), rule)
        if c:
            core.append(rid)
        if r:
            remote.append(rid)
    return core, remote


def _stored_rule(rule_id):
    return _rules_by_id(_stored(AUTOMATION_AREA)).get(str(rule_id))


def _automation_rule(name):
    def rule(args, rec):
        """ automation.rules_add / rules_update / rules_switch_on from the net """
        if name == 'automation.rules_switch_on':
            old = _stored_rule(args.get('rule_id'))
            return REMOTE_SYSTEM_TEXT if old is None or rule_hardware(old) else ''
        old = _stored_rule(args.get('rule_id')) if name == 'automation.rules_update' else None
        core, remote = rule_change(old, args.get('rule'))
        if core:
            return CORE_ONLY_TEXT
        return REMOTE_SYSTEM_TEXT if remote else ''
    return rule


DEVICE_RULES = {'port_cfgs': port_device_hits, 'gpio_cfg': gpio_device_hits, '1wire_cfg': onewire_device_hits,
                AUTOMATION_AREA: lambda old, new: automation_cfg_hits(old, new)[1]}


def _stored(area):
    from core.ui_port.cfg_port import _cfg
    return _cfg().get_area(area)[1]


# SECURITY>PRP-66 TEIL 2 (CORE-72 "cfg.set is no way around REMOTE_SYSTEM"): PRP RUN_COMMAND starts programs on this
# computer, asked for over PRP-Admin also by a third station. Switching it on, a new whitelist entry or any other
# admin_run_cmd* change from the net: only with gui.remote_system. Switching off and removing entries (an empty
# whitelist runs nothing, N41): always.
PRP_RUN_CMD_AREA = 'prp_cfg'
PRP_RUN_CMD_PREFIX = 'admin_run_cmd'
PRP_RUN_CMD_SWITCH = 'admin_run_cmd'
PRP_RUN_CMD_LIST = 'admin_run_cmd_whitelist'


def _run_list(value) -> set:
    if not isinstance(value, (list, tuple)):
        return set() if value in (None, '', [], ()) else {repr(value)}      # junk counts as an entry
    return {str(item).strip() for item in value}


def run_cmd_widened(old, new) -> bool:
    """ True when new (a prp_cfg value) opens RUN_COMMAND further than old. Any doubt: True (fail-closed) """
    if not isinstance(new, dict):
        return False
    old = old if isinstance(old, dict) else {}
    for key, value in new.items():
        if not (isinstance(key, str) and key.startswith(PRP_RUN_CMD_PREFIX)):
            continue
        before = old.get(key)
        if key == PRP_RUN_CMD_SWITCH:
            if value is not False and before is not True and value != before:
                return True                 # off -> on (or anything but exactly False)
        elif key == PRP_RUN_CMD_LIST:
            if _run_list(value) - _run_list(before):
                return True                 # a new entry
        elif value != before:
            return True                     # a later admin_run_cmd* setting: changed is widened
    return False


def _cfg_rule(name):
    def rule(args, rec):
        """ web.gui only narrower (SKIZZE §4); a program, file or device of this computer: REMOTE_SYSTEM (CORE-72);
        cfg.set, cfg.set_many and the facade setters (FACADE_ITEMS). Every item is looked at: a CORE_ONLY one
        later in a set_many wins over a REMOTE_SYSTEM one before it (remote_system clears only that) """
        remote = ''
        for area, old, value in _items3(name, args):
            why = _cfg_item_rule(area, old, value)
            if why and why != REMOTE_SYSTEM_TEXT:
                return why
            remote = remote or why
        return remote
    return rule


def _cfg_item_rule(area, old, value) -> str:
    if area in CORE_ONLY_AREAS:
        return f'{CORE_ONLY_TEXT} (from the net: {CORE_ONLY_AREAS[area]})'
    if opening_local_only(area, old, value) or (area == 'gpio_cfg' and gpio_local_only_hits(old, value)):
        return CORE_ONLY_TEXT               # OPEN_LOCAL_ONLY: switched on at the core's computer only
    if area == PRP_AREA and new_leaves(old, value, _is_shell_key):
        return CORE_ONLY_TEXT               # the console: never from the net, also with remote_system
    if area == AUTOMATION_AREA and automation_cfg_hits(old, value)[0]:
        return CORE_ONLY_TEXT               # a rules value of an unknown shape
    if area == 'web':
        why = area_rule('web', old, value)
        if why:
            return why
    if area == PRP_RUN_CMD_AREA and run_cmd_widened(old, value):
        return REMOTE_SYSTEM_TEXT           # RUN_COMMAND starts programs here (SECURITY>PRP-66 TEIL 2)
    files, _net = cfg_hits(area, old, value)
    if [k for k in files if not _closing(area, k, value)]:
        return REMOTE_SYSTEM_TEXT
    if area in DEVICE_RULES and DEVICE_RULES[area](old, value):
        return REMOTE_SYSTEM_TEXT
    return ''


# PRIO 104 (spec prp.md D.2, SECURITY>PRP-64 MUSS 2): the PRP console is switched on at the core's computer only -
# with gui.remote_system on as well, else one remote login would open a second, wider one
PRP_AREA = 'prp_cfg'
PRP_SHELL_PREFIX = 'admin_shell'


def _is_shell_key(key) -> bool:
    return isinstance(key, str) and key.startswith(PRP_SHELL_PREFIX)


def _cfg_secret(key) -> bool:
    from core.ui_port.leaks import SECRET_KEY
    return isinstance(key, str) and bool(SECRET_KEY.search(key))


def _endpoint_hits(area, old, value) -> list:
    """ the endpoint fields the client changes in area, but a CLOSE_ALWAYS switch it turns off (closing frees
    nothing: no step-up, no notice); web: what it opens wider (web_widened) """
    if area == 'web':
        return web_widened(old, value)
    return [k for k in cfg_hits(area, old, value)[1] if not _closing(area, k, value)]


def _cfg_step_up(name, args) -> str:
    """ CORE-72: a network endpoint (b) or a secret (SOLL 2) the client sets: 'switch' """
    for area, old, value in _items3(name, args):
        if _endpoint_hits(area, old, value) or new_leaves(*_secret_view(area, old, value), _cfg_secret) \
                or protection_off(area, old, value):
            return 'switch'
    return ''


def _secret_view(area, old, value) -> tuple:
    """ SECURITY>CORE-187: in gpio_cfg the pins are no secret (leaks.gpio_unpinned, the place rule of the redact) """
    from core.ui_port import leaks
    if area == leaks.GPIO_AREA:
        return leaks.gpio_unpinned(old), leaks.gpio_unpinned(value)
    return old, value


def _cfg_endpoints(name, args) -> list:
    return [f'{area}.{k}' for area, old, value in _items3(name, args) for k in _endpoint_hits(area, old, value)]


# R80 (SECURITY>CORE-164 MUSS): a command that carries a secret IN its arguments goes to the core only over a
# transport that may carry it (rec.plain exactly True: TLS, loopback or the switch secrets_plain) - the listener
# checks only the way out (reveal). Fail-closed: no record, no plain, an error - refused. Not standing: that is None
# without a valid step-up too, and this rule runs before the step-up. Each new entry: a reading of DEV-Security
SECRET_ARGS = {'prp.shell_key_set': ('secret',)}
SECRET_ARG_TEXT = ('secrets go to the core only over TLS, loopback or with the switch secrets_plain: this remote GUI '
                   'link runs without - the key went over the line in clear, make a new key')


def _transport_plain(rec) -> bool:
    try:
        plain = getattr(rec, 'plain', None) if rec is not None else None
        return (plain() if callable(plain) else plain) is True
    except Exception as ex:     # noqa: BLE001  fail-closed: an error is no safe transport
        log_throttled(logger, logging.WARNING, ('net_admin_plain',), f'net admin: transport check failed: {ex!r}')
        return False


def _secret_arg_rule(name):
    def rule(args, rec):
        if _transport_plain(rec):
            return ''
        try:
            from core.security import get_security
            get_security().audit('gui', 'secret_refused', by=safe_text(str(getattr(rec, 'account', '') or '?'), 12),
                                 why='no_tls', name=name)       # the name only, never the argument
        except Exception as ex:     # noqa: BLE001  the refusal stands without its audit line
            log_throttled(logger, logging.WARNING, ('net_admin_secret_audit',), f'net admin: audit: {ex!r}')
        return SECRET_ARG_TEXT
    return rule


ARG_RULES = {
    'security.remote_lock_set': _remote_lock_rule,
    'prp.admin_request': _prp_admin_rule,
    'cfg.set': _cfg_rule('cfg.set'),
    'cfg.set_many': _cfg_rule('cfg.set_many'),
    'cfg.patch': _cfg_rule('cfg.patch'),
}
ARG_RULES.update({name: _cfg_rule(name) for name in FACADE_ITEMS})
ARG_RULES.update({name: _account_rule(name) for name in ACCOUNT_CMDS})
ARG_RULES.update({name: _automation_rule(name) for name in ('automation.rules_add', 'automation.rules_update',
                                                              'automation.rules_switch_on')})
ARG_RULES.update({name: _secret_arg_rule(name) for name in SECRET_ARGS})


# R80 prp.md D.11 (table "Remote admin / Step-up"): the PRP console and remote GPIO ask the step-up per op, not
# per name (REMOTE_SYSTEM alone would be 'switch' for each). None: no rule here
PRP_KEY_COMMANDS = frozenset({'prp.shell_key_new', 'prp.shell_key_set', 'prp.shell_key_remove'})
PRP_NO_STEP_UP = frozenset({'prp.shell_client', 'prp.shell_check', 'prp.gpio_client',
                            'prp.shell_end'})     # SECURITY>PRP-105: ending only takes access away
GPIO_SWITCHING = ('set', 'pulse')


def _prp_step_up(name, args):
    if name == 'prp.shell_client_send':
        return 'always' if args.get('op') == 'open' else 'switch'      # open: the console of another station
    if name == 'prp.shell_set':
        # switching on (off -> on): the GUI sends on=True with every apply (PRP>CORE-13); a read error is off
        return 'always' if args.get('on') is True and not _prp_shell_on() else 'switch'
    if name in PRP_KEY_COMMANDS:
        return 'always'
    if name == 'prp.shell_brake_lift':
        return 'switch'
    if name == 'prp.gpio_client_send':
        return 'switch' if args.get('op') in GPIO_SWITCHING else ''
    if name in PRP_NO_STEP_UP:
        return ''
    return None


def _prp_shell_on() -> bool:
    """ the console switch of the core now; an error counts as off (the step-up 'always' then) """
    try:
        from prp.prp_shell import shell_enabled
        from prp.prp_shell.ui_port import AREA, _cfg
        return shell_enabled(_cfg().get_area(AREA)[1]) is True
    except Exception as ex:     # noqa: BLE001  fail-closed: off
        log_throttled(logger, logging.WARNING, ('net_admin_prp_shell_on',), f'net admin: console state: {ex!r}')
        return False


def _account_step_up(name, args, rec) -> str:
    """ RECHTE>CORE-9 B (F5: 'always') and C ('switch'); '' none """
    own = _base(getattr(rec, 'account', ''))
    if _rm('f5_action')(name, args, own):
        return 'always'     # (3) admin to another account, (4) a password of another admin (GUI, SYS, PRP, mail,
        #                     telnet - KOORDINATION R71); f5_action answers '' for every other name
    if name == 'userdb.sysweb_access_set' and str(args.get('password', '')):
        return 'switch'
    if name in ('userdb.entry_set', 'userdb.entry_delete', 'rights.block_list_set', 'userdb.telnet_access_set'):
        if _rm('rights_opening')(name, args):
            return 'switch'
        fields = args.get('fields') if isinstance(args.get('fields'), dict) else {}
        if name == 'userdb.entry_set' and (fields.get('sys_pw') or fields.get('bbs_pw')):
            return 'switch'
        if name == 'userdb.telnet_access_set' and args.get('password'):
            return 'switch'
    if name in CFG_WRITERS:
        for area, value in _cfg_items(name, args):          # set_many: per item (SECURITY KANN 3)
            if area in RIGHTS_AREAS and _rm('rights_opening')('cfg.set', {'area': area, 'value': value}):
                return 'switch'
        return _cfg_step_up(name, args)
    if name in FACADE_ITEMS:
        return _cfg_step_up(name, args)                     # an endpoint or a secret it sets (CORE-72)
    return ''

# ---------------------------------------------------------------------------------------------- web (area)
# KOORDINATION>CORE-158 / SECURITY>KOORDINATION-662 (N172/N173: switch, warning, step-up, audit instead of locks):
# from the net a WIDENING of the listeners web.sys, web.bbs and web.gui is allowed for an admin with step-up
# ('switch'), a notice "opens a listener" and an audit line naming the keys (no values). Narrowing is free.
# Only the switches of the remote control itself stay at the core's computer (CORE_ONLY): gui.remote_system on,
# gui.step_up off, gui.secrets_plain either way (N201). TLS files (tls_cert, tls_key): REMOTE_SYSTEM (cfg_hits).
WEB_SUBS = ('sys', 'bbs', 'gui')
WEB_OPEN_ON = ('enabled', 'allow_plain', 'behind_proxy', 'sys_actions', 'public_ok',     # False -> True: wider
               'send', 'send_bulletins', 'converse', 'reg_radio')     # who may do what (SECURITY>CORE-127 KANN 1)
WEB_OPEN_OFF = ('reg_approve',)         # True -> False: wider (registration without approval)
# SECURITY>CORE-127 SOLL 1 (fail-closed): only these keys change nothing about who reaches what; any other key
# that changes (one of a newer PoPT, a new proxy list or listener switch) counts as wider - step-up and notice,
# no lock. tests/test_cfg_patch_web_core158 holds every key of cfg/web_cfg against the lists
WEB_HARMLESS = ('aprs_map', 'map_tiles', 'map_max_age_min')
WEB_TLS_FILES = ('tls_cert', 'tls_key')     # REMOTE_SYSTEM (cfg_hits), not counted here
WEB_LIMITS_UP = ('max_gui', 'max_unauth', 'max_conn', 'max_conn_ip', 'idle_s', 'max_s', 'login_deadline_s',
                 'keepalive', 'max_body', 'max_head', 'head_timeout', 'body_timeout', 'abs_hours', 'idle_minutes')
WEB_LISTS_WIDER = ('allowed_hosts', 'private_nets')     # an entry added (or the list emptied: no limit any more)
# P100 W3-2 (9a10bf764): who reaches the System-Web (web.sys.net off / home / public) - set only at the core's
# computer: area_rule refuses any change from the net (web_sys_net_changed), the import keeps the local value
WEB_CORE_ONLY = ('net',)
GUI_META_ON = ('remote_system',)        # on from the net: never (it is the gate of the rest)
GUI_META_OFF = ('step_up',)             # off from the net: never
# N201: neither on nor off from the net; result_max (fern_gui.md §5.3, SECURITY>CORE-122 KANN 1): no change from the
# net - it bounds the core's memory for the remote GUI
GUI_META_ANY = ('secrets_plain', 'result_max')
# KOORDINATION>CORE-216: from the net only with gui.remote_system on (like the other access switches)
GUI_META_SYSTEM = ('error_addresses_plain',)
GUI_LIMITS_DOWN = WEB_LIMITS_UP         # kept for the old name
GUI_SWITCHES_OFF = WEB_OPEN_ON + GUI_META_ON
GUI_SWITCHES_ON = GUI_META_OFF


def _loopback(host) -> bool:
    try:
        from web.web_cfg import is_loopback
        return bool(is_loopback(host))
    except Exception:       # noqa: BLE001  in doubt not loopback: the change counts as wider
        return str(host or '') in ('127.0.0.1', '::1', 'localhost')


def _list_wider(a, b) -> bool:
    a = [str(x) for x in a] if isinstance(a, (list, tuple)) else []
    b = [str(x) for x in b] if isinstance(b, (list, tuple)) else []
    return bool(set(b) - set(a)) or (bool(a) and not b)


def gui_change(old, new) -> str:
    """ CORE_ONLY_TEXT if the gui dict new touches a switch of the remote control itself (GUI_META_*), else ''.
    A wider listener is no longer refused here: web_widened (step-up, notice, audit) """
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    for key in GUI_META_ANY:
        if old.get(key) != new.get(key):
            return CORE_ONLY_TEXT
    for key in GUI_META_ON:
        if new.get(key) is True and old.get(key) is not True:
            return CORE_ONLY_TEXT
    for key in GUI_META_OFF:
        if old.get(key) is True and new.get(key) is not True:
            return CORE_ONLY_TEXT
    for key in GUI_META_SYSTEM:
        if old.get(key, True) is not new.get(key, True):
            return REMOTE_SYSTEM_TEXT
    return ''


def _web_norm(sub, value) -> dict:
    """ SECURITY>CORE-131 MUSS 1: the area as the core will run it - cfg.set replaces the whole area and a key
    left out becomes its default; compared normalized, leaving a key out cannot open anything unseen """
    try:
        from cfg.web_cfg import normalize_web_area_cfg
        return normalize_web_area_cfg(sub, value)
    except Exception:       # noqa: BLE001  in doubt the raw value: an unknown key still counts as wider
        return value if isinstance(value, dict) else {}


def _sub_widened(sub, old, new) -> list:
    old = _web_norm(sub, old) if isinstance(old, dict) or sub != 'gui' else {}
    new = _web_norm(sub, new) if isinstance(new, dict) or sub != 'gui' else {}
    out = []
    for key in sorted(set(old) | set(new), key=str):
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        if key in WEB_OPEN_ON:
            wider = b is True and a is not True
        elif key in WEB_OPEN_OFF:
            wider = a is True and b is not True
        elif key in WEB_LIMITS_UP:
            wider = _num(b) is None or _num(a) is None or _num(b) > _num(a)
        elif key in WEB_LISTS_WIDER:
            wider = _list_wider(a, b)
        elif key == 'host':
            wider = not _loopback(b)
        elif key == 'port':
            wider = True                    # a listener on another port
        elif key in WEB_HARMLESS or key in WEB_TLS_FILES or (sub == 'gui' and key in GUI_META_ANY + GUI_META_ON
                                                              + GUI_META_OFF + GUI_META_SYSTEM):
            wider = False                   # a feature of the area; TLS files: cfg_hits; meta: gui_change
        else:
            wider = True                    # unknown: fail-closed (SECURITY>CORE-127 SOLL 1)
        if wider:
            out.append(f'{sub}.{key}')
    return out


def web_widened(old, new) -> list:
    """ ['sys.enabled', 'gui.host', ...] the area web new opens wider than old (old: the core's value) """
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    out = []
    for sub in WEB_SUBS:
        if sub in new or sub in old:    # a sub-area left out: its defaults (cfg.set replaces the area, MUSS 1)
            out += _sub_widened(sub, old.get(sub), new.get(sub))
    return out


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def area_rule(area: str, old, new) -> str:
    """ cfg.set / cfg.set_many / cfg.patch from a network admin: '' or the reason for one area (old: the core's
    value). web: only the switches of the remote control itself (gui_change); a wider listener is allowed with
    step-up and notice (web_widened via _endpoint_hits) """
    if area == 'web':
        if web_sys_net_changed(old, new):
            return CORE_ONLY_TEXT       # P100 (KOORDINATION): System-Web from the network - set only at the core
        return gui_change((old or {}).get('gui') if isinstance(old, dict) else None,
                          (new or {}).get('gui') if isinstance(new, dict) else None)
    return ''


_MISSING_NET, _BAD_NET = object(), object()


def web_sys_net_changed(old, new) -> bool:
    """ web.sys.net (P100 W3-2: which sources reach the System-Web) differs between old and new - added, removed or
        changed; an unreadable shape counts as changed (fail closed) """
    def net(value):
        if not isinstance(value, dict):
            return _MISSING_NET
        sys_cfg = value.get('sys', _MISSING_NET)
        if sys_cfg is _MISSING_NET:
            return _MISSING_NET
        if not isinstance(sys_cfg, dict):
            return _BAD_NET         # no dict: unreadable
        return sys_cfg.get('net', _MISSING_NET)
    before, after = net(old), net(new)
    if after is _BAD_NET:
        return True
    return before != after


# ---------------------------------------------------------------------------------------------- the decision
def error_addresses_plain() -> bool:
    """ KOORDINATION>CORE-216: gui.error_addresses_plain (default on); only exactly False is off, a read error
    too (fail-closed: masked) """
    try:
        from cfg.popt_config import POPT_CFG
        gui = (POPT_CFG.get_web_cfg() or {}).get('gui') or {}
        return not (isinstance(gui, dict) and gui.get('error_addresses_plain', True) is False)
    except Exception as ex:     # noqa: BLE001  fail-closed: masked
        log_throttled(logger, logging.WARNING, ('net_admin_err_addr',),
                      f'net admin: gui.error_addresses_plain not read: {ex!r}')
        return False


def remote_system_on() -> bool:
    """ the switch gui.remote_system (web config, area gui; DEV-Web). Off by default; a read error counts as off """
    try:
        from cfg.popt_config import POPT_CFG
        gui = (POPT_CFG.get_web_cfg() or {}).get('gui') or {}
        return isinstance(gui, dict) and gui.get('remote_system') is True
    except Exception as ex:     # noqa: BLE001  fail-closed (SKIZZE 2.2): an unreadable switch is off
        log_throttled(logger, logging.WARNING, ('net_admin_switch',), f'net admin: gui.remote_system not read: {ex!r}')
        return False


def refusal(entry, origin: str, role: str, args=None, rec=None, probe: bool = False) -> str:
    """ '' when entry may run for this client, else the reason. Never raises: an error is CORE_ONLY_TEXT.
    probe=True: may the name reach this client at all (a snapshot list, a recheck after the start) - its argument
    rules ran at the start; without probe an entry with a rule and no arguments is core_only (CORE-72 KANN 1) """
    try:
        if origin == 'local':
            return ''
        if not getattr(entry, 'local_only', True):
            return ''                   # open to the net already (the allow-list): the role check stays the caller's
        from core.ui_port.roles import rank
        if rank(role) < rank('admin'):
            return LOCAL_TEXT
        name = entry.name
        if name in CORE_ONLY:
            return CORE_ONLY_TEXT
        if name in REMOTE_SYSTEM and not remote_system_on():
            return REMOTE_SYSTEM_TEXT
        rule = ARG_RULES.get(name)
        if rule is not None and args is None and not probe:
            return CORE_ONLY_TEXT
        if rule is not None and args is not None:
            why = rule(dict(args), rec)
            if why == REMOTE_SYSTEM_TEXT and remote_system_on():
                why = ''
            if why:
                return why
        return ''
    except Exception as ex:     # noqa: BLE001  fail-closed (SKIZZE §4): an error in the decision is core_only
        log_throttled(logger, logging.WARNING, ('net_admin_refusal', getattr(entry, 'name', '?')),
                      f"net admin: {getattr(entry, 'name', '?')}: decision failed, refused: {ex!r}")
        return CORE_ONLY_TEXT


def step_up_need(entry, args=None, rec=None) -> str:
    """ 'always' (F5), 'switch' (gui.step_up), '' - for a network admin; fail-closed: an error is 'always' """
    try:
        name = entry.name
        if name in STEP_UP_ALWAYS:
            return 'always'
        need = _account_step_up(name, dict(args or {}), rec)
        if need:
            return need
        need = _prp_step_up(name, dict(args or {}))
        if need is not None:
            return need
        if name in STEP_UP:
            return 'switch'
        pred = STEP_UP_IF.get(name)
        return 'switch' if pred is not None and pred(dict(args or {})) else ''
    except Exception as ex:     # noqa: BLE001  fail-closed: ask for the password
        logger.warning(f'net admin: step-up need not decided: {ex!r}')
        return 'always'


def _ip(text):
    import ipaddress
    addr = ipaddress.ip_address(str(text).strip().strip('[]'))
    mapped = getattr(addr, 'ipv4_mapped', None)
    return mapped or addr


def own_address_hit(target, peer) -> bool:
    """ CORE-72 KANN: target (an address or a net) covers the login's peer - both normalized (IPv6 short/long,
    ::ffff:); a target that is no address: its text against the peer's; any error: True (the notice comes) """
    import ipaddress
    if not peer:
        return False
    try:
        mine = _ip(peer)
        text = str(target or '').strip()
        if '/' in text:
            net = ipaddress.ip_network(text, strict=False)
            return net.version == mine.version and mine in net
        try:
            return _ip(text) == mine
        except ValueError:
            return text.lower() == str(peer).strip().lower()     # a call or a name: no address of this login
    except Exception:       # noqa: BLE001  in doubt the notice (Security KANN)
        return True


_lock = threading.Lock()
_remote_system_said = collections.OrderedDict()     # login ids that got their first REMOTE_SYSTEM notice
SAID_MAX = 1024


RULE_ON_CMDS = ('automation.rules_add', 'automation.rules_update', 'automation.rules_switch_on')


def rule_switched_on(name, args) -> bool:
    """ D13.17: the command leaves a rule switched on (add/update with enabled True, switch_on) """
    if name == 'automation.rules_switch_on':
        return True
    rule = args.get('rule') if isinstance(args, dict) else None
    return name in RULE_ON_CMDS and isinstance(rule, dict) and rule.get('enabled', False) is True


# R83 (KOORDINATION point 7, DEV-Web review W2-1): web.sys.sys_actions on from the net stays allowed (existing
# step-up, user line "remote admin may do everything"), but the core says what it means - in the notice, the log
# and an audit line of its own (sys_actions_on), not only among the keys of remote_listener
SYS_ACTIONS_KEY = 'web.sys.sys_actions'
SYS_ACTIONS_TEXT = ' - System-Web actions are ON: a System-Web login may now run system actions of this computer'


class _Plan(tuple):
    """ (kind, text) of plan_notice, with the keys for the audit line (decided before the job runs) """
    def __new__(cls, kind, text, keys=()):
        plan = super().__new__(cls, (kind, text))
        plan.keys = list(keys)
        return plan


def plan_notice(entry, args, rec):
    """ (kind, text) of the SKIZZE §3 notice a network admin's command raises, or None - decided BEFORE the job
    is queued: it may run at once and then the stored state no longer shows the change (CORE-73 SOLL 4).
    Never raises: in doubt a notice remote_admin_action """
    try:
        name = entry.name
        account = safe_text(str(getattr(rec, 'account', '') or '?'), 12)
        kind = NOTICE_ALWAYS.get(name)
        target = ''
        if not kind:
            f5 = _rm('f5_action')(name, dict(args or {}), _base(getattr(rec, 'account', '')))
            if f5:                                      # F5 each time (SKIZZE §4, CORE-72 SOLL 1); never a password
                kind, target = f'remote_{f5}', safe_text(str((args or {}).get('call', '')), 12)
        if not kind and name in STEP_UP_ALWAYS:
            kind = 'remote_f5'
        if not kind and (name in CFG_WRITERS or name in FACADE_ITEMS):
            ends = _cfg_endpoints(name, dict(args or {}))
            if ends:                                    # a network endpoint of this computer (CORE-72 (b))
                # a listener of web opened wider (CORE-158): its own kind, the notice says it opens a listener
                web = all(e.startswith('web.') for e in ends)
                kind, target = 'remote_listener' if web else 'remote_endpoint', safe_text(','.join(ends), 80)
            offs = [o for area, old, value in _items3(name, dict(args or {})) for o in protection_off(area, old, value)]
            if offs:                                    # PROTECT_OFF: a protection switched off (R72), named too
                kind = kind or 'remote_protection_off'
                target = safe_text(','.join(ends + offs), 120)
            drops = [d for area, old, value in _items3(name, dict(args or {})) for d in data_drops(area, old, value)]
            if drops:                                   # B33: deletes data - notice and audit (old->new), no step-up
                kind = kind or 'remote_protection_off'
                target = safe_text(','.join(ends + offs + drops), 120)
                return _Plan(kind, f'Remote GUI: {name} ({target}) by {account} from the network: deletes older '
                                   f'data', drops)
        if not kind and name in CFG_WRITERS and any(
                area == PRP_RUN_CMD_AREA and run_cmd_widened(_stored(area), value)
                for area, value in _cfg_items(name, dict(args or {}))):
            kind, target = 'remote_run_cmd', 'prp_cfg.admin_run_cmd'   # RUN_COMMAND opened from the net
        if not kind and name == 'security.unban' and own_address_hit((args or {}).get('target'),
                                                                     getattr(rec, 'peer', '')):
            kind = 'remote_own_unban'                   # the login's own address (or its net) unbanned
        if not kind and name in ('automation.rules_add', 'automation.rules_update') and mqtt_release_on(
                _stored_rule((args or {}).get('rule_id')) if name == 'automation.rules_update' else None,
                (args or {}).get('rule')):
            # D13.18: 'MQTT may transmit' from the net (gui.remote_system was checked before): notice + audit
            kind = 'remote_mqtt_radio'
            rule = (args or {}).get('rule')
            target = safe_text(str((args or {}).get('rule_id') or (rule.get('id') if isinstance(rule, dict) else '')
                                   or 'new'), 40)
        if not kind and rule_switched_on(name, dict(args or {})):
            # D13.17 (user line N172: warning + audit, no lock): a rule comes on from the net at once
            kind = 'remote_rule_on'
            rule = (args or {}).get('rule')
            target = safe_text(str((args or {}).get('rule_id') or (rule.get('id') if isinstance(rule, dict) else '')
                                   or 'new'), 40)
        if not kind:
            return None
        what = f' ({target})' if target else ''
        if kind == 'remote_listener':
            text = f'Remote GUI: {name} opens a listener{what} by {account} from the network'
            if SYS_ACTIONS_KEY in ends:     # R83 (KOORDINATION point 7): said on its own, the core's warning
                text += SYS_ACTIONS_TEXT
            return _Plan(kind, text, [e[len('web.'):] for e in ends])
        return kind, f'Remote GUI: {name}{what} by {account} from the network'
    except Exception as ex:     # noqa: BLE001  in doubt the notice (fail-closed for visibility)
        log_throttled(logger, logging.WARNING, ('net_admin_plan',), f'net admin: notice not decided: {ex!r}')
        return 'remote_admin_action', f"Remote GUI: {getattr(entry, 'name', '?')} from the network"


def after_dispatch(entry, args, rec, plan=None):
    """ sends the notices of SKIZZE §3 for a queued command of a network admin (plan: plan_notice before the
    submit); never raises """
    try:
        from core.security import get_security
        name = entry.name
        account = safe_text(str(getattr(rec, 'account', '') or '?'), 12)
        if plan:
            get_security().notice('gui', plan[0], text=plan[1], severity='warn')
            keys = getattr(plan, 'keys', None)
            if keys:                                    # CORE-158: the audit line names the keys, never a value
                get_security().audit('gui', plan[0], by=account, keys=[safe_text(k, 40) for k in keys[:16]])
            if SYS_ACTIONS_KEY[len('web.'):] in (keys or ()):
                logger.warning(f'net admin: web.sys.sys_actions switched on from the network by {account}')
                get_security().audit('web', 'sys_actions_on', by=account)
        if name in REMOTE_SYSTEM:
            login = str(getattr(rec, 'id', ''))
            with _lock:
                first = login not in _remote_system_said
                _remote_system_said[login] = True
                while len(_remote_system_said) > SAID_MAX:
                    _remote_system_said.popitem(last=False)     # the oldest login (CORE-72 KANN 2)
            if first:
                get_security().notice('gui', 'remote_system_used',
                                      text=f'Remote GUI: {account} uses programs/files of this computer ({name})',
                                      severity='warn')
    except Exception as ex:     # noqa: BLE001  the command runs; a lost notice is logged, never raised
        log_throttled(logger, logging.WARNING, ('net_admin_notice',), f'net admin: notice lost: {ex!r}')
