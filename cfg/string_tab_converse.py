"""
Converse settings GUI texts (DEV-Converse), merged into cfg/string_tab.STR_TABLE.

Prefix cv_ = settings tab "Converse" (gui/settings/guiConverseSettings.py), plus the tab name.
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; a key missing in _TR_CONVERSE falls back to the English text
(translations of the other nine languages follow).
"""

_DE_EN = {
    'converse_settings': ('Converse', 'Converse'),
    # ------------------------------------------------------------ local converse
    'cv_local': ('Converse auf diesem Node', 'Converse on this node'),
    'cv_rate': ('Flutschutz je Nutzer:', 'Flood limit per user:'),
    'cv_rate_lines': ('Zeilen in', 'lines in'),
    'cv_rate_window': ('Sekunden (0 Zeilen = aus)', 'seconds (0 lines = off)'),
    # ------------------------------------------------------------ host links
    'cv_hosts': ('Host-Links (Ping-Pong zu anderen Converse-Hosts)', 'Host links (ping-pong to other converse hosts)'),
    'cv_host_enabled': ('Host-Links einschalten', 'Enable host links'),
    'cv_host_enabled_hint': ('Ab Werk aus. Aus: Es wird kein Partner angerufen oder angenommen; '
                             'die Einträge bleiben erhalten.',
                             'Off by default. Off: no partner is called or accepted; the entries are kept.'),
    'cv_hostname': ('Hostname:', 'Host name:'),
    'cv_hostname_hint': ('leer = Node-Rufzeichen ohne SSID; 4 bis 9 Zeichen a-z 0-9 . -',
                         'empty = node call without SSID; 4 to 9 characters a-z 0-9 . -'),
    'cv_ssid': ('SSID beim Anruf:', 'SSID when calling:'),
    'cv_trace': ('Protokoll-Mitschnitt in Kanal 32767 (nur zum Testen)',
                 'Protocol trace to channel 32767 (for testing only)'),
    'cv_axip_hint': ('AXIP-Partner: Die IP-Adresse kommt aus der User-DB (AXIP) oder der MH-Liste, '
                     'wie bei jeder AXIP-Verbindung. Telnet-Ports sind für Host-Links nicht geeignet.',
                     'AXIP partners: the IP address comes from the user DB (AXIP) or the MH list, '
                     'as for every AXIP connection. Telnet ports are not suitable for host links.'),
    # ------------------------------------------------------------ partner editor
    'cv_partner': ('Partner', 'Partner'),
    'cv_name': ('Name', 'Name'),
    'cv_name_hint': ('leer = Rufzeichen ohne SSID', 'empty = call without SSID'),
    'cv_call': ('Rufzeichen', 'Callsign'),
    'cv_mode': ('Art', 'Type'),
    'cv_mode_l2': ('anrufen (AX.25)', 'call (AX.25)'),
    'cv_mode_l4': ('anrufen (NET/ROM, folgt)', 'call (NET/ROM, follows)'),
    'cv_mode_accept': ('nur annehmen', 'accept only'),
    'cv_port': ('Port', 'Port'),
    'cv_port_none': ('–', '–'),
    'cv_via': ('über (Digis)', 'via (digis)'),
    'cv_via_hint': ('Rufzeichen mit Leerzeichen getrennt, höchstens 7; nur beim Anruf über AX.25',
                    'callsigns separated by spaces, at most 7; only when calling over AX.25'),
    'cv_active': ('aktiv', 'active'),
    'cv_set': ('Übernehmen', 'Apply'),
    'cv_new': ('Neu', 'New'),
    'cv_remove': ('Entfernen', 'Remove'),
    'cv_empty': ('Keine Partner eingetragen.', 'No partners set up.'),
    'cv_state': ('Zustand', 'State'),
    'cv_yes': ('ja', 'yes'),
    'cv_no': ('nein', 'no'),
    'cv_state_new': ('neu (mit Speichern)', 'new (on save)'),
    'cv_state_up': ('verbunden', 'connected'),
    'cv_state_connecting': ('baut auf', 'connecting'),
    'cv_state_idle': ('getrennt', 'disconnected'),
    'cv_state_off': ('aus', 'off'),
    'cv_state_locked': ('gesperrt (Schleife)', 'locked (loop)'),
    'cv_unsaved': ('Änderungen gelten mit „Speichern“ bzw. „OK“.', 'Changes apply with "Save" or "OK".'),
    # ------------------------------------------------------------ errors
    'cv_err_range': ('Bitte eine Zahl von {} bis {} eingeben.', 'Please enter a number from {} to {}.'),
    'cv_err_hostname': ('Ungültiger Hostname: 4 bis 9 Zeichen a-z 0-9 . - mit mindestens einem Buchstaben.',
                        'Invalid host name: 4 to 9 characters a-z 0-9 . - with at least one letter.'),
    'cv_err_call': ('Ungültiges Rufzeichen.', 'Invalid callsign.'),
    'cv_err_name': ('Ungültiger Name: bis 15 Zeichen a-z 0-9 . -', 'Invalid name: up to 15 characters a-z 0-9 . -'),
    'cv_err_name_used': ('Der Name {} ist schon vergeben.', 'The name {} is already used.'),
    'cv_err_too_many': ('Höchstens {} Partner.', 'At most {} partners.'),
    'cv_err_via': ('Ungültige Digis (höchstens 7 Rufzeichen).', 'Invalid digis (at most 7 callsigns).'),
    'cv_err_port': ('Bitte einen Port wählen.', 'Please choose a port.'),
    'cv_err_mode': ('Bitte die Art wählen.', 'Please choose the type.'),
}

_TR_CONVERSE = {}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_CONVERSE.get(key, (en,) * 9))
    return table


STR_TABLE_CONVERSE = _build()
