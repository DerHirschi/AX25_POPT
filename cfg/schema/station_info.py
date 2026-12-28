"""
Schema of the station map settings (config key 'station_info', cfg/station_info_cfg.py; P159, KOORDINATION>WEB-49,
SECURITY>KOORDINATION-716). Which access of this station the CLI command MAP shows to other users, and the public
address the sysop typed in for it. '*' in station_info.access.* is the access key (tnport_<port>, web_bbs, ...).
Default for every access: home network only (not shown). Read at every MAP: no restart.
Remote: an admin may write it; from the network every widening (public on, a new or changed address) needs the
step-up (core/ui_port/net_admin, SECURITY-716 MUSS 2). The address is never in the audit.
"""
from cfg.schema import P

ADDR_MAX = 80       # = cfg/station_info_cfg.ADDR_MAX (fnc/pub_addr.MAX_LEN); a schema module imports nothing else (pure)

GROUPS = {
    'station_info': ('Stationskarte (MAP)', 'Station map (MAP)'),
}

_OWNER = 'DEV-Web'

ENTRIES = [
    P('station_info.access.*.public', 'station_info',
      ('Öffentlich erreichbar', 'Publicly reachable'),
      ('An: MAP zeigt diesen Zugang auch fremden Nutzern. Aus (Standard): nur Heimnetz, MAP zeigt ihn nur dem '
       'Sysop.',
       'On: MAP shows this access to other users too. Off (default): home network only, MAP shows it to the '
       'sysop only.'),
      'bool', remote=True, owner=_OWNER),
    P('station_info.access.*.addr', 'station_info',
      ('Öffentliche Adresse', 'Public address'),
      ('Hostname mit TLD oder öffentliche IP-Adresse, wahlweise mit Port (telnet.example.org:10094). Wird nie '
       'aufgelöst. Adressen aus dem Heimnetz werden abgewiesen.',
       'Host name with TLD or public IP address, optional port (telnet.example.org:10094). Never resolved. '
       'Home network addresses are refused.'),
      'str', max_len=ADDR_MAX, remote=True, owner=_OWNER),
]
