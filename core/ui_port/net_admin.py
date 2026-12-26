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
import logging
import threading

from cfg.log_helpers import log_throttled, safe_text
from cfg.logger_config import logger

CORE_ONLY_TEXT = "only at the core's computer"
REMOTE_SYSTEM_TEXT = "needs the switch 'remote system' at the core's computer"
LOCAL_TEXT = 'only from the local user interface'

# whole names that never run for a network client, whatever the role (SKIZZE §4)
CORE_ONLY = frozenset({
})

# shell, computer, files and programs of the core's computer (SKIZZE §2.2 gui.remote_system, N173 F2)
REMOTE_SYSTEM = frozenset({
    'pipe.attach', 'pipe.detach', 'pipe.remove', 'pipe.save',      # the pipe tool starts programs
    'pipe.cfgs', 'pipe.of',
    'ext.start', 'ext.stop', 'ext.restart', 'ext.release', 'ext.end_leftover',     # external programs
    'ext.dw_conf',                      # reads a direwolf.conf at a path of the core's computer
    'ft.send', 'ft.paths',              # files of the core's computer
    'prp.file_save',                    # writes a downloaded file on the core's computer
    'cfg.import', 'cfg.export',         # a path on the core's computer (the file as content: not built yet)
    'routing.debug_bundle',             # writes a ZIP into the log folder, gives its path
    'station.dump',                     # writes a file, its path in station_dump_done
    'prp.logs_fetch',                   # writes the fetched logs into a folder of the core's computer
    'bbs.import_state',                 # the absolute mail import folder of the core's computer
})

# local_only entries the guard test would flag (argument path/file/cmd..., or dump/run/file... in the name) that
# touch no file or program of the core's computer - name: reason (SECURITY>CORE-70 SOLL A)
SAFE_REMOTE = {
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
    'security.run_checks': 'runs the setup check (reads the configuration)',
    'stats.audit_export_restart': 'restarts the configured audit export; its place is set locally only',
    'tncterm.tap_start': 'a read-only copy of a TNC port in memory',
    'ui.send': 'cmd is the AX.25 command bit',
    'chan.priv_login': 'login_cmd is the text sent over the link to the remote node',
    'dx.start': 'the DX mode on',
    'beacon.files': 'the names inside data/beacon only',
    'beacon.file_preview': 'the start of a file inside data/beacon only (file_preview confines the name)',
}

PRP_SYSTEM_SUB_OPS = frozenset({'RUN_COMMAND', 'REBOOT', 'SHUTDOWN', 'FILE_DOWNLOAD', 'FILE_CHUNK_REQ'})

# step-up (SKIZZE §5; with gui.step_up on, default off): passwords, roles, accounts, security lists, import,
# the openings of the rights, quitting PoPT and everything of REMOTE_SYSTEM
STEP_UP = frozenset({
    'userdb.prp_password_set', 'userdb.sys_password_set', 'userdb.mail_pw_set', 'userdb.mail_pw_clear',
    'userdb.telnet_access_set', 'userdb.telnet_password_clear', 'userdb.sysweb_access_set',
    'userdb.sysweb_password_clear', 'userdb.mail_access_set',
    # rights.block_list_set / entry_set / telnet_access_set / cfg glb_rights: only an opening (rights_opening);
    # rights.level_rename / level_clear open nothing (RECHTE>CORE-9 C)
    'security.cfg_set', 'security.unban', 'security.port_allow_add', 'security.port_allow_remove',
    'security.port_allow_set', 'security.reset_history', 'security.call_unblock', 'security.login_unlock',
    'security.incoming_set',
    'prp.ui_key_set', 'prp.ui_key_remove', 'udbsync.key_new', 'udbsync.key_set', 'udbsync.key_clear',
    'core.quit',
}) | REMOTE_SYSTEM
STEP_UP_ALWAYS = frozenset()            # F5 (another account admin, another admin's password): DEV-Rechte names them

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
    return REMOTE_SYSTEM_TEXT if str(args.get('sub_op', '')) in PRP_SYSTEM_SUB_OPS else ''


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


def _cfg_items(name, args):
    """ (area, new value) of cfg.set / cfg.set_many """
    if name == 'cfg.set':
        return [(args.get('area'), args.get('value'))]
    return [(item.get('area'), item.get('value')) for item in args.get('items') or () if isinstance(item, dict)]


def _cfg_rule(name):
    def rule(args, rec):
        """ the web.gui listener only narrower from the net (SKIZZE §4) """
        from core.ui_port.cfg_port import _cfg
        for area, value in _cfg_items(name, args):
            if area == 'web':
                why = area_rule('web', _cfg().get_area('web')[1], value)
                if why:
                    return why
        return ''
    return rule


ARG_RULES = {
    'security.remote_lock_set': _remote_lock_rule,
    'prp.admin_request': _prp_admin_rule,
    'cfg.set': _cfg_rule('cfg.set'),
    'cfg.set_many': _cfg_rule('cfg.set_many'),
}
ARG_RULES.update({name: _account_rule(name) for name in ACCOUNT_CMDS})


