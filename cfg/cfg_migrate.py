"""
Schema version and one-time migrations of the main config file (data/popt_cfg.popt).

The file carries 'cfg_schema' (int; files of older PoPT versions have none = 0).
On load (Main_CFG.__init__):
    migrate_main_cfg(config)    before the defaults are filled in:
        - schema differs from CFG_SCHEMA -> copy of the config files to data/backup/ first
        - migration steps up to CFG_SCHEMA, each at most once: the file lists the steps that ran
          (STEPS_KEY). A downgrade lowers 'cfg_schema' (an older version writes its own number) but
          keeps the unknown list, so a new upgrade does not run a step again and does not undo what
          the sysop set after it (U-5: bbs_main.auto_conn=False stays). A file without the list
          counts every step up to its schema as done.
        - a file of a newer PoPT (schema > CFG_SCHEMA) is kept as it is: unknown keys
          stay in the file
    merge_defaults(default, value)   per config key: missing keys get their default,
        nested records (dicts with str keys) are merged recursively, unknown keys stay

Rules for a new step: raise CFG_SCHEMA, add a function to _STEPS, never rely on keys
added by a later step, keep it idempotent (a very old version may drop the step list).
"""
from cfg.cfg_backup import make_backup
from cfg.logger_config import logger

CFG_SCHEMA = 6
SCHEMA_KEY = 'cfg_schema'
STEPS_KEY = 'cfg_steps_done'    # numbers of the migration steps that ran on this file (U-5)
# Top keys that older PoPT versions used and that are dropped on load.
# Every other key that this version does not know is kept (downgrade safety, B8).
OBSOLETE_KEYS = ('pms_main', 'pms_home_bbs', 'pipe_cfg')


def file_schema(config: dict) -> int:
    value = config.get(SCHEMA_KEY, 0)
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return 0


def _step_1_legacy_bbs(config: dict):
    """ Old BBS keys (B15): 'pms_main' -> 'bbs_main', 'home_bbs_cfg' -> 'fwd_bbs_cfg' """
    pms = config.pop('pms_main', None)
    if isinstance(pms, dict) and not isinstance(config.get('bbs_main'), dict):
        config['bbs_main'] = dict(pms)
    bbs = config.get('bbs_main')
    if isinstance(bbs, dict) and 'home_bbs_cfg' in bbs:
        home = bbs.pop('home_bbs_cfg')
        fwd = dict(home) if isinstance(home, dict) else {}
        current = bbs.get('fwd_bbs_cfg')
        if isinstance(current, dict):
            fwd.update(current)         # entries of the newer key win
        bbs['fwd_bbs_cfg'] = fwd


def _step_2_port_groups(config: dict):
    """ Dual-Port -> port group (DEV-AX25, N35): 'dualPort_cfg' -> 'portGroup_cfg' once, if there is no
    port group yet. 'dualPort_cfg' stays: an older PoPT version reads it (Main_CFG.set_portGroup_CFG
    keeps it in step). Idempotent: a downgrade + upgrade finds 'portGroup_cfg' and changes nothing. """
    if config.get('portGroup_cfg'):
        return
    dual = config.get('dualPort_cfg')
    if not isinstance(dual, dict) or not dual:
        return
    try:
        # a broken single entry is left out there (warning), the others are taken over
        from ax25.ax25_ports.port_group import portgroup_cfg_from_dualport
        config['portGroup_cfg'] = portgroup_cfg_from_dualport(dual)
    except Exception as ex:
        # never block the start: no port groups now; schema stays below 2, so the step runs
        # again on the next start (review R16 S5)
        logger.warning('Main CFG: Dual-Port -> port group takeover failed, ports work alone: {!r}'.format(ex))
        config['portGroup_cfg'] = {}
        return False
    return True


def _step_3_keep_igate_is_to_rf(config: dict):
    """ WZ4b (DEV-APRS): the factory value of 'igate_is_to_rf' became False. A file of an older
    version that has no value yet keeps the old factory value True, so merge_defaults does not
    change an existing config. A new config has the defaults already (set before the migration).
    Idempotent: a value that is there stays. """
    igate = config.get('aprs_igate')
    if igate is None:
        config['aprs_igate'] = {'igate_is_to_rf': True}     # merge_defaults adds the other keys
    elif isinstance(igate, dict) and 'igate_is_to_rf' not in igate:
        igate['igate_is_to_rf'] = True


# ---- Step 4: rights factory values N54 (DEV-Rechte) -------------------------------------------------
# R2a-1 (user decision): stations with a PRP password had PRP admin after the PRP login whatever their level
# (automatic grant, removed by N54). The UserDB pass keeps that for them once: level entries -> 'admin',
# custom rights -> + 'prp_admin'; the calls are listed in the log and in data/rights_n54_report.txt.
# key in glb_rights: work for the UserDB, done once when the UserDB is loaded (UserDB/rights_freeze.py)
N54_USERDB_TASK = 'n54_userdb'
_OLD_GUEST = ['QUIT', 'BYE', 'HELP', '?', 'Q']        # factory 'guest' before N54 (= CLI_DEF_CMD_BASIC)


