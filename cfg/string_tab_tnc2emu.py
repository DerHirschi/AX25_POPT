"""
TNC2 emulator port GUI texts (DEV-TNC T8), merged into cfg/string_tab.STR_TABLE.
Also the AGWPE part of the port settings (PRIO 39 G6, prefix t2e_agw_: DEV-TNC texts in the port window) and
the device part (R34: t2e_serial_apply_lines, t2e_dev_*, t2e_kiss_smack_tip).

Prefix t2e_. Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand; the other nine languages fall back to the English text until they are translated
(_TR_TNC2EMU, same rules as cfg/string_tab_telnet.py: placeholders {} and technical terms stay).
"""

_DE_EN = {
    't2e_grp_client': ('Anschluss des Terminalprogramms', 'Connection of the terminal program'),
    't2e_transport': ('Anschluss:', 'Connection:'),
    't2e_tr_tcp': ('TCP', 'TCP'),
    't2e_tr_pty': ('PTY (Linux/macOS)', 'PTY (Linux/macOS)'),
    't2e_tr_serial': ('Serielle Schnittstelle', 'Serial port'),
    't2e_tcp_bind': ('Bind-Adresse:', 'Bind address:'),
    't2e_tcp_port': ('TCP-Port:', 'TCP port:'),
    't2e_pty_link': ('Symlink (optional):', 'Symlink (optional):'),
    't2e_ser_dev': ('Gerät:', 'Device:'),
    't2e_ser_baud': ('Baud:', 'Baud:'),
    't2e_ser_format': ('Format:', 'Format:'),
    't2e_ser_rtscts': ('RTS/CTS', 'RTS/CTS'),
    't2e_grp_tnc': ('TNC', 'TNC'),
    't2e_radio_port': ('Funkport:', 'Radio port:'),
    't2e_channels': ('Kanäle:', 'Channels:'),
    't2e_mycalls': ('Rufzeichen des Clients:', 'Callsigns of the client:'),
    't2e_mycalls_hint': ('Werden beim Speichern als PoPT-Stationen (CLI TNC) am Funkport angelegt.',
                         'Created as PoPT stations (CLI TNC) on the radio port when saving.'),
    't2e_start_mode': ('Start-Modus:', 'Start mode:'),
    't2e_mode_terminal': ('Terminal (TF)', 'Terminal (TF)'),
    't2e_mode_host': ('Hostmode (WA8DED)', 'Host mode (WA8DED)'),
    't2e_mode_kiss': ('KISS', 'KISS'),
    't2e_radio_params': ('Funkparameter (T, P, W, @D):', 'Radio parameters (T, P, W, @D):'),
    't2e_rp_virtual': ('nur anzeigen', 'show only'),
    't2e_rp_port': ('auf den Funkport anwenden', 'apply to the radio port'),
    't2e_kiss_mode': ('KISS-Modus:', 'KISS mode:'),
    't2e_km_bridge': ('Brücke zum Funkport', 'Bridge to the radio port'),
    't2e_km_virtual': ('virtuelle Station an diesem Port', 'virtual station on this port'),
    't2e_resync': ('Resync-Zeit (s, 0 = aus):', 'Resync time (s, 0 = off):'),
    't2e_hint_tcp_local': ('Nur dieser Rechner erreicht den Port – aber jeder Benutzer darauf, ohne Login. '
                           'Auf Rechnern mit mehreren Benutzern PTY nehmen.',
                           'Only this computer reaches the port – but every user on it, without login. '
                           'On computers with several users use PTY.'),
    't2e_hint_tcp_net': ('Andere Rechner erreichen den Port. Das geht nur mit aktiver Security-Whitelist '
                         '„tnc_emu“. Es gibt keinen Login.',
                         'Other computers reach the port. This needs the active security whitelist '
                         '"tnc_emu". There is no login.'),
    't2e_hint_pty': ('Nur der PoPT-Benutzer kann das PTY öffnen (0600). Der Gerätename steht im Logbuch.',
                     'Only the PoPT user can open the PTY (0600). The device name is in the log book.'),
    't2e_hint_serial': ('Das Terminalprogramm hängt an einer seriellen Leitung (Nullmodem).',
                        'The terminal program is on a serial line (null modem).'),
    't2e_hint_bridge': ('KISS-Brücke: Das Programm sendet über den Funkport. Frames mit einem PoPT-Rufzeichen '
                        'als Absender werden verworfen.',
                        'KISS bridge: the program sends over the radio port. Frames with a PoPT callsign as '
                        'sender are dropped.'),
    't2e_hint_virtual': ('KISS virtuell (gilt nur nach ESC @K): Das Programm ist eine Station an diesem '
                         'Emulator-Port und erreicht das Netz über PoPTs Node und Digi. Stationen dieses Ports '
                         'rechts wählen. Der Funkport oben wird für Terminal und Hostmode trotzdem gebraucht.',
                         'KISS virtual (only after ESC @K): the program is a station on this emulator port and '
                         'reaches the network through PoPT\'s node and digi. Choose the stations of this port on '
                         'the right. The radio port above is still needed for terminal and host mode.'),
    't2e_err_number': ('keine Zahl', 'not a number'),
    't2e_err_range': ('erlaubt {} bis {}', 'allowed {} to {}'),
    't2e_err_bind': ('andere Adresse als 127.0.0.1 nur mit aktiver Security-Whitelist „tnc_emu“',
                     'other address than 127.0.0.1 only with the active security whitelist "tnc_emu"'),
    't2e_err_pty_link': ('Pfad muss mit / beginnen', 'path must start with /'),
    't2e_err_ser_dev': ('kein Gerät angegeben', 'no device given'),
    't2e_err_baud': ('Baudrate nicht unterstützt', 'baud rate not supported'),
    't2e_err_ser_format': ('Format wie 8N1', 'format like 8N1'),
    't2e_err_radio': ('keinen Funkport gewählt. Der Emulator braucht ihn in jedem Modus, auch bei KISS '
                      '„virtuelle Station“.',
                      'no radio port chosen. The emulator needs one in every mode, also with KISS '
                      '"virtual station".'),
    't2e_err_no_radio': ('es gibt noch keinen Port, an dem der Emulator arbeiten kann. Zuerst einen Funkport '
                         'anlegen (KISS, AXIP, AGWPE, Kernel …).',
                         'there is no port yet the emulator can work on. Create a radio port first '
                         '(KISS, AXIP, AGWPE, kernel …).'),
    't2e_hint_radio': ('Über diesen Port laufen die Verbindungen der Kanäle; dort werden die Rufzeichen des '
                       'Clients angelegt. Das gilt auch im KISS-Modus „virtuelle Station“.',
                       'The connections of the channels run over this port; the callsigns of the client are '
                       'created there. This also holds in KISS mode "virtual station".'),
    't2e_hint_no_radio': ('Keine Ports zur Auswahl: Der Emulator braucht einen Funkport (KISS, AXIP, AGWPE, '
                          'Kernel …). Bitte zuerst einen solchen Port anlegen.',
                          'No ports to choose: the emulator needs a radio port (KISS, AXIP, AGWPE, kernel …). '
                          'Please create such a port first.'),
    't2e_err_call': ('kein gültiges Rufzeichen: {}', 'not a valid callsign: {}'),
    't2e_err_no_call': ('mindestens ein Rufzeichen nötig', 'at least one callsign needed'),
    't2e_err_call_used': ('{} ist schon eine PoPT-Station (CLI {})', '{} is a PoPT station already (CLI {})'),
    # T11: port type INTERN (port pair in memory)
    't2e_radio_intern': ('neu, ohne Funk', 'new, no radio'),
    't2e_hint_intern': ('Beim Speichern legt PoPT zwei INTERN-Ports an (intern, ohne Funk): einen für den Emulator, '
                        'einen für PoPT. Über den PoPT-Port connectest du das Client-Rufzeichen (Vorgabe TNC2).',
                        'On saving PoPT creates two INTERN ports (internal, no radio): one for the emulator, '
                        'one for PoPT. Over the PoPT port you connect the client call (default TNC2).'),
    't2e_err_no_free_port': ('für „intern“ fehlen zwei freie Port-Nummern', 'two free port numbers are needed for "internal"'),
    't2e_intern_name_a': ('TNC {} intern (PoPT)', 'TNC {} internal (PoPT)'),
    't2e_intern_name_b': ('TNC {} intern (TNC)', 'TNC {} internal (TNC)'),
    't2e_intern_done': ('Port {} (TNC {} intern): Neue Ports {} (PoPT-Seite) und {} (TNC-Seite) angelegt. '
                        'PoPT connectet {} über Port {}.',
                        'Port {} (TNC {} internal): new ports {} (PoPT side) and {} (TNC side) created. '
                        'PoPT connects {} over port {}.'),
    't2e_intern_peer': ('Gegenport (intern, ohne Funk):', 'Other port (internal, no radio):'),
    't2e_intern_err_peer': ('Nummer des anderen INTERN-Ports angeben', 'give the number of the other INTERN port'),
    # PRIO 35: TNC terminal window
    't2e_term_title': ('TNC-Terminal', 'TNC terminal'),
    't2e_term_open': ('Terminal öffnen', 'Open terminal'),
    't2e_term_port': ('Port:', 'Port:'),
    't2e_term_connect': ('Verbinden', 'Connect'),
    't2e_term_disconnect': ('Trennen', 'Disconnect'),
    't2e_term_channel': ('Kanal:', 'Channel:'),
    't2e_term_esc': ('ESC', 'ESC'),
    't2e_term_esc_hint': ('ESC: Die Zeile ist ein TNC-Befehl (Taste Esc schaltet um)',
                          'ESC: the line is a TNC command (Esc key toggles)'),
    't2e_term_send': ('Senden', 'Send'),
    't2e_term_no_ports': ('Kein TNC2-EMU-Port läuft.', 'No TNC2-EMU port is running.'),
    't2e_term_connected': ('Verbunden mit Port {}.', 'Connected to port {}.'),
    't2e_term_disconnected': ('Nicht verbunden.', 'Not connected.'),
    't2e_term_busy': ('Port {} ist belegt: {}', 'Port {} is in use: {}'),
    't2e_term_stopped': ('Port {} läuft nicht.', 'Port {} is not running.'),
    't2e_term_closed': ('Port {} wurde beendet.', 'Port {} was stopped.'),
    't2e_term_full': ('Der Port nimmt gerade nichts an, bitte noch einmal senden.',
                      'The port does not take input right now, please send again.'),
    't2e_term_no_host': ('Hostmode geht im Fenster nicht. Dafür ein Hostmode-Programm anschließen.',
                         'Host mode does not work in this window. Connect a host mode program for it.'),
    't2e_term_no_kiss': ('KISS geht im Fenster nicht. Dafür ein KISS-Programm anschließen.',
                         'KISS does not work in this window. Connect a KISS program for it.'),
    't2e_term_locked': ('Der Port ist im Modus {}. Das Fenster bedient nur den Terminalmodus.',
                        'The port is in {} mode. This window only works in terminal mode.'),
    # ------------------------------------------------------------ port settings, AGWPE (PRIO 39 G6)
    't2e_agw_port': ('AGW-Port:', 'AGW port:'),
    't2e_agw_port_tip': ('-1 (ab Werk): senden auf AGW-Port 0, Frames aller AGW-Ports annehmen, wie bisher. '
                          'Ab 0: senden auf diesem AGW-Port und nur dessen Frames annehmen. Für ein Soundmodem '
                          'mit mehreren Funkkanälen je Kanal einen PoPT-Port anlegen.',
                          '-1 (default): send on AGW port 0 and take the frames of every AGW port, as before. '
                          'From 0: send on this AGW port and take only its frames. For a soundmodem with several '
                          'radio channels create one PoPT port per channel.'),
    't2e_agw_flow': ('Flusskontrolle (y)', 'Flow control (y)'),
    't2e_agw_flow_tip': ('Gibt keine Frames an den Server, solange dort so viele wie „Höchstens offen“ auf den '
                          'Funk warten (Abfrage „y“). T1 läuft dabei weiter; bei langem Stau bricht eine '
                          'Verbindung nach N2 × T1 ab. Mit DAMA-Master auf diesem Port pausiert auch der Master; '
                          'verzögerte Antworten der Slaves können dann als „keine Antwort“ zählen. Antwortet der '
                          'Server 5 s nicht auf „y“, schaltet PoPT die Flusskontrolle für diese Verbindung ab '
                          '(Warnung im Log). Ab Werk aus.',
                          'Hands no frames to the server while as many as "Max. outstanding" wait for the air '
                          "there ('y' query). T1 keeps running; a long jam drops a link after N2 x T1. With a DAMA "
                          'master on this port the master pauses too; delayed slave answers may then count as '
                          '"no answer". If the server does not answer \'y\' for 5 s, PoPT switches the flow '
                          'control off for this connection (warning in the log). Off by default.'),
    't2e_agw_outstanding': ('Höchstens offen:', 'Max. outstanding:'),
    # R34: device settings of a port (gui/settings/port_settings/device_model.py)
    't2e_serial_apply_lines': ('Leitungen setzen', 'Apply lines'),
    't2e_serial_apply_lines_tip': ('Ab Werk aus: unter Linux und Windows setzt PoPT DTR, RTS und XON/XOFF nicht, '
                                   'es gilt die Vorgabe des Treibers, wie bisher. An: die Haken DTR, RTS und '
                                   'XON/XOFF werden beim Öffnen gesetzt. Unter macOS werden sie immer gesetzt.',
                                   'Off by default: on Linux and Windows PoPT does not set DTR, RTS and XON/XOFF, '
                                   'the driver default applies, as before. On: the DTR, RTS and XON/XOFF boxes '
                                   'are applied when the port opens. On macOS they are always applied.'),
    't2e_dev_reconnect': ('Gerät neu öffnen', 'Reopen device'),
    't2e_dev_reconnect_tip': ('Ab Werk an: Bricht die Verbindung zum Gerät ab (TNC, Soundmodem, '
                              'Kernel-Interface), öffnet PoPT es wieder, mit wachsender Pause. Bestehende '
                              'Verbindungen bleiben stehen. Aus: der Port bleibt nach einem Abbruch zu.',
                              'On by default: if the link to the device breaks (TNC, soundmodem, kernel '
                              'interface), PoPT opens it again, with a growing pause. Existing links stay. '
                              'Off: the port stays closed after a break.'),
    't2e_dev_backoff': ('Längste Pause (s):', 'Longest pause (s):'),
    't2e_dev_backoff_tip': ('Die Pausen zwischen den Versuchen wachsen 1, 2, 5, 10, 30 s. Ein kleinerer Wert '
                            'kürzt sie (5 = höchstens 5 s), Werte über 30 ändern nichts. Ab Werk 30, '
                            'erlaubt 1 bis 3600.',
                            'The pauses between attempts grow 1, 2, 5, 10, 30 s. A smaller value cuts them '
                            '(5 = at most 5 s), values above 30 change nothing. Default 30, allowed 1 to 3600.'),
    't2e_kiss_smack_tip': ('SMACK = KISS mit Prüfsumme (CRC). auto (ab Werk): PoPT sendet mit CRC, sobald der '
                           'TNC so sendet. on: PoPT beginnt sofort mit CRC, nur für TNCs, die SMACK können. '
                           'off: nie mit CRC senden.',
                           'SMACK = KISS with checksum (CRC). auto (default): PoPT sends with CRC as soon as '
                           'the TNC does. on: PoPT starts with CRC at once, only for TNCs that know SMACK. '
                           'off: never send with CRC.'),
}

# other languages: (NL, FR, CZ, PL, PT, IT, RU, UA, ESP) - none yet, English is used
_TR_TNC2EMU = {}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_TNC2EMU.get(key, (en,) * 9))
    return table


STR_TABLE_TNC2EMU = _build()