def _account_step_up(name, args, rec) -> str:
    """ RECHTE>CORE-9 B (F5: 'always') and C ('switch'); '' none """
    own = _base(getattr(rec, 'account', ''))
    if name == 'userdb.sysweb_access_set':
        if _rm('f5_action')(name, args, own):
            return 'always'                              # (3) admin to another account, (4) another admin's pw
        if str(args.get('password', '')):
            return 'switch'
    if name in ('userdb.entry_set', 'userdb.entry_delete', 'rights.block_list_set', 'userdb.telnet_access_set'):
        if _rm('rights_opening')(name, args):
            return 'switch'
        fields = args.get('fields') if isinstance(args.get('fields'), dict) else {}
        if name == 'userdb.entry_set' and (fields.get('sys_pw') or fields.get('bbs_pw')):
            return 'switch'
        if name == 'userdb.telnet_access_set' and args.get('password'):
            return 'switch'
    if name in ('cfg.set', 'cfg.set_many'):
        for area, value in _cfg_items(name, args):          # set_many: per item (SECURITY KANN 3)
            if area in RIGHTS_AREAS and _rm('rights_opening')('cfg.set', {'area': area, 'value': value}):
                return 'switch'
    return ''

# ---------------------------------------------------------------------------------------------- web.gui (area)
# the listener of the remote GUI (cfg area 'web', key 'gui'): from the net only narrower (SKIZZE §4)
GUI_LIMITS_DOWN = ('max_gui', 'max_unauth', 'max_conn', 'max_conn_ip', 'idle_s', 'max_s', 'login_deadline_s',
                   'keepalive', 'max_body')
GUI_SWITCHES_OFF = ('enabled', 'public_ok', 'allow_plain', 'remote_system')    # may go True -> False from the net
GUI_SWITCHES_ON = ('step_up',)                                                 # may go False -> True from the net


def gui_change(old, new) -> str:
    """ '' if the gui dict new is not wider than old for a network admin, else CORE_ONLY_TEXT. Wider: a switch of
    GUI_SWITCHES_OFF on, step_up off, a limit up, any other key changed or added (host, port, certificate, the
    private nets, behind_proxy ...) """
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    for key in set(old) | set(new):
        a, b = old.get(key), new.get(key)
        if a == b:
            continue
        if key in GUI_SWITCHES_OFF and b is False:
            continue
        if key in GUI_SWITCHES_ON and b is True:
            continue
        if key in GUI_LIMITS_DOWN and _num(a) is not None and _num(b) is not None and _num(b) <= _num(a):
            continue
        return CORE_ONLY_TEXT
    return ''


def _num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else None


def area_rule(area: str, old, new) -> str:
    """ cfg.set / cfg.set_many from a network admin: '' or the reason for one area (old: the core's value) """
    if area == 'web':
        return gui_change((old or {}).get('gui') if isinstance(old, dict) else None,
                          (new or {}).get('gui') if isinstance(new, dict) else None)
    return ''


# ---------------------------------------------------------------------------------------------- the decision
def remote_system_on() -> bool:
    """ the switch gui.remote_system (web config, area gui; DEV-Web). Off by default; a read error counts as off """
    try:
        from cfg.popt_config import POPT_CFG
        gui = (POPT_CFG.get_web_cfg() or {}).get('gui') or {}
        return isinstance(gui, dict) and gui.get('remote_system') is True
    except Exception as ex:     # noqa: BLE001  fail-closed (SKIZZE 2.2): an unreadable switch is off
        log_throttled(logger, logging.WARNING, ('net_admin_switch',), f'net admin: gui.remote_system not read: {ex!r}')
        return False


def refusal(entry, origin: str, role: str, args=None, rec=None) -> str:
    """ '' when entry may run for this client, else the reason. Never raises: an error is CORE_ONLY_TEXT """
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
        return 'switch' if name in STEP_UP else ''
    except Exception as ex:     # noqa: BLE001  fail-closed: ask for the password
        logger.warning(f'net admin: step-up need not decided: {ex!r}')
        return 'always'


_lock = threading.Lock()
_remote_system_said = set()             # login ids that got their first REMOTE_SYSTEM notice


def after_dispatch(entry, args, rec):
    """ the notices of SKIZZE §3 for a queued command of a network admin; never raises """
    try:
        from core.security import get_security
        name = entry.name
        account = safe_text(str(getattr(rec, 'account', '') or '?'), 12)
        kind = NOTICE_ALWAYS.get(name)
        if not kind and step_up_need(entry, args, rec) == 'always':
            kind = 'remote_f5'                          # another account admin, another admin's password (F5)
        if not kind and name == 'security.unban' and str((args or {}).get('target', '')) == str(
                getattr(rec, 'peer', '') or '\x00'):
            kind = 'remote_own_unban'                   # the login's own address unbanned
        if kind:
            get_security().notice('gui', kind, text=f'Remote GUI: {name} by {account} from the network',
                                  severity='warn')
        if name in REMOTE_SYSTEM:
            login = str(getattr(rec, 'id', ''))
            with _lock:
                first = login not in _remote_system_said
                _remote_system_said.add(login)
                if len(_remote_system_said) > 1024:
                    _remote_system_said.clear()
            if first:
                get_security().notice('gui', 'remote_system_used',
                                      text=f'Remote GUI: {account} uses programs/files of this computer ({name})',
                                      severity='warn')
    except Exception as ex:     # noqa: BLE001  the command runs; a lost notice is logged, never raised
        log_throttled(logger, logging.WARNING, ('net_admin_notice',), f'net admin: notice lost: {ex!r}')