def _step_4_rights_n54(config: dict):
    """ N54 (user decision): unknown stations are guests with the TNN-like read-only commands, admin rights
    only after the login, PRP admin only for 'admin'. Known stations keep their rights (R2a-3).
    Here only the config tables; the entries of the user DB are done by the UserDB on load (task key).
    Idempotent: a second run finds 'guest' as default and the new tables and changes nothing.
    Order (U-1): this step runs before Main_CFG._migrate_cli_rights (v15 adds TNN commands to 'guest', T1);
    only then the old quit/help guest table is still recognised (tests/test_rights_u1_upgrade.py). """
    from cli.cli_const import CLI_GUEST_CMDS, CLI_TELNET_GUEST_CMDS, CLI_MINIMAL_CMDS
    glb = config.get('glb_rights')
    if not isinstance(glb, dict):
        # a file without rights settings: its stations had the old factory default 'basic'
        glb = config['glb_rights'] = {'default_level': 'basic'}
    levels = config.get('right_level_tab')
    if not isinstance(levels, dict):
        levels = None                       # filled with the new factory table by the defaults
    freeze = ''
    guest = levels.get('guest') if levels else None
    guest_replaced = False
    if isinstance(guest, dict) and guest.get('no_login') == _OLD_GUEST:
        guest['no_login'] = list(CLI_GUEST_CMDS)
        guest_replaced = True
    elif isinstance(guest, dict):
        logger.info('Main CFG: N54: rights level guest was changed by the sysop - kept as it is')
    # the old factory 'guest' (quit/help) was in force: replaced now, or no table stored at all
    old_guest = guest_replaced or levels is None
    old_default = glb.get('default_level', 'basic')
    if old_default == 'basic':
        glb['default_level'] = 'guest'
        freeze = 'basic'                    # known stations without own rights keep 'basic'
    elif old_default == 'guest' and old_guest:
        # U-1 (Lücken-Audit R42 Teil 6, KOORDINATION>RECHTE-22): a node the sysop closed (default 'guest' = quit/help)
        # stays closed - unknown stations get 'minimal', not the new, much bigger 'guest' table
        glb['default_level'] = 'minimal'
        freeze = 'minimal'                  # they had the old guest commands, they keep them
        logger.warning("Main CFG: N54: default level was 'guest' (only quit/help) - now 'minimal', so the node "
                       "stays closed for unknown stations; the new 'guest' level (read-only node commands) "
                       "is there to choose in the rights editor")
    # the old rights manager wrote 'prp_admin' into with_login of every level on each start: a table with it
    # comes from the time of the automatic PRP admin grant (a new config never has it)
    auto_grant_era = False
    if levels is not None:
        if not isinstance(levels.get('minimal'), dict):
            levels['minimal'] = {'no_login': list(CLI_MINIMAL_CMDS), 'with_login': []}   # old guest + TIME/STAT
        if not isinstance(levels.get('telnet_guest'), dict):
            # R-M2: the anonymous telnet guest had the fixed level 'guest' (L3), now a level of its own
            levels['telnet_guest'] = {'no_login': list(CLI_TELNET_GUEST_CMDS), 'with_login': []}
        for name, rights in levels.items():
            if not isinstance(rights, dict):
                continue
            with_login = rights.get('with_login')
            if isinstance(with_login, list) and 'prp_admin' in with_login:
                auto_grant_era = True
                if name != 'admin':
                    with_login.remove('prp_admin')
    else:
        auto_grant_era = True               # an old file without a rights table: the grant was active too
    keep_prp = auto_grant_era
    if freeze or old_guest or keep_prp:
        glb[N54_USERDB_TASK] = dict(freeze_level=freeze, guest_to_minimal=old_guest,
                                    prp_users_keep_admin=keep_prp, old_default_level=old_default)
    logger.info('Main CFG: N54 rights: default level {} -> {}, task for the user DB: {}'.format(
        old_default, glb.get('default_level'), glb.get(N54_USERDB_TASK)))


def _step_5_bbs_auto_conn_on(config: dict):
    """ R42 block A (DEV-Koordination / DEV-BBS): the BBS switch 'auto_conn' (Allow Outgoing Connects) is the
    master switch for outgoing forward calls now. Until R42 it had no effect and its factory value was False.
    It is never switched here (U-5, KOORDINATION>CONFIG-47): PoPT 2.127.11 drops unknown keys on save (also
    cfg_schema and cfg_steps_done), so after 2.127.11 -> new -> 2.127.11 -> new a stored False of the sysop
    could not be told from the old factory value. Instead: a stored value other than True with forward
    partners gives a WARNING and a monitor notice (switch it on in the BBS settings). A missing key gets the
    factory value True from the defaults. """
    bbs = config.get('bbs_main')
    if isinstance(bbs, dict) and 'auto_conn' in bbs and bbs['auto_conn'] is not True and bbs.get('fwd_bbs_cfg'):
        logger.warning('Main CFG: BBS outgoing connects (auto_conn) are off: no forward call goes out. It is the '
                       'master switch for the forward now; switch it on in the BBS settings if wanted')
        from cfg import cfg_notices
        cfg_notices.add('cfg_note_auto_conn_off')


