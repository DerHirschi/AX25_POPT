"""
Schema of the config section 'web' (cfg/web_cfg.py). Fields agreed with DEV-Web (B-0155).
Local only: no entry is remote (WEB>PRP-1, N51). Changes take effect when the listener restarts.
"""
from cfg.schema import P
from cfg.web_cfg import AREAS, CHOICES, RANGES

GROUPS = {
    'web':     ('Web-Oberfläche', 'Web interface'),
    'web.bbs': ('BBS-Web', 'BBS web'),
    'web.sys': ('System-Web', 'System web'),
}

_AREA_NAME = {'bbs': ('BBS-Web', 'BBS web'), 'sys': ('System-Web', 'System web')}

_ALLOW_PLAIN_HELP = {
    'bbs': ('Erlaubt den Betrieb außerhalb von 127.0.0.1 ohne TLS. Login und Inhalte gehen dann '
            'unverschlüsselt über das Netz. Nur lokal setzbar.',
            'Allows running outside 127.0.0.1 without TLS. Login and content then cross the network '
            'unencrypted. Can only be set locally.'),
    'sys': ('WARNUNG: Erlaubt das System-Web außerhalb von 127.0.0.1 ohne TLS. Das Sysop-Passwort '
            'geht dann im Klartext über das Netz. Nur lokal setzbar.',
            'WARNING: Allows the system web outside 127.0.0.1 without TLS. The sysop password then '
            'crosses the network in clear text. Can only be set locally.'),
}

# key: (type, label DE/EN, help DE/EN, unit)
_FIELDS = (
    ('enabled', 'bool', ('Eingeschaltet', 'Enabled'),
     ('Startet den Listener dieses Bereichs.', 'Starts the listener of this area.'), ''),
    ('host', 'host', ('Adresse', 'Address'),
     ('Adresse, auf der der Listener lauscht. 127.0.0.1 = nur dieser Rechner. Außerhalb davon ist TLS '
      'nötig.', 'Address the listener binds to. 127.0.0.1 = this computer only. Anything else needs '
      'TLS.'), ''),
    ('port', 'int', ('Port', 'Port'),
     ('TCP-Port des Listeners. Von Browsern gesperrte Ports startet der Server nicht.',
      'TCP port of the listener. The server does not start on ports browsers block.'), ''),
    ('tls_cert', 'path', ('TLS-Zertifikat', 'TLS certificate'),
     ('PEM-Datei des Zertifikats. Mit Schlüssel zusammen gesetzt = TLS.',
      'PEM file of the certificate. Set together with the key = TLS.'), ''),
    ('tls_key', 'path', ('TLS-Schlüsseldatei', 'TLS key file'),
     ('PEM-Datei des privaten Schlüssels.', 'PEM file of the private key.'), ''),
    ('allow_plain', 'bool', ('Ohne TLS erlauben', 'Allow without TLS'), None, ''),
    ('behind_proxy', 'bool', ('Hinter Reverse-Proxy', 'Behind reverse proxy'),
     ('Anfragen kommen über einen Reverse-Proxy. Dessen Adresse muss in der Security-Konfiguration '
      'stehen (trusted_proxies).', 'Requests come through a reverse proxy. Its address must be listed '
      'in the security configuration (trusted_proxies).'), ''),
    ('allowed_hosts', 'list', ('Erlaubte Hostnamen', 'Allowed host names'),
     ('Host-Header, die zusätzlich zur Adresse angenommen werden, als name oder name:port.',
      'Host headers accepted in addition to the address, as name or name:port.'), ''),
    ('max_conn', 'int', ('Max. Verbindungen', 'Max. connections'),
     ('Gleichzeitige Verbindungen des Listeners.', 'Simultaneous connections of the listener.'), ''),
    ('max_conn_ip', 'int', ('Max. Verbindungen je IP', 'Max. connections per IP'),
     ('Gleichzeitige Verbindungen einer IP, hinter einem Proxy Anfragen eines Clients.',
      'Simultaneous connections of one IP; behind a proxy, requests of one client.'), ''),
    ('head_timeout', 'float', ('Zeitlimit Kopfzeilen', 'Header timeout'),
     ('Zeit vom ersten Byte bis zum Ende der Kopfzeilen einer Anfrage.',
      'Time from the first byte to the end of the request head.'), 's'),
    ('body_timeout', 'float', ('Zeitlimit Inhalt', 'Body timeout'),
     ('Zeit für den Inhalt einer Anfrage.', 'Time for the body of a request.'), 's'),
    ('keepalive', 'float', ('Keep-Alive', 'Keep-alive'),
     ('Leerlauf zwischen zwei Anfragen einer Verbindung.', 'Idle time between two requests of a '
      'connection.'), 's'),
    ('max_head', 'int', ('Max. Kopfgröße', 'Max. head size'),
     ('Größe der Kopfzeilen einer Anfrage.', 'Size of the request head.'), 'B'),
    ('max_body', 'int', ('Max. Inhaltsgröße', 'Max. body size'),
     ('Größe des Inhalts einer Anfrage.', 'Size of a request body.'), 'B'),
    ('idle_minutes', 'int', ('Sitzung: Leerlauf', 'Session: idle'),
     ('Abmeldung nach so vielen Minuten ohne Aktivität.', 'Logout after this many minutes without '
      'activity.'), 'min'),
    ('abs_hours', 'int', ('Sitzung: Höchstdauer', 'Session: maximum'),
     ('Abmeldung spätestens nach so vielen Stunden.', 'Logout after this many hours at the latest.'),
     'h'),
)


