"""
TNC2 emulator port GUI texts (DEV-TNC T8), merged into cfg/string_tab.STR_TABLE.
Also the AGWPE part of the port settings (PRIO 39 G6, prefix t2e_agw_: DEV-TNC texts in the port window) and
the device part (R34: t2e_serial_apply_lines, t2e_dev_*, t2e_kiss_smack_tip) and the EAX.25 / DAMA part
(R35: _PROTO below, every language).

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
    't2e_mode_tapr': ('TAPR (cmd:)', 'TAPR (cmd:)'),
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
    't2e_hint_pty': ('Nur der PoPT-Benutzer kann das PTY öffnen (0600). Der Gerätename steht nach dem Start im '
                     'Monitor und hier.',
                     'Only the PoPT user can open the PTY (0600). After the start the device name is shown in the '
                     'monitor and here.'),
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
    't2e_err_bind_nocore': ('andere Adresse als 127.0.0.1 nicht prüfbar: Kern nicht erreichbar (Security-Whitelist '
                            '„tnc_emu“ unbekannt)',
                            'other address than 127.0.0.1 cannot be checked: core not reachable (security whitelist '
                            '"tnc_emu" unknown)'),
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
    't2e_term_session_gone': ('Die Terminal-Sitzung gibt es nicht mehr (abgelaufen oder vom Kern beendet).',
                              'The terminal session is gone (expired or ended by the core).'),
    't2e_term_session_twice': ('Diese Terminal-Sitzung läuft schon.', 'This terminal session is running already.'),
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
                            'kürzt sie (5 = höchstens 5 s). Ab Werk 30, erlaubt 1 bis 30.',
                            'The pauses between attempts grow 1, 2, 5, 10, 30 s. A smaller value cuts them '
                            '(5 = at most 5 s). Default 30, allowed 1 to 30.'),
    't2e_tcp_connect': ('Verbindungsaufbau (s):', 'Connect timeout (s):'),
    't2e_tcp_connect_tip': ('So lange wartet PoPT, bis die TCP-Verbindung zum Server (KISS-TCP, AGWPE, Dire Wolf) '
                            'steht. Ab Werk 3, erlaubt 1 bis 60. Mehr bei einem langsamen Server oder einer '
                            'VPN-Strecke.',
                            'How long PoPT waits for the TCP connection to the server (KISS TCP, AGWPE, Dire '
                            'Wolf). Default 3, allowed 1 to 60. More for a slow server or a VPN link.'),
    't2e_kiss_smack_tip': ('SMACK = KISS mit Prüfsumme (CRC). auto (ab Werk): PoPT sendet mit CRC, sobald der '
                           'TNC so sendet. on: PoPT beginnt sofort mit CRC, nur für TNCs, die SMACK können. '
                           'off: nie mit CRC senden.',
                           'SMACK = KISS with checksum (CRC). auto (default): PoPT sends with CRC as soon as '
                           'the TNC does. on: PoPT starts with CRC at once, only for TNCs that know SMACK. '
                           'off: never send with CRC.'),
}

# other languages: (NL, FR, CZ, PL, PT, IT, RU, UA, ESP); keys missing here fall back to English
_TR_TNC2EMU = {}

# R35: EAX.25 / DAMA part of the port settings (gui/settings/port_settings/protocol_model.py), every language:
# (DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
_PROTO = {
    't2e_grp_protocol': ("EAX.25 / DAMA",) * 11,
    't2e_proto_expert': ("Expertenwerte zeigen", "Show expert values", "Expertwaarden tonen",
                         "Afficher les valeurs expert", "Zobrazit expertní hodnoty", "Pokaż wartości eksperckie",
                         "Mostrar valores avançados", "Mostra valori esperti", "Показать экспертные значения",
                         "Показати експертні значення", "Mostrar valores expertos"),
    't2e_grp_eax': ("EAX.25",) * 11,
    't2e_grp_dama_slave': ("DAMA-Slave", "DAMA slave", "DAMA-slave", "DAMA esclave", "DAMA slave", "DAMA slave",
                           "DAMA escravo", "DAMA slave", "DAMA-ведомый", "DAMA-ведений", "DAMA esclavo"),
    't2e_grp_dama_master': ("DAMA-Master", "DAMA master", "DAMA-master", "DAMA maître", "DAMA master",
                            "DAMA master", "DAMA mestre", "DAMA master", "DAMA-мастер", "DAMA-майстер",
                            "DAMA maestro"),
    # -- EAX.25
    't2e_eax_mode': ("EAX.25-Modus", "EAX.25 mode", "EAX.25-modus", "Mode EAX.25", "Režim EAX.25", "Tryb EAX.25",
                     "Modo EAX.25", "Modalità EAX.25", "Режим EAX.25", "Режим EAX.25", "Modo EAX.25"),
    't2e_eax_mode_tip': (
        "Modulo 128 (SABME). Ein ankommendes SABM wird immer angenommen. Auf einem DAMA-Master-Port gilt immer „nie“.",
        "Modulo 128 (SABME). An incoming SABM is always accepted. On a DAMA master port “never” always applies.",
        "Modulo 128 (SABME). Een binnenkomende SABM wordt altijd geaccepteerd. Op een DAMA-masterpoort geldt altijd "
        "“nooit”.",
        "Modulo 128 (SABME). Un SABM entrant est toujours accepté. Sur un port maître DAMA, « jamais » s'applique "
        "toujours.",
        "Modulo 128 (SABME). Příchozí SABM je vždy přijat. Na portu DAMA master platí vždy „nikdy“.",
        "Modulo 128 (SABME). Przychodzący SABM jest zawsze przyjmowany. Na porcie DAMA master zawsze obowiązuje "
        "„nigdy”.",
        "Módulo 128 (SABME). Um SABM recebido é sempre aceite. Numa porta mestre DAMA aplica-se sempre “nunca”.",
        "Modulo 128 (SABME). Un SABM in arrivo è sempre accettato. Su una porta master DAMA vale sempre “mai”.",
        "Модуль 128 (SABME). Входящий SABM принимается всегда. На порту DAMA-мастера всегда действует «никогда».",
        "Модуль 128 (SABME). Вхідний SABM приймається завжди. На порту DAMA-майстра завжди діє «ніколи».",
        "Módulo 128 (SABME). Un SABM entrante se acepta siempre. En un puerto maestro DAMA siempre rige “nunca”."),
    't2e_eax_mode_off': ("nie", "never", "nooit", "jamais", "nikdy", "nigdy", "nunca", "mai", "никогда", "ніколи",
                         "nunca"),
    't2e_eax_mode_accept': ("nur wenn Gegenstelle", "only if the peer starts", "alleen als tegenstation begint",
                            "si la station distante commence", "jen když začne protistanice",
                            "tylko gdy zacznie stacja zdalna", "só se a estação remota começar",
                            "solo se inizia la stazione remota", "только если начинает корреспондент",
                            "лише якщо починає кореспондент", "solo si empieza la estación remota"),
    't2e_eax_mode_try': ("bevorzugt", "preferred", "voorkeur", "préféré", "preferováno", "preferowany", "preferido",
                         "preferito", "предпочтительно", "переважно", "preferido"),
    't2e_eax_mode_only': ("nur EAX", "EAX only", "alleen EAX", "EAX seulement", "jen EAX", "tylko EAX", "só EAX",
                          "solo EAX", "только EAX", "лише EAX", "solo EAX"),
    't2e_eax_maxframe': ("MaxFrame EAX (k)",) * 11,
    't2e_eax_maxframe_tip': (
        "Unbestätigte I-Frames je Verbindung bei Modulo 128. Ab Werk 32.",
        "Unacknowledged I frames per link at modulo 128. Default 32.",
        "Onbevestigde I-frames per verbinding bij modulo 128. Standaard 32.",
        "Trames I non acquittées par liaison en modulo 128. Par défaut 32.",
        "Nepotvrzené I-rámce na spojení při modulo 128. Výchozí 32.",
        "Niepotwierdzone ramki I na połączenie przy modulo 128. Domyślnie 32.",
        "Tramas I não confirmadas por ligação em módulo 128. Predefinição 32.",
        "Trame I non confermate per collegamento con modulo 128. Predefinito 32.",
        "Неподтверждённые I-кадры на соединение при модуле 128. По умолчанию 32.",
        "Непідтверджені I-кадри на з’єднання при модулі 128. Типово 32.",
        "Tramas I sin confirmar por enlace con módulo 128. Por defecto 32."),
    't2e_eax_fallback_tries': ("SABME-Versuche", "SABME tries", "SABME-pogingen", "Essais SABME", "Pokusy SABME",
                               "Próby SABME", "Tentativas SABME", "Tentativi SABME", "Попытки SABME", "Спроби SABME",
                               "Intentos SABME"),
    't2e_eax_fallback_tries_tip': (
        "Bei „bevorzugt“: so viele SABME (je T1), dann ruft PoPT mit SABM. Ab Werk 2.",
        "With “preferred”: this many SABME (one T1 each), then PoPT calls with SABM. Default 2.",
        "Bij “voorkeur”: zoveel SABME (elk één T1), daarna roept PoPT met SABM. Standaard 2.",
        "Avec « préféré » : autant de SABME (un T1 chacun), puis PoPT appelle avec SABM. Par défaut 2.",
        "Při „preferováno“: tolik SABME (každý jeden T1), pak PoPT volá s SABM. Výchozí 2.",
        "Przy „preferowany”: tyle SABME (każdy jeden T1), potem PoPT wywołuje SABM. Domyślnie 2.",
        "Com “preferido”: tantos SABME (um T1 cada), depois o PoPT chama com SABM. Predefinição 2.",
        "Con “preferito”: tanti SABME (un T1 ciascuno), poi PoPT chiama con SABM. Predefinito 2.",
        "При «предпочтительно»: столько SABME (по одному T1), затем PoPT вызывает с SABM. По умолчанию 2.",
        "При «переважно»: стільки SABME (по одному T1), потім PoPT викликає з SABM. Типово 2.",
        "Con “preferido”: tantos SABME (un T1 cada uno), luego PoPT llama con SABM. Por defecto 2."),
    't2e_eax_burst_max_s': ("Längster I-Frame-Block (s)", "Longest I frame block (s)", "Langste I-frameblok (s)",
                            "Bloc de trames I max (s)", "Nejdelší blok I-rámců (s)", "Najdłuższy blok ramek I (s)",
                            "Bloco de tramas I máximo (s)", "Blocco di trame I massimo (s)",
                            "Макс. блок I-кадров (с)", "Найдовший блок I-кадрів (с)",
                            "Bloque I más largo (s)"),
    't2e_eax_burst_max_s_tip': (
        "Längste Sendezeit eines Blocks von I-Frames am Stück. Ab Werk 10 s.",
        "Longest air time of one block of I frames. Default 10 s.",
        "Langste zendtijd van één blok I-frames. Standaard 10 s.",
        "Durée d'émission maximale d'un bloc de trames I. Par défaut 10 s.",
        "Nejdelší doba vysílání jednoho bloku I-rámců. Výchozí 10 s.",
        "Najdłuższy czas nadawania jednego bloku ramek I. Domyślnie 10 s.",
        "Tempo de emissão máximo de um bloco de tramas I. Predefinição 10 s.",
        "Tempo di trasmissione massimo di un blocco di trame I. Predefinito 10 s.",
        "Наибольшее время передачи одного блока I-кадров. По умолчанию 10 с.",
        "Найбільший час передавання одного блоку I-кадрів. Типово 10 с.",
        "Tiempo de emisión máximo de un bloque de tramas I. Por defecto 10 s."),
    't2e_eax_dm_fallback': ("Bei DM sofort SABM", "SABM at once on DM", "Bij DM direct SABM",
                            "SABM immédiat sur DM", "Při DM ihned SABM", "Przy DM od razu SABM",
                            "Com DM, SABM de imediato", "Con DM subito SABM", "При DM сразу SABM",
                            "При DM одразу SABM", "Con DM, SABM de inmediato"),
    't2e_eax_dm_fallback_tip': (
        "Bei „bevorzugt“: Antwortet die Gegenstelle auf SABME mit DM, ruft PoPT sofort mit SABM. Ab Werk an.",
        "With “preferred”: if the peer answers SABME with DM, PoPT calls with SABM at once. On by default.",
        "Bij “voorkeur”: antwoordt het tegenstation op SABME met DM, dan roept PoPT direct met SABM. Standaard aan.",
        "Avec « préféré » : si la station distante répond DM à SABME, PoPT appelle aussitôt avec SABM. Activé par "
        "défaut.",
        "Při „preferováno“: odpoví-li protistanice na SABME s DM, PoPT ihned volá s SABM. Výchozí zapnuto.",
        "Przy „preferowany”: gdy stacja zdalna odpowie na SABME przez DM, PoPT od razu wywołuje SABM. Domyślnie "
        "włączone.",
        "Com “preferido”: se a estação remota responder DM ao SABME, o PoPT chama de imediato com SABM. Ligado por "
        "predefinição.",
        "Con “preferito”: se la stazione remota risponde DM a SABME, PoPT chiama subito con SABM. Attivo per default.",
        "При «предпочтительно»: если корреспондент отвечает на SABME кадром DM, PoPT сразу вызывает с SABM. По "
        "умолчанию вкл.",
        "При «переважно»: якщо кореспондент відповідає на SABME кадром DM, PoPT одразу викликає з SABM. Типово увімк.",
        "Con “preferido”: si la estación remota responde DM a SABME, PoPT llama de inmediato con SABM. Activado por "
        "defecto."),
    't2e_eax_xid': ("XID senden", "Send XID", "XID verzenden", "Envoyer XID", "Posílat XID", "Wysyłaj XID",
                    "Enviar XID", "Invia XID", "Отправлять XID", "Надсилати XID", "Enviar XID"),
    't2e_eax_xid_tip': (
        "Nach UA auf eigenes SABME die eigenen Werte per XID melden. Wer XID mit FRMR oder DM ablehnt, bekommt keins "
        "mehr. Ab Werk aus (TNN lehnt XID mit FRMR ab, das kostet einen Link-Reset).",
        "After UA to our SABME, report our values with XID. Stations that refuse XID with FRMR or DM get none again. "
        "Off by default (TNN refuses XID with FRMR, which costs a link reset).",
        "Na UA op eigen SABME de eigen waarden met XID melden. Wie XID met FRMR of DM weigert, krijgt er geen meer. "
        "Standaard uit (TNN weigert XID met FRMR, dat kost een link-reset).",
        "Après UA à notre SABME, annoncer nos valeurs par XID. Qui refuse XID par FRMR ou DM n'en reçoit plus. "
        "Désactivé par défaut (TNN refuse XID par FRMR, ce qui coûte une réinitialisation du lien).",
        "Po UA na vlastní SABME oznámit vlastní hodnoty přes XID. Kdo XID odmítne s FRMR nebo DM, už žádné nedostane. "
        "Výchozí vypnuto (TNN odmítá XID s FRMR, to stojí reset linky).",
        "Po UA na własne SABME podać własne wartości przez XID. Kto odrzuci XID przez FRMR lub DM, nie dostanie go "
        "więcej. Domyślnie wyłączone (TNN odrzuca XID przez FRMR, to kosztuje reset łącza).",
        "Após UA ao nosso SABME, comunicar os nossos valores por XID. Quem recusar XID com FRMR ou DM não recebe mais. "
        "Desligado por predefinição (o TNN recusa XID com FRMR, o que custa um reset da ligação).",
        "Dopo UA al nostro SABME, comunicare i nostri valori con XID. Chi rifiuta XID con FRMR o DM non ne riceve più. "
        "Spento per default (TNN rifiuta XID con FRMR, costa un reset del link).",
        "После UA на наш SABME сообщить свои значения через XID. Кто отклоняет XID кадром FRMR или DM, больше его не "
        "получит. По умолчанию выкл (TNN отклоняет XID кадром FRMR, это стоит сброса линка).",
        "Після UA на наш SABME повідомити свої значення через XID. Хто відхиляє XID кадром FRMR або DM, більше його "
        "не отримає. Типово вимк (TNN відхиляє XID кадром FRMR, це коштує скидання лінку).",
        "Tras UA a nuestro SABME, comunicar nuestros valores con XID. Quien rechace XID con FRMR o DM no recibe más. "
        "Apagado por defecto (TNN rechaza XID con FRMR, eso cuesta un reset del enlace)."),
    # -- DAMA slave
    't2e_eax_xid_answer_s': ("XID-Antwort je Station (s)", "XID answer per station (s)", "XID-antwoord per station (s)",
                             "Réponse XID par station (s)", "Odpověď XID na stanici (s)", "Odpowiedź XID na stację (s)",
                             "Resposta XID por estação (s)", "Risposta XID per stazione (s)",
                             "Ответ XID на станцию (с)", "Відповідь XID на станцію (с)",
                             "Resp. XID por estación (s)"),
    't2e_eax_xid_answer_s_tip': (
        "Fragt eine Station vor dem Verbindungsaufbau per XID nach unseren Werten, antwortet PoPT ihr höchstens einmal "
        "in dieser Zeit; weitere XID bleiben unbeantwortet, die Station ruft dann mit SABM. 0 = jedes XID beantworten. "
        "Ab Werk 60 s.",
        "If a station asks for our values with XID before the link, PoPT answers it at most once in this time; "
        "further XID stay unanswered and the station calls with SABM. 0 = answer every XID. Default 60 s.",
        "Vraagt een station vóór de verbinding met XID naar onze waarden, dan antwoordt PoPT hoogstens één keer in "
        "deze tijd; verdere XID blijven onbeantwoord en het station roept met SABM. 0 = elke XID beantwoorden. "
        "Standaard 60 s.",
        "Si une station demande nos valeurs par XID avant la liaison, PoPT lui répond au plus une fois pendant ce "
        "temps ; les autres XID restent sans réponse et la station appelle avec SABM. 0 = répondre à chaque XID. "
        "Par défaut 60 s.",
        "Ptá-li se stanice před spojením pomocí XID na naše hodnoty, PoPT jí v této době odpoví nejvýše jednou; další "
        "XID zůstanou bez odpovědi a stanice volá s SABM. 0 = odpovídat na každé XID. Výchozí 60 s.",
        "Jeśli stacja przed połączeniem pyta przez XID o nasze wartości, PoPT odpowiada jej najwyżej raz w tym czasie; "
        "kolejne XID pozostają bez odpowiedzi, a stacja wywołuje SABM. 0 = odpowiadać na każde XID. Domyślnie 60 s.",
        "Se uma estação pedir os nossos valores por XID antes da ligação, o PoPT responde-lhe no máximo uma vez neste "
        "tempo; outros XID ficam sem resposta e a estação chama com SABM. 0 = responder a cada XID. Predefinição 60 s.",
        "Se una stazione chiede i nostri valori con XID prima del collegamento, PoPT le risponde al massimo una volta "
        "in questo tempo; altri XID restano senza risposta e la stazione chiama con SABM. 0 = rispondere a ogni XID. "
        "Default 60 s.",
        "Если станция до соединения запрашивает наши параметры через XID, PoPT отвечает ей не чаще одного раза за это "
        "время; остальные XID остаются без ответа, и станция вызывает с SABM. 0 = отвечать на каждый XID. "
        "По умолчанию 60 с.",
        "Якщо станція до з'єднання запитує наші параметри через XID, PoPT відповідає їй не частіше одного разу за цей "
        "час; інші XID лишаються без відповіді, і станція викликає з SABM. 0 = відповідати на кожен XID. "
        "Типово 60 с.",
        "Si una estación pide nuestros valores por XID antes del enlace, PoPT le responde como máximo una vez en este "
        "tiempo; los demás XID quedan sin respuesta y la estación llama con SABM. 0 = responder a cada XID. "
        "Por defecto 60 s."),
    't2e_dama_slave_mode': ("DAMA-Slave", "DAMA slave", "DAMA-slave", "DAMA esclave", "DAMA slave", "DAMA slave",
                            "DAMA escravo", "DAMA slave", "DAMA-ведомый", "DAMA-ведений", "DAMA esclavo"),
    't2e_dama_slave_mode_tip': (
        "aus (ab Werk): normales CSMA. feste Master: nur die eingetragenen Master gelten. automatisch: ein Master gilt, "
        "wenn er genug DAMA-Frames sendet und uns geantwortet hat. Mit Master sendet PoPT nur, wenn er pollt.",
        "off (default): normal CSMA. fixed masters: only the listed masters count. automatic: a master counts when it "
        "sends enough DAMA frames and has answered us. With a master PoPT sends only when polled.",
        "uit (standaard): normaal CSMA. vaste masters: alleen de ingevoerde masters tellen. automatisch: een master "
        "telt als hij genoeg DAMA-frames zendt en ons heeft geantwoord. Met master zendt PoPT alleen als hij pollt.",
        "arrêt (défaut) : CSMA normal. maîtres fixes : seuls les maîtres listés comptent. automatique : un maître "
        "compte s'il envoie assez de trames DAMA et nous a répondu. Avec un maître, PoPT n'émet que s'il est "
        "interrogé.",
        "vyp (výchozí): běžné CSMA. pevní mastři: platí jen zapsaní mastři. automaticky: master platí, když vysílá "
        "dost rámců DAMA a odpověděl nám. S masterem PoPT vysílá jen na výzvu.",
        "wył. (domyślnie): zwykłe CSMA. stali mastery: liczą się tylko wpisani mastery. automatycznie: master liczy "
        "się, gdy wysyła dość ramek DAMA i nam odpowiedział. Z masterem PoPT nadaje tylko po odpytaniu.",
        "desligado (predefinição): CSMA normal. mestres fixos: só contam os mestres indicados. automático: um mestre "
        "conta se enviar tramas DAMA suficientes e nos tiver respondido. Com mestre, o PoPT só emite quando "
        "sondado.",
        "spento (predefinito): CSMA normale. master fissi: valgono solo i master elencati. automatico: un master vale "
        "se invia abbastanza trame DAMA e ci ha risposto. Con un master PoPT trasmette solo quando interrogato.",
        "выкл (по умолчанию): обычный CSMA. фиксированные мастера: учитываются только указанные. автоматически: "
        "мастер учитывается, если шлёт достаточно DAMA-кадров и ответил нам. С мастером PoPT передаёт только по "
        "опросу.",
        "вимк (типово): звичайний CSMA. фіксовані майстри: враховуються лише вказані. автоматично: майстер "
        "враховується, якщо надсилає досить DAMA-кадрів і відповів нам. З майстром PoPT передає лише за "
        "опитуванням.",
        "apagado (por defecto): CSMA normal. maestros fijos: solo cuentan los maestros indicados. automático: un "
        "maestro cuenta si envía suficientes tramas DAMA y nos ha respondido. Con maestro, PoPT solo emite cuando "
        "lo sondean."),
    't2e_dama_slave_mode_off': ("aus", "off", "uit", "arrêt", "vyp", "wył.", "desligado", "spento", "выкл", "вимк",
                                "apagado"),
    't2e_dama_slave_mode_fixed': ("feste Master", "fixed masters", "vaste masters", "maîtres fixes", "pevní mastři",
                                  "stali mastery", "mestres fixos", "master fissi", "фиксированные мастера",
                                  "фіксовані майстри", "maestros fijos"),
    't2e_dama_slave_mode_auto': ("automatisch", "automatic", "automatisch", "automatique", "automaticky",
                                 "automatycznie", "automático", "automatico", "автоматически", "автоматично",
                                 "automático"),
    't2e_dama_masters': ("Master-Rufzeichen", "Master calls", "Master-roepnamen", "Indicatifs des maîtres",
                         "Značky masterů", "Znaki masterów", "Indicativos dos mestres", "Nominativi dei master",
                         "Позывные мастеров", "Позивні майстрів", "Indicativos de maestros"),
    't2e_dama_masters_tip': (
        "Rufzeichen mit SSID, durch Leerzeichen oder Komma getrennt; der erste ist der bevorzugte.",
        "Calls with SSID, separated by spaces or commas; the first is preferred.",
        "Roepnamen met SSID, gescheiden door spaties of komma's; de eerste heeft voorkeur.",
        "Indicatifs avec SSID, séparés par espaces ou virgules ; le premier est préféré.",
        "Značky se SSID oddělené mezerou nebo čárkou; první je preferovaný.",
        "Znaki z SSID, oddzielone spacją lub przecinkiem; pierwszy jest preferowany.",
        "Indicativos com SSID, separados por espaços ou vírgulas; o primeiro é o preferido.",
        "Nominativi con SSID, separati da spazi o virgole; il primo è il preferito.",
        "Позывные с SSID через пробел или запятую; первый — предпочтительный.",
        "Позивні з SSID через пробіл або кому; перший — пріоритетний.",
        "Indicativos con SSID, separados por espacios o comas; el primero es el preferido."),
    't2e_dama_min_frames': ("Mindestzahl Frames", "Minimum frames", "Minimum aantal frames", "Trames minimum",
                            "Minimum rámců", "Minimum ramek", "Mínimo de tramas", "Trame minime", "Минимум кадров",
                            "Мінімум кадрів", "Mínimo de tramas"),
    't2e_dama_min_frames_tip': (
        "So viele DAMA-Frames muss ein Master im Zeitfenster senden. Ab Werk 3.",
        "A master must send this many DAMA frames within the window. Default 3.",
        "Zoveel DAMA-frames moet een master binnen het venster zenden. Standaard 3.",
        "Nombre de trames DAMA qu'un maître doit émettre dans la fenêtre. Par défaut 3.",
        "Tolik rámců DAMA musí master v okně vyslat. Výchozí 3.",
        "Tyle ramek DAMA master musi wysłać w oknie. Domyślnie 3.",
        "Um mestre tem de enviar este número de tramas DAMA na janela. Predefinição 3.",
        "Un master deve inviare tante trame DAMA nella finestra. Predefinito 3.",
        "Столько DAMA-кадров мастер должен передать в окне. По умолчанию 3.",
        "Стільки DAMA-кадрів майстер має передати у вікні. Типово 3.",
        "Un maestro debe enviar tantas tramas DAMA en la ventana. Por defecto 3."),
    't2e_dama_window_s': ("Zeitfenster (s)", "Window (s)", "Venster (s)", "Fenêtre (s)", "Okno (s)", "Okno (s)",
                          "Janela (s)", "Finestra (s)", "Окно (с)", "Вікно (с)", "Ventana (s)"),
    't2e_dama_window_s_tip': (
        "Zeitfenster für die Mindestzahl Frames. Ab Werk 60 s.", "Window for the minimum frames. Default 60 s.",
        "Venster voor het minimum aantal frames. Standaard 60 s.", "Fenêtre pour le minimum de trames. Par défaut 60 s.",
        "Okno pro minimum rámců. Výchozí 60 s.", "Okno dla minimum ramek. Domyślnie 60 s.",
        "Janela para o mínimo de tramas. Predefinição 60 s.", "Finestra per le trame minime. Predefinito 60 s.",
        "Окно для минимума кадров. По умолчанию 60 с.", "Вікно для мінімуму кадрів. Типово 60 с.",
        "Ventana para el mínimo de tramas. Por defecto 60 s."),
    't2e_dama_lost_s': ("Master verloren nach (s)", "Master lost after (s)", "Master verloren na (s)",
                        "Maître perdu après (s)", "Master ztracen po (s)", "Master utracony po (s)",
                        "Mestre perdido após (s)", "Master perso dopo (s)", "Мастер потерян через (с)",
                        "Майстра втрачено через (с)", "Maestro perdido tras (s)"),
    't2e_dama_lost_s_tip': (
        "So lange kein Frame vom Master: zurück zu CSMA oder zum nächsten Master. Ab Werk 120 s.",
        "No frame from the master for this long: back to CSMA or to the next master. Default 120 s.",
        "Zo lang geen frame van de master: terug naar CSMA of naar de volgende master. Standaard 120 s.",
        "Aucune trame du maître pendant ce temps : retour en CSMA ou au maître suivant. Par défaut 120 s.",
        "Tak dlouho žádný rámec od mastera: zpět na CSMA nebo k dalšímu masteru. Výchozí 120 s.",
        "Tak długo brak ramki od mastera: powrót do CSMA lub do następnego mastera. Domyślnie 120 s.",
        "Sem tramas do mestre durante este tempo: volta a CSMA ou ao mestre seguinte. Predefinição 120 s.",
        "Nessuna trama dal master per questo tempo: ritorno a CSMA o al master successivo. Predefinito 120 s.",
        "Нет кадров от мастера столько времени: назад к CSMA или к следующему мастеру. По умолчанию 120 с.",
        "Немає кадрів від майстра стільки часу: назад до CSMA або до наступного майстра. Типово 120 с.",
        "Sin tramas del maestro durante este tiempo: vuelta a CSMA o al siguiente maestro. Por defecto 120 s."),
    't2e_dama_back_s': ("Zurück zum bevorzugten nach (s)", "Back to preferred after (s)",
                        "Terug naar voorkeur na (s)", "Retour au préféré après (s)", "Zpět k preferovanému po (s)",
                        "Powrót do preferowanego po (s)", "Voltar ao preferido após (s)",
                        "Ritorno al preferito dopo (s)", "Возврат к основному через (с)",
                        "Повернення до пріоритетного через (с)", "Volver al preferido tras (s)"),
    't2e_dama_back_s_tip': (
        "Nach dieser Zeit wechselt PoPT zurück zu einem weiter vorn eingetragenen Master. Ab Werk 300 s.",
        "After this time PoPT goes back to a master listed further up. Default 300 s.",
        "Na deze tijd gaat PoPT terug naar een master die hoger in de lijst staat. Standaard 300 s.",
        "Après ce délai, PoPT revient à un maître placé plus haut dans la liste. Par défaut 300 s.",
        "Po této době se PoPT vrátí k masteru zapsanému výše. Výchozí 300 s.",
        "Po tym czasie PoPT wraca do mastera wpisanego wyżej. Domyślnie 300 s.",
        "Após este tempo o PoPT volta a um mestre mais acima na lista. Predefinição 300 s.",
        "Dopo questo tempo PoPT torna a un master più in alto nella lista. Predefinito 300 s.",
        "Через это время PoPT возвращается к мастеру выше по списку. По умолчанию 300 с.",
        "Через цей час PoPT повертається до майстра вище у списку. Типово 300 с.",
        "Tras este tiempo PoPT vuelve a un maestro situado más arriba en la lista. Por defecto 300 s."),
    # P181 / PRIO 46: DAMA slave criterion 3 - the distance to the master (own locator to its locator, user database)
    't2e_dama_max_km': ("Master höchstens entfernt (km)", "Master at most away (km)", "Master hoogstens op (km)",
                        "Maître au plus à (km)", "Master nejvýše vzdálen (km)", "Maks. odległość mastera (km)",
                        "Mestre no máximo a (km)", "Master al massimo a (km)", "Мастер не дальше (км)",
                        "Майстер не далі (км)", "Maestro como máximo a (km)"),
    't2e_dama_max_km_tip': (
        "Ein Master gilt nur bis zu dieser Entfernung (eigener Locator zum Locator des Masters aus der "
        "Benutzerdatenbank). 0 = keine Grenze (ab Werk).",
        "A master counts only up to this distance (own locator to the master's locator from the user database). "
        "0 = no limit (default).",
        "Een master telt alleen tot deze afstand (eigen locator tot de locator van de master uit de "
        "gebruikersdatabase). 0 = geen grens (standaard).",
        "Un maître ne compte que jusqu'à cette distance (propre locator jusqu'au locator du maître dans la base "
        "des utilisateurs). 0 = pas de limite (par défaut).",
        "Master platí jen do této vzdálenosti (vlastní lokátor k lokátoru mastera z databáze uživatelů). "
        "0 = bez omezení (výchozí).",
        "Master liczy się tylko do tej odległości (własny lokator do lokatora mastera z bazy użytkowników). "
        "0 = bez limitu (domyślnie).",
        "Um mestre só conta até esta distância (locator próprio até ao locator do mestre na base de dados de "
        "utilizadores). 0 = sem limite (predefinição).",
        "Un master vale solo fino a questa distanza (proprio locator fino al locator del master nel database "
        "utenti). 0 = nessun limite (predefinito).",
        "Мастер учитывается только до этого расстояния (свой локатор до локатора мастера из базы "
        "пользователей). 0 = без ограничения (по умолчанию).",
        "Майстер враховується лише до цієї відстані (свій локатор до локатора майстра з бази користувачів). "
        "0 = без обмеження (типово).",
        "Un maestro solo cuenta hasta esta distancia (locator propio hasta el locator del maestro en la base de "
        "usuarios). 0 = sin límite (por defecto)."),
    't2e_dama_unknown_ok': ("Master ohne Locator gilt", "Master without locator counts",
                            "Master zonder locator telt", "Maître sans locator compte", "Master bez lokátoru platí",
                            "Bez lokatora: liczy się", "Mestre sem locator conta",
                            "Master senza locator vale", "Без локатора: учитывать",
                            "Без локатора: враховувати", "Maestro sin locator cuenta"),
    't2e_dama_unknown_ok_tip': (
        "An (ab Werk): ein Master ohne bekannte Entfernung gilt. Aus: nur mit Locator und innerhalb der "
        "Entfernung.",
        "On (default): a master with an unknown distance counts. Off: only with a locator and within the "
        "distance.",
        "Aan (standaard): een master met onbekende afstand telt. Uit: alleen met locator en binnen de afstand.",
        "Activé (par défaut) : un maître à distance inconnue compte. Désactivé : seulement avec un locator et dans "
        "la distance.",
        "Zapnuto (výchozí): master s neznámou vzdáleností platí. Vypnuto: jen s lokátorem a v rámci vzdálenosti.",
        "Włączone (domyślnie): master o nieznanej odległości się liczy. Wyłączone: tylko z lokatorem i w zasięgu "
        "odległości.",
        "Ligado (predefinição): um mestre com distância desconhecida conta. Desligado: só com locator e dentro da "
        "distância.",
        "Attivo (predefinito): un master a distanza sconosciuta vale. Disattivo: solo con locator ed entro la "
        "distanza.",
        "Вкл. (по умолчанию): мастер с неизвестным расстоянием учитывается. Выкл.: только с локатором и в "
        "пределах расстояния.",
        "Увімк. (типово): майстер з невідомою відстанню враховується. Вимк.: лише з локатором і в межах "
        "відстані.",
        "Activado (por defecto): un maestro con distancia desconocida cuenta. Desactivado: solo con locator y "
        "dentro de la distancia."),
    # -- DAMA master
    't2e_dama_master': ("Als DAMA-Master arbeiten", "Work as DAMA master", "Als DAMA-master werken",
                        "Fonctionner en maître DAMA", "Pracovat jako DAMA master", "Pracuj jako DAMA master",
                        "Funcionar como mestre DAMA", "Funziona come master DAMA", "Работать DAMA-мастером",
                        "Працювати DAMA-майстром", "Funcionar como maestro DAMA"),
    't2e_dama_master_tip': (
        "Ab Werk aus. An: PoPT bestimmt als Master, wann die Stationen auf diesem Kanal senden dürfen. Nur mit "
        "Einverständnis der Nutzer des Kanals. Ein eingeschalteter DAMA-Slave hat Vorrang. EAX.25 ist auf dem Port "
        "dann aus.",
        "Off by default. On: PoPT as master decides when the stations on this channel may send. Only with the consent "
        "of the users of the channel. A DAMA slave mode that is on wins. EAX.25 is off on the port then.",
        "Standaard uit. Aan: PoPT bepaalt als master wanneer de stations op dit kanaal mogen zenden. Alleen met "
        "instemming van de gebruikers van het kanaal. Een ingeschakelde DAMA-slave heeft voorrang. EAX.25 is dan uit "
        "op de poort.",
        "Désactivé par défaut. Activé : PoPT, en maître, décide quand les stations de ce canal peuvent émettre. "
        "Seulement avec l'accord des utilisateurs du canal. Un mode esclave DAMA actif a priorité. EAX.25 est alors "
        "désactivé sur le port.",
        "Výchozí vyp. Zap: PoPT jako master určuje, kdy smějí stanice na tomto kanálu vysílat. Jen se souhlasem "
        "uživatelů kanálu. Zapnutý DAMA slave má přednost. EAX.25 je pak na portu vypnuto.",
        "Domyślnie wył. Wł.: PoPT jako master decyduje, kiedy stacje na tym kanale mogą nadawać. Tylko za zgodą "
        "użytkowników kanału. Włączony DAMA slave ma pierwszeństwo. EAX.25 jest wtedy na porcie wyłączone.",
        "Desligado por predefinição. Ligado: o PoPT, como mestre, decide quando as estações deste canal podem emitir. "
        "Só com o consentimento dos utilizadores do canal. Um modo escravo DAMA ligado tem prioridade. O EAX.25 fica "
        "então desligado na porta.",
        "Spento per default. Acceso: PoPT come master decide quando le stazioni di questo canale possono trasmettere. "
        "Solo con il consenso degli utenti del canale. Un DAMA slave attivo ha la precedenza. EAX.25 è allora spento "
        "sulla porta.",
        "По умолчанию выкл. Вкл: PoPT как мастер решает, когда станциям этого канала можно передавать. Только с "
        "согласия пользователей канала. Включённый DAMA-ведомый имеет приоритет. EAX.25 на порту тогда выключен.",
        "Типово вимк. Увімк: PoPT як майстер вирішує, коли станціям цього каналу можна передавати. Лише за згодою "
        "користувачів каналу. Увімкнений DAMA-ведений має пріоритет. EAX.25 на порту тоді вимкнено.",
        "Apagado por defecto. Encendido: PoPT, como maestro, decide cuándo pueden emitir las estaciones de este canal. "
        "Solo con el consentimiento de los usuarios del canal. Un modo esclavo DAMA activo tiene prioridad. EAX.25 "
        "queda entonces apagado en el puerto."),
    't2e_dama_master_on': (
        "DAMA-Master an: PoPT steuert den Kanal. EAX.25 ist auf diesem Port aus.",
        "DAMA master on: PoPT controls the channel. EAX.25 is off on this port.",
        "DAMA-master aan: PoPT stuurt het kanaal. EAX.25 is uit op deze poort.",
        "Maître DAMA actif : PoPT pilote le canal. EAX.25 est désactivé sur ce port.",
        "DAMA master zap: PoPT řídí kanál. EAX.25 je na tomto portu vypnuto.",
        "DAMA master wł.: PoPT steruje kanałem. EAX.25 jest na tym porcie wyłączone.",
        "Mestre DAMA ligado: o PoPT controla o canal. O EAX.25 está desligado nesta porta.",
        "Master DAMA acceso: PoPT controlla il canale. EAX.25 è spento su questa porta.",
        "DAMA-мастер вкл: PoPT управляет каналом. EAX.25 на этом порту выключен.",
        "DAMA-майстер увімк: PoPT керує каналом. EAX.25 на цьому порту вимкнено.",
        "Maestro DAMA activo: PoPT controla el canal. EAX.25 está apagado en este puerto."),
    't2e_dama_master_slave_wins': (
        "DAMA-Master wirkt nicht: der DAMA-Slave-Modus ist an und hat Vorrang.",
        "DAMA master has no effect: the DAMA slave mode is on and wins.",
        "DAMA-master werkt niet: de DAMA-slavemodus staat aan en heeft voorrang.",
        "Le maître DAMA est sans effet : le mode esclave DAMA est actif et a priorité.",
        "DAMA master nepůsobí: režim DAMA slave je zapnutý a má přednost.",
        "DAMA master nie działa: tryb DAMA slave jest włączony i ma pierwszeństwo.",
        "O mestre DAMA não tem efeito: o modo escravo DAMA está ligado e tem prioridade.",
        "Il master DAMA non ha effetto: la modalità DAMA slave è attiva e ha la precedenza.",
        "DAMA-мастер не действует: режим DAMA-ведомого включён и имеет приоритет.",
        "DAMA-майстер не діє: режим DAMA-веденого увімкнено, він має пріоритет.",
        "El maestro DAMA no tiene efecto: el modo esclavo DAMA está activo y tiene prioridad."),
    't2e_dama_tout_s': ("Pause nach Poll (s)", "Pause after poll (s)", "Pauze na poll (s)",
                        "Pause après interrogation (s)", "Pauza po výzvě (s)", "Przerwa po odpytaniu (s)",
                        "Pausa após sondagem (s)", "Pausa dopo il poll (s)", "Пауза после опроса (с)",
                        "Пауза після опитування (с)", "Pausa tras sondeo (s)"),
    't2e_dama_tout_s_tip': (
        "Stille nach einem Poll, bevor der nächste Nutzer dran ist. Ab Werk 1 s.",
        "Silence after a poll before the next user. Default 1 s.",
        "Stilte na een poll voordat de volgende gebruiker aan de beurt is. Standaard 1 s.",
        "Silence après une interrogation avant l'utilisateur suivant. Par défaut 1 s.",
        "Ticho po výzvě, než přijde na řadu další uživatel. Výchozí 1 s.",
        "Cisza po odpytaniu przed kolejnym użytkownikiem. Domyślnie 1 s.",
        "Silêncio após uma sondagem antes do utilizador seguinte. Predefinição 1 s.",
        "Silenzio dopo un poll prima dell'utente successivo. Predefinito 1 s.",
        "Тишина после опроса перед следующим пользователем. По умолчанию 1 с.",
        "Тиша після опитування перед наступним користувачем. Типово 1 с.",
        "Silencio tras un sondeo antes del siguiente usuario. Por defecto 1 s."),
    't2e_dama_max_prio': ("Längster Poll-Abstand (s)", "Longest poll interval (s)", "Langste poll-interval (s)",
                          "Intervalle d'interrogation max (s)", "Nejdelší interval výzev (s)",
                          "Najdłuższy odstęp odpytań (s)", "Intervalo de sondagem máximo (s)",
                          "Intervallo di poll massimo (s)", "Наибольший интервал опроса (с)",
                          "Найбільший інтервал опитування (с)", "Intervalo de sondeo máximo (s)"),
    't2e_dama_max_prio_tip': (
        "Längster Abstand zwischen zwei Polls eines Nutzers ohne Daten. Ab Werk 15 s.",
        "Longest interval between two polls of a user without data. Default 15 s.",
        "Langste tijd tussen twee polls van een gebruiker zonder data. Standaard 15 s.",
        "Intervalle maximal entre deux interrogations d'un utilisateur sans données. Par défaut 15 s.",
        "Nejdelší interval mezi dvěma výzvami uživatele bez dat. Výchozí 15 s.",
        "Najdłuższy odstęp między dwoma odpytaniami użytkownika bez danych. Domyślnie 15 s.",
        "Intervalo máximo entre duas sondagens de um utilizador sem dados. Predefinição 15 s.",
        "Intervallo massimo tra due poll di un utente senza dati. Predefinito 15 s.",
        "Наибольший интервал между опросами пользователя без данных. По умолчанию 15 с.",
        "Найбільший інтервал між опитуваннями користувача без даних. Типово 15 с.",
        "Intervalo máximo entre dos sondeos de un usuario sin datos. Por defecto 15 s."),
    't2e_dama_idle_after_s': ("Ruhend nach (s)", "Idle after (s)", "Inactief na (s)", "Inactif après (s)",
                              "Nečinný po (s)", "Bezczynny po (s)", "Inativo após (s)", "Inattivo dopo (s)",
                              "Неактивен через (с)", "Неактивний через (с)", "Inactivo tras (s)"),
    't2e_dama_idle_after_s_tip': (
        "So lange keine Daten in beide Richtungen: der Nutzer gilt als ruhend. Ab Werk 600 s.",
        "No data both ways for this long: the user counts as idle. Default 600 s.",
        "Zo lang geen data in beide richtingen: de gebruiker geldt als inactief. Standaard 600 s.",
        "Aucune donnée dans les deux sens pendant ce temps : l'utilisateur est inactif. Par défaut 600 s.",
        "Tak dlouho žádná data oběma směry: uživatel je nečinný. Výchozí 600 s.",
        "Tak długo brak danych w obu kierunkach: użytkownik jest bezczynny. Domyślnie 600 s.",
        "Sem dados nos dois sentidos durante este tempo: o utilizador fica inativo. Predefinição 600 s.",
        "Nessun dato in entrambe le direzioni per questo tempo: l'utente è inattivo. Predefinito 600 s.",
        "Нет данных в обе стороны столько времени: пользователь считается неактивным. По умолчанию 600 с.",
        "Немає даних в обидва боки стільки часу: користувач вважається неактивним. Типово 600 с.",
        "Sin datos en ambos sentidos durante este tiempo: el usuario queda inactivo. Por defecto 600 s."),
    't2e_dama_idle_poll_s': ("Poll-Abstand ruhend (s)", "Poll interval idle (s)", "Poll-interval inactief (s)",
                             "Interrogation si inactif (s)", "Interval výzev nečinných (s)",
                             "Odstęp odpytań bezczynnych (s)", "Intervalo de sondagem inativo (s)",
                             "Intervallo di poll inattivo (s)", "Интервал опроса неактивных (с)",
                             "Інтервал опитування неактивних (с)", "Intervalo de sondeo inactivo (s)"),
    't2e_dama_idle_poll_s_tip': (
        "Ruhende Nutzer werden nur so oft gepollt. Ab Werk 60 s.",
        "Idle users are polled only this often. Default 60 s.",
        "Inactieve gebruikers worden slechts zo vaak gepolld. Standaard 60 s.",
        "Les utilisateurs inactifs ne sont interrogés qu'à cet intervalle. Par défaut 60 s.",
        "Nečinní uživatelé dostávají výzvu jen takto často. Výchozí 60 s.",
        "Bezczynni użytkownicy są odpytywani tylko tak często. Domyślnie 60 s.",
        "Os utilizadores inativos só são sondados com este intervalo. Predefinição 60 s.",
        "Gli utenti inattivi sono interrogati solo con questo intervallo. Predefinito 60 s.",
        "Неактивных пользователей опрашивают только с этим интервалом. По умолчанию 60 с.",
        "Неактивних користувачів опитують лише з цим інтервалом. Типово 60 с.",
        "Los usuarios inactivos solo se sondean con este intervalo. Por defecto 60 s."),
    't2e_dama_pause_every_s': ("Connect-Pause alle (s)", "Connect pause every (s)", "Connect-pauze elke (s)",
                               "Pause de connexion toutes les (s)", "Pauza pro spojení každých (s)",
                               "Przerwa na połączenia co (s)", "Pausa para ligações a cada (s)",
                               "Pausa per connessioni ogni (s)", "Пауза для соединений каждые (с)",
                               "Пауза для з’єднань кожні (с)", "Pausa para conexiones cada (s)"),
    't2e_dama_pause_every_s_tip': (
        "So oft eine stille Pause für neue Verbindungen. 0 = keine. Ab Werk 30 s.",
        "This often a silent pause for new connects. 0 = none. Default 30 s.",
        "Zo vaak een stille pauze voor nieuwe verbindingen. 0 = geen. Standaard 30 s.",
        "À cet intervalle, une pause silencieuse pour de nouvelles connexions. 0 = aucune. Par défaut 30 s.",
        "Takto často tichá pauza pro nová spojení. 0 = žádná. Výchozí 30 s.",
        "Tak często cicha przerwa na nowe połączenia. 0 = brak. Domyślnie 30 s.",
        "Com este intervalo, uma pausa silenciosa para novas ligações. 0 = nenhuma. Predefinição 30 s.",
        "Con questo intervallo una pausa silenziosa per nuove connessioni. 0 = nessuna. Predefinito 30 s.",
        "С этим интервалом тихая пауза для новых соединений. 0 = нет. По умолчанию 30 с.",
        "З цим інтервалом тиха пауза для нових з’єднань. 0 = немає. Типово 30 с.",
        "Con este intervalo, una pausa silenciosa para nuevas conexiones. 0 = ninguna. Por defecto 30 s."),
    't2e_dama_n2': ("Polls ohne Antwort", "Polls without answer", "Polls zonder antwoord",
                    "Interrogations sans réponse", "Výzvy bez odpovědi", "Odpytania bez odpowiedzi",
                    "Sondagens sem resposta", "Poll senza risposta", "Опросы без ответа",
                    "Опитування без відповіді", "Sondeos sin respuesta"),
    't2e_dama_n2_tip': (
        "So viele Polls ohne Antwort, dann wird die Verbindung getrennt. Ab Werk 10.",
        "This many polls without an answer, then the link is dropped. Default 10.",
        "Zoveel polls zonder antwoord, dan wordt de verbinding verbroken. Standaard 10.",
        "Après autant d'interrogations sans réponse, la liaison est coupée. Par défaut 10.",
        "Tolik výzev bez odpovědi, pak se spojení ukončí. Výchozí 10.",
        "Tyle odpytań bez odpowiedzi, potem połączenie jest rozłączane. Domyślnie 10.",
        "Após tantas sondagens sem resposta, a ligação é cortada. Predefinição 10.",
        "Dopo tanti poll senza risposta il collegamento viene chiuso. Predefinito 10.",
        "После стольких опросов без ответа соединение разрывается. По умолчанию 10.",
        "Після стількох опитувань без відповіді з’єднання розривається. Типово 10.",
        "Tras tantos sondeos sin respuesta, se corta el enlace. Por defecto 10."),
    't2e_dama_max_poll_violations': ("Senden ohne Poll: trennen nach", "Sending unpolled: drop after",
                                     "Zenden zonder poll: verbreken na", "Émission non sollicitée : couper après",
                                     "Vysílání bez výzvy: odpojit po", "Nadawanie bez odpytania: rozłącz po",
                                     "Emissão sem sondagem: cortar após", "Trasmissione senza poll: chiudi dopo",
                                     "Передача без опроса: разрыв после", "Передавання без опитування: розрив після",
                                     "Emisión sin sondeo: cortar tras"),
    't2e_dama_max_poll_violations_tip': (
        "Nutzer, die ohne Poll senden, nach so vielen Verstößen trennen. 0 = nur zählen (ab Werk).",
        "Drop users that send without a poll after this many violations. 0 = only count (default).",
        "Gebruikers die zonder poll zenden na zoveel overtredingen verbreken. 0 = alleen tellen (standaard).",
        "Couper les utilisateurs qui émettent sans interrogation après autant d'infractions. 0 = compter seulement "
        "(défaut).",
        "Uživatele vysílající bez výzvy odpojit po tolika porušeních. 0 = jen počítat (výchozí).",
        "Rozłączaj użytkowników nadających bez odpytania po tylu naruszeniach. 0 = tylko licz (domyślnie).",
        "Cortar utilizadores que emitem sem sondagem após tantas infrações. 0 = só contar (predefinição).",
        "Chiudere gli utenti che trasmettono senza poll dopo tante violazioni. 0 = solo contare (predefinito).",
        "Отключать пользователей, передающих без опроса, после стольких нарушений. 0 = только считать (по "
        "умолчанию).",
        "Відключати користувачів, що передають без опитування, після стількох порушень. 0 = лише рахувати (типово).",
        "Cortar a los usuarios que emiten sin sondeo tras tantas infracciones. 0 = solo contar (por defecto)."),
    't2e_dama_mc_rotation': ("Eine Verbindung je Station und Runde", "One link per station and round",
                             "Eén verbinding per station en ronde", "Une liaison par station et par tour",
                             "Jedno spojení na stanici a kolo", "Jedno połączenie na stację i rundę",
                             "Uma ligação por estação e ronda", "Un collegamento per stazione e giro",
                             "Одно соединение на станцию за круг", "Одне з’єднання на станцію за коло",
                             "Un enlace por estación y ronda"),
    't2e_dama_mc_rotation_tip': (
        "Hat eine Station mehrere Verbindungen, kommt je Runde nur eine dran. Ab Werk an.",
        "If a station has several links, only one gets a turn per round. On by default.",
        "Heeft een station meerdere verbindingen, dan komt er per ronde maar één aan de beurt. Standaard aan.",
        "Si une station a plusieurs liaisons, une seule passe par tour. Activé par défaut.",
        "Má-li stanice více spojení, přijde v každém kole na řadu jen jedno. Výchozí zapnuto.",
        "Gdy stacja ma kilka połączeń, w każdej rundzie obsługiwane jest tylko jedno. Domyślnie włączone.",
        "Se uma estação tiver várias ligações, só uma é atendida por ronda. Ligado por predefinição.",
        "Se una stazione ha più collegamenti, solo uno viene servito per giro. Attivo per default.",
        "Если у станции несколько соединений, за круг обслуживается только одно. По умолчанию вкл.",
        "Якщо станція має кілька з’єднань, за коло обслуговується лише одне. Типово увімк.",
        "Si una estación tiene varios enlaces, solo uno tiene turno por ronda. Activado por defecto."),
    # -- errors
    't2e_err_float': ("Bitte eine Zahl eingeben.", "Please enter a number.", "Voer een getal in.",
                      "Veuillez saisir un nombre.", "Zadejte číslo.", "Wpisz liczbę.", "Introduza um número.",
                      "Inserire un numero.", "Введите число.", "Введіть число.", "Introduzca un número."),
    't2e_err_call': ("Ungültiges Rufzeichen: {}", "Invalid call: {}", "Ongeldige roepnaam: {}",
                     "Indicatif invalide : {}", "Neplatná značka: {}", "Nieprawidłowy znak: {}",
                     "Indicativo inválido: {}", "Nominativo non valido: {}", "Неверный позывной: {}",
                     "Неправильний позивний: {}", "Indicativo no válido: {}"),
}
for _key, _texts in _PROTO.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]

# PRIO 35c: TNC terminal window, the other languages (NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
_TR_TNC2EMU.update({
    't2e_term_title': ("TNC-terminal", "Terminal TNC", "TNC terminál", "Terminal TNC", "Terminal TNC",
                       "Terminale TNC", "TNC-терминал", "TNC-термінал", "Terminal TNC"),
    't2e_term_open': ("Terminal openen", "Ouvrir le terminal", "Otevřít terminál", "Otwórz terminal",
                      "Abrir terminal", "Apri terminale", "Открыть терминал", "Відкрити термінал", "Abrir terminal"),
    't2e_term_port': ("Poort:", "Port :", "Port:", "Port:", "Porta:", "Porta:", "Порт:", "Порт:", "Puerto:"),
    't2e_term_connect': ("Verbinden", "Connecter", "Připojit", "Połącz", "Ligar", "Connetti", "Подключить",
                         "Під’єднати", "Conectar"),
    't2e_term_disconnect': ("Verbreken", "Déconnecter", "Odpojit", "Rozłącz", "Desligar", "Disconnetti",
                            "Отключить", "Від’єднати", "Desconectar"),
    't2e_term_channel': ("Kanaal:", "Canal :", "Kanál:", "Kanał:", "Canal:", "Canale:", "Канал:", "Канал:",
                         "Canal:"),
    't2e_term_esc': ("ESC",) * 9,
    't2e_term_esc_hint': (
        "ESC: de regel is een TNC-commando (Esc-toets schakelt om)",
        "ESC : la ligne est une commande TNC (la touche Échap bascule)",
        "ESC: řádek je příkaz TNC (klávesa Esc přepíná)",
        "ESC: wiersz jest poleceniem TNC (klawisz Esc przełącza)",
        "ESC: a linha é um comando TNC (a tecla Esc alterna)",
        "ESC: la riga è un comando TNC (il tasto Esc commuta)",
        "ESC: строка — команда TNC (клавиша Esc переключает)",
        "ESC: рядок — команда TNC (клавіша Esc перемикає)",
        "ESC: la línea es un comando TNC (la tecla Esc alterna)"),
    't2e_term_send': ("Verzenden", "Envoyer", "Odeslat", "Wyślij", "Enviar", "Invia", "Отправить", "Надіслати",
                      "Enviar"),
    't2e_term_no_ports': ("Er draait geen TNC2-EMU-poort.", "Aucun port TNC2-EMU actif.",
                          "Neběží žádný port TNC2-EMU.", "Nie działa żaden port TNC2-EMU.",
                          "Nenhuma porta TNC2-EMU ativa.", "Nessuna porta TNC2-EMU attiva.",
                          "Нет работающего порта TNC2-EMU.", "Немає робочого порту TNC2-EMU.",
                          "No hay ningún puerto TNC2-EMU activo."),
    't2e_term_connected': ("Verbonden met poort {}.", "Connecté au port {}.", "Připojeno k portu {}.",
                           "Połączono z portem {}.", "Ligado à porta {}.", "Connesso alla porta {}.",
                           "Подключено к порту {}.", "Під’єднано до порту {}.", "Conectado al puerto {}."),
    't2e_term_disconnected': ("Niet verbonden.", "Non connecté.", "Nepřipojeno.", "Nie połączono.",
                              "Não ligado.", "Non connesso.", "Не подключено.", "Не під’єднано.",
                              "No conectado."),
    't2e_term_busy': ("Poort {} is bezet: {}", "Le port {} est occupé : {}", "Port {} je obsazen: {}",
                      "Port {} jest zajęty: {}", "A porta {} está ocupada: {}", "La porta {} è occupata: {}",
                      "Порт {} занят: {}", "Порт {} зайнятий: {}", "El puerto {} está ocupado: {}"),
    't2e_term_stopped': ("Poort {} draait niet.", "Le port {} n'est pas actif.", "Port {} neběží.",
                         "Port {} nie działa.", "A porta {} não está ativa.", "La porta {} non è attiva.",
                         "Порт {} не работает.", "Порт {} не працює.", "El puerto {} no está activo."),
    't2e_term_closed': ("Poort {} is gestopt.", "Le port {} a été arrêté.", "Port {} byl ukončen.",
                        "Port {} został zatrzymany.", "A porta {} foi parada.", "La porta {} è stata fermata.",
                        "Порт {} остановлен.", "Порт {} зупинено.", "El puerto {} se ha detenido."),
    't2e_term_full': (
        "De poort neemt nu niets aan, verzend het nog eens.",
        "Le port n'accepte rien pour le moment, veuillez renvoyer.",
        "Port teď nic nepřijímá, odešlete prosím znovu.",
        "Port teraz nic nie przyjmuje, wyślij ponownie.",
        "A porta não aceita nada neste momento, envie de novo.",
        "La porta al momento non accetta nulla, inviare di nuovo.",
        "Порт сейчас ничего не принимает, отправьте ещё раз.",
        "Порт зараз нічого не приймає, надішліть ще раз.",
        "El puerto no acepta nada ahora, envíe de nuevo."),
    't2e_term_no_host': (
        "Hostmode werkt niet in dit venster. Sluit daarvoor een hostmode-programma aan.",
        "Le mode hôte ne fonctionne pas dans cette fenêtre. Connectez pour cela un programme en mode hôte.",
        "Hostmode v tomto okně nefunguje. Připojte k tomu program pro hostmode.",
        "Hostmode nie działa w tym oknie. Podłącz do tego program hostmode.",
        "O modo host não funciona nesta janela. Para isso ligue um programa de modo host.",
        "Il modo host non funziona in questa finestra. Collegare a tale scopo un programma host mode.",
        "Режим хоста в этом окне не работает. Для этого подключите программу режима хоста.",
        "Режим хоста в цьому вікні не працює. Для цього під’єднайте програму режиму хоста.",
        "El modo host no funciona en esta ventana. Para ello conecte un programa de modo host."),
    't2e_term_no_kiss': (
        "KISS werkt niet in dit venster. Sluit daarvoor een KISS-programma aan.",
        "KISS ne fonctionne pas dans cette fenêtre. Connectez pour cela un programme KISS.",
        "KISS v tomto okně nefunguje. Připojte k tomu program KISS.",
        "KISS nie działa w tym oknie. Podłącz do tego program KISS.",
        "O KISS não funciona nesta janela. Para isso ligue um programa KISS.",
        "KISS non funziona in questa finestra. Collegare a tale scopo un programma KISS.",
        "KISS в этом окне не работает. Для этого подключите программу KISS.",
        "KISS у цьому вікні не працює. Для цього під’єднайте програму KISS.",
        "KISS no funciona en esta ventana. Para ello conecte un programa KISS."),
    't2e_term_locked': (
        "De poort staat in modus {}. Het venster bedient alleen de terminalmodus.",
        "Le port est en mode {}. La fenêtre ne gère que le mode terminal.",
        "Port je v režimu {}. Okno obsluhuje jen terminálový režim.",
        "Port jest w trybie {}. Okno obsługuje tylko tryb terminala.",
        "A porta está no modo {}. A janela só trabalha no modo terminal.",
        "La porta è in modalità {}. La finestra gestisce solo la modalità terminale.",
        "Порт в режиме {}. Окно работает только в режиме терминала.",
        "Порт у режимі {}. Вікно працює лише в режимі термінала.",
        "El puerto está en modo {}. La ventana solo trabaja en modo terminal."),
})

# PRIO 35d: watch the host mode in the TNC terminal window, every language (DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
_TAP = {
    't2e_term_tap': ("Hostmode mitlesen", "Watch host mode", "Hostmode meelezen", "Suivre le mode hôte",
                     "Sledovat hostmode", "Podgląd hostmode", "Acompanhar modo host", "Segui modo host",
                     "Следить за режимом хоста", "Стежити за режимом хоста", "Seguir modo host"),
    't2e_term_tap_tip': (
        "Nur lesen: zeigt den Hostmode-Verkehr des gewählten Ports, wenn ein Programm (z. B. ein Node) ihn nutzt. "
        "Ab Werk aus. Die Mitschrift bleibt im Speicher, nie in Log oder Datei, und wird beim Ausschalten und "
        "Schließen gelöscht. Sie kann Texte von Nutzern enthalten.",
        "Read only: shows the host mode traffic of the chosen port while a program (e.g. a node) uses it. Off by "
        "default. The trace stays in memory, never in a log or file, and is deleted when switched off or closed. "
        "It can contain texts of users.",
        "Alleen lezen: toont het hostmode-verkeer van de gekozen poort als een programma (bijv. een node) die "
        "gebruikt. Standaard uit. De registratie blijft in het geheugen, nooit in log of bestand, en wordt bij "
        "uitschakelen en sluiten gewist. Ze kan teksten van gebruikers bevatten.",
        "Lecture seule : affiche le trafic en mode hôte du port choisi lorsqu'un programme (p. ex. un nœud) "
        "l'utilise. Désactivé par défaut. La trace reste en mémoire, jamais dans un journal ou un fichier, et est "
        "effacée à la désactivation et à la fermeture. Elle peut contenir des textes d'utilisateurs.",
        "Jen čtení: zobrazuje provoz hostmode zvoleného portu, když jej používá program (např. node). Výchozí "
        "vyp. Záznam zůstává v paměti, nikdy v logu ani souboru, a při vypnutí a zavření se smaže. Může "
        "obsahovat texty uživatelů.",
        "Tylko odczyt: pokazuje ruch hostmode wybranego portu, gdy używa go program (np. node). Domyślnie wył. "
        "Zapis zostaje w pamięci, nigdy w logu ani pliku, i jest usuwany przy wyłączeniu i zamknięciu. Może "
        "zawierać teksty użytkowników.",
        "Só leitura: mostra o tráfego em modo host da porta escolhida quando um programa (p. ex. um node) a usa. "
        "Desligado por predefinição. O registo fica em memória, nunca em log ou ficheiro, e é apagado ao desligar "
        "e ao fechar. Pode conter textos de utilizadores.",
        "Sola lettura: mostra il traffico in modo host della porta scelta mentre un programma (p. es. un nodo) la "
        "usa. Spento per default. La traccia resta in memoria, mai in log o file, e viene cancellata allo "
        "spegnimento e alla chiusura. Può contenere testi degli utenti.",
        "Только чтение: показывает обмен в режиме хоста выбранного порта, когда его использует программа "
        "(например, узел). По умолчанию выкл. Запись хранится только в памяти, никогда в логе или файле, и "
        "удаляется при выключении и закрытии. Может содержать тексты пользователей.",
        "Лише читання: показує обмін у режимі хоста вибраного порту, коли його використовує програма "
        "(наприклад, вузол). Типово вимк. Запис зберігається лише в пам’яті, ніколи в лозі чи файлі, і "
        "видаляється при вимкненні та закритті. Може містити тексти користувачів.",
        "Solo lectura: muestra el tráfico en modo host del puerto elegido mientras un programa (p. ej. un nodo) lo "
        "usa. Apagado por defecto. La traza queda en memoria, nunca en log ni archivo, y se borra al apagar y al "
        "cerrar. Puede contener textos de usuarios."),
    't2e_term_tap_polls': ("Polls ausblenden", "Hide polls", "Polls verbergen", "Masquer les interrogations",
                           "Skrýt dotazy", "Ukryj odpytania", "Ocultar sondagens", "Nascondi poll",
                           "Скрыть опросы", "Приховати опитування", "Ocultar sondeos"),
    't2e_term_tap_polls_tip': (
        "Blendet die ständigen G-Abfragen des Programms und leere OK-Antworten aus.",
        "Hides the program's constant G polls and empty OK answers.",
        "Verbergt de voortdurende G-polls van het programma en lege OK-antwoorden.",
        "Masque les interrogations G permanentes du programme et les réponses OK vides.",
        "Skryje stálé dotazy G programu a prázdné odpovědi OK.",
        "Ukrywa ciągłe odpytania G programu i puste odpowiedzi OK.",
        "Oculta as sondagens G constantes do programa e as respostas OK vazias.",
        "Nasconde i continui poll G del programma e le risposte OK vuote.",
        "Скрывает постоянные G-опросы программы и пустые ответы OK.",
        "Приховує постійні G-опитування програми та порожні відповіді OK.",
        "Oculta los sondeos G constantes del programa y las respuestas OK vacías."),
    't2e_term_tap_on': ("Hostmode von Port {} wird mitgelesen (nur lesen).",
                        "Watching the host mode of port {} (read only).",
                        "Hostmode van poort {} wordt meegelezen (alleen lezen).",
                        "Suivi du mode hôte du port {} (lecture seule).",
                        "Sleduje se hostmode portu {} (jen čtení).",
                        "Podgląd hostmode portu {} (tylko odczyt).",
                        "A acompanhar o modo host da porta {} (só leitura).",
                        "Si segue il modo host della porta {} (sola lettura).",
                        "Слежение за режимом хоста порта {} (только чтение).",
                        "Стеження за режимом хоста порту {} (лише читання).",
                        "Siguiendo el modo host del puerto {} (solo lectura)."),
    't2e_term_tap_wait': ("Port {} ist gerade nicht im Hostmode. Die Mitschrift beginnt, sobald ein Programm "
                          "JHOST1 sendet.",
                          "Port {} is not in host mode right now. The trace starts as soon as a program sends "
                          "JHOST1.",
                          "Poort {} staat nu niet in hostmode. De registratie begint zodra een programma JHOST1 "
                          "zendt.",
                          "Le port {} n'est pas en mode hôte. La trace commence dès qu'un programme envoie JHOST1.",
                          "Port {} teď není v hostmode. Záznam začne, jakmile program pošle JHOST1.",
                          "Port {} nie jest teraz w hostmode. Zapis zacznie się, gdy program wyśle JHOST1.",
                          "A porta {} não está em modo host. O registo começa assim que um programa enviar JHOST1.",
                          "La porta {} non è in modo host. La traccia inizia appena un programma invia JHOST1.",
                          "Порт {} сейчас не в режиме хоста. Запись начнётся, как только программа пошлёт JHOST1.",
                          "Порт {} зараз не в режимі хоста. Запис почнеться, щойно програма надішле JHOST1.",
                          "El puerto {} no está en modo host. La traza empieza en cuanto un programa envíe JHOST1."),
    't2e_term_tap_off': ("Mitlesen beendet, Mitschrift gelöscht.", "Watching ended, trace deleted.",
                         "Meelezen beëindigd, registratie gewist.", "Suivi terminé, trace effacée.",
                         "Sledování ukončeno, záznam smazán.", "Podgląd zakończony, zapis usunięty.",
                         "Acompanhamento terminado, registo apagado.", "Monitoraggio terminato, traccia cancellata.",
                         "Слежение завершено, запись удалена.", "Стеження завершено, запис видалено.",
                         "Seguimiento terminado, traza borrada."),
}
for _key, _texts in _TAP.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]

# PRIO 45a: probe the TNC when the port opens (port window), every language (DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
_PROBE = {
    't2e_tnc_probe': ("TNC beim Öffnen prüfen", "Probe the TNC when opening", "TNC bij openen controleren",
                      "Sonder le TNC à l'ouverture", "Při otevření zjistit TNC", "Sprawdź TNC przy otwarciu",
                      "Verificar o TNC ao abrir", "Verifica il TNC all'apertura", "Проверять TNC при открытии",
                      "Перевіряти TNC під час відкриття", "Comprobar el TNC al abrir"),
    't2e_tnc_probe_tip': (
        "Ab Werk aus. An: PoPT fragt beim Öffnen, in welchem Modus der TNC steht und welche Firmware er hat "
        "(TheFirmware, TAPR-artig), und zeigt das Ergebnis hier. Die Probe sendet erst ^C ^C ^C mit Pausen "
        "(Kommandomodus), nie eine leere Zeile: der TNC sendet dabei nichts auf Funk. Für TNCs mit "
        "Werkseinstellungen. Nicht erkannt: ein TNC im WA8DED-Hostmode. Das Öffnen dauert etwa 4 s länger.",
        "Off by default. On: when the port opens PoPT asks which mode the TNC is in and which firmware it has "
        "(TheFirmware, TAPR-like) and shows the result here. The probe first sends ^C ^C ^C with pauses (command "
        "mode), never an empty line: the TNC sends nothing on the air. For TNCs with factory settings. Not "
        "recognised: a TNC in WA8DED host mode. Opening takes about 4 s longer.",
        "Standaard uit. Aan: bij het openen vraagt PoPT in welke modus de TNC staat en welke firmware hij heeft "
        "(TheFirmware, TAPR-achtig) en toont het resultaat hier. De test zendt eerst ^C ^C ^C met pauzes "
        "(commandomodus), nooit een lege regel: de TNC zendt daarbij niets uit. Voor TNC's met "
        "fabrieksinstellingen. Niet herkend: een TNC in WA8DED-hostmode. Openen duurt ongeveer 4 s langer.",
        "Désactivé par défaut. Activé : à l'ouverture, PoPT demande dans quel mode est le TNC et quel firmware il "
        "a (TheFirmware, type TAPR) et affiche le résultat ici. Le sondage envoie d'abord ^C ^C ^C avec des "
        "pauses (mode commande), jamais une ligne vide : le TNC n'émet rien. Pour des TNC aux réglages d'usine. "
        "Non reconnu : un TNC en mode hôte WA8DED. L'ouverture prend environ 4 s de plus.",
        "Výchozí vyp. Zap: při otevření PoPT zjistí, v jakém režimu TNC je a jaký má firmware (TheFirmware, typ "
        "TAPR), a ukáže výsledek zde. Test nejprve pošle ^C ^C ^C s pauzami (příkazový režim), nikdy prázdný "
        "řádek: TNC přitom nic nevysílá. Pro TNC s továrním nastavením. Nerozpozná: TNC v hostmode WA8DED. "
        "Otevření trvá asi o 4 s déle.",
        "Domyślnie wył. Wł.: przy otwarciu PoPT sprawdza, w jakim trybie jest TNC i jaki ma firmware "
        "(TheFirmware, typu TAPR), i pokazuje wynik tutaj. Test najpierw wysyła ^C ^C ^C z przerwami (tryb "
        "poleceń), nigdy pustej linii: TNC niczego nie nadaje. Dla TNC z ustawieniami fabrycznymi. Nie "
        "rozpoznaje: TNC w hostmode WA8DED. Otwarcie trwa ok. 4 s dłużej.",
        "Desligado por predefinição. Ligado: ao abrir, o PoPT pergunta em que modo está o TNC e que firmware tem "
        "(TheFirmware, tipo TAPR) e mostra o resultado aqui. A sondagem envia primeiro ^C ^C ^C com pausas (modo "
        "de comando), nunca uma linha vazia: o TNC não transmite nada. Para TNCs com definições de fábrica. Não "
        "reconhecido: um TNC em modo host WA8DED. Abrir demora cerca de 4 s mais.",
        "Spento per default. Acceso: all'apertura PoPT chiede in che modo è il TNC e che firmware ha "
        "(TheFirmware, tipo TAPR) e mostra qui il risultato. La prova invia prima ^C ^C ^C con pause (modo "
        "comandi), mai una riga vuota: il TNC non trasmette nulla. Per TNC con impostazioni di fabbrica. Non "
        "riconosciuto: un TNC in modo host WA8DED. L'apertura dura circa 4 s in più.",
        "По умолчанию выкл. Вкл.: при открытии PoPT выясняет, в каком режиме TNC и какая у него прошивка "
        "(TheFirmware, типа TAPR), и показывает результат здесь. Проверка сначала посылает ^C ^C ^C с паузами "
        "(командный режим), никогда пустую строку: TNC ничего не передаёт в эфир. Для TNC с заводскими "
        "настройками. Не распознаётся: TNC в режиме хоста WA8DED. Открытие длится примерно на 4 с дольше.",
        "Типово вимк. Увімк.: під час відкриття PoPT з'ясовує, у якому режимі TNC і яка в нього прошивка "
        "(TheFirmware, типу TAPR), і показує результат тут. Перевірка спочатку надсилає ^C ^C ^C з паузами "
        "(командний режим), ніколи порожній рядок: TNC нічого не передає в ефір. Для TNC із заводськими "
        "налаштуваннями. Не розпізнається: TNC у режимі хоста WA8DED. Відкриття триває приблизно на 4 с довше.",
        "Apagado por defecto. Encendido: al abrir, PoPT pregunta en qué modo está el TNC y qué firmware tiene "
        "(TheFirmware, tipo TAPR) y muestra aquí el resultado. La prueba envía primero ^C ^C ^C con pausas (modo "
        "comando), nunca una línea vacía: el TNC no transmite nada. Para TNC con ajustes de fábrica. No "
        "reconocido: un TNC en modo host WA8DED. Abrir tarda unos 4 s más."),
    't2e_tnc_probe_kiss_exit': ("Version auch im KISS-Modus", "Version also in KISS mode",
                                "Versie ook in KISS-modus", "Version aussi en mode KISS", "Verze i v režimu KISS",
                                "Wersja także w trybie KISS", "Versão também em modo KISS",
                                "Versione anche in modo KISS", "Версия и в режиме KISS", "Версія і в режимі KISS",
                                "Versión también en modo KISS"),
    't2e_tnc_probe_kiss_exit_tip': (
        "Ab Werk aus. Nur mit der Prüfung: antwortet der TNC nicht (KISS), holt PoPT ihn mit C0 FF C0 kurz aus "
        "KISS, liest die Version und schaltet ihn auf dem Weg der Firmware zurück (TF: ESC @K, TAPR-artig: "
        "RESTART). Klappt das nicht, steht eine Warnung im Log. Reine KISS-Geräte bleiben unberührt. PoPT "
        "speichert dabei nichts im TNC.",
        "Off by default. Only with the probe: if the TNC does not answer (KISS), PoPT takes it out of KISS with "
        "C0 FF C0 for a moment, reads the version and switches it back the firmware's way (TF: ESC @K, TAPR-like: "
        "RESTART). If that fails, a warning is logged. KISS-only devices are not touched. PoPT stores nothing in "
        "the TNC.",
        "Standaard uit. Alleen met de test: antwoordt de TNC niet (KISS), dan haalt PoPT hem met C0 FF C0 even "
        "uit KISS, leest de versie en schakelt hem op de manier van de firmware terug (TF: ESC @K, TAPR-achtig: "
        "RESTART). Lukt dat niet, dan staat er een waarschuwing in het log. Pure KISS-apparaten blijven "
        "onaangeroerd. PoPT slaat daarbij niets op in de TNC.",
        "Désactivé par défaut. Seulement avec le sondage : si le TNC ne répond pas (KISS), PoPT le sort un instant "
        "de KISS avec C0 FF C0, lit la version et le remet à la manière du firmware (TF : ESC @K, type TAPR : "
        "RESTART). En cas d'échec, un avertissement est journalisé. Les appareils purement KISS ne sont pas "
        "touchés. PoPT n'enregistre rien dans le TNC.",
        "Výchozí vyp. Jen s testem: když TNC neodpovídá (KISS), PoPT ho pomocí C0 FF C0 na chvíli vyvede z KISS, "
        "přečte verzi a vrátí ho cestou firmwaru (TF: ESC @K, typ TAPR: RESTART). Když se to nepovede, je v logu "
        "varování. Čistá KISS zařízení zůstanou nedotčena. PoPT přitom do TNC nic neukládá.",
        "Domyślnie wył. Tylko z testem: gdy TNC nie odpowiada (KISS), PoPT na chwilę wyprowadza go z KISS przez "
        "C0 FF C0, czyta wersję i przełącza z powrotem sposobem firmware (TF: ESC @K, typu TAPR: RESTART). Gdy "
        "się nie uda, w logu jest ostrzeżenie. Czyste urządzenia KISS pozostają nietknięte. PoPT niczego nie "
        "zapisuje w TNC.",
        "Desligado por predefinição. Só com a sondagem: se o TNC não responder (KISS), o PoPT tira-o por um "
        "momento do KISS com C0 FF C0, lê a versão e volta a pô-lo pela via do firmware (TF: ESC @K, tipo TAPR: "
        "RESTART). Se falhar, fica um aviso no log. Aparelhos só KISS não são tocados. O PoPT não grava nada no "
        "TNC.",
        "Spento per default. Solo con la prova: se il TNC non risponde (KISS), PoPT lo fa uscire un attimo da "
        "KISS con C0 FF C0, legge la versione e lo riporta indietro nel modo del firmware (TF: ESC @K, tipo TAPR: "
        "RESTART). Se non riesce, c'è un avviso nel log. I dispositivi solo KISS non vengono toccati. PoPT non "
        "salva nulla nel TNC.",
        "По умолчанию выкл. Только вместе с проверкой: если TNC не отвечает (KISS), PoPT ненадолго выводит его "
        "из KISS через C0 FF C0, читает версию и возвращает способом прошивки (TF: ESC @K, типа TAPR: RESTART). "
        "Если не получилось, в логе предупреждение. Чистые KISS-устройства не затрагиваются. PoPT ничего не "
        "сохраняет в TNC.",
        "Типово вимк. Лише разом із перевіркою: якщо TNC не відповідає (KISS), PoPT ненадовго виводить його з "
        "KISS через C0 FF C0, читає версію і повертає способом прошивки (TF: ESC @K, типу TAPR: RESTART). Якщо "
        "не вдалося, у лозі попередження. Чисті KISS-пристрої не зачіпаються. PoPT нічого не зберігає в TNC.",
        "Apagado por defecto. Solo con la prueba: si el TNC no responde (KISS), PoPT lo saca un momento de KISS "
        "con C0 FF C0, lee la versión y lo devuelve a la manera del firmware (TF: ESC @K, tipo TAPR: RESTART). "
        "Si falla, queda un aviso en el log. Los aparatos solo KISS no se tocan. PoPT no guarda nada en el TNC."),
    't2e_tnc_probe_found': ("Zuletzt erkannt: {}", "Last found: {}", "Laatst herkend: {}",
                            "Dernier résultat : {}", "Naposledy zjištěno: {}", "Ostatnio wykryto: {}",
                            "Último resultado: {}", "Ultimo risultato: {}", "Последний результат: {}",
                            "Останній результат: {}", "Último resultado: {}"),
}
for _key, _texts in _PROBE.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]

# PRIO 45b: auto KISS and consent for stored TNC commands (port window), every language
_AUTO = {
    't2e_tnc_auto_kiss': ("TNC automatisch in KISS", "Switch the TNC to KISS", "TNC automatisch naar KISS",
                          "Passer le TNC en KISS", "Přepnout TNC do KISS", "Przełącz TNC w KISS",
                          "Pôr o TNC em KISS", "Porta il TNC in KISS", "Переключать TNC в KISS",
                          "Перемикати TNC у KISS", "Pasar el TNC a KISS"),
    't2e_tnc_auto_kiss_tip': (
        "Ab Werk aus. Nur mit der Prüfung: steht der TNC im Kommando- oder Terminalmodus, schaltet PoPT ihn in KISS "
        "und prüft das. TheFirmware: ESC @K (der TNC merkt sich das nicht). TAPR-artig: KISS ON und RESTART, das "
        "merkt sich der TNC auch nach dem Ausschalten: nur mit der Zustimmung rechts.",
        "Off by default. Only with the probe: if the TNC is in command or terminal mode, PoPT switches it to KISS "
        "and checks it. TheFirmware: ESC @K (not kept by the TNC). TAPR-like: KISS ON and RESTART, which the TNC "
        "keeps after a power-off: only with the consent on the right.",
        "Standaard uit. Alleen met de test: staat de TNC in commando- of terminalmodus, dan schakelt PoPT hem naar "
        "KISS en controleert dat. TheFirmware: ESC @K (de TNC onthoudt dat niet). TAPR-achtig: KISS ON en RESTART, "
        "dat onthoudt de TNC ook na uitschakelen: alleen met de toestemming rechts.",
        "Désactivé par défaut. Seulement avec le sondage : si le TNC est en mode commande ou terminal, PoPT le "
        "passe en KISS et le vérifie. TheFirmware : ESC @K (non mémorisé par le TNC). Type TAPR : KISS ON et "
        "RESTART, que le TNC garde même éteint : seulement avec l'accord à droite.",
        "Výchozí vyp. Jen s testem: je-li TNC v příkazovém nebo terminálovém režimu, PoPT ho přepne do KISS a "
        "ověří to. TheFirmware: ESC @K (TNC si to nepamatuje). Typ TAPR: KISS ON a RESTART, to si TNC pamatuje i "
        "po vypnutí: jen se souhlasem vpravo.",
        "Domyślnie wył. Tylko z testem: gdy TNC jest w trybie poleceń lub terminala, PoPT przełącza go w KISS i "
        "to sprawdza. TheFirmware: ESC @K (TNC tego nie zapamiętuje). Typu TAPR: KISS ON i RESTART, co TNC "
        "pamięta także po wyłączeniu: tylko ze zgodą po prawej.",
        "Desligado por predefinição. Só com a sondagem: se o TNC estiver em modo de comando ou terminal, o PoPT "
        "põe-no em KISS e verifica. TheFirmware: ESC @K (o TNC não guarda). Tipo TAPR: KISS ON e RESTART, que o "
        "TNC guarda mesmo desligado: só com o consentimento à direita.",
        "Spento per default. Solo con la prova: se il TNC è in modo comandi o terminale, PoPT lo porta in KISS e "
        "lo verifica. TheFirmware: ESC @K (il TNC non lo memorizza). Tipo TAPR: KISS ON e RESTART, che il TNC "
        "conserva anche da spento: solo con il consenso a destra.",
        "По умолчанию выкл. Только вместе с проверкой: если TNC в командном или терминальном режиме, PoPT "
        "переключает его в KISS и проверяет. TheFirmware: ESC @K (TNC это не запоминает). Типа TAPR: KISS ON и "
        "RESTART, это TNC помнит и после выключения: только с согласием справа.",
        "Типово вимк. Лише разом із перевіркою: якщо TNC у командному чи термінальному режимі, PoPT перемикає "
        "його в KISS і перевіряє. TheFirmware: ESC @K (TNC це не запам'ятовує). Типу TAPR: KISS ON і RESTART, "
        "це TNC пам'ятає і після вимкнення: лише зі згодою праворуч.",
        "Apagado por defecto. Solo con la prueba: si el TNC está en modo comando o terminal, PoPT lo pasa a KISS y "
        "lo comprueba. TheFirmware: ESC @K (el TNC no lo guarda). Tipo TAPR: KISS ON y RESTART, que el TNC guarda "
        "incluso apagado: solo con el consentimiento de la derecha."),
    't2e_tnc_store_ok': ("Dauerhafte TNC-Befehle erlaubt", "Stored TNC commands allowed",
                         "Blijvende TNC-commando's toegestaan", "Commandes TNC mémorisées autorisées",
                         "Trvalé příkazy TNC povoleny", "Trwałe polecenia TNC dozwolone",
                         "Comandos TNC guardados permitidos", "Comandi TNC memorizzati consentiti",
                         "Разрешены сохраняемые команды TNC", "Дозволено збережувані команди TNC",
                         "Comandos TNC guardados permitidos"),
    't2e_tnc_store_ok_tip': (
        "Ab Werk aus. Zustimmung für diesen Port: PoPT darf Befehle senden, die der TNC dauerhaft speichert (KISS "
        "ON). Ausschalten nimmt die Zustimmung zurück.",
        "Off by default. Consent for this port: PoPT may send commands the TNC stores (KISS ON). Switching it off "
        "takes the consent back.",
        "Standaard uit. Toestemming voor deze poort: PoPT mag commando's zenden die de TNC blijvend opslaat (KISS "
        "ON). Uitschakelen trekt de toestemming in.",
        "Désactivé par défaut. Accord pour ce port : PoPT peut envoyer des commandes que le TNC mémorise (KISS "
        "ON). Désactiver retire l'accord.",
        "Výchozí vyp. Souhlas pro tento port: PoPT smí posílat příkazy, které si TNC trvale uloží (KISS ON). "
        "Vypnutím se souhlas odvolá.",
        "Domyślnie wył. Zgoda dla tego portu: PoPT może wysyłać polecenia, które TNC trwale zapisuje (KISS ON). "
        "Wyłączenie cofa zgodę.",
        "Desligado por predefinição. Consentimento para esta porta: o PoPT pode enviar comandos que o TNC guarda "
        "(KISS ON). Desligar retira o consentimento.",
        "Spento per default. Consenso per questa porta: PoPT può inviare comandi che il TNC memorizza (KISS ON). "
        "Spegnere ritira il consenso.",
        "По умолчанию выкл. Согласие для этого порта: PoPT может посылать команды, которые TNC сохраняет (KISS "
        "ON). Выключение отзывает согласие.",
        "Типово вимк. Згода для цього порту: PoPT може надсилати команди, які TNC зберігає (KISS ON). Вимкнення "
        "відкликає згоду.",
        "Apagado por defecto. Consentimiento para este puerto: PoPT puede enviar comandos que el TNC guarda (KISS "
        "ON). Apagarlo retira el consentimiento."),
    't2e_tnc_store_ok_ask': (
        "PoPT darf an diesem Port einen TAPR-artigen TNC mit KISS ON in KISS schalten. Der TNC speichert das: er "
        "startet danach auch ohne PoPT in KISS, bis jemand im Terminal KISS OFF eingibt. Zustimmen?",
        "PoPT may switch a TAPR-like TNC on this port to KISS with KISS ON. The TNC stores this: it then starts in "
        "KISS also without PoPT, until someone enters KISS OFF in a terminal. Agree?",
        "PoPT mag een TAPR-achtige TNC op deze poort met KISS ON naar KISS schakelen. De TNC slaat dat op: hij "
        "start daarna ook zonder PoPT in KISS, tot iemand in een terminal KISS OFF invoert. Akkoord?",
        "PoPT peut passer un TNC de type TAPR de ce port en KISS avec KISS ON. Le TNC le mémorise : il démarre "
        "ensuite en KISS même sans PoPT, jusqu'à ce que quelqu'un tape KISS OFF dans un terminal. D'accord ?",
        "PoPT smí na tomto portu přepnout TNC typu TAPR příkazem KISS ON do KISS. TNC si to uloží: pak startuje "
        "v KISS i bez PoPT, dokud někdo v terminálu nezadá KISS OFF. Souhlasíte?",
        "PoPT może na tym porcie przełączyć TNC typu TAPR poleceniem KISS ON w KISS. TNC to zapisuje: potem "
        "startuje w KISS także bez PoPT, dopóki ktoś w terminalu nie wpisze KISS OFF. Zgoda?",
        "O PoPT pode pôr um TNC tipo TAPR desta porta em KISS com KISS ON. O TNC guarda isso: depois arranca em "
        "KISS também sem o PoPT, até alguém escrever KISS OFF num terminal. Concorda?",
        "PoPT può portare in KISS un TNC tipo TAPR su questa porta con KISS ON. Il TNC lo memorizza: poi parte in "
        "KISS anche senza PoPT, finché qualcuno non digita KISS OFF in un terminale. D'accordo?",
        "PoPT может переключить TNC типа TAPR на этом порту в KISS командой KISS ON. TNC это сохранит: потом он "
        "стартует в KISS и без PoPT, пока кто-нибудь не введёт KISS OFF в терминале. Согласны?",
        "PoPT може перемкнути TNC типу TAPR на цьому порту в KISS командою KISS ON. TNC це збереже: потім він "
        "стартує в KISS і без PoPT, доки хтось не введе KISS OFF у терміналі. Згодні?",
        "PoPT puede pasar a KISS un TNC tipo TAPR de este puerto con KISS ON. El TNC lo guarda: después arranca "
        "en KISS también sin PoPT, hasta que alguien escriba KISS OFF en un terminal. ¿De acuerdo?"),
}
_AUTO['t2e_tnc_probe_ask'] = (
    "Die Probe ist nur für TNCs mit dem Befehlszeichen ^C (Werkseinstellung) gedacht. Wurde es im TNC geändert, "
    "kann ein TAPR-artiger TNC die Zeichen der Probe senden, unverbunden auch als UI-Paket. Probe einschalten?",
    "The probe is meant for TNCs with the command character ^C (factory setting). If it was changed in the TNC, a "
    "TAPR-like TNC can send the probe characters, when not connected even as UI frame. Switch the probe on?",
    "De test is alleen bedoeld voor TNC's met het commandoteken ^C (fabrieksinstelling). Is dat in de TNC "
    "gewijzigd, dan kan een TAPR-achtige TNC de testtekens zenden, onverbonden zelfs als UI-pakket. Test "
    "inschakelen?",
    "Le sondage est prévu pour des TNC avec le caractère de commande ^C (réglage d'usine). S'il a été modifié dans "
    "le TNC, un TNC de type TAPR peut émettre les caractères du sondage, hors connexion même en trame UI. Activer "
    "le sondage ?",
    "Test je určen jen pro TNC s příkazovým znakem ^C (tovární nastavení). Byl-li v TNC změněn, může TNC typu TAPR "
    "znaky testu vyslat, bez spojení i jako UI rámec. Zapnout test?",
    "Test jest przeznaczony tylko dla TNC ze znakiem poleceń ^C (ustawienie fabryczne). Jeśli zmieniono go w TNC, "
    "TNC typu TAPR może nadać znaki testu, bez połączenia nawet jako ramkę UI. Włączyć test?",
    "A sondagem destina-se só a TNCs com o carácter de comando ^C (definição de fábrica). Se foi alterado no TNC, "
    "um TNC tipo TAPR pode transmitir os caracteres da sondagem, sem ligação até como trama UI. Ligar a sondagem?",
    "La prova è pensata solo per TNC con il carattere di comando ^C (impostazione di fabbrica). Se è stato cambiato "
    "nel TNC, un TNC tipo TAPR può trasmettere i caratteri della prova, senza connessione anche come trama UI. "
    "Attivare la prova?",
    "Проверка рассчитана только на TNC с командным символом ^C (заводская настройка). Если его изменили в TNC, "
    "TNC типа TAPR может передать символы проверки, без соединения даже как UI-кадр. Включить проверку?",
    "Перевірка розрахована лише на TNC з командним символом ^C (заводське налаштування). Якщо його змінили в TNC, "
    "TNC типу TAPR може передати символи перевірки, без з'єднання навіть як UI-кадр. Увімкнути перевірку?",
    "La prueba está pensada solo para TNC con el carácter de comando ^C (ajuste de fábrica). Si se cambió en el "
    "TNC, un TNC tipo TAPR puede transmitir los caracteres de la prueba, sin conexión incluso como trama UI. "
    "¿Activar la prueba?")
for _key, _texts in _AUTO.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]

# PRIO 45c: TNC terminal on a real TNC (port lent to the window), every language
_LEND = {
    't2e_term_lend_ask': (
        "Port {} wird für das Terminal abgeschaltet, bis du trennst oder das Fenster schließt. {} Verbindung(en) "
        "werden vorher getrennt. Danach öffnet PoPT den Port wieder und schaltet den TNC in KISS. Fortfahren?",
        "Port {} is switched off for the terminal until you disconnect or close the window. {} link(s) are ended "
        "first. Afterwards PoPT opens the port again and switches the TNC to KISS. Continue?",
        "Poort {} wordt voor de terminal uitgeschakeld tot je verbreekt of het venster sluit. {} verbinding(en) "
        "worden eerst verbroken. Daarna opent PoPT de poort weer en schakelt de TNC naar KISS. Doorgaan?",
        "Le port {} est coupé pour le terminal jusqu'à la déconnexion ou la fermeture de la fenêtre. {} liaison(s) "
        "sont d'abord terminées. Ensuite PoPT rouvre le port et repasse le TNC en KISS. Continuer ?",
        "Port {} se pro terminál vypne, dokud neodpojíš nebo nezavřeš okno. {} spojení se nejprve ukončí. Potom "
        "PoPT port znovu otevře a přepne TNC do KISS. Pokračovat?",
        "Port {} zostanie wyłączony dla terminala, aż rozłączysz lub zamkniesz okno. Najpierw zostanie zakończonych "
        "{} połączeń. Potem PoPT ponownie otworzy port i przełączy TNC w KISS. Kontynuować?",
        "A porta {} é desligada para o terminal até desligares ou fechares a janela. Antes terminam {} ligação(ões). "
        "Depois o PoPT volta a abrir a porta e põe o TNC em KISS. Continuar?",
        "La porta {} viene spenta per il terminale finché non disconnetti o chiudi la finestra. Prima vengono chiusi "
        "{} collegamenti. Poi PoPT riapre la porta e riporta il TNC in KISS. Continuare?",
        "Порт {} отключается для терминала, пока вы не разъедините или не закроете окно. Сначала будут разорваны "
        "соединения: {}. Затем PoPT снова откроет порт и переключит TNC в KISS. Продолжить?",
        "Порт {} вимикається для термінала, доки ви не роз'єднаєте або не закриєте вікно. Спочатку буде розірвано "
        "з'єднання: {}. Потім PoPT знову відкриє порт і перемкне TNC у KISS. Продовжити?",
        "El puerto {} se apaga para el terminal hasta que desconectes o cierres la ventana. Antes se terminan {} "
        "enlace(s). Después PoPT vuelve a abrir el puerto y pasa el TNC a KISS. ¿Continuar?"),
    't2e_term_lending': ("Port {} wird übernommen (Verbindungen trennen, Gerät schließen) …",
                         "Taking over port {} (ending links, closing the device) …",
                         "Poort {} wordt overgenomen (verbindingen verbreken, apparaat sluiten) …",
                         "Reprise du port {} (fin des liaisons, fermeture de l'appareil) …",
                         "Port {} se přebírá (ukončení spojení, zavření zařízení) …",
                         "Przejmowanie portu {} (kończenie połączeń, zamykanie urządzenia) …",
                         "A assumir a porta {} (terminar ligações, fechar o aparelho) …",
                         "Presa della porta {} (chiusura collegamenti e dispositivo) …",
                         "Порт {} перехватывается (разрыв соединений, закрытие устройства) …",
                         "Порт {} перехоплюється (розрив з'єднань, закриття пристрою) …",
                         "Tomando el puerto {} (terminar enlaces, cerrar el aparato) …"),
    't2e_term_lend_failed': ("Port {} konnte nicht übernommen werden ({}). Er läuft weiter wie vorher.",
                             "Port {} could not be taken over ({}). It keeps running as before.",
                             "Poort {} kon niet worden overgenomen ({}). Hij loopt verder als voorheen.",
                             "Le port {} n'a pas pu être repris ({}). Il continue comme avant.",
                             "Port {} se nepodařilo převzít ({}). Běží dál jako předtím.",
                             "Nie udało się przejąć portu {} ({}). Działa dalej jak wcześniej.",
                             "Não foi possível assumir a porta {} ({}). Continua como antes.",
                             "Impossibile prendere la porta {} ({}). Continua come prima.",
                             "Не удалось перехватить порт {} ({}). Он работает как прежде.",
                             "Не вдалося перехопити порт {} ({}). Він працює як раніше.",
                             "No se pudo tomar el puerto {} ({}). Sigue como antes."),
    't2e_term_serial_lost': ("Verbindung zum TNC an Port {} verloren. PoPT öffnet den Port wieder.",
                             "Lost the line to the TNC on port {}. PoPT opens the port again.",
                             "Verbinding met de TNC op poort {} verloren. PoPT opent de poort weer.",
                             "Liaison avec le TNC du port {} perdue. PoPT rouvre le port.",
                             "Spojení s TNC na portu {} ztraceno. PoPT port znovu otevře.",
                             "Utracono łącze z TNC na porcie {}. PoPT ponownie otworzy port.",
                             "Perdida a ligação ao TNC na porta {}. O PoPT volta a abrir a porta.",
                             "Persa la linea verso il TNC sulla porta {}. PoPT riapre la porta.",
                             "Потеряна связь с TNC на порту {}. PoPT снова откроет порт.",
                             "Втрачено зв'язок з TNC на порту {}. PoPT знову відкриє порт.",
                             "Perdida la línea con el TNC del puerto {}. PoPT vuelve a abrir el puerto."),
    # PRIO 45d: a configured serial port that does not run
    't2e_term_port_stopped': ("{}: {} (gestoppt)", "{}: {} (stopped)", "{}: {} (gestopt)", "{}: {} (arrêté)",
                              "{}: {} (zastaven)", "{}: {} (zatrzymany)", "{}: {} (parada)", "{}: {} (fermata)",
                              "{}: {} (остановлен)", "{}: {} (зупинено)", "{}: {} (detenido)"),
    't2e_term_stopped_ask': (
        "Port {} läuft nicht. Das Terminal öffnet die Schnittstelle direkt. Beim Trennen versucht PoPT, den Port "
        "wieder zu starten. Fortfahren?",
        "Port {} is not running. The terminal opens the interface directly. When you disconnect, PoPT tries to "
        "start the port again. Continue?",
        "Poort {} draait niet. De terminal opent de interface direct. Bij het verbreken probeert PoPT de poort "
        "weer te starten. Doorgaan?",
        "Le port {} ne tourne pas. Le terminal ouvre l'interface directement. À la déconnexion, PoPT essaie de "
        "redémarrer le port. Continuer ?",
        "Port {} neběží. Terminál otevře rozhraní přímo. Po odpojení se PoPT pokusí port znovu spustit. "
        "Pokračovat?",
        "Port {} nie działa. Terminal otwiera interfejs bezpośrednio. Po rozłączeniu PoPT spróbuje ponownie "
        "uruchomić port. Kontynuować?",
        "A porta {} não está a funcionar. O terminal abre a interface diretamente. Ao desligar, o PoPT tenta "
        "voltar a iniciar a porta. Continuar?",
        "La porta {} non è attiva. Il terminale apre direttamente l'interfaccia. Alla disconnessione PoPT prova "
        "a riavviare la porta. Continuare?",
        "Порт {} не работает. Терминал открывает интерфейс напрямую. При отключении PoPT попробует снова "
        "запустить порт. Продолжить?",
        "Порт {} не працює. Термінал відкриває інтерфейс напряму. Під час від'єднання PoPT спробує знову "
        "запустити порт. Продовжити?",
        "El puerto {} no está en marcha. El terminal abre la interfaz directamente. Al desconectar, PoPT intenta "
        "arrancar el puerto de nuevo. ¿Continuar?"),
    't2e_term_return_failed': (
        "Port {} ließ sich nicht wieder öffnen. PoPT versucht es mit Pausen weiter, wenn der Geräte-Neustart "
        "eingeschaltet ist.",
        "Port {} could not be opened again. PoPT keeps trying with pauses if the device restart is on.",
        "Poort {} kon niet opnieuw worden geopend. PoPT blijft het met pauzes proberen als de apparaatherstart "
        "aan staat.",
        "Le port {} n'a pas pu être rouvert. PoPT réessaie avec des pauses si le redémarrage de l'appareil est "
        "activé.",
        "Port {} se nepodařilo znovu otevřít. PoPT to zkouší dál s pauzami, pokud je restart zařízení zapnutý.",
        "Nie udało się ponownie otworzyć portu {}. PoPT próbuje dalej z przerwami, jeśli restart urządzenia jest "
        "włączony.",
        "Não foi possível voltar a abrir a porta {}. O PoPT continua a tentar com pausas se o reinício do "
        "dispositivo estiver ligado.",
        "Impossibile riaprire la porta {}. PoPT continua a provare con pause se il riavvio del dispositivo è "
        "attivo.",
        "Порт {} не удалось открыть снова. PoPT продолжает попытки с паузами, если перезапуск устройства "
        "включён.",
        "Порт {} не вдалося відкрити знову. PoPT продовжує спроби з паузами, якщо перезапуск пристрою "
        "увімкнено.",
        "No se pudo abrir de nuevo el puerto {}. PoPT sigue intentándolo con pausas si el reinicio del "
        "dispositivo está activado."),
}
# U2c B1: device not reachable at start / while restarting (port settings header, system message)
_DEV_WAIT = {
    't2e_dev_start_wait': (
        "Port {}: Gerät noch nicht erreichbar, PoPT verbindet weiter …",
        "Port {}: device not reachable yet, PoPT keeps connecting …",
        "Poort {}: apparaat nog niet bereikbaar, PoPT blijft verbinden …",
        "Port {} : appareil pas encore joignable, PoPT continue de se connecter …",
        "Port {}: zařízení zatím nedostupné, PoPT se dál připojuje …",
        "Port {}: urządzenie jeszcze niedostępne, PoPT łączy się dalej …",
        "Porta {}: dispositivo ainda inacessível, o PoPT continua a ligar …",
        "Porta {}: dispositivo non ancora raggiungibile, PoPT continua a connettersi …",
        "Порт {}: устройство пока недоступно, PoPT продолжает подключаться …",
        "Порт {}: пристрій ще недоступний, PoPT продовжує підключатися …",
        "Puerto {}: dispositivo aún no accesible, PoPT sigue conectando …"),
    't2e_dev_state_reconnecting': (
        "verbindet … (Versuch {})", "connecting … (attempt {})", "verbindt … (poging {})",
        "connexion … (essai {})", "připojuje … (pokus {})", "łączy … (próba {})", "a ligar … (tentativa {})",
        "connessione … (tentativo {})", "подключение … (попытка {})", "підключення … (спроба {})",
        "conectando … (intento {})"),
}
_LEND.update(_DEV_WAIT)
for _key, _texts in _LEND.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]


# PRIO 50 (DEV-AX25): T2 learning and answers before the wait after RX, port window expert part
# order: de, en, nl, fr, cs, pl, pt, it, ru, uk, es
_ACKW = {
    't2e_grp_ack': ("Quittung", "Acknowledge", "Bevestiging", "Acquittement", "Potvrzení", "Potwierdzenie",
                    "Confirmação", "Conferma", "Подтверждение", "Підтвердження", "Confirmación"),
    't2e_t2_learn': ("T2 lernen", "Learn T2", "T2 leren", "Apprendre T2", "Učit se T2", "Ucz się T2",
                     "Aprender T2", "Apprendi T2", "Обучать T2", "Навчати T2", "Aprender T2"),
    't2e_t2_learn_tip': (
        "Ab Werk aus. An: Wiederholt die Gegenstelle ein I-Frame, bevor unser T2 abgelaufen ist, senkt PoPT T2 "
        "dieser Verbindung auf den halben Wiederholabstand (mindestens 10 ms). Ändert nur die eigene Antwortzeit.",
        "Off by default. On: if the peer repeats an I frame before our T2 ran out, PoPT lowers T2 of that link to "
        "half the repeat interval (at least 10 ms). Only our own answer time changes.",
        "Standaard uit. Aan: herhaalt het tegenstation een I-frame voordat onze T2 verlopen is, dan verlaagt PoPT "
        "T2 van die verbinding tot de helft van de herhaalafstand (minstens 10 ms). Alleen de eigen antwoordtijd "
        "verandert.",
        "Désactivé par défaut. Activé : si la station distante répète une trame I avant la fin de notre T2, PoPT "
        "abaisse T2 de cette liaison à la moitié de l'intervalle de répétition (au moins 10 ms). Seul notre temps "
        "de réponse change.",
        "Výchozí vypnuto. Zapnuto: zopakuje-li protistanice I-rámec dřív, než vyprší naše T2, sníží PoPT T2 "
        "tohoto spojení na polovinu intervalu opakování (nejméně 10 ms). Mění se jen vlastní doba odpovědi.",
        "Domyślnie wyłączone. Włączone: gdy stacja zdalna powtórzy ramkę I przed upływem naszego T2, PoPT obniża "
        "T2 tego połączenia do połowy odstępu powtórzeń (co najmniej 10 ms). Zmienia się tylko własny czas "
        "odpowiedzi.",
        "Desligado por predefinição. Ligado: se a estação remota repetir uma trama I antes de o nosso T2 acabar, "
        "o PoPT baixa o T2 dessa ligação para metade do intervalo de repetição (no mínimo 10 ms). Só muda o "
        "nosso tempo de resposta.",
        "Spento per default. Acceso: se la stazione remota ripete un frame I prima che scada il nostro T2, PoPT "
        "abbassa il T2 di quel collegamento a metà dell'intervallo di ripetizione (almeno 10 ms). Cambia solo il "
        "nostro tempo di risposta.",
        "По умолчанию выкл. Вкл.: если корреспондент повторяет I-кадр раньше, чем истёк наш T2, PoPT снижает "
        "T2 этого соединения до половины интервала повтора (не меньше 10 мс). Меняется только наше время "
        "ответа.",
        "Типово вимк. Увімк.: якщо кореспондент повторює I-кадр раніше, ніж минув наш T2, PoPT знижує T2 "
        "цього з'єднання до половини інтервалу повтору (не менше 10 мс). Змінюється лише наш час відповіді.",
        "Apagado por defecto. Encendido: si la estación remota repite una trama I antes de que acabe nuestro "
        "T2, PoPT baja el T2 de ese enlace a la mitad del intervalo de repetición (al menos 10 ms). Solo cambia "
        "nuestro tiempo de respuesta."),
    't2e_rx_wait_bypass': ("Vor Ende der Wartezeit", "Before the wait ends", "Voor einde wachttijd",
                           "Avant la fin de l'attente", "Před koncem čekání", "Przed końcem oczekiwania",
                           "Antes do fim da espera", "Prima della fine dell'attesa", "До конца ожидания",
                           "До кінця очікування", "Antes del fin de la espera"),
    't2e_rx_wait_bypass_tip': (
        "Nach jedem Empfang wartet PoPT TXD, bevor es sendet. aus (ab Werk): alles wartet. Poll-Antwort: die "
        "Antwort auf einen Poll der Gegenstelle geht sofort. Mit Quittung: dazu jede fällige Quittung (RR/RNR). "
        "I-Frames, UI, Digi und RX-Echo warten immer; nicht mit DAMA. Auf Simplex-Funk wird ein dritter Sender "
        "nicht geschützt: für Kabel, Pty, AXIP und schnelle Strecken.",
        "After each reception PoPT waits TXD before it sends. off (default): everything waits. poll answer: the "
        "answer to a poll of the peer goes at once. with ack: also every due ack (RR/RNR). I frames, UI, digi and "
        "RX echo always wait; not with DAMA. On a simplex radio channel a third station is not guarded: for "
        "cable, pty, AXIP and fast links.",
        "Na elke ontvangst wacht PoPT TXD voordat het zendt. uit (standaard): alles wacht. Poll-antwoord: het "
        "antwoord op een poll gaat direct. Met bevestiging: ook elke verschuldigde bevestiging (RR/RNR). I-frames, "
        "UI, digi en RX-echo wachten altijd; niet met DAMA. Op simplex-radio wordt een derde zender niet "
        "beschermd: voor kabel, pty, AXIP en snelle verbindingen.",
        "Après chaque réception, PoPT attend TXD avant d'émettre. arrêt (défaut) : tout attend. Réponse au poll : "
        "la réponse à un poll part aussitôt. Avec acquittement : aussi chaque acquittement dû (RR/RNR). Trames I, "
        "UI, digi et écho RX attendent toujours ; pas avec DAMA. Sur une voie radio simplex, une troisième station "
        "n'est pas protégée : pour câble, pty, AXIP et liaisons rapides.",
        "Po každém příjmu PoPT čeká TXD, než vysílá. vyp (výchozí): vše čeká. Odpověď na poll: odpověď na poll "
        "jde ihned. S potvrzením: navíc každé splatné potvrzení (RR/RNR). I-rámce, UI, digi a RX echo čekají "
        "vždy; ne s DAMA. Na simplexním rádiu není chráněna třetí stanice: pro kabel, pty, AXIP a rychlé trasy.",
        "Po każdym odbiorze PoPT czeka TXD, zanim nada. wył. (domyślnie): wszystko czeka. Odpowiedź na poll: "
        "odpowiedź na poll idzie od razu. Z potwierdzeniem: także każde należne potwierdzenie (RR/RNR). Ramki I, "
        "UI, digi i echo RX czekają zawsze; nie z DAMA. Na radiu simplex trzecia stacja nie jest chroniona: dla "
        "kabla, pty, AXIP i szybkich łączy.",
        "Após cada receção, o PoPT espera TXD antes de emitir. desligado (predefinição): tudo espera. Resposta ao "
        "poll: a resposta a um poll sai de imediato. Com confirmação: também cada confirmação devida (RR/RNR). "
        "Tramas I, UI, digi e eco RX esperam sempre; não com DAMA. Em rádio simplex uma terceira estação não é "
        "protegida: para cabo, pty, AXIP e ligações rápidas.",
        "Dopo ogni ricezione PoPT attende TXD prima di trasmettere. spento (default): tutto attende. Risposta al "
        "poll: la risposta a un poll parte subito. Con conferma: anche ogni conferma dovuta (RR/RNR). Frame I, UI, "
        "digi ed eco RX attendono sempre; non con DAMA. Su radio simplex una terza stazione non è protetta: per "
        "cavo, pty, AXIP e collegamenti veloci.",
        "После каждого приёма PoPT ждёт TXD перед передачей. выкл (по умолчанию): всё ждёт. Ответ на опрос: "
        "ответ на опрос уходит сразу. С подтверждением: также каждое положенное подтверждение (RR/RNR). I-кадры, "
        "UI, дигипитер и RX-эхо ждут всегда; не с DAMA. На симплексном радиоканале третья станция не защищена: "
        "для кабеля, pty, AXIP и быстрых линий.",
        "Після кожного прийому PoPT чекає TXD перед передаванням. вимк (типово): усе чекає. Відповідь на "
        "опитування: відповідь іде одразу. З підтвердженням: також кожне належне підтвердження (RR/RNR). "
        "I-кадри, UI, дигіпітер і RX-луна чекають завжди; не з DAMA. На симплексному радіоканалі третя станція "
        "не захищена: для кабелю, pty, AXIP і швидких ліній.",
        "Tras cada recepción PoPT espera TXD antes de transmitir. apagado (por defecto): todo espera. Respuesta "
        "al poll: la respuesta a un poll sale enseguida. Con confirmación: también cada confirmación debida "
        "(RR/RNR). Tramas I, UI, digi y eco RX esperan siempre; no con DAMA. En radio símplex una tercera estación "
        "no queda protegida: para cable, pty, AXIP y enlaces rápidos."),
    't2e_rx_wait_bypass_off': ("aus", "off", "uit", "arrêt", "vyp", "wył.", "desligado", "spento", "выкл", "вимк",
                               "apagado"),
    't2e_rx_wait_bypass_poll': ("Poll-Antwort", "poll answer", "poll-antwoord", "réponse au poll",
                                "odpověď na poll", "odpowiedź na poll", "resposta ao poll", "risposta al poll",
                                "ответ на опрос", "відповідь на опитування", "respuesta al poll"),
    't2e_rx_wait_bypass_ack': ("Poll-Antwort + Quittung", "poll answer + ack", "poll-antwoord + bevestiging",
                               "réponse au poll + acquittement", "odpověď na poll + potvrzení",
                               "odpowiedź na poll + potwierdzenie", "resposta ao poll + confirmação",
                               "risposta al poll + conferma", "ответ на опрос + подтверждение",
                               "відповідь на опитування + підтвердження", "respuesta al poll + confirmación"),
    # PRIO 9 L3 (2): UI gateway ALIAS-n
    't2e_grp_gateway': ("UI-Gateway", "UI gateway", "UI-gateway", "Passerelle UI", "UI brána", "Bramka UI",
                        "Gateway UI", "Gateway UI", "UI-шлюз", "UI-шлюз", "Pasarela UI"),
    't2e_ui_gateway': ("UI über ALIAS-n weitergeben", "Pass UI via ALIAS-n on", "UI via ALIAS-n doorgeven",
                       "Relayer l'UI via ALIAS-n", "Předávat UI přes ALIAS-n", "Przekazuj UI przez ALIAS-n",
                       "Passar UI via ALIAS-n", "Inoltra UI via ALIAS-n", "Передавать UI через ALIAS-n",
                       "Передавати UI через ALIAS-n", "Pasar UI vía ALIAS-n"),
    't2e_ui_gateway_tip': (
        "Ab Werk aus; an beiden Ports nötig. Ein UI-Frame (PID F0) über den Routing-Alias mit SSID n, z. B. die "
        "MAIL-Bake einer Box, geht auf Port n erneut raus, wie bei TNN. Nie auf den Empfangsport. Nur mit Routing. "
        "Fremde können damit auf Port n senden.",
        "Off by default; needed on both ports. A UI frame (PID F0) via the routing alias with SSID n, e.g. the MAIL "
        "beacon of a BBS, goes out again on port n, as in TNN. Never on the receiving port. Only with routing. "
        "Others can send on port n with it.",
        "Standaard uit; op beide poorten nodig. Een UI-frame (PID F0) via de routing-alias met SSID n, bijv. de "
        "MAIL-baken van een box, gaat opnieuw uit op poort n, zoals bij TNN. Nooit op de ontvangstpoort. Alleen "
        "met routing. Anderen kunnen zo op poort n zenden.",
        "Désactivé par défaut ; nécessaire sur les deux ports. Une trame UI (PID F0) via l'alias de routage avec "
        "SSID n, p. ex. la balise MAIL d'une BBS, repart sur le port n, comme avec TNN. Jamais sur le port de "
        "réception. Seulement avec le routage. D'autres peuvent ainsi émettre sur le port n.",
        "Výchozí vypnuto; nutné na obou portech. UI-rámec (PID F0) přes směrovací alias se SSID n, např. MAIL "
        "maják BBS, odejde znovu na port n, jako u TNN. Nikdy na přijímací port. Jen se směrováním. Cizí tak mohou "
        "vysílat na portu n.",
        "Domyślnie wyłączone; potrzebne na obu portach. Ramka UI (PID F0) przez alias routingu z SSID n, np. "
        "boja MAIL skrzynki, wychodzi ponownie na porcie n, jak w TNN. Nigdy na port odbioru. Tylko z routingiem. "
        "Obcy mogą tak nadawać na porcie n.",
        "Desligado por predefinição; necessário nas duas portas. Uma trama UI (PID F0) via o alias de routing com "
        "SSID n, p. ex. o farol MAIL de uma BBS, sai de novo na porta n, como no TNN. Nunca na porta de receção. "
        "Só com routing. Outros podem assim emitir na porta n.",
        "Spento per default; serve su entrambe le porte. Un frame UI (PID F0) via l'alias di routing con SSID n, "
        "p. es. il beacon MAIL di una BBS, riparte sulla porta n, come in TNN. Mai sulla porta di ricezione. Solo "
        "con il routing. Altri possono così trasmettere sulla porta n.",
        "По умолчанию выкл; нужно на обоих портах. UI-кадр (PID F0) через алиас маршрутизации с SSID n, напр. "
        "MAIL-маяк BBS, снова уходит на порт n, как в TNN. Никогда на порт приёма. Только с маршрутизацией. "
        "Чужие станции могут так передавать на порту n.",
        "Типово вимк; потрібно на обох портах. UI-кадр (PID F0) через аліас маршрутизації з SSID n, напр. "
        "MAIL-маяк BBS, знову йде на порт n, як у TNN. Ніколи на порт прийому. Лише з маршрутизацією. Чужі "
        "станції можуть так передавати на порту n.",
        "Apagado por defecto; hace falta en ambos puertos. Una trama UI (PID F0) vía el alias de routing con SSID "
        "n, p. ej. la baliza MAIL de una BBS, sale de nuevo por el puerto n, como en TNN. Nunca por el puerto de "
        "recepción. Solo con routing. Otros pueden así transmitir por el puerto n."),
    # U4 (Lücken-Audit R42): digi wait after RX, AXIP full duplex and watch, kernel foreign frames
    't2e_grp_digi': ("Digipeater", "Digipeater", "Digipeater", "Digipeater", "Digipeater", "Digipeater",
                     "Digipeater", "Digipeater", "Дигипитер", "Дигіпітер", "Digipeater"),
    't2e_digi_txd_factor': ("Wartezeit (× TXD)", "Wait (× TXD)", "Wachttijd (× TXD)", "Attente (× TXD)",
                            "Čekání (× TXD)", "Oczekiwanie (× TXD)", "Espera (× TXD)", "Attesa (× TXD)",
                            "Ожидание (× TXD)", "Очікування (× TXD)", "Espera (× TXD)"),
    't2e_digi_txd_factor_tip': (
        "Nach jedem Empfang wartet der Digipeater so viele TXD, bevor er wiederholt. 0 = sofort. Ab Werk 4.",
        "After each reception the digipeater waits this many TXD before repeating. 0 = at once. Default 4.",
        "Na elke ontvangst wacht de digipeater zoveel TXD voordat hij herhaalt. 0 = meteen. Standaard 4.",
        "Après chaque réception, le digipeater attend autant de TXD avant de répéter. 0 = aussitôt. Par défaut 4.",
        "Po každém příjmu čeká digipeater tolik TXD, než zopakuje. 0 = hned. Výchozí 4.",
        "Po każdym odbiorze digipeater czeka tyle TXD, zanim powtórzy. 0 = od razu. Domyślnie 4.",
        "Após cada receção o digipeater espera tantos TXD antes de repetir. 0 = de imediato. Predefinição 4.",
        "Dopo ogni ricezione il digipeater attende tanti TXD prima di ripetere. 0 = subito. Default 4.",
        "После каждого приёма дигипитер ждёт столько TXD, прежде чем повторить. 0 = сразу. По умолчанию 4.",
        "Після кожного прийому дигіпітер чекає стільки TXD, перш ніж повторити. 0 = одразу. Типово 4.",
        "Tras cada recepción el digipeater espera tantos TXD antes de repetir. 0 = en el acto. Por defecto 4."),
    't2e_full_duplex': ("Vollduplex", "Full duplex", "Volledig duplex", "Duplex intégral", "Plný duplex",
                        "Pełny dupleks", "Duplex total", "Full duplex", "Полный дуплекс", "Повний дуплекс",
                        "Dúplex completo"),
    't2e_full_duplex_tip': (
        "Ab Werk aus. An: senden, ohne auf das Ende des Empfangs zu warten; auch im XID angekündigt. Nur AXIP.",
        "Off by default. On: send without waiting for reception to end; also announced in XID. AXIP only.",
        "Standaard uit. Aan: zenden zonder op het einde van de ontvangst te wachten; ook in XID gemeld. Alleen AXIP.",
        "Désactivé par défaut. Activé : émettre sans attendre la fin de la réception ; annoncé aussi dans le XID. "
        "AXIP seulement.",
        "Výchozí vypnuto. Zapnuto: vysílat bez čekání na konec příjmu; oznámeno i v XID. Jen AXIP.",
        "Domyślnie wyłączone. Włączone: nadawanie bez czekania na koniec odbioru; ogłaszane też w XID. Tylko AXIP.",
        "Desligado por predefinição. Ligado: emitir sem esperar pelo fim da receção; anunciado também no XID. "
        "Só AXIP.",
        "Spento per default. Acceso: trasmettere senza attendere la fine della ricezione; annunciato anche "
        "nell'XID. Solo AXIP.",
        "По умолчанию выкл. Вкл: передавать, не дожидаясь конца приёма; сообщается и в XID. Только AXIP.",
        "Типово вимк. Увімк: передавати, не чекаючи кінця прийому; повідомляється і в XID. Лише AXIP.",
        "Apagado por defecto. Encendido: transmitir sin esperar al fin de la recepción; se anuncia también en el "
        "XID. Solo AXIP."),
    't2e_axip_watch': ("Erreichbarkeit prüfen", "Check reachability", "Bereikbaarheid controleren",
                       "Vérifier l'accessibilité", "Kontrolovat dosažitelnost", "Sprawdzaj osiągalność",
                       "Verificar acessibilidade", "Verifica raggiungibilità", "Проверять доступность",
                       "Перевіряти доступність", "Comprobar alcance"),
    't2e_axip_watch_tip': (
        "Ab Werk an. Warnt (je Gegenstelle höchstens einmal pro Stunde), wenn ihr UDP-Port zu ist, ihr Quellport "
        "ständig wechselt (NAT) oder sie nur kurz nach eigenem Senden erreichbar ist (Firewall).",
        "On by default. Warns (at most once per peer and hour) when its UDP port is closed, its source port keeps "
        "changing (NAT) or it is only reachable shortly after its own transmission (firewall).",
        "Standaard aan. Waarschuwt (hoogstens eens per uur per tegenstation) als zijn UDP-poort dicht is, zijn "
        "bronpoort steeds wisselt (NAT) of hij alleen kort na eigen zenden bereikbaar is (firewall).",
        "Activé par défaut. Avertit (au plus une fois par heure et par station) si son port UDP est fermé, si son "
        "port source change sans cesse (NAT) ou s'il n'est joignable que peu après sa propre émission (pare-feu).",
        "Výchozí zapnuto. Varuje (nejvýše jednou za hodinu na protistanici), když je její UDP port zavřený, "
        "zdrojový port se stále mění (NAT) nebo je dosažitelná jen krátce po vlastním vysílání (firewall).",
        "Domyślnie włączone. Ostrzega (najwyżej raz na godzinę na stację), gdy jej port UDP jest zamknięty, port "
        "źródłowy ciągle się zmienia (NAT) lub jest osiągalna tylko krótko po własnym nadawaniu (zapora).",
        "Ligado por predefinição. Avisa (no máximo uma vez por hora e estação) quando a porta UDP está fechada, a "
        "porta de origem muda sempre (NAT) ou só é alcançável pouco após emitir (firewall).",
        "Acceso per default. Avvisa (al massimo una volta all'ora per stazione) se la sua porta UDP è chiusa, la "
        "porta sorgente cambia di continuo (NAT) o è raggiungibile solo poco dopo la propria trasmissione "
        "(firewall).",
        "По умолчанию вкл. Предупреждает (не чаще раза в час на станцию), если её UDP-порт закрыт, порт "
        "источника постоянно меняется (NAT) или она доступна только сразу после своей передачи (файрвол).",
        "Типово увімк. Попереджає (не частіше разу на годину на станцію), якщо її UDP-порт закритий, порт "
        "джерела постійно змінюється (NAT) або вона досяжна лише одразу після власної передачі (файрвол).",
        "Encendido por defecto. Avisa (como mucho una vez por hora y estación) si su puerto UDP está cerrado, su "
        "puerto de origen cambia sin cesar (NAT) o solo es alcanzable poco después de transmitir (cortafuegos)."),
    't2e_kernel_out': ("Fremde Sendungen", "Foreign frames", "Vreemde uitzendingen", "Trames étrangères",
                       "Cizí vysílání", "Obce nadawanie", "Tramas alheias", "Frame altrui", "Чужие кадры",
                       "Чужі кадри", "Tramas ajenas"),
    't2e_kernel_out_tip': (
        "Was andere Programme auf dem Kernel-Interface senden (z. B. beacon). Änderung öffnet den Port neu.",
        "What other programs send on the kernel interface (e.g. beacon). A change reopens the port.",
        "Wat andere programma's op de kernel-interface zenden (bijv. beacon). Een wijziging opent de poort opnieuw.",
        "Ce que d'autres programmes émettent sur l'interface noyau (p. ex. beacon). Un changement rouvre le port.",
        "Co jiné programy vysílají na rozhraní jádra (např. beacon). Změna port znovu otevře.",
        "Co inne programy nadają na interfejsie jądra (np. beacon). Zmiana ponownie otwiera port.",
        "O que outros programas emitem na interface do kernel (p. ex. beacon). Uma alteração reabre a porta.",
        "Ciò che altri programmi trasmettono sull'interfaccia del kernel (p. es. beacon). Una modifica riapre la "
        "porta.",
        "Что другие программы передают через интерфейс ядра (напр. beacon). Изменение заново открывает порт.",
        "Що інші програми передають через інтерфейс ядра (напр. beacon). Зміна заново відкриває порт.",
        "Lo que otros programas transmiten por la interfaz del kernel (p. ej. beacon). Un cambio reabre el "
        "puerto."),
    't2e_axip_i_dupe': ("I-Duplikate", "I duplicates", "I-duplicaten", "Doublons I", "Duplikáty I",
                        "Duplikaty I", "Duplicados I", "Duplicati I", "Дубли I", "Дублі I", "Duplicados I"),
    't2e_axip_i_dupe_tip': (
        "Kopie eines I-Frames von derselben Adresse binnen dieser Zeit verwerfen (verspätete IP-Duplikate). "
        "0 = aus (ab Werk), sinnvoll 10 s.",
        "Drop a copy of an I frame from the same address within this time (late IP copies). 0 = off (default), useful 10 s.",
        "Kopie van een I-frame van hetzelfde adres binnen deze tijd weggooien (late IP-duplicaten). 0 = uit "
        "(standaard), zinvol 10 s.",
        "Rejeter une copie d'une trame I de la même adresse pendant ce délai (doublons IP tardifs). 0 = désactivé "
        "(par défaut), utile 10 s.",
        "Zahodit kopii rámce I ze stejné adresy během této doby (opožděné duplikáty IP). 0 = vypnuto (výchozí), vhodné 10 s.",
        "Odrzuć kopię ramki I z tego samego adresu w tym czasie (spóźnione duplikaty IP). 0 = wyłączone "
        "(domyślnie), sensownie 10 s.",
        "Descartar uma cópia de uma trama I do mesmo endereço neste tempo (duplicados IP atrasados). 0 = desligado "
        "(predefinição), útil 10 s.",
        "Scartare una copia di un frame I dallo stesso indirizzo entro questo tempo (duplicati IP in ritardo). "
        "0 = spento (default), utile 10 s.",
        "Отбрасывать копию I-кадра с того же адреса в течение этого времени (запоздалые IP-дубли). 0 = выкл "
        "(по умолчанию), разумно 10 с.",
        "Відкидати копію I-кадру з тієї ж адреси протягом цього часу (запізнілі IP-дублі). 0 = вимк (типово), доцільно 10 с.",
        "Descartar una copia de una trama I de la misma dirección en este tiempo (duplicados IP tardíos). "
        "0 = apagado (por defecto), útil 10 s."),
    't2e_frmr_resets_max': ("Resets nach FRMR", "Resets after FRMR", "Resets na FRMR", "Réinitialisations après FRMR",
                            "Resety po FRMR", "Resety po FRMR", "Reinícios após FRMR", "Reset dopo FRMR",
                            "Сбросы после FRMR", "Скидання після FRMR", "Reinicios tras FRMR"),
    't2e_frmr_resets_max_tip': (
        "So viele Link-Resets nach FRMR ohne Fortschritt dazwischen, dann gibt PoPT die Verbindung mit DISC auf. "
        "Ab Werk 3.",
        "This many link resets after FRMR with no progress in between, then PoPT gives the link up with DISC. "
        "Default 3.",
        "Zoveel link-resets na FRMR zonder voortgang ertussen, dan geeft PoPT de verbinding op met DISC. Standaard 3.",
        "Autant de réinitialisations après FRMR sans progrès entre elles, puis PoPT abandonne la liaison par DISC. "
        "3 par défaut.",
        "Tolik resetů spojení po FRMR bez pokroku mezi nimi, pak PoPT spojení ukončí přes DISC. Výchozí 3.",
        "Tyle resetów łącza po FRMR bez postępu pomiędzy, potem PoPT kończy połączenie przez DISC. Domyślnie 3.",
        "Tantos reinícios da ligação após FRMR sem progresso entre eles, depois o PoPT desiste da ligação com DISC. "
        "Predefinição 3.",
        "Tanti reset del collegamento dopo FRMR senza progressi nel mezzo, poi PoPT abbandona il collegamento con "
        "DISC. Default 3.",
        "Столько сбросов соединения после FRMR без прогресса между ними, затем PoPT завершает соединение DISC. "
        "По умолчанию 3.",
        "Стільки скидань з’єднання після FRMR без поступу між ними, потім PoPT завершує з’єднання DISC. Типово 3.",
        "Tantos reinicios del enlace tras FRMR sin progreso entre ellos, luego PoPT abandona el enlace con DISC. "
        "Por defecto 3."),
    't2e_t1_hold_total': ("T1-Halt gesamt", "T1 hold in total", "T1-pauze totaal", "Maintien T1 total",
                          "Celkové držení T1", "Łączne wstrzymanie T1", "Retenção total de T1", "Blocco T1 totale",
                          "Удержание T1 всего", "Утримання T1 загалом", "Retención total de T1"),
    't2e_t1_hold_total_tip': (
        "Hält der TNC ein Frame wegen belegtem Kanal fest, wartet T1 je Verbindung höchstens so viele Sekunden "
        "seit die Gegenstation zuletzt zu hören war. 0 = ohne Grenze, ab Werk 300.",
        "While the TNC holds a frame for a busy channel, T1 waits at most this many seconds per link since the peer "
        "was last heard. 0 = no limit, default 300.",
        "Houdt de TNC een frame vast wegens een bezet kanaal, dan wacht T1 per verbinding hoogstens zoveel seconden "
        "sinds het tegenstation laatst gehoord werd. 0 = geen grens, standaard 300.",
        "Si le TNC retient une trame (canal occupé), T1 attend au plus ce nombre de secondes par liaison depuis la "
        "dernière écoute du correspondant. 0 = sans limite, 300 par défaut.",
        "Drží-li TNC rámec kvůli obsazenému kanálu, čeká T1 na spojení nejvýše tolik sekund od posledního slyšení "
        "protistanice. 0 = bez omezení, výchozí 300.",
        "Gdy TNC wstrzymuje ramkę z powodu zajętego kanału, T1 czeka na połączenie najwyżej tyle sekund od ostatniego "
        "usłyszenia stacji. 0 = bez limitu, domyślnie 300.",
        "Enquanto o TNC retém uma trama por canal ocupado, T1 espera no máximo estes segundos por ligação desde que a "
        "outra estação foi ouvida. 0 = sem limite, predefinição 300.",
        "Se il TNC trattiene un frame per canale occupato, T1 attende al massimo questi secondi per collegamento "
        "dall'ultimo ascolto della stazione. 0 = nessun limite, default 300.",
        "Пока TNC держит кадр из-за занятого канала, T1 ждёт на соединение не более стольких секунд с последнего "
        "приёма станции. 0 = без предела, по умолчанию 300.",
        "Поки TNC тримає кадр через зайнятий канал, T1 чекає на з’єднання не більше стількох секунд від останнього "
        "прийому станції. 0 = без межі, типово 300.",
        "Mientras el TNC retiene una trama por canal ocupado, T1 espera como mucho estos segundos por enlace desde "
        "que se oyó la otra estación. 0 = sin límite, por defecto 300."),
    # P99 B (KOORDINATION): source "channel busy" of a KISS port, GPIO DCD input (protocol_model.AX25_DCD)
    't2e_dcd_source': (
        'Quelle „Kanal belegt“',
        'Source "channel busy"',
        'Bron "kanaal bezet"',
        'Source « canal occupé »',
        'Zdroj „kanál obsazen“',
        'Źródło „kanał zajęty”',
        'Fonte "canal ocupado"',
        'Sorgente "canale occupato"',
        'Источник «канал занят»',
        'Джерело «канал зайнятий»',
        'Fuente "canal ocupado"',
    ),
    't2e_dcd_source_tip': (
        'Woher PoPT weiß, dass eine andere Station den Kanal belegt (für „T1 halten bei fremdem Träger“): die DCD-Zeilen von Dire Wolf (ab Werk), ein GPIO-Eingang an der DCD- bzw. Squelch-Leitung des Funkgeräts, oder aus. Nicht Dire Wolfs eigener DCD-Ausgang. Anleitung: doc/anleitungen/direwolf_dcd_gpio.md.',
        'Where PoPT learns that another station holds the channel (for "Hold T1 on a foreign carrier"): the DCD lines of Dire Wolf (factory), a GPIO input on the radio\'s DCD or squelch line, or off. Not Dire Wolf\'s own DCD output. Guide: doc/anleitungen/direwolf_dcd_gpio.md.',
        'Waar PoPT van weet dat een ander station het kanaal bezet (voor "T1 vasthouden"): de DCD-regels van Dire Wolf (standaard), een GPIO-ingang op de DCD- of squelchlijn van de zender, of uit. Niet de eigen DCD-uitgang van Dire Wolf.',
        "D'où PoPT sait qu'une autre station occupe le canal (pour « Maintenir T1 ») : les lignes DCD de Dire Wolf (par défaut), une entrée GPIO sur la ligne DCD ou squelch de la radio, ou désactivé. Pas la sortie DCD propre de Dire Wolf.",
        'Odkud PoPT ví, že kanál obsadila jiná stanice (pro „Držet T1“): řádky DCD z Dire Wolf (výchozí), vstup GPIO na lince DCD nebo squelch rádia, nebo vypnuto. Ne vlastní výstup DCD Dire Wolf.',
        'Skąd PoPT wie, że inna stacja zajmuje kanał (dla „Wstrzymaj T1”): linie DCD z Dire Wolf (domyślnie), wejście GPIO na linii DCD lub squelch radia albo wyłączone. Nie własne wyjście DCD Dire Wolf.',
        'De onde o PoPT sabe que outra estação ocupa o canal (para "Reter T1"): as linhas DCD do Dire Wolf (predefinição), uma entrada GPIO na linha DCD ou squelch do rádio, ou desligado. Não a saída DCD própria do Dire Wolf.',
        'Da dove PoPT sa che un\'altra stazione occupa il canale (per "Blocca T1"): le righe DCD di Dire Wolf (default), un ingresso GPIO sulla linea DCD o squelch della radio, oppure spento. Non l\'uscita DCD propria di Dire Wolf.',
        'Откуда PoPT знает, что канал занят другой станцией (для «Держать T1»): строки DCD от Dire Wolf (по умолчанию), вход GPIO на линии DCD или шумоподавителя радиостанции или выкл. Не собственный выход DCD Dire Wolf.',
        'Звідки PoPT знає, що канал зайняла інша станція (для «Тримати T1»): рядки DCD від Dire Wolf (типово), вхід GPIO на лінії DCD або шумоподавлювача радіостанції, або вимк. Не власний вихід DCD Dire Wolf.',
        'De dónde sabe PoPT que otra estación ocupa el canal (para "Retener T1"): las líneas DCD de Dire Wolf (por defecto), una entrada GPIO en la línea DCD o squelch de la radio, o apagado. No la salida DCD propia de Dire Wolf.',
    ),
    't2e_dcd_source_dw_lines': (
        'Dire-Wolf-DCD-Zeilen',
        'Dire Wolf DCD lines',
        'Dire Wolf DCD-regels',
        'lignes DCD Dire Wolf',
        'řádky DCD Dire Wolf',
        'linie DCD Dire Wolf',
        'linhas DCD Dire Wolf',
        'righe DCD Dire Wolf',
        'строки DCD Dire Wolf',
        'рядки DCD Dire Wolf',
        'líneas DCD Dire Wolf',
    ),
    't2e_dcd_source_gpio': (
        'GPIO-Eingang',
        'GPIO input',
        'GPIO-ingang',
        'entrée GPIO',
        'vstup GPIO',
        'wejście GPIO',
        'entrada GPIO',
        'ingresso GPIO',
        'вход GPIO',
        'вхід GPIO',
        'entrada GPIO',
    ),
    't2e_dcd_source_off': (
        'aus',
        'off',
        'uit',
        'arrêt',
        'vyp',
        'wył.',
        'desligado',
        'spento',
        'выкл',
        'вимк',
        'apagado',
    ),
    't2e_dcd_pin': (
        'GPIO-Pin',
        'GPIO pin',
        'GPIO-pin',
        'broche GPIO',
        'pin GPIO',
        'pin GPIO',
        'pino GPIO',
        'pin GPIO',
        'вывод GPIO',
        'вивід GPIO',
        'pin GPIO',
    ),
    't2e_dcd_pin_tip': (
        'BCM-Nummer des Eingangs, nur lesen. Nicht erlaubt: Bus-Pins, Pins des GPIO-Werkzeugs bzw. seiner Regeln, PTT/DCD-Pins von Dire Wolf, Pin eines anderen Ports. -1 = keiner.',
        'BCM number of the input, read only. Not allowed: bus pins, pins of the GPIO tool or its rules, PTT/DCD pins of Dire Wolf, the pin of another port. -1 = none.',
        'BCM-nummer van de ingang, alleen lezen. Niet toegestaan: buspinnen, pinnen van de GPIO-tool of zijn regels, PTT/DCD-pinnen van Dire Wolf, pin van een andere poort. -1 = geen.',
        "Numéro BCM de l'entrée, lecture seule. Interdits : broches de bus, broches de l'outil GPIO ou de ses règles, broches PTT/DCD de Dire Wolf, broche d'un autre port. -1 = aucune.",
        'Číslo BCM vstupu, jen čtení. Nepovoleno: piny sběrnice, piny nástroje GPIO a jeho pravidel, piny PTT/DCD Dire Wolf, pin jiného portu. -1 = žádný.',
        'Numer BCM wejścia, tylko odczyt. Niedozwolone: piny magistrali, piny narzędzia GPIO lub jego reguł, piny PTT/DCD Dire Wolf, pin innego portu. -1 = brak.',
        'Número BCM da entrada, só leitura. Não permitido: pinos de barramento, pinos da ferramenta GPIO ou das suas regras, pinos PTT/DCD do Dire Wolf, pino de outra porta. -1 = nenhum.',
        "Numero BCM dell'ingresso, solo lettura. Non ammessi: pin di bus, pin dello strumento GPIO o delle sue regole, pin PTT/DCD di Dire Wolf, pin di un'altra porta. -1 = nessuno.",
        'Номер BCM входа, только чтение. Нельзя: выводы шины, выводы инструмента GPIO и его правил, выводы PTT/DCD Dire Wolf, вывод другого порта. -1 = нет.',
        'Номер BCM входу, лише читання. Не можна: виводи шини, виводи інструмента GPIO та його правил, виводи PTT/DCD Dire Wolf, вивід іншого порту. -1 = немає.',
        'Número BCM de la entrada, solo lectura. No permitido: pines de bus, pines de la herramienta GPIO o sus reglas, pines PTT/DCD de Dire Wolf, pin de otro puerto. -1 = ninguno.',
    ),
    't2e_dcd_active_low': (
        'aktiv-tief',
        'active low',
        'actief laag',
        'actif bas',
        'aktivní v nule',
        'aktywny niski',
        'ativo baixo',
        'attivo basso',
        'активный низкий',
        'активний низький',
        'activo bajo',
    ),
    't2e_dcd_active_low_tip': (
        'An: belegt bei 0 V (Optokoppler mit Pull-up, ab Werk).',
        'On: busy at 0 V (optocoupler with pull-up, factory).',
        'Aan: bezet bij 0 V (optocoupler met pull-up, standaard).',
        'Activé : occupé à 0 V (optocoupleur avec pull-up, par défaut).',
        'Zapnuto: obsazeno při 0 V (optočlen s pull-up, výchozí).',
        'Wł.: zajęty przy 0 V (transoptor z pull-up, domyślnie).',
        'Ligado: ocupado a 0 V (optoacoplador com pull-up, predefinição).',
        'Acceso: occupato a 0 V (optoaccoppiatore con pull-up, default).',
        'Вкл: занят при 0 В (оптопара с подтяжкой, по умолчанию).',
        'Увімк: зайнятий при 0 В (оптопара з підтяжкою, типово).',
        'Activado: ocupado a 0 V (optoacoplador con pull-up, por defecto).',
    ),
    't2e_dcd_debounce': (
        'Entprellen (ms)',
        'Debounce (ms)',
        'Ontdenderen (ms)',
        'Anti-rebond (ms)',
        'Odrušení (ms)',
        'Eliminacja drgań (ms)',
        'Anti-ressalto (ms)',
        'Antirimbalzo (ms)',
        'Антидребезг (мс)',
        'Антибрязкіт (мс)',
        'Antirrebote (ms)',
    ),
    't2e_dcd_debounce_tip': (
        'So lange muss ein neuer Pegel stehen, bevor er zählt (die Squelch flattert). Ab Werk 20, 0 bis 1000.',
        'A new level must stand this long before it counts (the squelch flutters). Factory 20, 0 to 1000.',
        'Zo lang moet een nieuw niveau staan voor het telt. Standaard 20, 0 tot 1000.',
        'Durée pendant laquelle un nouveau niveau doit tenir avant de compter. Par défaut 20, 0 à 1000.',
        'Tak dlouho musí nová úroveň trvat, než se počítá. Výchozí 20, 0 až 1000.',
        'Tyle musi trwać nowy poziom, zanim zostanie uznany. Domyślnie 20, 0 do 1000.',
        'Tempo que um novo nível tem de durar antes de contar. Predefinição 20, 0 a 1000.',
        'Per quanto un nuovo livello deve restare prima di contare. Default 20, da 0 a 1000.',
        'Столько должен держаться новый уровень, прежде чем засчитаться. По умолчанию 20, от 0 до 1000.',
        'Стільки має триматися новий рівень, перш ніж зарахуватися. Типово 20, від 0 до 1000.',
        'Tiempo que un nivel nuevo debe mantenerse antes de contar. Por defecto 20, de 0 a 1000.',
    ),
    't2e_dcd_hold': (
        'Nachhalten (ms)',
        'Hold (ms)',
        'Nahouden (ms)',
        'Maintien (ms)',
        'Přidržení (ms)',
        'Podtrzymanie (ms)',
        'Retenção (ms)',
        'Mantenimento (ms)',
        'Удержание (мс)',
        'Утримання (мс)',
        'Retención (ms)',
    ),
    't2e_dcd_hold_tip': (
        'So lange gilt der Kanal nach dem Ende der Leitung noch als belegt. Ab Werk 100, 0 bis 5000.',
        'The channel counts as busy this long after the line went idle. Factory 100, 0 to 5000.',
        'Zo lang geldt het kanaal na het einde van de lijn nog als bezet. Standaard 100, 0 tot 5000.',
        'Le canal reste occupé pendant cette durée après la fin de la ligne. Par défaut 100, 0 à 5000.',
        'Tak dlouho platí kanál po konci linky ještě za obsazený. Výchozí 100, 0 až 5000.',
        'Tyle kanał uchodzi jeszcze za zajęty po końcu sygnału. Domyślnie 100, 0 do 5000.',
        'Tempo em que o canal ainda conta como ocupado após o fim da linha. Predefinição 100, 0 a 5000.',
        'Per quanto il canale conta ancora come occupato dopo la fine della linea. Default 100, da 0 a 5000.',
        'Столько канал ещё считается занятым после конца сигнала. По умолчанию 100, от 0 до 5000.',
        'Стільки канал ще вважається зайнятим після кінця сигналу. Типово 100, від 0 до 5000.',
        'Tiempo que el canal sigue ocupado tras el fin de la línea. Por defecto 100, de 0 a 5000.',
    ),
    't2e_err_dcd_pin': (
        'GPIO {} geht nicht: {}',
        'GPIO {} cannot be used: {}',
        'GPIO {} kan niet: {}',
        'GPIO {} impossible : {}',
        'GPIO {} nelze: {}',
        'GPIO {} niemożliwy: {}',
        'GPIO {} não pode: {}',
        'GPIO {} non utilizzabile: {}',
        'GPIO {} нельзя: {}',
        'GPIO {} не можна: {}',
        'GPIO {} no se puede: {}',
    ),
    't2e_err_dcd_pin_none': (
        'kein gültiger Pin (BCM-Nummer)',
        'no valid pin (BCM number)',
        'geen geldige pin (BCM-nummer)',
        'pas de broche valide (numéro BCM)',
        'žádný platný pin (číslo BCM)',
        'brak prawidłowego pinu (numer BCM)',
        'nenhum pino válido (número BCM)',
        'nessun pin valido (numero BCM)',
        'нет допустимого вывода (номер BCM)',
        'немає допустимого виводу (номер BCM)',
        'ningún pin válido (número BCM)',
    ),
    't2e_dcd_why_bus': (
        'Bus-Pin',
        'bus pin',
        'buspin',
        'broche de bus',
        'pin sběrnice',
        'pin magistrali',
        'pino de barramento',
        'pin di bus',
        'вывод шины',
        'вивід шини',
        'pin de bus',
    ),
    't2e_dcd_why_dw': (
        'PTT/DCD-Pin von Dire Wolf',
        'PTT/DCD pin of Dire Wolf',
        'PTT/DCD-pin van Dire Wolf',
        'broche PTT/DCD de Dire Wolf',
        'pin PTT/DCD Dire Wolf',
        'pin PTT/DCD Dire Wolf',
        'pino PTT/DCD do Dire Wolf',
        'pin PTT/DCD di Dire Wolf',
        'вывод PTT/DCD Dire Wolf',
        'вивід PTT/DCD Dire Wolf',
        'pin PTT/DCD de Dire Wolf',
    ),
    't2e_dcd_dw_wait': (
        'Dire-Wolf-Pins werden beim Kern abgefragt …',
        "Asking the core for Dire Wolf's pins …",
        'Dire Wolf-pinnen worden bij de kern opgevraagd …',
        'Demande des broches de Dire Wolf au noyau …',
        'Dotaz jádra na piny Dire Wolf …',
        'Pytanie rdzenia o piny Dire Wolf …',
        'A perguntar ao núcleo pelos pinos do Dire Wolf …',
        'Richiesta al nucleo dei pin di Dire Wolf …',
        'Запрос пинов Dire Wolf у ядра …',
        'Запит пінів Dire Wolf у ядра …',
        'Consultando al núcleo los pines de Dire Wolf …',
    ),
    't2e_dcd_dw_unchecked': (
        'Dire-Wolf-Pins nicht geprüft ({}). Der Kern prüft beim Start erneut.',
        "Dire Wolf's pins not checked ({}). The core checks again at its start.",
        'Dire Wolf-pinnen niet gecontroleerd ({}). De kern controleert opnieuw bij het starten.',
        'Broches de Dire Wolf non vérifiées ({}). Le noyau revérifie au démarrage.',
        'Piny Dire Wolf nezkontrolovány ({}). Jádro je zkontroluje znovu při startu.',
        'Piny Dire Wolf nie sprawdzone ({}). Rdzeń sprawdzi je ponownie przy starcie.',
        'Pinos do Dire Wolf não verificados ({}). O núcleo verifica de novo ao iniciar.',
        'Pin di Dire Wolf non controllati ({}). Il nucleo ricontrolla all\'avvio.',
        'Пины Dire Wolf не проверены ({}). Ядро проверит их снова при запуске.',
        'Піни Dire Wolf не перевірено ({}). Ядро перевірить їх знову під час запуску.',
        'Pines de Dire Wolf sin comprobar ({}). El núcleo vuelve a comprobar al arrancar.',
    ),
    't2e_dcd_dw_unread': (
        'Dire-Wolf-Pins von {} nicht geprüft: eigene direwolf.conf nicht lesbar.',
        'Dire Wolf pins of {} not checked: own direwolf.conf not readable.',
        'Dire Wolf-pinnen van {} niet gecontroleerd: eigen direwolf.conf niet leesbaar.',
        'Broches Dire Wolf de {} non vérifiées : direwolf.conf propre illisible.',
        'Piny Dire Wolf instance {} nezkontrolovány: vlastní direwolf.conf nelze číst.',
        'Piny Dire Wolf {} nie sprawdzone: własny direwolf.conf nieczytelny.',
        'Pinos do Dire Wolf de {} não verificados: direwolf.conf próprio ilegível.',
        'Pin di Dire Wolf di {} non controllati: direwolf.conf proprio non leggibile.',
        'Пины Dire Wolf ({}) не проверены: собственный direwolf.conf не читается.',
        'Піни Dire Wolf ({}) не перевірено: власний direwolf.conf не читається.',
        'Pines de Dire Wolf de {} sin comprobar: direwolf.conf propio no legible.',
    ),
    't2e_dcd_why_chip': (
        'nicht auf dem GPIO-Chip des SoC',
        "not on the SoC's GPIO chip",
        'niet op de GPIO-chip van de SoC',
        'pas sur la puce GPIO du SoC',
        'není na GPIO čipu SoC',
        'nie na układzie GPIO SoC',
        'não está no chip GPIO do SoC',
        'non sul chip GPIO del SoC',
        'не на GPIO-чипе SoC',
        'не на GPIO-чипі SoC',
        'no está en el chip GPIO del SoC',
    ),
    't2e_dcd_why_gpio': (
        'Pin der GPIO-Automation',
        'pin of the GPIO automation',
        'pin van de GPIO-automatisering',
        "broche de l'automatisation GPIO",
        'pin automatizace GPIO',
        'pin automatyki GPIO',
        'pino da automação GPIO',
        "pin dell'automazione GPIO",
        'вывод автоматики GPIO',
        'вивід автоматики GPIO',
        'pin de la automatización GPIO',
    ),
    't2e_dcd_why_port': (
        'DCD-Eingang von Port {}',
        'DCD input of port {}',
        'DCD-ingang van poort {}',
        'entrée DCD du port {}',
        'vstup DCD portu {}',
        'wejście DCD portu {}',
        'entrada DCD da porta {}',
        'ingresso DCD della porta {}',
        'вход DCD порта {}',
        'вхід DCD порту {}',
        'entrada DCD del puerto {}',
    ),
    't2e_t1_hold_dcd': ("T1 halten bei fremdem Träger (DCD)", "Hold T1 on a foreign carrier (DCD)",
                        "T1 vasthouden bij vreemde draaggolf (DCD)", "Maintenir T1 sur porteuse étrangère (DCD)",
                        "Držet T1 při cizí nosné (DCD)", "Wstrzymaj T1 przy obcej nośnej (DCD)",
                        "Reter T1 com portadora alheia (DCD)", "Blocca T1 con portante estranea (DCD)",
                        "Держать T1 при чужой несущей (DCD)", "Тримати T1 при чужій несучій (DCD)",
                        "Retener T1 con portadora ajena (DCD)"),
    't2e_t1_hold_dcd_tip': (     # KOORDINATION 27.12. D7: also with the source GPIO input
        "Meldet die Quelle „Kanal belegt“ des Ports (DCD-Zeilen von Dire Wolf oder ein GPIO-Eingang), dass eine "
        "andere Station sendet, läuft T1 nicht ab, solange der Träger da ist. Ist die Quelle aus, ohne Wirkung. "
        "Höchstens 30 s je T1-Start, 120 s gesamt. Ab Werk aus.",
        "While the port's source \"channel busy\" (DCD lines of Dire Wolf or a GPIO input) reports another "
        "station sending, T1 does not run out as long as the carrier is there. With the source off, no effect. "
        "At most 30 s per T1 start, 120 s in total. Factory off.",
        "Meldt de bron „kanaal bezet” van de poort (DCD-regels van Dire Wolf of een GPIO-ingang) dat een ander "
        "station zendt, dan loopt T1 niet af zolang de draaggolf er is. Staat de bron uit, dan zonder effect. "
        "Hoogstens 30 s per T1-start, 120 s totaal. Standaard uit.",
        "Tant que la source « canal occupé » du port (lignes DCD de Dire Wolf ou une entrée GPIO) signale une "
        "autre station en émission, T1 n’expire pas. Source désactivée : sans effet. Au plus 30 s par départ "
        "de T1, 120 s au total. Désactivé par défaut.",
        "Hlásí-li zdroj „kanál obsazen“ portu (řádky DCD z Dire Wolf nebo vstup GPIO), že vysílá jiná stanice, "
        "T1 nevyprší, dokud je nosná přítomna. Je-li zdroj vypnut, bez účinku. Nejvýše 30 s na start T1, "
        "celkem 120 s. Výchozí vypnuto.",
        "Gdy źródło „kanał zajęty” portu (linie DCD z Dire Wolf lub wejście GPIO) zgłasza nadawanie innej "
        "stacji, T1 nie wygasa, dopóki jest nośna. Przy wyłączonym źródle bez efektu. Najwyżej 30 s na start "
        "T1, łącznie 120 s. Domyślnie wyłączone.",
        "Enquanto a fonte «canal ocupado» da porta (linhas DCD do Dire Wolf ou uma entrada GPIO) indicar que "
        "outra estação transmite, T1 não expira. Com a fonte desligada, sem efeito. No máximo 30 s por "
        "arranque de T1, 120 s no total. Desligado por predefinição.",
        "Finché la sorgente «canale occupato» della porta (righe DCD di Dire Wolf o un ingresso GPIO) segnala "
        "un’altra stazione in trasmissione, T1 non scade. Con la sorgente spenta, senza effetto. Al massimo "
        "30 s per avvio di T1, 120 s in totale. Disattivo di default.",
        "Пока источник «канал занят» порта (строки DCD от Dire Wolf или вход GPIO) сообщает о передаче другой "
        "станции, T1 не истекает. Если источник выключен, без эффекта. Не более 30 с на запуск T1, всего "
        "120 с. По умолчанию выключено.",
        "Поки джерело «канал зайнятий» порту (рядки DCD від Dire Wolf або вхід GPIO) повідомляє про передачу "
        "іншої станції, T1 не спливає. Якщо джерело вимкнено, без ефекту. Не більше 30 с на запуск T1, "
        "загалом 120 с. Типово вимкнено.",
        "Mientras la fuente «canal ocupado» del puerto (líneas DCD de Dire Wolf o una entrada GPIO) indique que "
        "otra estación transmite, T1 no vence. Con la fuente apagada, sin efecto. Como mucho 30 s por "
        "arranque de T1, 120 s en total. Desactivado por defecto."),
    't2e_kernel_out_monitor': ("nur Monitor", "monitor only", "alleen monitor", "moniteur seulement",
                               "jen monitor", "tylko monitor", "só monitor", "solo monitor", "только монитор",
                               "лише монітор", "solo monitor"),
    't2e_kernel_out_ignore': ("ignorieren", "ignore", "negeren", "ignorer", "ignorovat", "ignoruj", "ignorar",
                              "ignora", "игнорировать", "ігнорувати", "ignorar"),
    't2e_kernel_out_rx': ("als Empfang", "as reception", "als ontvangst", "comme réception", "jako příjem",
                          "jako odbiór", "como receção", "come ricezione", "как приём", "як прийом",
                          "como recepción"),
}
for _key, _texts in _ACKW.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]

# E1 (Lückenprüfung Einrichten): TF start values in the port settings
_SETUP = {
    't2e_tf_text': (
        'TF-Startwerte:', 'TF start values:', 'TF-startwaarden:', 'Valeurs TF :',
        'Startovní hodnoty TF:', 'Wartości startowe TF:', 'Valores iniciais TF:', 'Valori TF:',
        'Стартовые значения TF:', 'Стартові значення TF:', 'Valores iniciales TF:'),
    't2e_tf_hint': (
        'TF-Befehl und Wert, z. B. „T 30  W 10  @T3 30000“. Gilt nach jedem Start des Ports; '
        'leer = TF-Vorgaben. Grenzen wie bei den ESC-Befehlen.',
        'TF command and value, e.g. "T 30  W 10  @T3 30000". Applies after every start of the port; '
        'empty = TF defaults. Limits as for the ESC commands.',
        'TF-commando en waarde, bv. "T 30  W 10  @T3 30000". Geldt na elke start van de poort; '
        'leeg = TF-standaard. Grenzen als bij de ESC-commando\'s.',
        'Commande TF et valeur, p. ex. « T 30  W 10  @T3 30000 ». Vaut après chaque démarrage du port ; '
        'vide = valeurs TF par défaut. Limites comme pour les commandes ESC.',
        'Příkaz TF a hodnota, např. „T 30  W 10  @T3 30000“. Platí po každém startu portu; '
        'prázdné = výchozí TF. Meze jako u příkazů ESC.',
        'Polecenie TF i wartość, np. „T 30  W 10  @T3 30000”. Obowiązuje po każdym starcie portu; '
        'puste = domyślne TF. Granice jak dla poleceń ESC.',
        'Comando TF e valor, p. ex. "T 30  W 10  @T3 30000". Vale após cada arranque da porta; '
        'vazio = predefinições TF. Limites como nos comandos ESC.',
        'Comando TF e valore, p. es. "T 30  W 10  @T3 30000". Vale dopo ogni avvio della porta; '
        'vuoto = valori TF predefiniti. Limiti come per i comandi ESC.',
        'Команда TF и значение, напр. «T 30  W 10  @T3 30000». Действует после каждого запуска порта; '
        'пусто = значения TF по умолчанию. Границы как у команд ESC.',
        'Команда TF і значення, напр. «T 30  W 10  @T3 30000». Діє після кожного запуску порту; '
        'порожньо = типові значення TF. Межі як у команд ESC.',
        'Comando TF y valor, p. ej. "T 30  W 10  @T3 30000". Vale tras cada arranque del puerto; '
        'vacío = valores TF por defecto. Límites como en los comandos ESC.'),
    't2e_err_clash': (
        'schon belegt von Port {}', 'already used by port {}', 'al in gebruik door poort {}',
        'déjà utilisé par le port {}', 'už používá port {}', 'już używany przez port {}',
        'já usado pela porta {}', 'già usato dalla porta {}', 'уже занят портом {}', 'вже зайнятий портом {}',
        'ya usado por el puerto {}'),
    't2e_err_pty_exists': (
        '{} gibt es schon und ist kein Link – PoPT ersetzt die Datei nicht',
        '{} already exists and is no link – PoPT does not replace the file',
        '{} bestaat al en is geen link – PoPT vervangt het bestand niet',
        '{} existe déjà et n’est pas un lien – PoPT ne remplace pas le fichier',
        '{} už existuje a není odkaz – PoPT soubor nenahradí',
        '{} już istnieje i nie jest dowiązaniem – PoPT nie zastąpi pliku',
        '{} já existe e não é uma ligação – o PoPT não substitui o ficheiro',
        '{} esiste già e non è un link – PoPT non sostituisce il file',
        '{} уже существует и не является ссылкой – PoPT не заменяет файл',
        '{} вже існує і не є посиланням – PoPT не замінює файл',
        '{} ya existe y no es un enlace – PoPT no reemplaza el archivo'),
    't2e_err_pty_folder': (
        'Ordner für {} nicht beschreibbar', 'folder of {} not writable', 'map van {} niet beschrijfbaar',
        'dossier de {} non inscriptible', 'složka pro {} není zapisovatelná', 'folder dla {} niezapisywalny',
        'pasta de {} sem permissão de escrita', 'cartella di {} non scrivibile', 'папка для {} недоступна для записи',
        'тека для {} недоступна для запису', 'carpeta de {} sin permiso de escritura'),
    't2e_err_tf': (
        'nicht übernommen: {}', 'not taken: {}', 'niet overgenomen: {}', 'non repris : {}', 'nepřevzato: {}',
        'nie przyjęto: {}', 'não aceite: {}', 'non accettato: {}', 'не принято: {}', 'не прийнято: {}',
        'no aceptado: {}'),
}
for _key, _texts in _SETUP.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]

# Gap audit r42 part 2 (KOORDINATION>TNC-19): port events the sysop must see (ax25/ax25_ports/port_notice.py),
# DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_GAPS = {
    't2e_sysmsg_agw_port_missing': (
        'Port {}: Der AGW-Server bietet AGW-Port {} nicht an ({} Port(s), ab 0 gezählt). Was PoPT sendet, '
        'geht dort verloren. AGW-Port in den Port-Einstellungen prüfen.',
        'Port {}: the AGW server does not offer AGW port {} ({} port(s), counted from 0). What PoPT sends is '
        'lost there. Check the AGW port in the port settings.',
        'Poort {}: de AGW-server biedt AGW-poort {} niet aan ({} poort(en), geteld vanaf 0). Wat PoPT verstuurt, '
        'gaat daar verloren. Controleer de AGW-poort in de poortinstellingen.',
        'Port {} : le serveur AGW ne propose pas le port AGW {} ({} port(s), comptés à partir de 0). Ce que PoPT '
        'envoie y est perdu. Vérifiez le port AGW dans les réglages du port.',
        'Port {}: AGW server nenabízí AGW port {} ({} port(ů), počítáno od 0). Co PoPT odešle, se tam ztratí. '
        'Zkontrolujte AGW port v nastavení portu.',
        'Port {}: serwer AGW nie oferuje portu AGW {} ({} port(ów), liczone od 0). To, co wysyła PoPT, tam '
        'przepada. Sprawdź port AGW w ustawieniach portu.',
        'Porta {}: o servidor AGW não oferece a porta AGW {} ({} porta(s), contadas a partir de 0). O que o PoPT '
        'envia perde-se lá. Verifique a porta AGW nas definições da porta.',
        'Porta {}: il server AGW non offre la porta AGW {} ({} porta/e, contate da 0). Ciò che PoPT invia va '
        'perso. Controllare la porta AGW nelle impostazioni della porta.',
        'Порт {}: сервер AGW не предлагает AGW-порт {} ({} порт(ов), счёт с 0). Всё, что отправляет PoPT, '
        'там теряется. Проверьте AGW-порт в настройках порта.',
        'Порт {}: сервер AGW не пропонує AGW-порт {} ({} порт(ів), лік від 0). Усе, що надсилає PoPT, там '
        'губиться. Перевірте AGW-порт у налаштуваннях порту.',
        'Puerto {}: el servidor AGW no ofrece el puerto AGW {} ({} puerto(s), contados desde 0). Lo que envía '
        'PoPT se pierde allí. Revise el puerto AGW en los ajustes del puerto.'),
    't2e_agw_port_missing_hint': (
        'Der Server bietet AGW-Port {} nicht an (er hat {} Port(s), ab 0 gezählt): Gesendetes geht verloren.',
        'The server does not offer AGW port {} (it has {} port(s), counted from 0): what is sent is lost.',
        'De server biedt AGW-poort {} niet aan (hij heeft {} poort(en), vanaf 0): verzonden data gaat verloren.',
        'Le serveur ne propose pas le port AGW {} (il a {} port(s), à partir de 0) : ce qui est envoyé est perdu.',
        'Server nenabízí AGW port {} (má {} port(ů), od 0): odeslaná data se ztratí.',
        'Serwer nie oferuje portu AGW {} (ma {} port(ów), od 0): wysłane dane przepadają.',
        'O servidor não oferece a porta AGW {} (tem {} porta(s), a partir de 0): o que é enviado perde-se.',
        'Il server non offre la porta AGW {} (ne ha {}, contate da 0): ciò che viene inviato va perso.',
        'Сервер не предлагает AGW-порт {} (у него {} порт(ов), с 0): отправленное теряется.',
        'Сервер не пропонує AGW-порт {} (у нього {} порт(ів), від 0): надіслане губиться.',
        'El servidor no ofrece el puerto AGW {} (tiene {} puerto(s), desde 0): lo enviado se pierde.'),
    't2e_sysmsg_multich_busy': (
        'Port {}: TNC-Kanal {} am Multi-Kanal-Master Port {} hat schon Port {}. Port nicht gestartet, '
        'Kanal in den KISS-Einstellungen ändern.',
        'Port {}: TNC channel {} at multi channel master port {} is taken by port {}. Port not started, '
        'change the channel in the KISS settings.',
        'Poort {}: TNC-kanaal {} op multikanaal-master poort {} is al bezet door poort {}. Poort niet gestart, '
        'wijzig het kanaal in de KISS-instellingen.',
        'Port {} : le canal TNC {} du port maître multicanal {} est déjà pris par le port {}. Port non démarré, '
        'changez le canal dans les réglages KISS.',
        'Port {}: TNC kanál {} na vícekanálovém master portu {} už používá port {}. Port nespuštěn, '
        'změňte kanál v nastavení KISS.',
        'Port {}: kanał TNC {} na wielokanałowym porcie master {} zajmuje już port {}. Port nie uruchomiony, '
        'zmień kanał w ustawieniach KISS.',
        'Porta {}: o canal TNC {} da porta mestre multicanal {} já está ocupado pela porta {}. Porta não '
        'iniciada, altere o canal nas definições KISS.',
        'Porta {}: il canale TNC {} della porta master multicanale {} è già occupato dalla porta {}. Porta non '
        'avviata, cambiare il canale nelle impostazioni KISS.',
        'Порт {}: канал TNC {} на многоканальном мастер-порту {} уже занят портом {}. Порт не запущен, '
        'измените канал в настройках KISS.',
        'Порт {}: канал TNC {} на багатоканальному майстер-порту {} уже зайнятий портом {}. Порт не запущено, '
        'змініть канал у налаштуваннях KISS.',
        'Puerto {}: el canal TNC {} del puerto maestro multicanal {} ya lo ocupa el puerto {}. Puerto no '
        'iniciado, cambie el canal en los ajustes KISS.'),
    't2e_sysmsg_multich_same': (
        'Port {}: TNC-Kanal {} ist der Kanal des Multi-Kanal-Masters Port {}. Port nicht gestartet, '
        'Kanal in den KISS-Einstellungen ändern.',
        'Port {}: TNC channel {} is the channel of multi channel master port {}. Port not started, '
        'change the channel in the KISS settings.',
        'Poort {}: TNC-kanaal {} is het kanaal van multikanaal-master poort {}. Poort niet gestart, '
        'wijzig het kanaal in de KISS-instellingen.',
        'Port {} : le canal TNC {} est celui du port maître multicanal {}. Port non démarré, '
        'changez le canal dans les réglages KISS.',
        'Port {}: TNC kanál {} je kanál vícekanálového master portu {}. Port nespuštěn, '
        'změňte kanál v nastavení KISS.',
        'Port {}: kanał TNC {} to kanał wielokanałowego portu master {}. Port nie uruchomiony, '
        'zmień kanał w ustawieniach KISS.',
        'Porta {}: o canal TNC {} é o canal da porta mestre multicanal {}. Porta não iniciada, '
        'altere o canal nas definições KISS.',
        'Porta {}: il canale TNC {} è quello della porta master multicanale {}. Porta non avviata, '
        'cambiare il canale nelle impostazioni KISS.',
        'Порт {}: канал TNC {} — это канал многоканального мастер-порта {}. Порт не запущен, '
        'измените канал в настройках KISS.',
        'Порт {}: канал TNC {} — це канал багатоканального майстер-порту {}. Порт не запущено, '
        'змініть канал у налаштуваннях KISS.',
        'Puerto {}: el canal TNC {} es el del puerto maestro multicanal {}. Puerto no iniciado, '
        'cambie el canal en los ajustes KISS.'),
    't2e_multich_ch_taken': (
        'TNC-Kanal {} hat schon Port {} an diesem Multi-Kanal-TNC. Bitte einen freien Kanal wählen.',
        'TNC channel {} is already used by port {} on this multi channel TNC. Please choose a free channel.',
        'TNC-kanaal {} wordt op deze multikanaal-TNC al gebruikt door poort {}. Kies een vrij kanaal.',
        'Le canal TNC {} est déjà utilisé par le port {} sur ce TNC multicanal. Choisissez un canal libre.',
        'TNC kanál {} už na tomto vícekanálovém TNC používá port {}. Zvolte volný kanál.',
        'Kanał TNC {} jest już używany przez port {} na tym wielokanałowym TNC. Wybierz wolny kanał.',
        'O canal TNC {} já é usado pela porta {} neste TNC multicanal. Escolha um canal livre.',
        'Il canale TNC {} è già usato dalla porta {} su questo TNC multicanale. Scegliere un canale libero.',
        'Канал TNC {} уже занят портом {} на этом многоканальном TNC. Выберите свободный канал.',
        'Канал TNC {} уже зайнятий портом {} на цьому багатоканальному TNC. Виберіть вільний канал.',
        'El canal TNC {} ya lo usa el puerto {} en este TNC multicanal. Elija un canal libre.'),
    't2e_sysmsg_kiss_no_frame': (
        'Port {}: Das Gerät sendet Daten, aber keine KISS-Frames. Ist es nicht im KISS-Modus oder ist es das '
        'falsche Gerät? Es kommen keine Pakete an.',
        'Port {}: the device sends data, but no KISS frames. Is it not in KISS mode, or is it the wrong device? '
        'No packets will arrive.',
        'Poort {}: het apparaat stuurt data, maar geen KISS-frames. Staat het niet in KISS-modus of is het het '
        'verkeerde apparaat? Er komen geen pakketten binnen.',
        'Port {} : l\'appareil envoie des données mais aucune trame KISS. N\'est-il pas en mode KISS ou est-ce le '
        'mauvais appareil ? Aucun paquet n\'arrivera.',
        'Port {}: zařízení posílá data, ale žádné KISS rámce. Není v režimu KISS, nebo je to špatné zařízení? '
        'Žádné pakety nepřijdou.',
        'Port {}: urządzenie wysyła dane, ale nie ramki KISS. Czy nie jest w trybie KISS albo to złe urządzenie? '
        'Żadne pakiety nie dotrą.',
        'Porta {}: o dispositivo envia dados, mas nenhuma trama KISS. Não está em modo KISS ou é o dispositivo '
        'errado? Não chegarão pacotes.',
        'Porta {}: il dispositivo invia dati ma nessun frame KISS. Non è in modalità KISS o è il dispositivo '
        'sbagliato? Non arriveranno pacchetti.',
        'Порт {}: устройство передаёт данные, но не кадры KISS. Оно не в режиме KISS или это не то '
        'устройство? Пакеты не придут.',
        'Порт {}: пристрій надсилає дані, але не кадри KISS. Він не в режимі KISS або це не той пристрій? '
        'Пакети не надходитимуть.',
        'Puerto {}: el dispositivo envía datos pero ninguna trama KISS. ¿No está en modo KISS o es el '
        'dispositivo equivocado? No llegarán paquetes.'),
    't2e_sysmsg_tnc_cmd_mode': (
        'Port {}: Der TNC ist im Kommandomodus und der Port sendet keinen KISS-Startbefehl. Es kommen keine '
        'Pakete an. KISS-Startbefehle oder Auto-KISS in den Port-Einstellungen prüfen.',
        'Port {}: the TNC is in command mode and the port sends no KISS start command. No packets will arrive. '
        'Check the KISS start commands or auto KISS in the port settings.',
        'Poort {}: de TNC staat in commandomodus en de poort stuurt geen KISS-startcommando. Er komen geen '
        'pakketten binnen. Controleer de KISS-startcommando\'s of auto-KISS in de poortinstellingen.',
        'Port {} : le TNC est en mode commande et le port n\'envoie aucune commande de démarrage KISS. Aucun '
        'paquet n\'arrivera. Vérifiez les commandes de démarrage KISS ou l\'auto-KISS dans les réglages du port.',
        'Port {}: TNC je v příkazovém režimu a port neposílá žádný startovací příkaz KISS. Žádné pakety '
        'nepřijdou. Zkontrolujte startovací příkazy KISS nebo auto KISS v nastavení portu.',
        'Port {}: TNC jest w trybie poleceń, a port nie wysyła polecenia startu KISS. Żadne pakiety nie dotrą. '
        'Sprawdź polecenia startu KISS lub auto KISS w ustawieniach portu.',
        'Porta {}: o TNC está em modo de comando e a porta não envia comando de arranque KISS. Não chegarão '
        'pacotes. Verifique os comandos de arranque KISS ou o auto KISS nas definições da porta.',
        'Porta {}: il TNC è in modalità comandi e la porta non invia alcun comando di avvio KISS. Non '
        'arriveranno pacchetti. Controllare i comandi di avvio KISS o l\'auto KISS nelle impostazioni della porta.',
        'Порт {}: TNC в командном режиме, а порт не отправляет команду запуска KISS. Пакеты не придут. '
        'Проверьте команды запуска KISS или авто-KISS в настройках порта.',
        'Порт {}: TNC у командному режимі, а порт не надсилає команду запуску KISS. Пакети не надходитимуть. '
        'Перевірте команди запуску KISS або авто-KISS у налаштуваннях порту.',
        'Puerto {}: el TNC está en modo comando y el puerto no envía orden de arranque KISS. No llegarán '
        'paquetes. Revise las órdenes de arranque KISS o el auto KISS en los ajustes del puerto.'),
    't2e_sysmsg_tnc_consent': (
        'Port {}: TNC im Kommandomodus. KISS ON würde der TNC dauerhaft speichern und braucht die Zustimmung '
        'in den Port-Einstellungen. Nicht gesendet, es kommen keine Pakete an.',
        'Port {}: TNC in command mode. The TNC would store KISS ON for good, which needs the consent in the port '
        'settings. Not sent, no packets will arrive.',
        'Poort {}: TNC in commandomodus. KISS ON zou de TNC blijvend opslaan en vereist toestemming in de '
        'poortinstellingen. Niet verzonden, er komen geen pakketten binnen.',
        'Port {} : TNC en mode commande. Le TNC enregistrerait KISS ON de façon permanente, ce qui demande '
        'l\'accord dans les réglages du port. Non envoyé, aucun paquet n\'arrivera.',
        'Port {}: TNC v příkazovém režimu. KISS ON by si TNC trvale uložil, to vyžaduje souhlas v nastavení '
        'portu. Neodesláno, žádné pakety nepřijdou.',
        'Port {}: TNC w trybie poleceń. KISS ON TNC zapisałby na stałe, to wymaga zgody w ustawieniach portu. '
        'Nie wysłano, żadne pakiety nie dotrą.',
        'Porta {}: TNC em modo de comando. O TNC guardaria KISS ON de forma permanente, o que requer o '
        'consentimento nas definições da porta. Não enviado, não chegarão pacotes.',
        'Porta {}: TNC in modalità comandi. Il TNC memorizzerebbe KISS ON in modo permanente, serve il consenso '
        'nelle impostazioni della porta. Non inviato, non arriveranno pacchetti.',
        'Порт {}: TNC в командном режиме. KISS ON TNC сохранит навсегда, для этого нужно согласие в '
        'настройках порта. Не отправлено, пакеты не придут.',
        'Порт {}: TNC у командному режимі. KISS ON TNC збереже назавжди, для цього потрібна згода в '
        'налаштуваннях порту. Не надіслано, пакети не надходитимуть.',
        'Puerto {}: TNC en modo comando. El TNC guardaría KISS ON de forma permanente, lo que requiere el '
        'consentimiento en los ajustes del puerto. No enviado, no llegarán paquetes.'),
    't2e_sysmsg_tnc_no_kiss': (
        'Port {}: Auto-KISS gesendet, aber der TNC ist nicht in KISS gegangen. Es kommen keine Pakete an.',
        'Port {}: auto KISS sent, but the TNC did not go into KISS. No packets will arrive.',
        'Poort {}: auto-KISS verzonden, maar de TNC is niet naar KISS gegaan. Er komen geen pakketten binnen.',
        'Port {} : auto-KISS envoyé, mais le TNC n\'est pas passé en KISS. Aucun paquet n\'arrivera.',
        'Port {}: auto KISS odeslán, ale TNC nepřešel do KISS. Žádné pakety nepřijdou.',
        'Port {}: auto KISS wysłano, ale TNC nie przeszedł w KISS. Żadne pakiety nie dotrą.',
        'Porta {}: auto KISS enviado, mas o TNC não entrou em KISS. Não chegarão pacotes.',
        'Porta {}: auto KISS inviato, ma il TNC non è passato in KISS. Non arriveranno pacchetti.',
        'Порт {}: авто-KISS отправлен, но TNC не перешёл в KISS. Пакеты не придут.',
        'Порт {}: авто-KISS надіслано, але TNC не перейшов у KISS. Пакети не надходитимуть.',
        'Puerto {}: auto KISS enviado, pero el TNC no pasó a KISS. No llegarán paquetes.'),
    't2e_sysmsg_pty_ready': (
        'Port {}: TNC2-EMU-Gerät für das Client-Programm: {} (Link: {}).',
        'Port {}: TNC2-EMU device for the client program: {} (link: {}).',
        'Poort {}: TNC2-EMU-apparaat voor het clientprogramma: {} (link: {}).',
        'Port {} : périphérique TNC2-EMU pour le programme client : {} (lien : {}).',
        'Port {}: zařízení TNC2-EMU pro klientský program: {} (odkaz: {}).',
        'Port {}: urządzenie TNC2-EMU dla programu klienta: {} (dowiązanie: {}).',
        'Porta {}: dispositivo TNC2-EMU para o programa cliente: {} (ligação: {}).',
        'Porta {}: dispositivo TNC2-EMU per il programma client: {} (link: {}).',
        'Порт {}: устройство TNC2-EMU для клиентской программы: {} (ссылка: {}).',
        'Порт {}: пристрій TNC2-EMU для клієнтської програми: {} (посилання: {}).',
        'Puerto {}: dispositivo TNC2-EMU para el programa cliente: {} (enlace: {}).'),
    't2e_sysmsg_pty_link_failed': (
        'Port {}: TNC2-EMU-Link {} nicht angelegt ({}). Das Client-Programm muss {} öffnen oder der Link '
        'in den Port-Einstellungen geändert werden.',
        'Port {}: TNC2-EMU link {} not made ({}). The client program must open {}, or change the link in the '
        'port settings.',
        'Poort {}: TNC2-EMU-link {} niet aangemaakt ({}). Het clientprogramma moet {} openen, of wijzig de link '
        'in de poortinstellingen.',
        'Port {} : lien TNC2-EMU {} non créé ({}). Le programme client doit ouvrir {}, ou modifiez le lien dans '
        'les réglages du port.',
        'Port {}: odkaz TNC2-EMU {} nevytvořen ({}). Klientský program musí otevřít {}, nebo změňte odkaz v '
        'nastavení portu.',
        'Port {}: dowiązanie TNC2-EMU {} nie utworzone ({}). Program klienta musi otworzyć {} albo zmień '
        'dowiązanie w ustawieniach portu.',
        'Porta {}: ligação TNC2-EMU {} não criada ({}). O programa cliente tem de abrir {}, ou altere a ligação '
        'nas definições da porta.',
        'Porta {}: link TNC2-EMU {} non creato ({}). Il programma client deve aprire {}, oppure cambiare il link '
        'nelle impostazioni della porta.',
        'Порт {}: ссылка TNC2-EMU {} не создана ({}). Клиентская программа должна открыть {}, или измените '
        'ссылку в настройках порта.',
        'Порт {}: посилання TNC2-EMU {} не створено ({}). Клієнтська програма має відкрити {}, або змініть '
        'посилання в налаштуваннях порту.',
        'Puerto {}: enlace TNC2-EMU {} no creado ({}). El programa cliente debe abrir {}, o cambie el enlace en '
        'los ajustes del puerto.'),
    't2e_sysmsg_ser_open_failed': (
        'Port {}: TNC2-EMU kann {} nicht öffnen, das Client-Programm bekommt keine Verbindung. Neuer Versuch '
        'alle {:g} s.',
        'Port {}: TNC2-EMU cannot open {}, the client program gets no connection. Next try every {:g} s.',
        'Poort {}: TNC2-EMU kan {} niet openen, het clientprogramma krijgt geen verbinding. Nieuwe poging elke '
        '{:g} s.',
        'Port {} : TNC2-EMU ne peut pas ouvrir {}, le programme client n\'obtient pas de connexion. Nouvel essai '
        'toutes les {:g} s.',
        'Port {}: TNC2-EMU nemůže otevřít {}, klientský program nedostane spojení. Nový pokus každých {:g} s.',
        'Port {}: TNC2-EMU nie może otworzyć {}, program klienta nie dostaje połączenia. Kolejna próba co {:g} s.',
        'Porta {}: o TNC2-EMU não consegue abrir {}, o programa cliente não obtém ligação. Nova tentativa a '
        'cada {:g} s.',
        'Porta {}: TNC2-EMU non riesce ad aprire {}, il programma client non ottiene connessione. Nuovo '
        'tentativo ogni {:g} s.',
        'Порт {}: TNC2-EMU не может открыть {}, клиентская программа не получает соединения. Новая попытка '
        'каждые {:g} с.',
        'Порт {}: TNC2-EMU не може відкрити {}, клієнтська програма не отримує з\'єднання. Нова спроба '
        'кожні {:g} с.',
        'Puerto {}: TNC2-EMU no puede abrir {}, el programa cliente no obtiene conexión. Nuevo intento cada '
        '{:g} s.'),
    't2e_live_device': (
        'Läuft: das Client-Programm öffnet {}',
        'Running: the client program opens {}',
        'Actief: het clientprogramma opent {}',
        'En marche : le programme client ouvre {}',
        'Běží: klientský program otevírá {}',
        'Działa: program klienta otwiera {}',
        'Em execução: o programa cliente abre {}',
        'In funzione: il programma client apre {}',
        'Работает: клиентская программа открывает {}',
        'Працює: клієнтська програма відкриває {}',
        'En marcha: el programa cliente abre {}'),
    't2e_live_problem': (
        'Problem: {}',
        'Problem: {}',
        'Probleem: {}',
        'Problème : {}',
        'Problém: {}',
        'Problem: {}',
        'Problema: {}',
        'Problema: {}',
        'Проблема: {}',
        'Проблема: {}',
        'Problema: {}'),
}
for _key, _texts in _GAPS.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]


# R43 E5/E6: setup without the GUI (ax25/ax25_ports/tnc_emu/setup.py) - notes and errors for console and wizard
_SETUP_CORE = {
    't2e_note_tcp_port': (
        'kein TCP-Port angegeben: PoPT nimmt {} (frei)', 'no TCP port given: PoPT takes {} (free)',
        'geen TCP-poort opgegeven: PoPT neemt {} (vrij)', 'aucun port TCP indiqué : PoPT prend {} (libre)',
        'TCP port nezadán: PoPT použije {} (volný)', 'nie podano portu TCP: PoPT bierze {} (wolny)',
        'nenhuma porta TCP indicada: o PoPT usa {} (livre)', 'nessuna porta TCP indicata: PoPT usa {} (libera)',
        'TCP-порт не указан: PoPT берёт {} (свободен)', 'TCP-порт не вказано: PoPT бере {} (вільний)',
        'no se indicó puerto TCP: PoPT usa {} (libre)'),
    't2e_note_pty_nolink': (
        'kein Link-Pfad: Das Gerät (/dev/pts/N) zeigt PoPT nach dem Start; es kann sich bei jedem Start ändern',
        'no link path: PoPT shows the device (/dev/pts/N) after the start; it may change with every start',
        'geen linkpad: PoPT toont het apparaat (/dev/pts/N) na de start; het kan bij elke start veranderen',
        'pas de chemin de lien : PoPT affiche le périphérique (/dev/pts/N) après le démarrage ; il peut changer',
        'bez cesty odkazu: zařízení (/dev/pts/N) PoPT ukáže po startu; může se při každém startu změnit',
        'brak ścieżki dowiązania: urządzenie (/dev/pts/N) PoPT pokaże po starcie; może się zmieniać',
        'sem caminho de ligação: o PoPT mostra o dispositivo (/dev/pts/N) após o arranque; pode mudar',
        'nessun percorso link: PoPT mostra il dispositivo (/dev/pts/N) dopo l’avvio; può cambiare',
        'нет пути ссылки: PoPT покажет устройство (/dev/pts/N) после запуска; оно может меняться',
        'немає шляху посилання: PoPT покаже пристрій (/dev/pts/N) після запуску; він може змінюватися',
        'sin ruta de enlace: PoPT muestra el dispositivo (/dev/pts/N) tras el arranque; puede cambiar'),
    't2e_note_intern': (
        'intern: ohne Funk, PoPT legt ein INTERN-Portpaar an (Client und PoPT im selben Rechner)',
        'intern: no radio, PoPT creates an INTERN port pair (client and PoPT on the same computer)',
        'intern: zonder radio, PoPT maakt een INTERN-poortpaar (client en PoPT op dezelfde computer)',
        'interne : sans radio, PoPT crée une paire de ports INTERN (client et PoPT sur le même ordinateur)',
        'interní: bez rádia, PoPT založí pár portů INTERN (klient a PoPT na stejném počítači)',
        'wewnętrzny: bez radia, PoPT tworzy parę portów INTERN (klient i PoPT na tym samym komputerze)',
        'interno: sem rádio, o PoPT cria um par de portas INTERN (cliente e PoPT no mesmo computador)',
        'interno: senza radio, PoPT crea una coppia di porte INTERN (client e PoPT sullo stesso computer)',
        'внутренний: без радио, PoPT создаёт пару портов INTERN (клиент и PoPT на одном компьютере)',
        'внутрішній: без радіо, PoPT створює пару портів INTERN (клієнт і PoPT на одному комп’ютері)',
        'interno: sin radio, PoPT crea un par de puertos INTERN (cliente y PoPT en el mismo ordenador)'),
    't2e_err_transport': (
        'unbekannte Verbindung, erlaubt: {}', 'unknown connection, allowed: {}', 'onbekende verbinding, toegestaan: {}',
        'connexion inconnue, autorisé : {}', 'neznámé spojení, povoleno: {}', 'nieznane połączenie, dozwolone: {}',
        'ligação desconhecida, permitido: {}', 'connessione sconosciuta, ammesso: {}',
        'неизвестное соединение, разрешено: {}', 'невідоме з’єднання, дозволено: {}',
        'conexión desconocida, permitido: {}'),
    't2e_err_start_mode': (
        'unbekannter Startmodus, erlaubt: {}', 'unknown start mode, allowed: {}', 'onbekende startmodus, toegestaan: {}',
        'mode de démarrage inconnu, autorisé : {}', 'neznámý režim startu, povoleno: {}',
        'nieznany tryb startu, dozwolone: {}', 'modo de arranque desconhecido, permitido: {}',
        'modalità di avvio sconosciuta, ammesso: {}', 'неизвестный режим запуска, разрешено: {}',
        'невідомий режим запуску, дозволено: {}', 'modo de arranque desconocido, permitido: {}'),
}
for _key, _texts in _SETUP_CORE.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]


# R78 (KOORDINATION>GUI-2-99): the TCP connect timeout of the port dialog (DEV-Core dd0b3cbe7) in all languages
_TCP_CONNECT = {
    't2e_tcp_connect': (
        'Verbindungsaufbau (s):', 'Connect timeout (s):', 'Verbindingsopbouw (s):', 'Délai de connexion (s) :',
        'Navázání spojení (s):', 'Nawiązanie połączenia (s):', 'Tempo de ligação (s):', 'Attesa connessione (s):',
        'Тайм-аут соединения (с):', 'Тайм-аут з’єднання (с):', 'Espera de conexión (s):'),
    't2e_tcp_connect_tip': (
        'So lange wartet PoPT, bis die TCP-Verbindung zum Server (KISS-TCP, AGWPE, Dire Wolf) steht. Ab Werk 3, '
        'erlaubt 1 bis 60. Mehr bei einem langsamen Server oder einer VPN-Strecke.',
        'How long PoPT waits for the TCP connection to the server (KISS TCP, AGWPE, Dire Wolf). Default 3, allowed '
        '1 to 60. More for a slow server or a VPN link.',
        'Zo lang wacht PoPT tot de TCP-verbinding met de server (KISS-TCP, AGWPE, Dire Wolf) staat. Standaard 3, '
        'toegestaan 1 tot 60. Meer bij een trage server of een VPN-verbinding.',
        'Durée pendant laquelle PoPT attend la connexion TCP au serveur (KISS TCP, AGWPE, Dire Wolf). Par défaut 3, '
        'autorisé de 1 à 60. Plus pour un serveur lent ou une liaison VPN.',
        'Tak dlouho PoPT čeká, než stojí TCP spojení se serverem (KISS TCP, AGWPE, Dire Wolf). Výchozí 3, povoleno '
        '1 až 60. Více u pomalého serveru nebo VPN trasy.',
        'Tyle PoPT czeka, aż połączenie TCP z serwerem (KISS TCP, AGWPE, Dire Wolf) zostanie nawiązane. Domyślnie '
        '3, dozwolone 1 do 60. Więcej przy wolnym serwerze lub łączu VPN.',
        'Tempo que o PoPT espera até a ligação TCP ao servidor (KISS TCP, AGWPE, Dire Wolf) estar feita. Por '
        'omissão 3, permitido 1 a 60. Mais para um servidor lento ou uma ligação VPN.',
        'Quanto PoPT attende che la connessione TCP al server (KISS TCP, AGWPE, Dire Wolf) sia stabilita. Di '
        'fabbrica 3, ammesso da 1 a 60. Di più per un server lento o un collegamento VPN.',
        'Столько PoPT ждёт установки TCP-соединения с сервером (KISS TCP, AGWPE, Dire Wolf). По умолчанию 3, '
        'допустимо от 1 до 60. Больше для медленного сервера или VPN-канала.',
        'Стільки PoPT чекає встановлення TCP-з’єднання із сервером (KISS TCP, AGWPE, Dire Wolf). Типово 3, '
        'дозволено від 1 до 60. Більше для повільного сервера або VPN-каналу.',
        'Tiempo que PoPT espera hasta que la conexión TCP con el servidor (KISS TCP, AGWPE, Dire Wolf) esté '
        'hecha. De fábrica 3, permitido de 1 a 60. Más para un servidor lento o un enlace VPN.'),
}
for _key, _texts in _TCP_CONNECT.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]


# KOORDINATION>GUI-2-136 (R81): the T8 base texts of the port tab were never translated - NL, FR, CZ, PL, PT, IT,
# RU, UA and ES showed English (e.g. the radio port "INTERN: new, no radio" and its hint)
_BASE_TR = {
    't2e_grp_client': (
        "Aansluiting van het terminalprogramma",
        "Connexion du programme terminal",
        "Připojení terminálového programu",
        "Podłączenie programu terminalowego",
        "Ligação do programa de terminal",
        "Collegamento del programma terminale",
        "Подключение терминальной программы",
        "Під’єднання термінальної програми",
        "Conexión del programa de terminal"),
    't2e_transport': ("Aansluiting:", "Connexion :", "Připojení:", "Podłączenie:", "Ligação:", "Collegamento:",
                      "Подключение:", "Під’єднання:", "Conexión:"),
    't2e_tr_serial': ("Seriële poort", "Port série", "Sériový port", "Port szeregowy", "Porta série",
                      "Porta seriale", "Последовательный порт", "Послідовний порт", "Puerto serie"),
    't2e_tcp_bind': ("Bind-adres:", "Adresse d'écoute :", "Adresa pro bind:", "Adres bind:", "Endereço de bind:",
                     "Indirizzo di bind:", "Адрес привязки:", "Адреса прив’язки:", "Dirección de bind:"),
    't2e_tcp_port': ("TCP-poort:", "Port TCP :", "TCP port:", "Port TCP:", "Porta TCP:", "Porta TCP:",
                     "TCP-порт:", "TCP-порт:", "Puerto TCP:"),
    't2e_ser_dev': ("Apparaat:", "Périphérique :", "Zařízení:", "Urządzenie:", "Dispositivo:", "Dispositivo:",
                    "Устройство:", "Пристрій:", "Dispositivo:"),
    't2e_radio_port': ("Radiopoort:", "Port radio :", "Rádiový port:", "Port radiowy:", "Porta de rádio:",
                       "Porta radio:", "Радиопорт:", "Радіопорт:", "Puerto de radio:"),
    't2e_channels': ("Kanalen:", "Canaux :", "Kanály:", "Kanały:", "Canais:", "Canali:", "Каналы:", "Канали:",
                     "Canales:"),
    't2e_mycalls': ("Roepnamen van de client:", "Indicatifs du client :", "Značky klienta:", "Znaki klienta:",
                    "Indicativos do cliente:", "Nominativi del client:", "Позывные клиента:", "Позивні клієнта:",
                    "Indicativos del cliente:"),
    't2e_mycalls_hint': (
        "Worden bij het opslaan als PoPT-stations (CLI TNC) op de radiopoort aangemaakt.",
        "Créés comme stations PoPT (CLI TNC) sur le port radio lors de l'enregistrement.",
        "Při uložení se vytvoří jako stanice PoPT (CLI TNC) na rádiovém portu.",
        "Przy zapisie zostaną utworzone jako stacje PoPT (CLI TNC) na porcie radiowym.",
        "Ao guardar, são criados como estações PoPT (CLI TNC) na porta de rádio.",
        "Al salvataggio vengono creati come stazioni PoPT (CLI TNC) sulla porta radio.",
        "При сохранении создаются как станции PoPT (CLI TNC) на радиопорту.",
        "Під час збереження створюються як станції PoPT (CLI TNC) на радіопорту.",
        "Al guardar se crean como estaciones PoPT (CLI TNC) en el puerto de radio."),
    't2e_start_mode': ("Startmodus:", "Mode de démarrage :", "Režim při startu:", "Tryb startowy:",
                       "Modo de arranque:", "Modalità di avvio:", "Режим запуска:", "Режим запуску:",
                       "Modo de inicio:"),
    't2e_mode_host': ("Hostmode (WA8DED)", "Mode hôte (WA8DED)", "Hostmode (WA8DED)", "Hostmode (WA8DED)",
                      "Modo host (WA8DED)", "Modo host (WA8DED)", "Режим хоста (WA8DED)", "Режим хоста (WA8DED)",
                      "Modo host (WA8DED)"),
    't2e_radio_params': (
        "Radioparameters (T, P, W, @D):",
        "Paramètres radio (T, P, W, @D) :",
        "Rádiové parametry (T, P, W, @D):",
        "Parametry radiowe (T, P, W, @D):",
        "Parâmetros de rádio (T, P, W, @D):",
        "Parametri radio (T, P, W, @D):",
        "Радиопараметры (T, P, W, @D):",
        "Радіопараметри (T, P, W, @D):",
        "Parámetros de radio (T, P, W, @D):"),
    't2e_rp_virtual': ("alleen tonen", "afficher seulement", "jen zobrazit", "tylko pokaż", "só mostrar",
                       "solo mostrare", "только показывать", "лише показувати", "solo mostrar"),
    't2e_rp_port': ("op de radiopoort toepassen", "appliquer au port radio", "použít na rádiový port",
                    "zastosuj do portu radiowego", "aplicar à porta de rádio", "applicare alla porta radio",
                    "применить к радиопорту", "застосувати до радіопорту", "aplicar al puerto de radio"),
    't2e_kiss_mode': ("KISS-modus:", "Mode KISS :", "Režim KISS:", "Tryb KISS:", "Modo KISS:", "Modalità KISS:",
                      "Режим KISS:", "Режим KISS:", "Modo KISS:"),
    't2e_km_bridge': ("Brug naar de radiopoort", "Pont vers le port radio", "Most k rádiovému portu",
                      "Most do portu radiowego", "Ponte para a porta de rádio", "Ponte verso la porta radio",
                      "Мост к радиопорту", "Міст до радіопорту", "Puente al puerto de radio"),
    't2e_km_virtual': ("virtueel station op deze poort", "station virtuelle sur ce port",
                       "virtuální stanice na tomto portu", "wirtualna stacja na tym porcie",
                       "estação virtual nesta porta", "stazione virtuale su questa porta",
                       "виртуальная станция на этом порту", "віртуальна станція на цьому порту",
                       "estación virtual en este puerto"),
    't2e_resync': ("Resync-tijd (s, 0 = uit):", "Délai de resync (s, 0 = arrêt) :", "Čas resync (s, 0 = vyp):",
                   "Czas resync (s, 0 = wył.):", "Tempo de resync (s, 0 = desligado):",
                   "Tempo di resync (s, 0 = spento):", "Время resync (с, 0 = выкл):",
                   "Час resync (с, 0 = вимк):", "Tiempo de resync (s, 0 = apagado):"),
    't2e_hint_tcp_local': (
        "Alleen deze computer bereikt de poort – maar elke gebruiker erop, zonder login. "
        "Op computers met meerdere gebruikers PTY gebruiken.",
        "Seul cet ordinateur atteint le port – mais chaque utilisateur de celui-ci, sans login. "
        "Sur un ordinateur à plusieurs utilisateurs, utilisez PTY.",
        "Port je dosažitelný jen z tohoto počítače – ale pro každého jeho uživatele, bez přihlášení. "
        "Na počítačích s více uživateli použijte PTY.",
        "Port jest osiągalny tylko z tego komputera – ale dla każdego jego użytkownika, bez logowania. "
        "Na komputerach z wieloma użytkownikami użyj PTY.",
        "Só este computador alcança a porta – mas qualquer utilizador nele, sem login. "
        "Em computadores com vários utilizadores use PTY.",
        "Solo questo computer raggiunge la porta – ma ogni suo utente, senza login. "
        "Su computer con più utenti usare PTY.",
        "Порт доступен только с этого компьютера – но любому его пользователю, без входа. "
        "На компьютерах с несколькими пользователями используйте PTY.",
        "Порт доступний лише з цього комп’ютера – але будь-якому його користувачу, без входу. "
        "На комп’ютерах із кількома користувачами використовуйте PTY.",
        "Solo este ordenador alcanza el puerto – pero cualquier usuario en él, sin login. "
        "En ordenadores con varios usuarios use PTY."),
    't2e_hint_tcp_net': (
        "Andere computers bereiken de poort. Dat kan alleen met de actieve security-whitelist “tnc_emu”. "
        "Er is geen login.",
        "D'autres ordinateurs atteignent le port. Cela exige la whitelist de sécurité « tnc_emu » active. "
        "Il n'y a pas de login.",
        "Port je dosažitelný z jiných počítačů. Funguje to jen s aktivním security whitelistem „tnc_emu“. "
        "Přihlášení není.",
        "Inne komputery osiągają port. Działa to tylko z aktywną białą listą security „tnc_emu”. "
        "Nie ma logowania.",
        "Outros computadores alcançam a porta. Isso só funciona com a whitelist de segurança “tnc_emu” ativa. "
        "Não há login.",
        "Altri computer raggiungono la porta. Serve la whitelist di sicurezza “tnc_emu” attiva. "
        "Non c'è login.",
        "Порт доступен с других компьютеров. Это возможно только с активным security-whitelist «tnc_emu». "
        "Входа нет.",
        "Порт доступний з інших комп’ютерів. Це можливо лише з активним security-whitelist «tnc_emu». "
        "Входу немає.",
        "Otros ordenadores alcanzan el puerto. Solo funciona con la whitelist de seguridad “tnc_emu” activa. "
        "No hay login."),
    't2e_hint_pty': (
        "Alleen de PoPT-gebruiker kan de PTY openen (0600). Na de start staat de apparaatnaam in de monitor en hier.",
        "Seul l'utilisateur PoPT peut ouvrir le PTY (0600). Après le démarrage, le nom du périphérique s'affiche "
        "dans le moniteur et ici.",
        "PTY může otevřít jen uživatel PoPT (0600). Po startu je název zařízení v monitoru a zde.",
        "PTY może otworzyć tylko użytkownik PoPT (0600). Po starcie nazwa urządzenia jest w monitorze i tutaj.",
        "Só o utilizador do PoPT pode abrir o PTY (0600). Após o arranque o nome do dispositivo aparece "
        "no monitor e aqui.",
        "Solo l'utente PoPT può aprire il PTY (0600). Dopo l'avvio il nome del dispositivo appare nel monitor e qui.",
        "Открыть PTY может только пользователь PoPT (0600). После запуска имя устройства видно в мониторе и здесь.",
        "Відкрити PTY може лише користувач PoPT (0600). Після запуску ім’я пристрою видно в моніторі й тут.",
        "Solo el usuario de PoPT puede abrir el PTY (0600). Tras el inicio el nombre del dispositivo aparece "
        "en el monitor y aquí."),
    't2e_hint_serial': (
        "Het terminalprogramma hangt aan een seriële lijn (nulmodem).",
        "Le programme terminal est sur une ligne série (null modem).",
        "Terminálový program je na sériové lince (nulový modem).",
        "Program terminalowy jest na łączu szeregowym (null modem).",
        "O programa de terminal está numa linha série (null modem).",
        "Il programma terminale è su una linea seriale (null modem).",
        "Терминальная программа подключена к последовательной линии (нуль-модем).",
        "Термінальна програма під’єднана до послідовної лінії (нуль-модем).",
        "El programa de terminal está en una línea serie (módem nulo)."),
    't2e_hint_bridge': (
        "KISS-brug: het programma zendt via de radiopoort. Frames met een PoPT-roepnaam als afzender worden "
        "verworpen.",
        "Pont KISS : le programme émet par le port radio. Les trames ayant un indicatif PoPT comme expéditeur "
        "sont rejetées.",
        "Most KISS: program vysílá přes rádiový port. Rámce se značkou PoPT jako odesílatelem se zahazují.",
        "Most KISS: program nadaje przez port radiowy. Ramki ze znakiem PoPT jako nadawcą są odrzucane.",
        "Ponte KISS: o programa emite pela porta de rádio. Tramas com um indicativo PoPT como remetente são "
        "descartadas.",
        "Ponte KISS: il programma trasmette tramite la porta radio. Le trame con un nominativo PoPT come mittente "
        "vengono scartate.",
        "KISS-мост: программа передаёт через радиопорт. Кадры с позывным PoPT в качестве отправителя "
        "отбрасываются.",
        "KISS-міст: програма передає через радіопорт. Кадри з позивним PoPT як відправником відкидаються.",
        "Puente KISS: el programa emite por el puerto de radio. Las tramas con un indicativo PoPT como remitente "
        "se descartan."),
    't2e_hint_virtual': (
        "KISS virtueel (alleen na ESC @K): het programma is een station op deze emulatorpoort en bereikt het net "
        "via de node en digi van PoPT. Kies rechts de stations van deze poort. De radiopoort hierboven is voor "
        "terminal en hostmode toch nodig.",
        "KISS virtuel (seulement après ESC @K) : le programme est une station sur ce port d'émulateur et atteint "
        "le réseau via le node et le digi de PoPT. Choisissez à droite les stations de ce port. Le port radio "
        "ci-dessus reste nécessaire pour le terminal et le mode hôte.",
        "KISS virtuální (jen po ESC @K): program je stanice na tomto portu emulátoru a do sítě se dostane přes "
        "node a digi PoPT. Stanice tohoto portu vyberte vpravo. Rádiový port nahoře je pro terminál a hostmode "
        "přesto potřeba.",
        "KISS wirtualny (tylko po ESC @K): program jest stacją na tym porcie emulatora i osiąga sieć przez node "
        "i digi PoPT. Stacje tego portu wybierz po prawej. Port radiowy powyżej i tak jest potrzebny dla "
        "terminala i hostmode.",
        "KISS virtual (só após ESC @K): o programa é uma estação nesta porta do emulador e alcança a rede pelo "
        "node e digi do PoPT. Escolha à direita as estações desta porta. A porta de rádio acima continua "
        "necessária para o terminal e o modo host.",
        "KISS virtuale (solo dopo ESC @K): il programma è una stazione su questa porta dell'emulatore e raggiunge "
        "la rete tramite il node e il digi di PoPT. Scegliere a destra le stazioni di questa porta. La porta "
        "radio sopra serve comunque per terminale e modo host.",
        "KISS виртуальный (только после ESC @K): программа — станция на этом порту эмулятора и выходит в сеть "
        "через node и digi PoPT. Станции этого порта выберите справа. Радиопорт выше всё равно нужен для "
        "терминала и режима хоста.",
        "KISS віртуальний (лише після ESC @K): програма — станція на цьому порту емулятора й виходить у мережу "
        "через node і digi PoPT. Станції цього порту виберіть праворуч. Радіопорт вище все одно потрібен для "
        "термінала й режиму хоста.",
        "KISS virtual (solo tras ESC @K): el programa es una estación en este puerto del emulador y alcanza la "
        "red por el node y el digi de PoPT. Elija a la derecha las estaciones de este puerto. El puerto de radio "
        "de arriba sigue siendo necesario para el terminal y el modo host."),
    't2e_err_number': ("geen getal", "pas un nombre", "není číslo", "to nie liczba", "não é um número",
                       "non è un numero", "не число", "не число", "no es un número"),
    't2e_err_range': ("toegestaan {} tot {}", "autorisé de {} à {}", "povoleno {} až {}", "dozwolone od {} do {}",
                      "permitido de {} a {}", "consentito da {} a {}", "допустимо от {} до {}",
                      "допустимо від {} до {}", "permitido de {} a {}"),
    't2e_err_bind': (
        "ander adres dan 127.0.0.1 alleen met actieve security-whitelist “tnc_emu”",
        "adresse autre que 127.0.0.1 seulement avec la whitelist de sécurité « tnc_emu » active",
        "jiná adresa než 127.0.0.1 jen s aktivním security whitelistem „tnc_emu“",
        "adres inny niż 127.0.0.1 tylko z aktywną białą listą security „tnc_emu”",
        "endereço diferente de 127.0.0.1 só com a whitelist de segurança “tnc_emu” ativa",
        "indirizzo diverso da 127.0.0.1 solo con la whitelist di sicurezza “tnc_emu” attiva",
        "адрес, отличный от 127.0.0.1, только с активным security-whitelist «tnc_emu»",
        "адреса, відмінна від 127.0.0.1, лише з активним security-whitelist «tnc_emu»",
        "dirección distinta de 127.0.0.1 solo con la whitelist de seguridad “tnc_emu” activa"),
    't2e_err_bind_nocore': (
        "ander adres dan 127.0.0.1 niet te controleren: kern niet bereikbaar (security-whitelist “tnc_emu” "
        "onbekend)",
        "adresse autre que 127.0.0.1 non vérifiable : noyau injoignable (whitelist de sécurité « tnc_emu » "
        "inconnue)",
        "jinou adresu než 127.0.0.1 nelze ověřit: jádro nedostupné (security whitelist „tnc_emu“ neznámý)",
        "adresu innego niż 127.0.0.1 nie można sprawdzić: rdzeń nieosiągalny (biała lista security „tnc_emu” "
        "nieznana)",
        "endereço diferente de 127.0.0.1 não verificável: núcleo inacessível (whitelist de segurança “tnc_emu” "
        "desconhecida)",
        "indirizzo diverso da 127.0.0.1 non verificabile: core non raggiungibile (whitelist di sicurezza "
        "“tnc_emu” sconosciuta)",
        "адрес, отличный от 127.0.0.1, проверить нельзя: ядро недоступно (security-whitelist «tnc_emu» "
        "неизвестен)",
        "адресу, відмінну від 127.0.0.1, перевірити не можна: ядро недоступне (security-whitelist «tnc_emu» "
        "невідомий)",
        "dirección distinta de 127.0.0.1 no comprobable: núcleo no accesible (whitelist de seguridad “tnc_emu” "
        "desconocida)"),
    't2e_err_pty_link': ("pad moet met / beginnen", "le chemin doit commencer par /", "cesta musí začínat /",
                         "ścieżka musi zaczynać się od /", "o caminho tem de começar por /",
                         "il percorso deve iniziare con /", "путь должен начинаться с /",
                         "шлях має починатися з /", "la ruta debe empezar por /"),
    't2e_err_ser_dev': ("geen apparaat opgegeven", "aucun périphérique indiqué", "není zadáno zařízení",
                        "nie podano urządzenia", "nenhum dispositivo indicado", "nessun dispositivo indicato",
                        "устройство не указано", "пристрій не вказано", "no se indicó ningún dispositivo"),
    't2e_err_baud': ("baudrate niet ondersteund", "débit en bauds non pris en charge", "přenosová rychlost "
                     "není podporována", "prędkość transmisji nieobsługiwana", "baud rate não suportado",
                     "baud rate non supportato", "скорость не поддерживается", "швидкість не підтримується",
                     "velocidad en baudios no admitida"),
    't2e_err_ser_format': ("formaat zoals 8N1", "format comme 8N1", "formát jako 8N1", "format jak 8N1",
                           "formato como 8N1", "formato come 8N1", "формат вида 8N1", "формат на кшталт 8N1",
                           "formato como 8N1"),
    't2e_err_radio': (
        "geen radiopoort gekozen. De emulator heeft er in elke modus een nodig, ook bij KISS “virtueel station”.",
        "aucun port radio choisi. L'émulateur en a besoin dans chaque mode, même avec KISS « station virtuelle ».",
        "není zvolen rádiový port. Emulátor ho potřebuje v každém režimu, i u KISS „virtuální stanice“.",
        "nie wybrano portu radiowego. Emulator potrzebuje go w każdym trybie, także przy KISS „wirtualna stacja”.",
        "nenhuma porta de rádio escolhida. O emulador precisa de uma em todos os modos, também com KISS "
        "“estação virtual”.",
        "nessuna porta radio scelta. L'emulatore ne ha bisogno in ogni modalità, anche con KISS "
        "“stazione virtuale”.",
        "радиопорт не выбран. Эмулятору он нужен в любом режиме, также при KISS «виртуальная станция».",
        "радіопорт не вибрано. Емулятору він потрібен у будь-якому режимі, також при KISS «віртуальна станція».",
        "ningún puerto de radio elegido. El emulador necesita uno en todos los modos, también con KISS "
        "“estación virtual”."),
    't2e_err_no_radio': (
        "er is nog geen poort waarop de emulator kan werken. Maak eerst een radiopoort aan (KISS, AXIP, AGWPE, "
        "kernel …).",
        "il n'y a encore aucun port sur lequel l'émulateur peut travailler. Créez d'abord un port radio (KISS, "
        "AXIP, AGWPE, kernel …).",
        "zatím neexistuje port, na kterém by emulátor mohl pracovat. Nejprve vytvořte rádiový port (KISS, AXIP, "
        "AGWPE, kernel …).",
        "nie ma jeszcze portu, na którym emulator mógłby pracować. Najpierw utwórz port radiowy (KISS, AXIP, "
        "AGWPE, kernel …).",
        "ainda não há nenhuma porta em que o emulador possa trabalhar. Crie primeiro uma porta de rádio (KISS, "
        "AXIP, AGWPE, kernel …).",
        "non c'è ancora una porta su cui l'emulatore possa lavorare. Creare prima una porta radio (KISS, AXIP, "
        "AGWPE, kernel …).",
        "пока нет порта, на котором может работать эмулятор. Сначала создайте радиопорт (KISS, AXIP, AGWPE, "
        "kernel …).",
        "ще немає порту, на якому може працювати емулятор. Спершу створіть радіопорт (KISS, AXIP, AGWPE, "
        "kernel …).",
        "aún no hay ningún puerto en el que pueda trabajar el emulador. Cree primero un puerto de radio (KISS, "
        "AXIP, AGWPE, kernel …)."),
    't2e_hint_radio': (
        "Over deze poort lopen de verbindingen van de kanalen; daar worden de roepnamen van de client aangemaakt. "
        "Dat geldt ook in KISS-modus “virtueel station”.",
        "Les connexions des canaux passent par ce port ; les indicatifs du client y sont créés. Cela vaut aussi "
        "en mode KISS « station virtuelle ».",
        "Přes tento port běží spojení kanálů; vytvářejí se na něm značky klienta. Platí to i v režimu KISS "
        "„virtuální stanice“.",
        "Przez ten port idą połączenia kanałów; tam tworzone są znaki klienta. Dotyczy to także trybu KISS "
        "„wirtualna stacja”.",
        "As ligações dos canais passam por esta porta; nela são criados os indicativos do cliente. Isto vale "
        "também no modo KISS “estação virtual”.",
        "Le connessioni dei canali passano per questa porta; lì vengono creati i nominativi del client. Vale "
        "anche in modalità KISS “stazione virtuale”.",
        "Через этот порт идут соединения каналов; на нём создаются позывные клиента. Это действует и в режиме "
        "KISS «виртуальная станция».",
        "Через цей порт ідуть з’єднання каналів; на ньому створюються позивні клієнта. Це діє і в режимі KISS "
        "«віртуальна станція».",
        "Por este puerto pasan las conexiones de los canales; en él se crean los indicativos del cliente. Esto "
        "vale también en el modo KISS “estación virtual”."),
    't2e_hint_no_radio': (
        "Geen poorten om te kiezen: de emulator heeft een radiopoort nodig (KISS, AXIP, AGWPE, kernel …). "
        "Maak eerst zo'n poort aan.",
        "Aucun port à choisir : l'émulateur a besoin d'un port radio (KISS, AXIP, AGWPE, kernel …). "
        "Créez d'abord un tel port.",
        "Žádné porty k výběru: emulátor potřebuje rádiový port (KISS, AXIP, AGWPE, kernel …). "
        "Nejprve takový port vytvořte.",
        "Brak portów do wyboru: emulator potrzebuje portu radiowego (KISS, AXIP, AGWPE, kernel …). "
        "Najpierw utwórz taki port.",
        "Nenhuma porta para escolher: o emulador precisa de uma porta de rádio (KISS, AXIP, AGWPE, kernel …). "
        "Crie primeiro uma porta assim.",
        "Nessuna porta da scegliere: l'emulatore ha bisogno di una porta radio (KISS, AXIP, AGWPE, kernel …). "
        "Creare prima una porta di questo tipo.",
        "Нет портов для выбора: эмулятору нужен радиопорт (KISS, AXIP, AGWPE, kernel …). "
        "Сначала создайте такой порт.",
        "Немає портів для вибору: емулятору потрібен радіопорт (KISS, AXIP, AGWPE, kernel …). "
        "Спершу створіть такий порт.",
        "No hay puertos para elegir: el emulador necesita un puerto de radio (KISS, AXIP, AGWPE, kernel …). "
        "Cree primero un puerto así."),
    't2e_err_no_call': ("minstens één roepnaam nodig", "au moins un indicatif requis", "nutná aspoň jedna značka",
                        "wymagany co najmniej jeden znak", "é preciso pelo menos um indicativo",
                        "serve almeno un nominativo", "нужен хотя бы один позывной",
                        "потрібен щонайменше один позивний", "se necesita al menos un indicativo"),
    't2e_err_call_used': ("{} is al een PoPT-station (CLI {})", "{} est déjà une station PoPT (CLI {})",
                          "{} už je stanice PoPT (CLI {})", "{} jest już stacją PoPT (CLI {})",
                          "{} já é uma estação PoPT (CLI {})", "{} è già una stazione PoPT (CLI {})",
                          "{} уже является станцией PoPT (CLI {})", "{} уже є станцією PoPT (CLI {})",
                          "{} ya es una estación PoPT (CLI {})"),
    't2e_radio_intern': ("nieuw, zonder radio", "nouveau, sans radio", "nový, bez rádia", "nowy, bez radia",
                         "nova, sem rádio", "nuova, senza radio", "новый, без радио", "новий, без радіо",
                         "nuevo, sin radio"),
    't2e_hint_intern': (
        "Bij het opslaan maakt PoPT twee INTERN-poorten aan (intern, zonder radio): één voor de emulator, één "
        "voor PoPT. Via de PoPT-poort connect je de roepnaam van de client (standaard TNC2).",
        "À l'enregistrement, PoPT crée deux ports INTERN (internes, sans radio) : un pour l'émulateur, un pour "
        "PoPT. Par le port PoPT, vous connectez l'indicatif du client (par défaut TNC2).",
        "Při uložení PoPT vytvoří dva porty INTERN (interní, bez rádia): jeden pro emulátor, jeden pro PoPT. "
        "Přes port PoPT se připojíte na značku klienta (výchozí TNC2).",
        "Przy zapisie PoPT tworzy dwa porty INTERN (wewnętrzne, bez radia): jeden dla emulatora, jeden dla PoPT. "
        "Przez port PoPT łączysz się ze znakiem klienta (domyślnie TNC2).",
        "Ao guardar, o PoPT cria duas portas INTERN (internas, sem rádio): uma para o emulador, outra para o "
        "PoPT. Pela porta do PoPT liga-se ao indicativo do cliente (predefinição TNC2).",
        "Al salvataggio PoPT crea due porte INTERN (interne, senza radio): una per l'emulatore, una per PoPT. "
        "Tramite la porta PoPT ti connetti al nominativo del client (predefinito TNC2).",
        "При сохранении PoPT создаёт два порта INTERN (внутренние, без радио): один для эмулятора, один для "
        "PoPT. Через порт PoPT вы подключаетесь к позывному клиента (по умолчанию TNC2).",
        "Під час збереження PoPT створює два порти INTERN (внутрішні, без радіо): один для емулятора, один для "
        "PoPT. Через порт PoPT ви під’єднуєтеся до позивного клієнта (типово TNC2).",
        "Al guardar, PoPT crea dos puertos INTERN (internos, sin radio): uno para el emulador y otro para PoPT. "
        "Por el puerto de PoPT conectas con el indicativo del cliente (por defecto TNC2)."),
    't2e_err_no_free_port': (
        "voor “intern” ontbreken twee vrije poortnummers",
        "il manque deux numéros de port libres pour « interne »",
        "pro „interní“ chybí dvě volná čísla portů",
        "dla „wewnętrzny” brakuje dwóch wolnych numerów portów",
        "para “interna” faltam dois números de porta livres",
        "per “interna” mancano due numeri di porta liberi",
        "для «внутренний» не хватает двух свободных номеров портов",
        "для «внутрішній» бракує двох вільних номерів портів",
        "para “interno” faltan dos números de puerto libres"),
    't2e_intern_name_a': ("TNC {} intern (PoPT)", "TNC {} interne (PoPT)", "TNC {} interní (PoPT)",
                          "TNC {} wewnętrzny (PoPT)", "TNC {} interna (PoPT)", "TNC {} interna (PoPT)",
                          "TNC {} внутренний (PoPT)", "TNC {} внутрішній (PoPT)", "TNC {} interno (PoPT)"),
    't2e_intern_name_b': ("TNC {} intern (TNC)", "TNC {} interne (TNC)", "TNC {} interní (TNC)",
                          "TNC {} wewnętrzny (TNC)", "TNC {} interna (TNC)", "TNC {} interna (TNC)",
                          "TNC {} внутренний (TNC)", "TNC {} внутрішній (TNC)", "TNC {} interno (TNC)"),
    't2e_intern_done': (
        "Poort {} (TNC {} intern): nieuwe poorten {} (PoPT-kant) en {} (TNC-kant) aangemaakt. "
        "PoPT connect {} via poort {}.",
        "Port {} (TNC {} interne) : nouveaux ports {} (côté PoPT) et {} (côté TNC) créés. "
        "PoPT connecte {} par le port {}.",
        "Port {} (TNC {} interní): vytvořeny nové porty {} (strana PoPT) a {} (strana TNC). "
        "PoPT se připojuje na {} přes port {}.",
        "Port {} (TNC {} wewnętrzny): utworzono nowe porty {} (strona PoPT) i {} (strona TNC). "
        "PoPT łączy się z {} przez port {}.",
        "Porta {} (TNC {} interna): criadas novas portas {} (lado PoPT) e {} (lado TNC). "
        "O PoPT liga-se a {} pela porta {}.",
        "Porta {} (TNC {} interna): create nuove porte {} (lato PoPT) e {} (lato TNC). "
        "PoPT si connette a {} tramite la porta {}.",
        "Порт {} (TNC {} внутренний): созданы новые порты {} (сторона PoPT) и {} (сторона TNC). "
        "PoPT подключается к {} через порт {}.",
        "Порт {} (TNC {} внутрішній): створено нові порти {} (бік PoPT) і {} (бік TNC). "
        "PoPT під’єднується до {} через порт {}.",
        "Puerto {} (TNC {} interno): creados los puertos nuevos {} (lado PoPT) y {} (lado TNC). "
        "PoPT conecta con {} por el puerto {}."),
    't2e_intern_peer': ("Tegenpoort (intern, zonder radio):", "Port opposé (interne, sans radio) :",
                        "Protější port (interní, bez rádia):", "Port przeciwny (wewnętrzny, bez radia):",
                        "Porta oposta (interna, sem rádio):", "Porta opposta (interna, senza radio):",
                        "Ответный порт (внутренний, без радио):", "Зустрічний порт (внутрішній, без радіо):",
                        "Puerto opuesto (interno, sin radio):"),
    't2e_intern_err_peer': ("geef het nummer van de andere INTERN-poort op",
                            "indiquez le numéro de l'autre port INTERN",
                            "zadejte číslo druhého portu INTERN",
                            "podaj numer drugiego portu INTERN",
                            "indique o número da outra porta INTERN",
                            "indicare il numero dell'altra porta INTERN",
                            "укажите номер другого порта INTERN",
                            "вкажіть номер іншого порту INTERN",
                            "indique el número del otro puerto INTERN"),
    't2e_term_session_gone': (
        "De terminalsessie bestaat niet meer (verlopen of door de kern beëindigd).",
        "La session de terminal n'existe plus (expirée ou terminée par le noyau).",
        "Terminálová relace už neexistuje (vypršela nebo ji ukončilo jádro).",
        "Sesja terminala już nie istnieje (wygasła lub zakończona przez rdzeń).",
        "A sessão de terminal já não existe (expirou ou foi terminada pelo núcleo).",
        "La sessione terminale non esiste più (scaduta o terminata dal core).",
        "Терминальной сессии больше нет (истекла или завершена ядром).",
        "Термінальної сесії більше немає (сплила або завершена ядром).",
        "La sesión de terminal ya no existe (caducada o terminada por el núcleo)."),
    't2e_term_session_twice': (
        "Deze terminalsessie draait al.",
        "Cette session de terminal est déjà active.",
        "Tato terminálová relace už běží.",
        "Ta sesja terminala już działa.",
        "Esta sessão de terminal já está ativa.",
        "Questa sessione terminale è già attiva.",
        "Эта терминальная сессия уже работает.",
        "Ця термінальна сесія вже працює.",
        "Esta sesión de terminal ya está activa."),
    't2e_agw_port': ("AGW-poort:", "Port AGW :", "AGW port:", "Port AGW:", "Porta AGW:", "Porta AGW:",
                     "AGW-порт:", "AGW-порт:", "Puerto AGW:"),
    't2e_agw_port_tip': (
        "-1 (standaard): zenden op AGW-poort 0 en frames van alle AGW-poorten aannemen, zoals voorheen. Vanaf 0: "
        "zenden op deze AGW-poort en alleen zijn frames aannemen. Voor een soundmodem met meerdere radiokanalen "
        "per kanaal een PoPT-poort aanmaken.",
        "-1 (par défaut) : émettre sur le port AGW 0 et accepter les trames de tous les ports AGW, comme avant. "
        "À partir de 0 : émettre sur ce port AGW et n'accepter que ses trames. Pour un soundmodem à plusieurs "
        "canaux radio, créez un port PoPT par canal.",
        "-1 (výchozí): vysílat na AGW portu 0 a přijímat rámce všech AGW portů, jako dosud. Od 0: vysílat na "
        "tomto AGW portu a přijímat jen jeho rámce. Pro soundmodem s více rádiovými kanály vytvořte pro každý "
        "kanál jeden port PoPT.",
        "-1 (domyślnie): nadawanie na porcie AGW 0 i przyjmowanie ramek ze wszystkich portów AGW, jak dotąd. "
        "Od 0: nadawanie na tym porcie AGW i przyjmowanie tylko jego ramek. Dla soundmodemu z wieloma kanałami "
        "radiowymi utwórz po jednym porcie PoPT na kanał.",
        "-1 (predefinição): emitir na porta AGW 0 e aceitar as tramas de todas as portas AGW, como antes. "
        "A partir de 0: emitir nesta porta AGW e aceitar só as suas tramas. Para um soundmodem com vários "
        "canais de rádio crie uma porta PoPT por canal.",
        "-1 (predefinito): trasmettere sulla porta AGW 0 e accettare le trame di tutte le porte AGW, come prima. "
        "Da 0: trasmettere su questa porta AGW e accettare solo le sue trame. Per un soundmodem con più canali "
        "radio creare una porta PoPT per canale.",
        "-1 (по умолчанию): передавать на AGW-порт 0 и принимать кадры всех AGW-портов, как раньше. С 0: "
        "передавать на этот AGW-порт и принимать только его кадры. Для soundmodem с несколькими радиоканалами "
        "создайте по одному порту PoPT на канал.",
        "-1 (типово): передавати на AGW-порт 0 і приймати кадри всіх AGW-портів, як раніше. Від 0: передавати "
        "на цей AGW-порт і приймати лише його кадри. Для soundmodem із кількома радіоканалами створіть по "
        "одному порту PoPT на канал.",
        "-1 (por defecto): emitir en el puerto AGW 0 y aceptar las tramas de todos los puertos AGW, como antes. "
        "Desde 0: emitir en este puerto AGW y aceptar solo sus tramas. Para un soundmodem con varios canales de "
        "radio cree un puerto PoPT por canal."),
    't2e_agw_flow': ("Flow control (y)", "Contrôle de flux (y)", "Řízení toku (y)", "Kontrola przepływu (y)",
                     "Controlo de fluxo (y)", "Controllo di flusso (y)", "Управление потоком (y)",
                     "Керування потоком (y)", "Control de flujo (y)"),
    't2e_agw_flow_tip': (
        "Geeft geen frames aan de server zolang daar zoveel als “Max. open” op de zender wachten ('y'-vraag). "
        "T1 loopt daarbij door; een lange opstopping verbreekt een verbinding na N2 x T1. Met een DAMA-master op "
        "deze poort pauzeert ook de master; vertraagde antwoorden van slaves kunnen dan als “geen antwoord” "
        "tellen. Antwoordt de server 5 s niet op 'y', dan schakelt PoPT de flow control voor deze verbinding uit "
        "(waarschuwing in het log). Standaard uit.",
        "Ne transmet aucune trame au serveur tant qu'autant que « Max. en attente » y attendent l'émission "
        "(requête 'y'). T1 continue de tourner ; un long bouchon coupe une liaison après N2 x T1. Avec un maître "
        "DAMA sur ce port, le maître fait aussi une pause ; des réponses retardées des esclaves peuvent alors "
        "compter comme « pas de réponse ». Si le serveur ne répond pas à 'y' pendant 5 s, PoPT désactive le "
        "contrôle de flux pour cette connexion (avertissement dans le log). Désactivé par défaut.",
        "Nepředává serveru žádné rámce, dokud tam na vysílání čeká tolik, kolik je „Max. otevřených“ (dotaz "
        "'y'). T1 přitom běží dál; dlouhá zácpa ukončí spojení po N2 x T1. S DAMA masterem na tomto portu se "
        "pozastaví i master; zpožděné odpovědi slave stanic pak mohou platit jako „žádná odpověď“. Neodpoví-li "
        "server 5 s na 'y', PoPT pro toto spojení řízení toku vypne (varování v logu). Výchozí vypnuto.",
        "Nie przekazuje ramek do serwera, dopóki czeka tam na nadanie tyle, ile „Maks. otwartych” (zapytanie "
        "'y'). T1 przy tym biegnie dalej; długi zator zrywa połączenie po N2 x T1. Z DAMA masterem na tym "
        "porcie pauzuje też master; opóźnione odpowiedzi slave'ów mogą wtedy liczyć się jako „brak odpowiedzi”. "
        "Jeśli serwer przez 5 s nie odpowie na 'y', PoPT wyłącza kontrolę przepływu dla tego połączenia "
        "(ostrzeżenie w logu). Domyślnie wył.",
        "Não entrega tramas ao servidor enquanto lá esperarem pela emissão tantas quanto “Máx. pendentes” "
        "(consulta 'y'). O T1 continua a correr; um congestionamento longo derruba uma ligação após N2 x T1. "
        "Com um mestre DAMA nesta porta o mestre também pausa; respostas atrasadas dos escravos podem então "
        "contar como “sem resposta”. Se o servidor não responder a 'y' durante 5 s, o PoPT desliga o controlo "
        "de fluxo para esta ligação (aviso no log). Desligado por predefinição.",
        "Non passa trame al server finché lì ne attendono la trasmissione tante quante “Max. in sospeso” "
        "(richiesta 'y'). T1 continua a scorrere; un ingorgo lungo fa cadere un collegamento dopo N2 x T1. Con "
        "un master DAMA su questa porta si ferma anche il master; risposte ritardate degli slave possono allora "
        "contare come “nessuna risposta”. Se il server non risponde a 'y' per 5 s, PoPT disattiva il controllo "
        "di flusso per questa connessione (avviso nel log). Spento per default.",
        "Не передаёт кадры серверу, пока там ждут эфира столько, сколько «Макс. в очереди» (запрос 'y'). T1 при "
        "этом идёт дальше; при долгом заторе соединение рвётся после N2 x T1. С DAMA-мастером на этом порту "
        "мастер тоже делает паузу; задержанные ответы ведомых могут тогда считаться «нет ответа». Если сервер "
        "5 с не отвечает на 'y', PoPT отключает управление потоком для этого соединения (предупреждение в "
        "логе). По умолчанию выкл.",
        "Не передає кадри серверу, поки там чекають ефіру стільки, скільки «Макс. у черзі» (запит 'y'). T1 при "
        "цьому йде далі; при довгому заторі з’єднання рветься після N2 x T1. З DAMA-майстром на цьому порту "
        "майстер теж робить паузу; затримані відповіді ведених можуть тоді вважатися «немає відповіді». Якщо "
        "сервер 5 с не відповідає на 'y', PoPT вимикає керування потоком для цього з’єднання (попередження в "
        "лозі). Типово вимк.",
        "No entrega tramas al servidor mientras allí esperen al aire tantas como “Máx. pendientes” (consulta "
        "'y'). T1 sigue corriendo; un atasco largo corta un enlace tras N2 x T1. Con un maestro DAMA en este "
        "puerto también el maestro hace pausa; las respuestas retrasadas de los esclavos pueden contar entonces "
        "como “sin respuesta”. Si el servidor no responde a 'y' durante 5 s, PoPT desactiva el control de flujo "
        "para esta conexión (aviso en el log). Apagado por defecto."),
    't2e_agw_outstanding': ("Max. open:", "Max. en attente :", "Max. otevřených:", "Maks. otwartych:",
                            "Máx. pendentes:", "Max. in sospeso:", "Макс. в очереди:", "Макс. у черзі:",
                            "Máx. pendientes:"),
    't2e_serial_apply_lines': ("Lijnen instellen", "Appliquer les lignes", "Nastavit linky", "Ustaw linie",
                               "Aplicar linhas", "Applica linee", "Задать линии", "Задати лінії",
                               "Aplicar líneas"),
    't2e_serial_apply_lines_tip': (
        "Standaard uit: onder Linux en Windows zet PoPT DTR, RTS en XON/XOFF niet, de standaard van de driver "
        "geldt, zoals voorheen. Aan: de vinkjes DTR, RTS en XON/XOFF worden bij het openen gezet. Onder macOS "
        "worden ze altijd gezet.",
        "Désactivé par défaut : sous Linux et Windows, PoPT ne règle pas DTR, RTS et XON/XOFF, la valeur du "
        "pilote s'applique, comme avant. Activé : les cases DTR, RTS et XON/XOFF sont appliquées à l'ouverture "
        "du port. Sous macOS, elles sont toujours appliquées.",
        "Výchozí vypnuto: v Linuxu a Windows PoPT nenastavuje DTR, RTS a XON/XOFF, platí výchozí hodnota "
        "ovladače, jako dosud. Zapnuto: zaškrtnutí DTR, RTS a XON/XOFF se nastaví při otevření portu. V macOS "
        "se nastavují vždy.",
        "Domyślnie wył.: pod Linuksem i Windows PoPT nie ustawia DTR, RTS i XON/XOFF, obowiązuje ustawienie "
        "sterownika, jak dotąd. Wł.: pola DTR, RTS i XON/XOFF są ustawiane przy otwarciu portu. Pod macOS są "
        "ustawiane zawsze.",
        "Desligado por predefinição: em Linux e Windows o PoPT não define DTR, RTS e XON/XOFF, vale a "
        "predefinição do driver, como antes. Ligado: as caixas DTR, RTS e XON/XOFF são aplicadas ao abrir a "
        "porta. Em macOS são sempre aplicadas.",
        "Spento per default: su Linux e Windows PoPT non imposta DTR, RTS e XON/XOFF, vale il default del "
        "driver, come prima. Acceso: le caselle DTR, RTS e XON/XOFF vengono applicate all'apertura della porta. "
        "Su macOS vengono sempre applicate.",
        "По умолчанию выкл: в Linux и Windows PoPT не задаёт DTR, RTS и XON/XOFF, действует настройка драйвера, "
        "как раньше. Вкл: флажки DTR, RTS и XON/XOFF применяются при открытии порта. В macOS они применяются "
        "всегда.",
        "Типово вимк: у Linux і Windows PoPT не задає DTR, RTS і XON/XOFF, діє налаштування драйвера, як "
        "раніше. Увімк: прапорці DTR, RTS і XON/XOFF застосовуються під час відкриття порту. У macOS вони "
        "застосовуються завжди.",
        "Apagado por defecto: en Linux y Windows PoPT no fija DTR, RTS ni XON/XOFF, rige el valor del driver, "
        "como antes. Encendido: las casillas DTR, RTS y XON/XOFF se aplican al abrir el puerto. En macOS se "
        "aplican siempre."),
    't2e_dev_reconnect': ("Apparaat opnieuw openen", "Rouvrir le périphérique", "Znovu otevřít zařízení",
                          "Otwórz urządzenie ponownie", "Reabrir dispositivo", "Riapri dispositivo",
                          "Переоткрыть устройство", "Перевідкрити пристрій", "Reabrir dispositivo"),
    't2e_dev_reconnect_tip': (
        "Standaard aan: breekt de verbinding met het apparaat af (TNC, soundmodem, kernel-interface), dan opent "
        "PoPT het opnieuw, met groeiende pauze. Bestaande verbindingen blijven staan. Uit: de poort blijft na "
        "een onderbreking dicht.",
        "Activé par défaut : si la liaison avec le périphérique se rompt (TNC, soundmodem, interface kernel), "
        "PoPT le rouvre, avec une pause croissante. Les liaisons existantes restent. Désactivé : le port reste "
        "fermé après une coupure.",
        "Výchozí zapnuto: přeruší-li se spojení se zařízením (TNC, soundmodem, rozhraní kernel), PoPT ho znovu "
        "otevře, s rostoucí pauzou. Stávající spojení zůstanou. Vypnuto: port po přerušení zůstane zavřený.",
        "Domyślnie wł.: gdy zerwie się połączenie z urządzeniem (TNC, soundmodem, interfejs kernel), PoPT "
        "otwiera je ponownie, z rosnącą przerwą. Istniejące połączenia pozostają. Wył.: port po zerwaniu "
        "pozostaje zamknięty.",
        "Ligado por predefinição: se a ligação ao dispositivo cair (TNC, soundmodem, interface kernel), o PoPT "
        "volta a abri-lo, com pausa crescente. As ligações existentes mantêm-se. Desligado: a porta fica fechada "
        "após uma quebra.",
        "Acceso per default: se il collegamento al dispositivo si interrompe (TNC, soundmodem, interfaccia "
        "kernel), PoPT lo riapre, con pausa crescente. I collegamenti esistenti restano. Spento: la porta resta "
        "chiusa dopo un'interruzione.",
        "По умолчанию вкл: если связь с устройством обрывается (TNC, soundmodem, интерфейс kernel), PoPT снова "
        "открывает его, с растущей паузой. Существующие соединения остаются. Выкл: порт после обрыва остаётся "
        "закрытым.",
        "Типово увімк: якщо зв’язок із пристроєм обривається (TNC, soundmodem, інтерфейс kernel), PoPT знову "
        "відкриває його, зі зростаючою паузою. Наявні з’єднання залишаються. Вимк: порт після обриву лишається "
        "закритим.",
        "Encendido por defecto: si se corta el enlace con el dispositivo (TNC, soundmodem, interfaz kernel), "
        "PoPT lo vuelve a abrir, con una pausa creciente. Los enlaces existentes se mantienen. Apagado: el "
        "puerto queda cerrado tras un corte."),
    't2e_dev_backoff': ("Langste pauze (s):", "Pause maximale (s) :", "Nejdelší pauza (s):",
                        "Najdłuższa przerwa (s):", "Pausa máxima (s):", "Pausa massima (s):",
                        "Наибольшая пауза (с):", "Найдовша пауза (с):", "Pausa máxima (s):"),
    't2e_dev_backoff_tip': (
        "De pauzes tussen de pogingen groeien 1, 2, 5, 10, 30 s. Een kleinere waarde kort ze in (5 = hoogstens "
        "5 s). Standaard 30, toegestaan 1 tot 30.",
        "Les pauses entre les essais croissent 1, 2, 5, 10, 30 s. Une valeur plus petite les raccourcit (5 = au "
        "plus 5 s). Par défaut 30, autorisé de 1 à 30.",
        "Pauzy mezi pokusy rostou 1, 2, 5, 10, 30 s. Menší hodnota je zkrátí (5 = nejvýše 5 s). Výchozí 30, "
        "povoleno 1 až 30.",
        "Przerwy między próbami rosną 1, 2, 5, 10, 30 s. Mniejsza wartość je skraca (5 = najwyżej 5 s). "
        "Domyślnie 30, dozwolone od 1 do 30.",
        "As pausas entre tentativas crescem 1, 2, 5, 10, 30 s. Um valor menor encurta-as (5 = no máximo 5 s). "
        "Predefinição 30, permitido de 1 a 30.",
        "Le pause tra i tentativi crescono 1, 2, 5, 10, 30 s. Un valore minore le accorcia (5 = al massimo 5 s). "
        "Predefinito 30, consentito da 1 a 30.",
        "Паузы между попытками растут 1, 2, 5, 10, 30 с. Меньшее значение их сокращает (5 = не более 5 с). "
        "По умолчанию 30, допустимо от 1 до 30.",
        "Паузи між спробами зростають 1, 2, 5, 10, 30 с. Менше значення їх скорочує (5 = не більше 5 с). "
        "Типово 30, допустимо від 1 до 30.",
        "Las pausas entre intentos crecen 1, 2, 5, 10, 30 s. Un valor menor las acorta (5 = como máximo 5 s). "
        "Por defecto 30, permitido de 1 a 30."),
    't2e_kiss_smack_tip': (
        "SMACK = KISS met checksum (CRC). auto (standaard): PoPT zendt met CRC zodra de TNC dat doet. on: PoPT "
        "begint meteen met CRC, alleen voor TNC's die SMACK kennen. off: nooit met CRC zenden.",
        "SMACK = KISS avec somme de contrôle (CRC). auto (par défaut) : PoPT émet avec CRC dès que le TNC le "
        "fait. on : PoPT commence aussitôt avec CRC, seulement pour les TNC qui connaissent SMACK. off : ne "
        "jamais émettre avec CRC.",
        "SMACK = KISS s kontrolním součtem (CRC). auto (výchozí): PoPT vysílá s CRC, jakmile tak vysílá TNC. "
        "on: PoPT začne s CRC hned, jen pro TNC, které umí SMACK. off: nikdy nevysílat s CRC.",
        "SMACK = KISS z sumą kontrolną (CRC). auto (domyślnie): PoPT nadaje z CRC, gdy tylko TNC tak nadaje. "
        "on: PoPT od razu zaczyna z CRC, tylko dla TNC obsługujących SMACK. off: nigdy nie nadawać z CRC.",
        "SMACK = KISS com soma de verificação (CRC). auto (predefinição): o PoPT emite com CRC logo que o TNC o "
        "faça. on: o PoPT começa logo com CRC, só para TNCs que suportam SMACK. off: nunca emitir com CRC.",
        "SMACK = KISS con checksum (CRC). auto (predefinito): PoPT trasmette con CRC non appena lo fa il TNC. "
        "on: PoPT inizia subito con CRC, solo per TNC che supportano SMACK. off: non trasmettere mai con CRC.",
        "SMACK = KISS с контрольной суммой (CRC). auto (по умолчанию): PoPT передаёт с CRC, как только так "
        "передаёт TNC. on: PoPT сразу начинает с CRC, только для TNC, знающих SMACK. off: никогда не "
        "передавать с CRC.",
        "SMACK = KISS з контрольною сумою (CRC). auto (типово): PoPT передає з CRC, щойно так передає TNC. "
        "on: PoPT одразу починає з CRC, лише для TNC, що знають SMACK. off: ніколи не передавати з CRC.",
        "SMACK = KISS con suma de comprobación (CRC). auto (por defecto): PoPT emite con CRC en cuanto el TNC "
        "lo hace. on: PoPT empieza enseguida con CRC, solo para TNC que conocen SMACK. off: nunca emitir con CRC."),
}
_TR_TNC2EMU.update(_BASE_TR)


# KOORDINATION>DIREWOLF-73 (R83, user find): TNC terminal - command list (gui/tnc_term/tf_commands.py, one key per
# command of spec Tab. 5), the dialog 'Commands ...' and the window's own hint on NO SOURCE CALLSIGN.
# Every language: (DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP); the TF names stay as they are.
_TERM_CMDS = {
    't2e_term_cmds_btn': ("Befehle …", "Commands …", "Opdrachten …", "Commandes …", "Příkazy …", "Polecenia …",
                          "Comandos …", "Comandi …", "Команды …", "Команди …", "Comandos …"),
    't2e_term_cmds_title': ("TNC-Befehle (TF 2.7)", "TNC commands (TF 2.7)", "TNC-opdrachten (TF 2.7)",
                            "Commandes TNC (TF 2.7)", "Příkazy TNC (TF 2.7)", "Polecenia TNC (TF 2.7)",
                            "Comandos TNC (TF 2.7)", "Comandi TNC (TF 2.7)", "Команды TNC (TF 2.7)",
                            "Команди TNC (TF 2.7)", "Comandos TNC (TF 2.7)"),
    't2e_term_cmds_col_cmd': ("Befehl", "Command", "Opdracht", "Commande", "Příkaz", "Polecenie", "Comando",
                              "Comando", "Команда", "Команда", "Comando"),
    't2e_term_cmds_col_range': ("Bereich", "Range", "Bereik", "Plage", "Rozsah", "Zakres", "Intervalo",
                                "Intervallo", "Диапазон", "Діапазон", "Rango"),
    't2e_term_cmds_col_effect': ("Wirkung", "Effect", "Werking", "Effet", "Účinek", "Działanie", "Efeito",
                                 "Effetto", "Действие", "Дія", "Efecto"),
    't2e_term_cmds_hint': (
        "Doppelklick: Befehl mit ESC ins Eingabefeld. Ohne Wert zeigt ein Befehl den aktuellen Wert.",
        "Double click: the command with ESC into the input line. Without a value a command shows the current value.",
        "Dubbelklik: opdracht met ESC in de invoerregel. Zonder waarde toont een opdracht de huidige waarde.",
        "Double-clic : la commande avec ESC dans la saisie. Sans valeur, une commande montre la valeur actuelle.",
        "Dvojklik: příkaz s ESC do vstupního řádku. Bez hodnoty příkaz ukáže aktuální hodnotu.",
        "Dwuklik: polecenie z ESC do wiersza wpisywania. Bez wartości polecenie pokazuje bieżącą wartość.",
        "Duplo clique: o comando com ESC na linha de entrada. Sem valor, um comando mostra o valor atual.",
        "Doppio clic: il comando con ESC nella riga di inserimento. Senza valore un comando mostra il valore attuale.",
        "Двойной щелчок: команда с ESC в строку ввода. Без значения команда показывает текущее значение.",
        "Подвійне клацання: команда з ESC у рядок введення. Без значення команда показує поточне значення.",
        "Doble clic: el comando con ESC en la línea de entrada. Sin valor un comando muestra el valor actual."),
    't2e_term_cmds_close': ("Schließen", "Close", "Sluiten", "Fermer", "Zavřít", "Zamknij", "Fechar", "Chiudi",
                            "Закрыть", "Закрити", "Cerrar"),
    't2e_term_hint_no_call': (
        "PoPT: Text auf Kanal 0 geht als UI raus. Für Befehle ESC aktivieren (Esc-Taste). Zuerst das eigene "
        "Rufzeichen: ESC I <Call> (ein Rufzeichen des Clients aus den Port-Einstellungen, eine Station mit CLI TNC).",
        "PoPT: text on channel 0 goes out as UI. For commands switch ESC on (Esc key). First your own callsign: "
        "ESC I <call> (a callsign of the client from the port settings, a station with CLI TNC).",
        "PoPT: tekst op kanaal 0 gaat als UI de lucht in. Voor opdrachten ESC aanzetten (Esc-toets). Eerst de eigen "
        "roepnaam: ESC I <call> (een roepnaam van de client uit de poortinstellingen, een station met CLI TNC).",
        "PoPT : le texte sur le canal 0 part en UI. Pour les commandes, activer ESC (touche Échap). D'abord votre "
        "indicatif : ESC I <indicatif> (un indicatif du client dans les réglages du port, une station CLI TNC).",
        "PoPT: text na kanálu 0 jde ven jako UI. Pro příkazy zapněte ESC (klávesa Esc). Nejdřív vlastní značka: "
        "ESC I <značka> (značka klienta z nastavení portu, stanice s CLI TNC).",
        "PoPT: tekst na kanale 0 wychodzi jako UI. Dla poleceń włącz ESC (klawisz Esc). Najpierw własny znak: "
        "ESC I <znak> (znak klienta z ustawień portu, stacja z CLI TNC).",
        "PoPT: texto no canal 0 sai como UI. Para comandos ative ESC (tecla Esc). Primeiro o seu indicativo: "
        "ESC I <indicativo> (um indicativo do cliente nas definições da porta, uma estação com CLI TNC).",
        "PoPT: il testo sul canale 0 esce come UI. Per i comandi attivare ESC (tasto Esc). Prima il proprio "
        "nominativo: ESC I <nominativo> (un nominativo del client dalle impostazioni della porta, stazione CLI TNC).",
        "PoPT: текст на канале 0 уходит как UI. Для команд включите ESC (клавиша Esc). Сначала свой позывной: "
        "ESC I <позывной> (позывной клиента из настроек порта, станция с CLI TNC).",
        "PoPT: текст на каналі 0 іде як UI. Для команд увімкніть ESC (клавіша Esc). Спершу власний позивний: "
        "ESC I <позивний> (позивний клієнта з налаштувань порту, станція з CLI TNC).",
        "PoPT: el texto en el canal 0 sale como UI. Para comandos active ESC (tecla Esc). Primero su indicativo: "
        "ESC I <indicativo> (un indicativo del cliente en los ajustes del puerto, una estación con CLI TNC)."),
    # DIREWOLF-74: the own calls I takes on this port, and where more are released
    't2e_term_hint_mycalls': (
        "PoPT: Eigene Rufzeichen für ESC I an diesem Port: {}",
        "PoPT: own callsigns for ESC I on this port: {}",
        "PoPT: eigen roepnamen voor ESC I op deze poort: {}",
        "PoPT : indicatifs propres pour ESC I sur ce port : {}",
        "PoPT: vlastní značky pro ESC I na tomto portu: {}",
        "PoPT: własne znaki dla ESC I na tym porcie: {}",
        "PoPT: indicativos próprios para ESC I nesta porta: {}",
        "PoPT: nominativi propri per ESC I su questa porta: {}",
        "PoPT: свои позывные для ESC I на этом порту: {}",
        "PoPT: власні позивні для ESC I на цьому порту: {}",
        "PoPT: indicativos propios para ESC I en este puerto: {}"),
    't2e_term_hint_bad_call': (
        "PoPT: ESC I nimmt an diesem Port nur: {}. Weitere Rufzeichen geben Sie in den Port-Einstellungen frei, "
        "Reiter „TNC“, Feld „Rufzeichen des Clients“ (Stationen mit CLI TNC).",
        "PoPT: ESC I takes only these on this port: {}. Release more callsigns in the port settings, tab \"TNC\", "
        "field \"Callsigns of the client\" (stations with CLI TNC).",
        "PoPT: ESC I neemt op deze poort alleen: {}. Meer roepnamen geeft u vrij in de poortinstellingen, tabblad "
        "\"TNC\", veld \"Roepnamen van de client\" (stations met CLI TNC).",
        "PoPT : ESC I n'accepte sur ce port que : {}. D'autres indicatifs se libèrent dans les réglages du port, "
        "onglet « TNC », champ « Indicatifs du client » (stations CLI TNC).",
        "PoPT: ESC I bere na tomto portu jen: {}. Další značky povolíte v nastavení portu, karta „TNC“, pole "
        "„Značky klienta“ (stanice s CLI TNC).",
        "PoPT: ESC I przyjmuje na tym porcie tylko: {}. Kolejne znaki odblokujesz w ustawieniach portu, karta "
        "„TNC“, pole „Znaki klienta“ (stacje z CLI TNC).",
        "PoPT: ESC I só aceita nesta porta: {}. Mais indicativos libertam-se nas definições da porta, separador "
        "«TNC», campo «Indicativos do cliente» (estações com CLI TNC).",
        "PoPT: ESC I accetta su questa porta solo: {}. Altri nominativi si abilitano nelle impostazioni della porta, "
        "scheda «TNC», campo «Nominativi del client» (stazioni con CLI TNC).",
        "PoPT: ESC I на этом порту принимает только: {}. Другие позывные разрешаются в настройках порта, вкладка "
        "«TNC», поле «Позывные клиента» (станции с CLI TNC).",
        "PoPT: ESC I на цьому порту приймає лише: {}. Інші позивні дозволяються в налаштуваннях порту, вкладка "
        "«TNC», поле «Позивні клієнта» (станції з CLI TNC).",
        "PoPT: ESC I en este puerto solo acepta: {}. Más indicativos se liberan en los ajustes del puerto, pestaña "
        "«TNC», campo «Indicativos del cliente» (estaciones con CLI TNC)."),
}
_SAME = ('O', 'T', 'W', 'at_T2', 'at_T3')
_TERM_CMDS.update({f't2e_cmd_{k}': (v,) * 11 for k, v in zip(_SAME, ('MAXFRAME', 'TXDELAY ×10 ms', 'Slottime ms',
                                                                      'T2 ×10 ms', 'T3 ×10 ms'))})
_TERM_CMDS.update({
    't2e_cmd_A': ("Auto-LF nach CR", "Auto LF after CR", "Auto-LF na CR", "LF auto après CR", "Auto-LF po CR",
                  "Auto-LF po CR", "LF automático após CR", "LF automatico dopo CR", "Авто-LF после CR",
                  "Авто-LF після CR", "LF automático tras CR"),
    't2e_cmd_B': ("Schleifen pro Sekunde (PoPT)", "Loops per second (PoPT)", "Lussen per seconde (PoPT)",
                  "Boucles par seconde (PoPT)", "Smyček za sekundu (PoPT)", "Pętle na sekundę (PoPT)",
                  "Ciclos por segundo (PoPT)", "Cicli al secondo (PoPT)", "Циклов в секунду (PoPT)",
                  "Циклів за секунду (PoPT)", "Ciclos por segundo (PoPT)"),
    't2e_cmd_C': ("Verbinden; Kanal 0: UI-Ziel und -Pfad", "Connect; channel 0: UI destination and path",
                  "Verbinden; kanaal 0: UI-doel en -pad", "Connecter ; canal 0 : dest. et chemin UI",
                  "Spojit; kanál 0: cíl a cesta UI", "Połącz; kanał 0: cel i ścieżka UI",
                  "Ligar; canal 0: destino e caminho UI", "Connetti; canale 0: destinaz. e percorso UI",
                  "Соединить; канал 0: адресат и путь UI", "З'єднати; канал 0: адресат і шлях UI",
                  "Conectar; canal 0: destino y ruta UI"),
    't2e_cmd_D': ("Trennen", "Disconnect", "Verbreken", "Déconnecter", "Odpojit", "Rozłącz", "Desligar",
                  "Disconnetti", "Разъединить", "Роз'єднати", "Desconectar"),
    't2e_cmd_E': ("Echo", "Echo", "Echo", "Écho", "Echo", "Echo", "Eco", "Eco", "Эхо", "Відлуння", "Eco"),
    't2e_cmd_F': ("FRACK/IRTT (T1), unter 16 = Sekunden", "FRACK/IRTT (T1), below 16 = seconds",
                  "FRACK/IRTT (T1), onder 16 = seconden", "FRACK/IRTT (T1), sous 16 = secondes",
                  "FRACK/IRTT (T1), pod 16 = sekundy", "FRACK/IRTT (T1), poniżej 16 = sekundy",
                  "FRACK/IRTT (T1), abaixo de 16 = segundos", "FRACK/IRTT (T1), sotto 16 = secondi",
                  "FRACK/IRTT (T1), меньше 16 = секунды", "FRACK/IRTT (T1), менше 16 = секунди",
                  "FRACK/IRTT (T1), menos de 16 = segundos"),
    't2e_cmd_G': ("Nur im Hostmode", "Host mode only", "Alleen in hostmode", "Mode hôte seulement",
                  "Jen v režimu host", "Tylko w trybie host", "Só em modo host", "Solo in modo host",
                  "Только в режиме host", "Лише в режимі host", "Solo en modo host"),
    't2e_cmd_H': ("Gibt es nicht (wie TF 2.7)", "Not there (as in TF 2.7)", "Bestaat niet (zoals TF 2.7)",
                  "N'existe pas (comme TF 2.7)", "Neexistuje (jako TF 2.7)", "Nie istnieje (jak TF 2.7)",
                  "Não existe (como TF 2.7)", "Non esiste (come TF 2.7)", "Нет (как в TF 2.7)",
                  "Немає (як у TF 2.7)", "No existe (como TF 2.7)"),
    't2e_cmd_I': ("Eigenes Rufzeichen (MYCALL)", "Own callsign (MYCALL)", "Eigen roepnaam (MYCALL)",
                  "Indicatif propre (MYCALL)", "Vlastní značka (MYCALL)", "Własny znak (MYCALL)",
                  "Indicativo próprio (MYCALL)", "Nominativo proprio (MYCALL)", "Свой позывной (MYCALL)",
                  "Власний позивний (MYCALL)", "Indicativo propio (MYCALL)"),
    't2e_cmd_JHOST': ("Hostmode (nicht in diesem Fenster)", "Host mode (not in this window)",
                      "Hostmode (niet in dit venster)", "Mode hôte (pas dans cette fenêtre)",
                      "Režim host (ne v tomto okně)", "Tryb host (nie w tym oknie)", "Modo host (não nesta janela)",
                      "Modo host (non in questa finestra)", "Режим host (не в этом окне)",
                      "Режим host (не в цьому вікні)", "Modo host (no en esta ventana)"),
    't2e_cmd_K': ("Zeitstempel", "Time stamp", "Tijdstempel", "Horodatage", "Časové razítko", "Znacznik czasu",
                  "Carimbo de hora", "Marca temporale", "Отметка времени", "Позначка часу", "Marca de tiempo"),
    't2e_cmd_L': ("Linkstatus", "Link status", "Linkstatus", "État des liaisons", "Stav spojení", "Stan połączeń",
                  "Estado das ligações", "Stato dei collegamenti", "Состояние связей", "Стан з'єднань",
                  "Estado de los enlaces"),
    't2e_cmd_M': ("Monitor: Auswahl und Calls", "Monitor: selection and calls", "Monitor: keuze en roepnamen",
                  "Moniteur : sélection et indicatifs", "Monitor: výběr a značky", "Monitor: wybór i znaki",
                  "Monitor: seleção e indicativos", "Monitor: scelta e nominativi", "Монитор: выбор и позывные",
                  "Монітор: вибір і позивні", "Monitor: selección e indicativos"),
    't2e_cmd_N': ("Wiederholungen N2 (0 = unendlich)", "Retries N2 (0 = endless)", "Herhalingen N2 (0 = eindeloos)",
                  "Répétitions N2 (0 = sans fin)", "Opakování N2 (0 = bez konce)", "Powtórzenia N2 (0 = bez końca)",
                  "Repetições N2 (0 = sem fim)", "Ripetizioni N2 (0 = infinite)", "Повторы N2 (0 = бесконечно)",
                  "Повтори N2 (0 = безкінечно)", "Reintentos N2 (0 = sin fin)"),
    't2e_cmd_P': ("Persistenz", "Persistence", "Persistentie", "Persistance", "Perzistence", "Persystencja",
                  "Persistência", "Persistenza", "Персистентность", "Персистентність", "Persistencia"),
    't2e_cmd_QRES': ("Kaltstart", "Cold start", "Koude start", "Démarrage à froid", "Studený start", "Zimny start",
                     "Arranque a frio", "Avvio a freddo", "Холодный старт", "Холодний старт", "Arranque en frío"),
    't2e_cmd_R': ("Digipeat (nur gespeichert)", "Digipeat (stored only)", "Digipeat (alleen opgeslagen)",
                  "Digipeat (enregistré seulement)", "Digipeat (jen uloženo)", "Digipeat (tylko zapisany)",
                  "Digipeat (só guardado)", "Digipeat (solo memorizzato)", "Digipeat (только хранится)",
                  "Digipeat (лише зберігається)", "Digipeat (solo guardado)"),
    't2e_cmd_S': ("Kanal wählen", "Choose channel", "Kanaal kiezen", "Choisir le canal", "Zvolit kanál",
                  "Wybierz kanał", "Escolher canal", "Scegli canale", "Выбрать канал", "Вибрати канал",
                  "Elegir canal"),
    't2e_cmd_U': ("Connect-Text (höchstens 72 Zeichen)", "Connect text (at most 72 characters)",
                  "Connect-tekst (hoogstens 72 tekens)", "Texte de connexion (72 caractères max.)",
                  "Text po spojení (nejvýše 72 znaků)", "Tekst połączenia (najwyżej 72 znaki)",
                  "Texto de ligação (até 72 caracteres)", "Testo di connessione (max 72 caratteri)",
                  "Текст соединения (до 72 знаков)", "Текст з'єднання (до 72 знаків)",
                  "Texto de conexión (máx. 72 caracteres)"),
    't2e_cmd_V': ("Version", "Version", "Versie", "Version", "Verze", "Wersja", "Versão", "Versione", "Версия",
                  "Версія", "Versión"),
    't2e_cmd_X': ("Senden des Emulators (0 = gesperrt)", "Emulator transmits (0 = blocked)",
                  "Zenden van de emulator (0 = geblokkeerd)", "Émission de l'émulateur (0 = bloquée)",
                  "Vysílání emulátoru (0 = blokováno)", "Nadawanie emulatora (0 = zablokowane)",
                  "Emissão do emulador (0 = bloqueada)", "Trasmissione dell'emulatore (0 = bloccata)",
                  "Передача эмулятора (0 = заблокирована)", "Передача емулятора (0 = заблоковано)",
                  "Emisión del emulador (0 = bloqueada)"),
    't2e_cmd_Y': ("Höchstzahl ankommender Verbindungen", "Max. incoming connections", "Max. inkomende verbindingen",
                  "Connexions entrantes max.", "Max. příchozích spojení", "Maks. połączeń przychodzących",
                  "Máx. de ligações recebidas", "Max. connessioni in arrivo", "Макс. входящих соединений",
                  "Макс. вхідних з'єднань", "Máx. conexiones entrantes"),
    't2e_cmd_Z': ("Flusskontrolle XON/XOFF", "Flow control XON/XOFF", "Stroomregeling XON/XOFF",
                  "Contrôle de flux XON/XOFF", "Řízení toku XON/XOFF", "Kontrola przepływu XON/XOFF",
                  "Controlo de fluxo XON/XOFF", "Controllo di flusso XON/XOFF", "Управление потоком XON/XOFF",
                  "Керування потоком XON/XOFF", "Control de flujo XON/XOFF"),
    't2e_cmd_at_B': ("Freie Puffer (32 Byte)", "Free buffers (32 bytes)", "Vrije buffers (32 bytes)",
                     "Tampons libres (32 octets)", "Volné buffery (32 bajtů)", "Wolne bufory (32 bajty)",
                     "Buffers livres (32 bytes)", "Buffer liberi (32 byte)", "Свободные буферы (32 байта)",
                     "Вільні буфери (32 байти)", "Búferes libres (32 bytes)"),
    't2e_cmd_at_D': ("Vollduplex", "Full duplex", "Volledig duplex", "Duplex intégral", "Plný duplex",
                     "Pełny dupleks", "Duplex total", "Full duplex", "Полный дуплекс", "Повний дуплекс", "Dúplex completo"),
    't2e_cmd_at_F': ("Flags in Pausen", "Flags in pauses", "Flags in pauzes", "Fanions dans les pauses",
                     "Příznaky v pauzách", "Flagi w przerwach", "Flags nas pausas", "Flag nelle pause",
                     "Флаги в паузах", "Прапорці в паузах", "Banderas en pausas"),
    't2e_cmd_at_I': ("IPOLL-Länge (nur gespeichert)", "IPOLL length (stored only)", "IPOLL-lengte (alleen opgeslagen)",
                     "Longueur IPOLL (enregistrée seulement)", "Délka IPOLL (jen uloženo)",
                     "Długość IPOLL (tylko zapisana)", "Comprimento IPOLL (só guardado)",
                     "Lunghezza IPOLL (solo memorizzata)", "Длина IPOLL (только хранится)",
                     "Довжина IPOLL (лише зберігається)", "Longitud IPOLL (solo guardada)"),
    't2e_cmd_at_K': ("KISS ein (nicht in diesem Fenster)", "KISS on (not in this window)",
                     "KISS aan (niet in dit venster)", "KISS activé (pas dans cette fenêtre)",
                     "KISS zapnout (ne v tomto okně)", "KISS włącz (nie w tym oknie)", "KISS ligado (não nesta janela)",
                     "KISS attivo (non in questa finestra)", "Включить KISS (не в этом окне)",
                     "Увімкнути KISS (не в цьому вікні)", "KISS activado (no en esta ventana)"),
    't2e_cmd_at_S': ("Linkzustand des Kanals", "Link state of the channel", "Linkstatus van het kanaal",
                     "État de liaison du canal", "Stav spojení kanálu", "Stan łącza kanału",
                     "Estado da ligação do canal", "Stato del collegamento del canale", "Состояние связи канала",
                     "Стан зв'язку каналу", "Estado del enlace del canal"),
    't2e_cmd_at_U': ("UIPOLL (nur gespeichert)", "UIPOLL (stored only)", "UIPOLL (alleen opgeslagen)",
                     "UIPOLL (enregistré seulement)", "UIPOLL (jen uloženo)", "UIPOLL (tylko zapisany)",
                     "UIPOLL (só guardado)", "UIPOLL (solo memorizzato)", "UIPOLL (только хранится)",
                     "UIPOLL (лише зберігається)", "UIPOLL (solo guardado)"),
    't2e_cmd_at_V': ("Rufzeichenprüfung bei C und I", "Callsign check for C and I", "Roepnaamcontrole bij C en I",
                     "Vérif. d'indicatif pour C et I", "Kontrola značky u C a I", "Sprawdzanie znaku przy C i I",
                     "Verificação de indicativo em C e I", "Verifica nominativo per C e I",
                     "Проверка позывного для C и I", "Перевірка позивного для C і I",
                     "Comprobación de indicativo en C e I"),
})
for _key, _texts in _TERM_CMDS.items():
    _DE_EN[_key] = _texts[:2]
    _TR_TNC2EMU[_key] = _texts[2:]


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_TNC2EMU.get(key, (en,) * 9))
    return table


STR_TABLE_TNC2EMU = _build()
