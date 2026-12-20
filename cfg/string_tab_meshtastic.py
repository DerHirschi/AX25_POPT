"""
Mesh port GUI texts (DEV-Meshtastic, M6), merged into cfg/string_tab.STR_TABLE.

Prefix mesh_. Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand; the other languages fall back to the English text until DEV-Doku translates them.
"""

_DE_EN = {
    'mesh_target': ('Host / Gerät', 'Host / device'),
    'mesh_grp_device': ('Mesh-Gerät', 'Mesh device'),
    'mesh_meshcore_hint': ('MeshCore: nur Kanal-Chat zur Konsole, keine Direktnachrichten und kein Converse. '
                           'Absendernamen sind frei wählbar und nicht geprüft; die Knoten-ID eines Absenders '
                           'leitet PoPT aus seinem Namen ab (siehe Port-Status).',
                           'MeshCore: channel chat to the console only, no direct messages and no converse. '
                           'Sender names are free text and not verified; PoPT derives the node id of a sender '
                           'from its name (see port status).'),
    'mesh_conn': ('Anbindung:', 'Connection:'),
    'mesh_conn_tcp': ('TCP (WLAN/LAN)', 'TCP (WiFi/LAN)'),
    'mesh_conn_serial': ('Seriell (USB)', 'Serial (USB)'),
    'mesh_grp_mesh': ('Mesh', 'Mesh'),
    'mesh_channel_index': ('Kanal-Index', 'Channel index'),
    'mesh_hop_limit': ('Hop-Limit', 'Hop limit'),
    'mesh_ax25_portnum': ('AX.25 senden als:', 'Send AX.25 as:'),
    'mesh_portnum_private': ('PRIVATE_APP (empfohlen)', 'PRIVATE_APP (recommended)'),
    'mesh_portnum_text': ('TEXT_MESSAGE_APP (mit Hülle)', 'TEXT_MESSAGE_APP (with envelope)'),
    'mesh_tx_gap': ('Abstand zwischen Paketen (s)', 'Gap between packets (s)'),
    'mesh_tx_budget_hour': ('Höchstens Pakete je Stunde', 'At most packets per hour'),
    'mesh_show_monitor': ('AX.25-Frames im Monitor zeigen', 'Show AX.25 frames in the monitor'),
    'mesh_grp_link': ('Verbindung zum Gerät', 'Link to the device'),
    'mesh_tx_queue': ('Sendepuffer (Pakete)', 'TX buffer (packets)'),
    'mesh_rx_queue': ('Empfangspuffer (Pakete)', 'RX buffer (packets)'),
    'mesh_reconnect_min': ('Neuverbindung ab (s)', 'Reconnect from (s)'),
    'mesh_reconnect_max': ('Neuverbindung bis (s)', 'Reconnect up to (s)'),
    'mesh_connect_timeout': ('Verbindungsaufbau max. (s)', 'Connect timeout (s)'),
    'mesh_grp_bridge': ('Textbrücke (Chat der Mesh-Apps)', 'Text bridge (chat of the mesh apps)'),
    'mesh_bridge_console': ('Mesh-Chat in die lokale Konsole (Anzeige folgt)',
                            'Mesh chat to the local console (display follows)'),
    'mesh_bridge_trust_names': ('Namen der Mesh-Apps als Rufzeichen annehmen (nur Konsole, ungeprüft!)',
                                'Take names of the mesh apps as callsign (console only, not verified!)'),
    'mesh_bridge_converse': ('Direktnachrichten in den Converse-Kanal', 'Direct messages to the converse channel'),
    'mesh_converse_channel': ('Converse-Kanal', 'Converse channel'),
    'mesh_bridge_rate_lines': ('Zeilen je Absender', 'Lines per sender'),
    'mesh_bridge_rate_window': ('… in Sekunden', '… in seconds'),
    'mesh_bridge_total_lines': ('Zeilen gesamt im selben Zeitraum', 'Lines in total in the same time'),
    'mesh_bridge_idle_logout': ('Converse-Abmeldung nach Leerlauf (s)', 'Converse logout after idle (s)'),
    'mesh_bridge_nodes': ('Mesh-Knoten → Rufzeichen (je Zeile „!0000abcd MD1ABC“):',
                          'Mesh node → callsign (one per line "!0000abcd MD1ABC"):'),
    'mesh_bridge_hint': ('Nur Absender mit Rufzeichen in der User-DB (und nicht gesperrt) kommen durch. '
                         'Converse nur für Knoten aus dieser Tabelle. Für die Konsole gilt ohne Eintrag das '
                         'Rufzeichen aus AX.25-Frames des Knotens, mit der Option oben auch das erste Wort '
                         'seines Namens – den kann jeder frei setzen.',
                         'Only senders whose callsign is in the user DB (and not blocked) get through. '
                         'Converse only for nodes of this table. For the console, without an entry the callsign '
                         'of AX.25 frames of the node is used, with the option above also the first word of '
                         'its name - anyone can set that freely.'),
    'mesh_hint_legal': ('Phase 1: nur UI-Frames (Baken, Unproto-Chat). Verbindungen, Digipeater, NODES und IP '
                        'gehen nicht ins Mesh. Kanal-Schlüssel bleiben im Gerät, PoPT speichert keine. '
                        'Auf 868 MHz gelten keine Amateurfunk-Regeln; Ham-Modus nur auf Amateurfunkfrequenzen.',
                        'Phase 1: UI frames only (beacons, unproto chat). Connections, digipeating, NODES and IP '
                        'never go into the mesh. Channel keys stay in the device, PoPT stores none. '
                        'On 868 MHz no amateur radio rules apply; ham mode only on amateur radio frequencies.'),
    'mesh_no_library': ("Python-Paket 'meshtastic' ist nicht installiert (optional, GPL-3.0, nicht mitgeliefert). "
                        'Der Port startet erst nach der Installation. Installieren (PoPT danach neu starten):\n{}\n'
                        'Anleitung: {}',
                        "Python package 'meshtastic' is not installed (optional, GPL-3.0, not bundled). "
                        'The port starts only after it is installed. Install it (then restart PoPT):\n{}\n'
                        'Guide: {}'),
    'mesh_status': ('Zustand: {}  ·  Knoten: {}  ·  RX {} / TX {}  ·  verworfen RX {} / TX {}',
                    'State: {}  ·  node: {}  ·  RX {} / TX {}  ·  dropped RX {} / TX {}'),
    'mesh_status_off': ('Port läuft nicht.', 'Port is not running.'),
    'mesh_fixed_hint': ('Feste AX.25-Werte dieses Port-Typs: {}', 'Fixed AX.25 values of this port type: {}'),
    'mesh_err_number': ('keine Zahl', 'not a number'),
    'mesh_err_range': ('erlaubt {} bis {}', 'allowed {} to {}'),
    'mesh_err_target': ('Host bzw. Gerät fehlt', 'host or device missing'),
    'mesh_err_tcp_port': ('TCP-Port 1 bis 65535', 'TCP port 1 to 65535'),
    'mesh_err_nodes': ('Zeile {}: erwartet „!0000abcd RUFZEICHEN“', 'line {}: expected "!0000abcd CALLSIGN"'),
}


def _build() -> dict:
    return {key: (de, en) + (en,) * 9 for key, (de, en) in _DE_EN.items()}


STR_TABLE_MESHTASTIC = _build()