# per_service values of the new service 'gui' (R66), frozen as they were then (core/security/rules.RULE_DEFS): a
# stored security config has per_service as it was saved, which replaces the defaults
# (core/security/config.normalize_security_cfg), so a new service would never get its own values
GUI_RULE_VALUES_6 = {
    'login_fail': {'count': 3, 'window': 3600, 'mode': 'ban'},
    'http_abuse': {'count': 10, 'window': 60, 'mode': 'ban'},
}


def _step_6_security_gui_service(config: dict):
    """ R66 (remote GUI listener S3.1, SECURITY>KOORDINATION-373): the rules got per_service values for the new
    service 'gui' (login_fail bans 3 per hour, http_abuse bans 10 per 60 s). A stored per_service of an older file
    replaces the defaults and has no 'gui' - before R66 no sysop could have set or deleted one - so the factory
    values are added there once. Only missing entries; nothing the sysop set is changed. """
    sec = config.get('security')
    rules = sec.get('rules') if isinstance(sec, dict) else None
    if not isinstance(rules, dict):
        return
    for rule_id, values in GUI_RULE_VALUES_6.items():
        stored = rules.get(rule_id)
        per = stored.get('per_service') if isinstance(stored, dict) else None
        if isinstance(per, dict) and 'gui' not in per:
            per['gui'] = dict(values)
            logger.info(f'Main CFG: security rule {rule_id}: own values for the new service gui added')


# schema reached after the step -> step
_STEPS = (
    (1, _step_1_legacy_bbs),
    (2, _step_2_port_groups),
    (3, _step_3_keep_igate_is_to_rf),
    (4, _step_4_rights_n54),
    (5, _step_5_bbs_auto_conn_on),
    (6, _step_6_security_gui_service),
)


def all_steps() -> list:
    """ the step list of a new config (every step of this version) """
    return [schema for schema, _step in _STEPS]


def steps_done(config: dict, old: int) -> set:
    """ Steps that ran on this file: its list (numbers of a newer version stay) and, for a file of a
    version before the list, every step up to its schema. A file without schema (PoPT before the schema,
    or a damaged one) is migrated from the start; a list in it does not count. """
    stored = config.get(STEPS_KEY)
    done = set()
    if old > 0 and isinstance(stored, (list, tuple)):
        done = {n for n in stored if isinstance(n, int) and not isinstance(n, bool) and n > 0}
    done.update(schema for schema, _step in _STEPS if schema <= old)
    return done


def migrate_main_cfg(config: dict, backup=True) -> dict:
    """
    Migrates the loaded main config in place and sets its schema to CFG_SCHEMA.
    Returns dict(old=<schema of the file>, backup=<backup dir or ''>).
    """
    old = file_schema(config)
    backup_dir = ''
    if old != CFG_SCHEMA and backup:
        backup_dir = make_backup(tag='schema{}-{}'.format(old, CFG_SCHEMA))
        logger.info('Main CFG: schema {} -> {}, backup of the config files: {}'.format(
            old, CFG_SCHEMA, backup_dir))
    if old > CFG_SCHEMA:
        logger.warning('Main CFG: config file of a newer PoPT version (schema {} > {}); '
                       'unknown settings are kept'.format(old, CFG_SCHEMA))
    done = steps_done(config, old)
    reached = CFG_SCHEMA
    for schema, step in _STEPS:
        if schema in done:
            continue
        if step(config) is False:
            # step failed: the file keeps the schema before it, the step runs again next start
            reached = min(reached, schema - 1)
        else:
            done.add(schema)
    config[SCHEMA_KEY] = reached
    config[STEPS_KEY] = sorted(done)
    return dict(old=old, backup=backup_dir)


def _is_record(default) -> bool:
    # dicts with fixed str keys; maps like {port_id: ...} or {1..12: F-text} are no records
    return isinstance(default, dict) and bool(default) and all(isinstance(k, str) for k in default)


def merge_defaults(default, value):
    """ value completed with the default keys; nested records recursively; unknown keys stay. """
    if not isinstance(default, dict) or not default:
        return value
    if not isinstance(value, dict):
        return default
    result = dict(value)
    for key, def_value in default.items():
        if key not in value:
            result[key] = def_value
        elif _is_record(def_value):
            result[key] = merge_defaults(def_value, value[key])
    return result
