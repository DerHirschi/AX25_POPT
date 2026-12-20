"""
Schema version and one-time migrations of the main config file (data/popt_cfg.popt).

The file carries 'cfg_schema' (int; files of older PoPT versions have none = 0).
On load (Main_CFG.__init__):
    migrate_main_cfg(config)    before the defaults are filled in:
        - schema differs from CFG_SCHEMA -> copy of the config files to data/backup/ first
        - migration steps up to CFG_SCHEMA (each step is idempotent)
        - a file of a newer PoPT (schema > CFG_SCHEMA) is kept as it is: unknown keys
          stay in the file, the newer version runs its steps again after an upgrade
    merge_defaults(default, value)   per config key: missing keys get their default,
        nested records (dicts with str keys) are merged recursively, unknown keys stay

Rules for a new step: raise CFG_SCHEMA, add a function to _STEPS, never rely on keys
added by a later step, keep it idempotent (a downgrade + upgrade runs it twice).
"""
from cfg.cfg_backup import make_backup
from cfg.logger_config import logger

CFG_SCHEMA = 3
SCHEMA_KEY = 'cfg_schema'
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


# schema reached after the step -> step
_STEPS = (
    (1, _step_1_legacy_bbs),
    (2, _step_2_port_groups),
    (3, _step_3_keep_igate_is_to_rf),
)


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
    reached = CFG_SCHEMA
    for schema, step in _STEPS:
        if old < schema and step(config) is False:
            # step failed: the file keeps the schema before it, the step runs again next start
            reached = min(reached, schema - 1)
    config[SCHEMA_KEY] = reached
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