# only in the area 'bbs' (B-0230, DEV-Web W2): key, label, help
_BBS_FIELDS = (
    ('reg_radio', ('Anmeldung per Funk', 'Registration by radio'),
     ('Konten per Funkbestätigung (WEBCODE in der BOX). Aus: nur der Sysop legt Konten an.',
      'Accounts by radio confirmation (WEBCODE in the BOX). Off: only the sysop sets up accounts.')),
    ('reg_approve', ('Freigabe durch den Sysop', 'Approval by the sysop'),
     ('Neue Konten dürfen nur lesen, bis der Sysop sie freigibt.',
      'New accounts may only read until the sysop approves them.')),
    ('aprs_map', ('APRS-Karte auf der Webseite', 'APRS map on the web page'),
     ('Angemeldete Web-Nutzer sehen im Reiter „Karte“ die APRS-Stationen, Wetterstationen und Objekte, die diese '
      'Station gehört hat. Ohne Kartenkacheln: Der Browser fragt keinen fremden Server.',
      'Logged-in web users see the APRS stations, weather stations and objects this station heard in the tab '
      '"Map". Without map tiles: the browser asks no other server.')),
    ('converse', ('Converse über die Webseite', 'Converse over the web page'),
     ('Freigegebene Web-Nutzer können am Converse teilnehmen (Reiter „Converse“). Ob ihre Texte über Host-Links '
      'gehen, stellt der Converse-Tab ein (ab Werk nur lokal).',
      'Approved web users can join the converse (tab "Converse"). Whether their texts go over host links is set '
      'in the converse tab (local only by default).')),
    ('send', ('Mails schreiben über die Webseite', 'Write mails over the web page'),
     ('Freigegebene Web-Nutzer schreiben und beantworten persönliche Nachrichten (PN). Absender ist immer das '
      'angemeldete Rufzeichen; Prüfung und Weiterleitung wie am Prompt. Grenzen: 5 in 10 Minuten, 30 am Tag. '
      'Ein Import oder Fernzugriff schaltet das nie ein.',
      'Approved web users write and answer personal messages (PN). The sender is always the logged-in call; '
      'checks and forward as at the prompt. Limits: 5 in 10 minutes, 30 a day. An import or remote access never '
      'switches this on.')),
    ('send_bulletins', ('Bulletins schreiben über die Webseite', 'Write bulletins over the web page'),
     ('Dazu auch Bulletins, nur in die Verteiler der BBS-Liste „Web-Bulletins: Verteiler“ (leer = keine). '
      'Höchstens 3 am Tag je Konto.',
      'Bulletins too, only into the distributors of the BBS list "web bulletins: distributors" (empty = none). '
      'At most 3 a day per account.')),
)


