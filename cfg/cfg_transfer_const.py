"""
Names of cfg/cfg_transfer.py that the settings page needs (R60): the import modes and the sections of an export.
Constants only, standard library only, pure at import (tests/test_import_allowed_pure.py); cfg/cfg_transfer.py
keeps the names.
"""
from collections import OrderedDict

MODE_MERGE = 'merge'
MODE_REPLACE = 'replace'
MODES = (MODE_MERGE, MODE_REPLACE)

# Section name -> config keys. Order is the order shown to the user.
SECTIONS = OrderedDict([
    ('stations', ('stat_cfgs',)),
    ('ports',    ('port_cfgs', 'block_list')),
    ('beacons',  ('beacon_tasks',)),
    ('digi',     ('digi_cfg',)),
    ('dualport', ('dualPort_cfg', 'portGroup_cfg')),
    ('pipes',    ('pipe_cfgs',)),
    ('mcast',    ('mcast_cfg',)),
    ('bbs',      ('bbs_main', 'pms_signatures', 'pms_quote', 'pms_footer', 'bbs_mail_servers')),
    # message center: cfg/pms_compose_cfg.py; mail footer: cfg/pms_footer_cfg.py (PRIO 90)
    ('aprs',     ('aprs_ais', 'aprs_igate', 'aprs_digi', 'aprs_srv')),
    ('routing',  ('routing',)),
    ('security', ('security',)),
    ('web',      ('web',)),         # allow_plain is never imported (local GUI only, N51)
    ('notify',   ('notify',)),      # notifications (core/notify); a bot token only with secrets (SECRET_KEY)
    # MQTT / Home Assistant (PRIO 107): the broker password only with secrets; an import keeps broker, login,
    # prefix and the switches local (cfg/schema LOCAL_FIELDS)
    ('mqtt',     ('mqtt_cfg',)),
    ('rights',   ('glb_rights', 'right_level_tab', 'prp_cfg')),
    ('gpio',     ('gpio_cfg', '1wire_cfg')),
    ('automation', ('automation_rules_cfg',)),    # own rules: checked by automation/rules_store.for_import
    ('extproc',  ('ext_process',)),
    ('gui',      ('gui_main_parm',)),
    ('general',  ('mh_cfg', 'log_cfg', 'unit_cfg', 'rx_echo_cfg', 'cli_alias', 'converse', 'ft_cfg',
                  'shutdown_cfg', 'guestbook', 'net_inventory', 'dx_mode_cfg', 'planner_cfg',
                  'printer_cfg', 'stat_audit_export', 'route_audit_cfg', 'stat_compaction', 'sd_mode_cfg',
                  'station_info',       # P159: never exported nor imported (cfg_transfer NOT_EXPORTED_SUBKEYS)
                  'plot_export_cfg')),  # PRIO 184 rest e: the timed plot export tasks
    ('database', ('db_cfg', 'db_maint_cfg')),     # password only with secrets (SECRET_KEY)
])
