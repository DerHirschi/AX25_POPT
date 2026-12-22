"""
Schema of the converse (config key 'converse', cfg/converse_cfg.py, DEV-Converse).

Remote (PRP, later web) only for the user rate limit: host links dial other stations, change the
identity of this host in the network and the protocol trace shows private messages, so they stay
local. Changes take effect at once when the writer calls LocalConverse.reload_cfg() (the settings
tab and CONV C/H/S do); otherwise at the next start.

Not described yet (asked DEV-Config, B-0241): host_links (a table of dicts, at most
MAX_HOST_LINKS) and host_limits (optional overrides, keys of HOST_LIMIT_RANGES); the hostname
pattern is checked by cfg.converse_cfg.normalize_hostname.
"""
from cfg.converse_cfg import LIMITS
from cfg.schema import P

GROUPS = {
    'converse':      ('Converse', 'Converse'),
    'converse.host': ('Converse: Host-Links', 'Converse: host links'),
}

_OWNER = 'DEV-Converse'
HOSTNAME_LEN = 9            # cfg.converse_cfg._HOSTNAME_RE: 4..9 characters

ENTRIES = [
    P('converse.rate_lines', 'converse', ('Zeilen je Zeitfenster', 'Lines per window'),
      ('Drossel: so viele Zeilen darf ein Nutzer je Zeitfenster schreiben, 0 = aus.',
       'Rate limit: lines a user may write per window, 0 = off.'),
      'int', range=LIMITS['rate_lines'], remote=True, owner=_OWNER),
    P('converse.rate_window', 'converse', ('Zeitfenster', 'Window'),
      ('Länge des Zeitfensters der Drossel.', 'Length of the rate limit window.'),
      'int', range=LIMITS['rate_window'], unit='s', remote=True, owner=_OWNER),
    P('converse.trace', 'converse', ('Protokoll-Mitschnitt', 'Protocol trace'),
      ('Zeigt alle Zeilen der Host-Links in Kanal 32767, auch private Nachrichten. Nur zur Fehlersuche.',
       'Shows all lines of the host links in channel 32767, private messages too. For debugging only.'),
      'bool', owner=_OWNER),
    P('converse.host_enabled', 'converse.host', ('Host-Links ein', 'Host links on'),
      ('Hauptschalter: verbindet den Converse mit den eingetragenen Partnern (TNN, PoPT).',
       'Master switch: links the converse with the configured partners (TNN, PoPT).'),
      'bool', owner=_OWNER),
    P('converse.hostname', 'converse.host', ('Hostname', 'Host name'),
      ('4 bis 9 Zeichen a-z 0-9 . -, mindestens ein Buchstabe; leer = Node-Rufzeichen.',
       '4 to 9 characters a-z 0-9 . -, at least one letter; empty = node call.'),
      'str', max_len=HOSTNAME_LEN, owner=_OWNER),
    P('converse.host_ssid', 'converse.host', ('SSID beim Wählen', 'SSID when dialing'),
      ('SSID des Node-Rufzeichens für ausgehende Host-Links.', 'SSID of the node call for outgoing host links.'),
      'int', range=LIMITS['host_ssid'], owner=_OWNER),
    P('converse.station_call', 'converse.host', ('Converse-Station', 'Converse station'),
      ('Rufzeichen einer eigenen Station mit Typ CONV: Host-Links rufen unter ihm an. Leer = Node-Rufzeichen '
       'mit der SSID oben. Connects auf jede CONV-Station landen direkt im Converse.',
       'Call of an own station of type CONV: host links dial from it. Empty = node call with the SSID '
       'above. Connects to any CONV station go straight into the converse.'),
      'str', max_len=9, owner=_OWNER),
    P('converse.nodes_alias', 'converse.host', ('NODES-Alias', 'NODES alias'),
      ('Alias der Converse-Station im NET/ROM-Rundspruch (NODES), z. B. CONV wie bei xnet. Leer (ab Werk) = '
       'nicht melden. Nur mit Converse-Station; ein eigener Eintrag in der Routing-Liste „lokal“ hat Vorrang.',
       'Alias of the converse station in the NET/ROM broadcast (NODES), e.g. CONV as with xnet. Empty '
       '(default) = not announced. Only with a converse station; an own entry in the routing list "local" '
       'wins.'),
      'str', max_len=6, owner=_OWNER),
    P('converse.web_hostnet', 'converse.host', ('Web-Nutzer im Host-Netz sichtbar', 'Web users visible in the host network'),
      ('Aus: Nutzer des Web-Converse und ihre Texte bleiben auf diesem Host (gehen nicht über Host-Links, '
       'also auch nicht auf Funk). Gilt ab der nächsten Anmeldung.',
       'Off: users of the web converse and their texts stay on this host (not over host links, so not on '
       'the air). Applies from the next login.'),
      'bool', owner=_OWNER),
    P('converse.tcp_listen', 'converse.host', ('TCP-Server für Host-Links', 'TCP server for host links'),
      ('Nimmt Host-Links über TCP an, nur von eingetragenen Partnern (Weg TCP oder „nur annehmen“ mit '
       'Adresse) und nur mit dem Hauptschalter. Ab Werk aus. Prüft das Security-System.',
       'Accepts host links over TCP, only from configured partners (way TCP or "accept only" with an '
       'address) and only with the master switch. Off by default. Checked by the security system.'),
      'bool', owner=_OWNER),
    P('converse.tcp_bind', 'converse.host', ('TCP-Server: Adresse', 'TCP server: address'),
      ('IP-Adresse, auf der der Server hört. Ab Werk 127.0.0.1 (nur dieser Rechner); 0.0.0.0 = alle.',
       'IP address the server listens on. Default 127.0.0.1 (this computer only); 0.0.0.0 = all.'),
      'str', max_len=45, owner=_OWNER),
    P('converse.tcp_listen_port', 'converse.host', ('TCP-Server: Port', 'TCP server: port'),
      ('Port des Servers, ab Werk 3600 (wie conversd).', 'Port of the server, default 3600 (as conversd).'),
      'int', range=(1, 65535), owner=_OWNER),
]