def _entries():
    ret = []
    for area in AREAS:
        for key, typ, label, help_txt, unit in _FIELDS:
            if help_txt is None:
                help_txt = _ALLOW_PLAIN_HELP[area]
            ret.append(P(f'web.{area}.{key}', group=f'web.{area}', label=label, help=help_txt, type=typ,
                         range=RANGES.get(key), unit=unit, item_type='host' if typ == 'list' else '',
                         remote=False, restart=True, owner='DEV-Web'))
    ret.append(P('web.sys.sys_actions', group='web.sys', label=('Aktionen erlauben', 'Allow actions'),
                 help=('System-Web Stufe B: Der Sysop darf über die Seite handeln (z. B. Sperre aufheben, Login '
                       'entsperren, Konto einschränken, eigene Regel ausschalten, BBS-Mail freigeben), nicht nur '
                       'lesen. Jede Aktion mit Rolle, Drossel, Prüfungen und Audit. Nur von diesem Rechner aus. '
                       'Nur lokal setzbar: ein Import oder Fernzugriff schaltet das nie ein.',
                       'System web stage B: the sysop may act over the page (e.g. lift a ban, unlock a login, '
                       'limit an account, switch an own rule off, release a BBS mail), not only read. '
                       'Every action with role, rate limit, checks and audit. From this computer only. Can only '
                       'be set locally: an import or remote access never switches this on.'),
                 type='bool', remote=False, restart=True, owner='DEV-Web'))
    # PRIO 100 W3-2 (KOORDINATION 30.12. question 1): who reaches System-Web; set only at this computer
    nets = {'off': ('Aus (nur dieser Rechner)', 'Off (this computer only)'),
            'home': ('Heimnetz (private Adressen)', 'Home network (private addresses)'),
            'public': ('Auch öffentliche Adressen', 'Public addresses too')}
    ret.append(P('web.sys.net', group='web.sys', label=('Aus dem Netz', 'From the network'),
                 help=('Wer System-Web erreicht. Aus: nur dieser Rechner (127.0.0.1). Heimnetz: auch private '
                       'Adressen (10/8, 172.16/12, 192.168/16, fc00::/7). Auch öffentlich: jede Adresse. Ohne TLS '
                       'gehen Sysop-Passwort und Inhalte im Klartext durchs Netz, Geheimnisse zeigt die Seite dann '
                       'nie. Nur an diesem Rechner setzbar: Fernzugriff und Import ändern es nie.',
                       'Who reaches the system web. Off: this computer only (127.0.0.1). Home network: private '
                       'addresses too (10/8, 172.16/12, 192.168/16, fc00::/7). Public too: every address. Without '
                       'TLS the sysop password and the contents cross the network in clear text; the page then '
                       'never shows secrets. Set only at this computer: remote access and import never change it.'),
                 type='choice', choices=tuple((v, nets[v]) for v in CHOICES['net']), remote=False,
                 restart=True, owner='DEV-Web'))
    for key, label, help_txt in _BBS_FIELDS:
        ret.append(P(f'web.bbs.{key}', group='web.bbs', label=label, help=help_txt, type='bool',
                     remote=False, restart=True, owner='DEV-Web'))
    ret.append(P('web.bbs.map_max_age_min', group='web.bbs', label=('Karte: Zeitfenster', 'Map: time window'),
                 help=('Die APRS-Karte zeigt, was in so vielen Minuten gehört wurde.',
                       'The APRS map shows what was heard within this many minutes.'),
                 type='int', range=RANGES.get('map_max_age_min'), unit='min', remote=False, restart=True,
                 owner='DEV-Web'))
    names = {'off': ('Aus (nur Gitter)', 'Off (grid only)'),
             'cache': ('Nur gespeicherte Kacheln', 'Stored tiles only'),
             'fetch': ('Fehlende Kacheln nachladen', 'Fetch missing tiles'),
             'folder': ('Kacheln aus eigenem Ordner', 'Tiles from own folder'),
             'mbtiles': ('Kacheln aus MBTiles-Datei', 'Tiles from MBTiles file')}
    ret.append(P('web.bbs.map_tiles', group='web.bbs', label=('Karte: Hintergrund', 'Map: background'),
                 help=('Aus: nur das Maidenhead-Gitter. Nur gespeicherte: Kacheln, die die Karte der GUI schon geladen '
                       'hat; der Browser fragt keinen fremden Server, es wird nichts nachgeladen. Nachladen: fehlende '
                       'Kacheln holt der PoPT-Rechner beim Kachelserver der GUI-Karte (OpenStreetMap); der Server sieht '
                       'dann die IP dieses Rechners und welche Gegend angesehen wird. Nur nach Rückfrage. Eigener Ordner: '
                       'Kacheln, die du selbst nach data/map_tiles_web/<z>/<x>/<y>.png legst; PoPT lädt nichts. Die '
                       'Quellenangabe kommt aus ATTRIBUTION.txt in diesem Ordner. MBTiles-Datei: eine Datei, die du '
                       'selbst nach data/map_tiles_web.mbtiles legst; PoPT liest sie nur und lädt nichts. Die '
                       'Quellenangabe kommt aus der Datei. Die Karte zoomt nicht weiter, als der Ordner '
                       'oder die Datei Kacheln hat.',
                       'Off: Maidenhead grid only. Stored tiles: tiles the GUI map already loaded; the browser asks no '
                       'other server, nothing is fetched. Fetch: the PoPT computer fetches missing tiles from the tile '
                       'server of the GUI map (OpenStreetMap); that server then sees the IP of this computer and which '
                       'area is looked at. Only after a confirmation. Own folder: tiles you put into '
                       'data/map_tiles_web/<z>/<x>/<y>.png yourself; PoPT downloads nothing. The attribution comes from '
                       'ATTRIBUTION.txt in that folder. MBTiles file: one file you put to '
                       'data/map_tiles_web.mbtiles yourself; PoPT only reads it and downloads nothing. The '
                       'attribution comes from the file. The map zooms no further than the folder or the file has '
                       'tiles.'),
                 type='choice', choices=tuple((v, names[v]) for v in CHOICES['map_tiles']), remote=False,
                 restart=True, owner='DEV-Web'))
    return ret


ENTRIES = _entries()
