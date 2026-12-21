"""
Schema of the DX alarm settings of the MH list (config key 'mh_cfg', cfg/default_config.getNew_MH_cfg,
read by ax25/ax25_util/ax25MHList.py). Alarm history lists are runtime data, not in the schema.
"""
from cfg.schema import P

GROUPS = {
    'mh': ('MH-Liste und DX-Alarm', 'MH list and DX alarm'),
}

_OWNER = 'DEV-Statistik'

ENTRIES = [
    P('mh_cfg.parm_new_call_alarm', 'mh', ('Alarm bei neuer Station', 'Alarm on a new station'),
      ('DX-Alarm, wenn eine Station zum ersten Mal gehört wird.', 'DX alarm when a station is heard for the first time.'),
      'bool', remote=True, owner=_OWNER),
    P('mh_cfg.parm_distance_alarm', 'mh', ('Alarm ab Entfernung', 'Alarm from distance'),
      ('DX-Alarm, wenn eine Station mindestens so weit entfernt ist, 0 = aus.',
       'DX alarm when a station is at least this far away, 0 = off.'),
      'int', range=(0, 20000), unit='km', remote=True, owner=_OWNER),
    P('mh_cfg.parm_lastseen_alarm', 'mh', ('Alarm nach Pause', 'Alarm after a pause'),
      ('DX-Alarm, wenn eine Station so viele Tage nicht gehört wurde, 0 = aus.',
       'DX alarm when a station has not been heard for this many days, 0 = off.'),
      'int', range=(0, 3650), unit='d', remote=True, owner=_OWNER),
    P('mh_cfg.parm_alarm_ports', 'mh', ('Alarm-Ports', 'Alarm ports'),
      ('Ports, auf denen der DX-Alarm gilt.', 'Ports the DX alarm applies to.'),
      'list', item_type='port_id', remote=True, owner=_OWNER),
]
