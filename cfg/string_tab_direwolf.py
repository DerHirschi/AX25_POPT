"""
Direwolf-Port GUI texts (DEV-Direwolf S4), merged into cfg/string_tab.STR_TABLE.

Prefix: dw_. Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; the other nine languages in _TR_DIREWOLF were translated by an
AI agent and keep placeholders ({}) and technical terms (Dire Wolf, KISS, TCP, GPIO, PTT, PID).
A key missing in _TR_DIREWOLF falls back to the English text.
"""

_DE_EN = {
    # P182: frame GPIO status (gui/guiMain/gpio_status_view.py)
    'dw_gs_title': ('GPIO-Status', 'GPIO status'),
    'dw_gs_all': ('Alle Dire-Wolf-Ports', 'All Dire Wolf ports'),
    'dw_gs_port': ('Port {}', 'Port {}'),
    'dw_gs_none': (
        'Kein Port mit Dire Wolf oder eigenem GPIO-Eingang',
        'No port with Dire Wolf or a GPIO input of its own'),
    'dw_gs_col_signal': ('Signal', 'Signal'),
    'dw_gs_col_pin': ('Pin', 'Pin'),
    'dw_gs_col_state': ('Zustand', 'State'),
    'dw_gs_col_since': ('Seit', 'Since'),
    'dw_gs_col_changes': ('Wechsel', 'Changes'),
    'dw_gs_sig_ptt': ('PTT (Dire Wolf)', 'PTT (Dire Wolf)'),
    'dw_gs_sig_dcd_led': ('DCD-LED (Dire Wolf)', 'DCD LED (Dire Wolf)'),
    'dw_gs_sig_txinh': ('TXINH (Dire Wolf)', 'TXINH (Dire Wolf)'),
    'dw_gs_sig_popt_dcd': ('DCD-Eingang (PoPT)', 'DCD input (PoPT)'),
    'dw_gs_sig_popt_ptt': ('PTT-Eingang (PoPT)', 'PTT input (PoPT)'),
    'dw_gs_on': ('an', 'on'),
    'dw_gs_off': ('aus', 'off'),
    'dw_gs_unknown': ('unbekannt', 'unknown'),
    'dw_gs_no_gpio': ('kein GPIO', 'no GPIO'),
    'dw_gs_stale': ('veraltet – keine Antwort', 'stale - no answer'),
    'dw_gs_hint_mismatch': (
        'Dire Wolf und der Pin widersprechen sich: falscher Pin oder falsche Polarität?',
        'Dire Wolf and the pin disagree: wrong pin or polarity?'),
    'dw_gs_hint_fallback': (
        'Eingang nicht in Betrieb (abgelehnt oder aufgegeben), siehe Einrichtungsprüfung',
        'Input not in use (refused or given up), see the setup check'),
    'dw_gs_hint_no_lines': (
        'Noch keine PTT/DCD-Zeilen von Dire Wolf (TX-Bestätigung aus?)',
        'No PTT/DCD lines from Dire Wolf yet (TX confirmation off?)'),
    'dw_gs_hint_not_running': ('Dire Wolf läuft nicht', 'Dire Wolf is not running'),
    'dw_gs_no_levels': (
        'Pinpegel sind auf diesem Rechner nicht lesbar (kein pinctrl)',
        'Pin levels cannot be read on this computer (no pinctrl)'),
    'dw_gs_open': ('Details …', 'Details …'),
    'dw_rxq_level': ('Empfangspegel', 'Receive level'),
    'dw_rxq_fx25': ('Anteil FX.25', 'FX.25 share'),
    # PRIO 162: tooltip of the MH column 'Signal' / station view
    'dw_rxq_dec': ('Decoder-Anteil', 'Decoder share'),
    'dw_rxq_7d': ('Median 7 Tage', '7-day median'),
    'dw_rxq_last': ('Zuletzt gehört', 'Last heard'),
    'dw_rxq_hint_fx25': ('{} sendet FX.25, eigenes FX.25-Senden ist aus',
                         '{} sends FX.25, own FX.25 transmit is off'),
    'dw_rxq_btn_setting': ('Einstellung öffnen', 'Open setting'),
    # P99 B: GPIO DCD input vs automation GPIO (setup check hint, pin setup warning)
    'sec_hint_gpio_dcd': ('Port {port}: DCD-Eingang GPIO {pin} nicht genutzt ({why}); der Port nimmt DCD aus den '
                          'Dire-Wolf-Zeilen.',
                          'Port {port}: GPIO DCD input {pin} not used ({why}); the port takes DCD from the '
                          'Dire Wolf lines.'),
    'gpio_pinwarn_dcd': ('DCD-Eingang von {port}', 'DCD input of {port}'),
    'gpio_pinwarn_dcd_refused': ('Den Pin nimmt PoPT nicht. Erst in den Einstellungen des Ports eine andere DCD-Quelle '
                                 'oder einen anderen Pin wählen.',
                                 'PoPT does not take this pin. First choose another DCD source or another pin in '
                                 'the settings of the port.'),
    'dw_grp_prog': ('Programm (Dire Wolf)', 'Program (Dire Wolf)'),
    'dw_grp_status': ('Zustand und Log', 'Status and log'),
    'dw_name': ('Instanz', 'Instance'),
    'dw_exe': ('Programm', 'Program'),
    'dw_conf': ('direwolf.conf', 'direwolf.conf'),
    'dw_extra_args': ('Zusatz-Argumente', 'Extra arguments'),
    'dw_autostart': ('Mit PoPT starten', 'Start with PoPT'),
    'dw_restart': ('Nach Absturz neu starten', 'Restart after a crash'),
    'dw_ready_timeout': ('Warten auf KISS-Port (s)', 'Wait for KISS port (s)'),
    'dw_restart_backoff': ('Wartezeiten vor Neustart (s)', 'Waits before restart (s)'),
    'dw_restart_max': ('Höchstens Neustarts', 'At most restarts'),
    'dw_restart_window': ('… innerhalb (s)', '… within (s)'),
    'dw_stop_timeout': ('Frist beim Beenden (s)', 'Stop deadline (s)'),
    'dw_browse': ('…', '…'),
    'dw_btn_start': ('Starten', 'Start'),
    'dw_btn_stop': ('Stoppen', 'Stop'),
    'dw_btn_restart': ('Neu starten', 'Restart'),
    'dw_log': ('Ausgabe von Dire Wolf', 'Output of Dire Wolf'),
    'dw_hint_save': ('Programm-Einstellungen gelten nach „Speichern“; der Port und Dire Wolf starten dann neu.',
                     'Program settings apply after "Save"; the port and Dire Wolf restart then.'),
    'dw_hint_manual': ('Ohne „Mit PoPT starten“ bleibt der Port zu, bis Dire Wolf hier gestartet wird.',
                       'Without "Start with PoPT" the port stays closed until Dire Wolf is started here.'),
    'dw_hint_local': ('Pfade gibt es nur hier lokal, nie über Fernzugriff. PoPT ändert die direwolf.conf nicht.',
                      'Paths are only set here locally, never remotely. PoPT does not change the direwolf.conf.'),
    'dw_hint_no_conf': ('Keine direwolf.conf gewählt.', 'No direwolf.conf chosen.'),
    'dw_hint_conf_wait': ('direwolf.conf wird geprüft …', 'Checking the direwolf.conf …'),
    'dw_hint_conf_unchecked': ('Ohne Verbindung zum Kern: direwolf.conf nicht geprüft.',
                               'No connection to the core: direwolf.conf not checked.'),
    'dw_hint_files_unchecked': ('Ohne Kern: Programm und Dateien ungeprüft.',
                                'No core: program and files not checked.'),
    'dw_hint_kissport': ('KISS-Port laut direwolf.conf: {}', 'KISS port in direwolf.conf: {}'),
    'dw_hint_channels': ('direwolf.conf hat die Funkkanäle {}: je Kanal ein eigener Port mit diesem KISS-Port und '
                         'seinem KISS-Kanal (KISS-Einstellungen des Ports).',
                         'direwolf.conf has the radio channels {}: one port per channel, with this KISS port and '
                         'its KISS channel (KISS settings of the port).'),
    'dw_hint_gpio': ('PTT über GPIO-Pin {} – nicht zugleich im GPIO-Werkzeug von PoPT verwenden.',
                     'PTT on GPIO pin {} – do not use it in the PoPT GPIO tool at the same time.'),
    'dw_err_text': ('{}', '{}'),
    'dw_err_args': ('Anführungszeichen nicht geschlossen', 'Quote not closed'),
    'dw_st_not_loaded': ('Noch nicht geladen – erst speichern.', 'Not loaded yet – save first.'),
    'dw_st_stopped': ('Gestoppt.', 'Stopped.'),
    'dw_st_starting': ('Startet, wartet auf den KISS-Port …', 'Starting, waiting for the KISS port …'),
    'dw_st_running': ('Läuft.', 'Running.'),
    'dw_st_stopping': ('Wird beendet …', 'Stopping …'),
    'dw_st_exited': ('Hat sich normal beendet.', 'Ended normally.'),
    'dw_st_crashed': ('Abgestürzt.', 'Crashed.'),
    'dw_st_crashed_wait': ('Abgestürzt – Neustart in {} s.', 'Crashed – restart in {} s.'),
    'dw_st_given_up': ('Zu viele Abstürze – aufgegeben. Bitte Log prüfen und von Hand starten.',
                       'Too many crashes – given up. Check the log and start by hand.'),
    'dw_st_foreign': ('Ein anderes Programm belegt den KISS-Port – PoPT nutzt es, startet und beendet es aber nicht.',
                      'Another program holds the KISS port – PoPT uses it but does not start or end it.'),
    'dw_st_failed': ('Start nicht möglich.', 'Start not possible.'),
    'dw_pid': ('PID', 'PID'),
    'dw_uptime': ('Laufzeit', 'Uptime'),
    'dw_restarts': ('Neustarts', 'Restarts'),
    'dw_last_rc': ('Letzter Exit-Code', 'Last exit code'),
    'dw_last_error': ('Fehler', 'Error'),
    'dw_note': ('Hinweis', 'Note'),
    'dw_import_review': ('Importierte externe Programme starten nicht automatisch, bitte prüfen und von Hand starten: {}',
                         'Imported external programs do not start by themselves, please check and start by hand: {}'),
    'dw_btn_end_leftover': ('Alte Instanz beenden', 'End old instance'),
    'dw_ask_end_leftover': ('Dire Wolf vom früheren PoPT-Lauf (PID {}) beenden?\n\n'
                            'Der Port bleibt danach zu, bis Dire Wolf hier gestartet wird.',
                            'End Dire Wolf from the earlier PoPT run (PID {})?\n\n'
                            'The port stays closed until Dire Wolf is started here.'),
    'dw_conf_mode': ('Konfiguration', 'Configuration'),
    'dw_mode_own': ('Eigene direwolf.conf', 'Own direwolf.conf'),
    'dw_mode_popt': ('Von PoPT erzeugen', 'Generated by PoPT'),
    'dw_grp_gen': ('Erzeugte direwolf.conf', 'Generated direwolf.conf'),
    'dw_g_adevice': ('RX-Audiogerät', 'RX audio device'),
    # R77: transmit device of its own; empty = the receive device
    'dw_g_adevice_out': ('TX-Audiogerät', 'TX audio device'),
    'dw_g_adevice_out_tip': ('Leer = dasselbe Gerät wie RX (eine ADEVICE-Angabe). Sonst schreibt PoPT '
                             '„ADEVICE RX TX“: erst das Aufnahme-, dann das Wiedergabegerät.',
                             'Empty = the same device as RX (one ADEVICE value). Otherwise PoPT writes '
                             '"ADEVICE RX TX": first the capture, then the playback device.'),
    'dw_g_dcd_invert': ('DCD invertiert', 'DCD inverted'),
    'dw_hint_gpio_clash': ('GPIO {} steuert schon Dire-Wolf-Instanz {} – zwei Instanzen auf einem Pin stören '
                           'sich am Sender. Bitte einen anderen Pin wählen.',
                           'GPIO {} is already driven by Dire Wolf instance {} - two instances on one pin get in '
                           'each other\'s way at the transmitter. Please choose another pin.'),
    'dw_hint_adevice_old': ('Gespeichertes Audiogerät „{}“ passt nicht zur neuen Prüfung (je Gerät nur Buchstaben, '
                            'Ziffern und : , . _ - =). Es bleibt, bis ein anderes gewählt wird.',
                            'Stored audio device "{}" does not pass the new check (per device only letters, '
                            'digits and : , . _ - =). It stays until another one is chosen.'),
    'dw_g_scan': ('Geräte suchen', 'Find devices'),
    'dw_g_arate': ('Abtastrate', 'Sample rate'),
    'dw_g_modem': ('Modem (Baud)', 'Modem (baud)'),
    'dw_g_ptt_type': ('PTT', 'PTT'),
    'dw_ptt_none': ('keine (VOX)', 'none (VOX)'),
    'dw_ptt_serial': ('serielle Leitung', 'serial line'),
    'dw_ptt_gpio': ('GPIO', 'GPIO'),
    'dw_ptt_cm108': ('CM108', 'CM108'),
    'dw_g_ptt_device': ('PTT-Gerät', 'PTT device'),
    'dw_g_ptt_line': ('Leitung', 'Line'),
    'dw_g_ptt_gpio': ('PTT-GPIO', 'PTT GPIO'),
    'dw_g_ptt_invert': ('PTT invertiert', 'PTT inverted'),
    'dw_g_dcd_gpio': ('DCD-GPIO (-1 = aus)', 'DCD GPIO (-1 = off)'),
    # R71 gap audit: tooltip of Dire Wolf's own DCD output (not the port's DCD input "channel busy")
    'dw_g_dcd_gpio_tip': ('Dire Wolfs eigener DCD-Ausgang: PoPT schreibt „DCD GPIO n“ in die direwolf.conf, und Dire '
                          'Wolf setzt den Pin, solange es auf dem Kanal ein Signal erkennt. PoPT liest ihn nicht. '
                          '-1 = aus (ab Werk). Nur unter Linux, nie derselbe Pin wie PTT. Die GPIO-Automation und '
                          'der DCD-Eingang eines Ports nehmen diesen Pin nicht. Nicht verwechseln mit „Quelle „Kanal '
                          'belegt““ auf dem Reiter AX.25. Hilfe: HELP DIREWOLF.',
                          'Dire Wolf\'s own DCD output: PoPT writes "DCD GPIO n" into the direwolf.conf, and Dire '
                          'Wolf sets the pin while it detects a signal on the channel. PoPT does not read it. '
                          '-1 = off (factory). Linux only, never the same pin as PTT. The GPIO automation and the '
                          'DCD input of a port do not take this pin. Not to be confused with "Source channel busy" '
                          'on the tab AX.25. Help: HELP DIREWOLF.'),
    'dw_g_txdelay': ('TXDELAY (x10 ms)', 'TXDELAY (x10 ms)'),
    'dw_g_txtail': ('TXTAIL (x10 ms)', 'TXTAIL (x10 ms)'),
    'dw_g_slottime': ('SLOTTIME (x10 ms)', 'SLOTTIME (x10 ms)'),
    'dw_g_persist': ('PERSIST (0-255)', 'PERSIST (0-255)'),
    'dw_g_dwait': ('DWAIT (x10 ms)', 'DWAIT (x10 ms)'),
    'dw_g_fulldup': ('Vollduplex', 'Full duplex'),
    'dw_g_fx25tx': ('FX.25 senden (0 = aus)', 'Send FX.25 (0 = off)'),
    'dw_g_il2ptx': ('IL2P senden (-1 = aus)', 'Send IL2P (-1 = off)'),
    'dw_g_mycall': ('Rufzeichen (vom Port)', 'Callsign (from the port)'),
    'dw_kiss_port': ('TCP-Port (KISSPORT)', 'TCP port (KISSPORT)'),
    'dw_g_preview': ('Vorschau', 'Preview'),
    'dw_hint_gen': ('PoPT schreibt die Datei nach data/ext_process/<Instanz>/direwolf.conf. MYCALL ist das erste '
                    'Rufzeichen des Ports, KISSPORT der TCP-Port oben. Eine Datei, die nicht von PoPT stammt, '
                    'wird nie überschrieben.',
                    'PoPT writes the file to data/ext_process/<instance>/direwolf.conf. MYCALL is the first '
                    'callsign of the port, KISSPORT the TCP port above. A file not made by PoPT is never '
                    'overwritten.'),
    'dw_hint_gen_nocall': ('Für diesen Port ist noch kein Rufzeichen (Station) gewählt – nötig für MYCALL.',
                           'No callsign (station) chosen for this port yet - needed for MYCALL.'),
    'dw_hint_ptt_vox': ('PTT: keine – Dire Wolf tastet den Sender nicht selbst (VOX am Funkgerät oder Interface).',
                        'PTT: none - Dire Wolf does not key the transmitter itself (VOX at the radio or interface).'),
    'dw_audio_not_found': ('arecord nicht gefunden – Audiogerät bitte von Hand eintragen (z. B. plughw:1,0).',
                           'arecord not found - please enter the audio device by hand (e.g. plughw:1,0).'),
    'dw_audio_failed': ('Audiogeräte konnten nicht gelesen werden – bitte von Hand eintragen.',
                        'Audio devices could not be read - please enter it by hand.'),
    'dw_audio_none': ('Keine Aufnahmegeräte gefunden.', 'No capture devices found.'),
    'dw_audio_found': ('{} Aufnahmegerät(e) gefunden.', '{} capture device(s) found.'),
    'dw_audio_found_out': ('{} Wiedergabegerät(e) gefunden.', '{} playback device(s) found.'),
    'dw_preview_errors': ('Noch nicht erzeugbar: {}', 'Cannot be generated yet: {}'),
    'dw_g_from_kiss': ('TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – aus den '
                       'KISS-Einstellungen des Ports (PoPT sendet sie beim Verbinden auch an Dire Wolf).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} - from the KISS '
                       'settings of the port (PoPT also sends them to Dire Wolf on connect).'),
    # Direwolf monitor in the main window (R40, gui/guiMain/dw_monitor_*.py)
    'dwmon_title': ('Dire Wolf', 'Dire Wolf'),
    'dwmon_none': ('Kein Direwolf-Port', 'No Dire Wolf port'),
    'dwmon_pause': ('Anzeige anhalten', 'Pause the display'),
    'dwmon_resume': ('Anzeige fortsetzen', 'Resume the display'),
    'dwmon_clear': ('Anzeige leeren', 'Clear the display'),
    'dwmon_copy': ('Kopieren', 'Copy'),
    'dwmon_select_all': ('Alles auswählen', 'Select all'),
    'dwmon_more': ('Mehr', 'More'),
    'dwmon_jump': ('Zur letzten Warnung oder zum letzten Fehler', 'To the last warning or error'),
    'dwmon_skipped': ('… {} Zeilen übersprungen', '… {} lines skipped'),
    'dwmon_unknown': ('Instanz nicht gefunden', 'Instance not found'),
    'dwmon_foreign': ('Instanz läuft außerhalb von PoPT – keine Ausgabe', 'Instance runs outside PoPT – no output'),
    'dwmon_start': ('Start {} · {}', 'Start {} · {}'),
    'dwmon_restart_in': ('Neustart in {} s', 'Restart in {} s'),
    'dwmon_st_stopped': ('gestoppt', 'stopped'),
    'dwmon_st_starting': ('startet', 'starting'),
    'dwmon_st_running': ('läuft', 'running'),
    'dwmon_st_stopping': ('wird beendet', 'stopping'),
    'dwmon_st_exited': ('beendet', 'ended'),
    'dwmon_st_crashed': ('abgestürzt', 'crashed'),
    'dwmon_st_given_up': ('aufgegeben', 'given up'),
    'dwmon_st_foreign': ('fremd', 'foreign'),
    'dwmon_st_failed': ('Start fehlgeschlagen', 'start failed'),
    # R42 B-0141 (DEV-GUI-2): TX confirmation, doc/protokolle/TX_BESTAETIGUNG.md §6
    'dw_txc': ('TX-Bestätigung', 'TX confirmation'),
    'dw_txc_off': ('Aus', 'Off'),
    'dw_txc_ptt': ('PTT-Ende von Dire Wolf', 'PTT end from Dire Wolf'),
    'dw_txc_queue_calc': ('Warteschlange + Rechnung', 'Queue + calculation'),
    'dw_txc_switch': ('Dire Wolf meldet PTT (-d o)', 'Dire Wolf reports PTT (-d o)'),
    'dw_txc_tip': ('Ab wann laufen T1 und die gemessene Antwortzeit?\n'
                   'Aus: ab dem Einreihen in den Sendepuffer (wie bisher).\n'
                   'PTT-Ende von Dire Wolf: ab dem Ende der Aussendung, wie Dire Wolf es meldet. Liegt ein Frame '
                   'noch beim TNC (z. B. weil eine andere Station sendet), wartet T1.\n'
                   'Dafür muss Dire Wolf PTT melden (Häkchen oder -d o in den Zusatz-Argumenten). Das schreibt '
                   'nur Log-Zeilen, Dire Wolf sendet nichts zusätzlich. Nur bei Halbduplex; fehlt eine Meldung, '
                   'arbeitet der Port wie mit „Aus“.',
                   'When do T1 and the measured answer time start?\n'
                   'Off: when the frame is queued for sending (as before).\n'
                   'PTT end from Dire Wolf: at the end of the transmission, as Dire Wolf reports it. While a frame '
                   'is still in the TNC (e.g. because another station is sending), T1 waits.\n'
                   'For this Dire Wolf must report PTT (tick, or -d o in the extra arguments). That only writes log '
                   'lines, Dire Wolf sends nothing more. Half duplex only; without a report the port works as with '
                   '"Off".'),
    'dw_txc_hint_nolines': ('„PTT-Ende von Dire Wolf“ wirkt erst, wenn Dire Wolf PTT meldet: Häkchen '
                            '„Dire Wolf meldet PTT (-d o)“ setzen.',
                            '"PTT end from Dire Wolf" only works when Dire Wolf reports PTT: tick '
                            '"Dire Wolf reports PTT (-d o)".'),
    'dw_txc_hint_duplex': ('Der Port läuft in KISS-Vollduplex: Dort gibt es keine TX-Bestätigung, er arbeitet wie '
                           'mit „Aus“.',
                           'The port runs KISS full duplex: there is no TX confirmation there, it works as with '
                           '"Off".'),
    # P99 (2) timing proposal (frame on the AX.25 tab of a Dire Wolf port, core/ext_process/timing_advice.py)
    'dw_adv_grp': ('Timing-Vorschlag', 'Timing proposal'),
    'dw_adv_btn': ('übernehmen', 'apply'),
    'dw_adv_info': ('PoPT misst an den eigenen Sendungen dieses Ports (TX-Bestätigung, Dire Wolf mit -d o) und an '
                    'den DCD-Zeilen. Ein Vorschlag kommt erst ab genug Proben. „übernehmen“ trägt den Wert nur ins '
                    'Formular ein; gespeichert wird mit „Speichern“. TXDELAY wird nie kürzer vorgeschlagen.',
                    'PoPT measures the own transmissions of this port (TX confirmation, Dire Wolf with -d o) and '
                    'the DCD lines. A proposal only comes with enough samples. "apply" only puts the value into '
                    'the form; "Save" stores it. TXDELAY is never proposed shorter.'),
    'dw_adv_none': ('Nichts vorzuschlagen ({} von {} Werten mit genug Daten).',
                    'Nothing to propose ({} of {} values with enough data).'),
    'dw_adv_no_txc': ('Keine Messung: Die TX-Bestätigung des Ports läuft nicht (Dire Wolf mit -d o, '
                      '„PTT-Ende von Dire Wolf“).',
                      'No measurement: the TX confirmation of the port does not run (Dire Wolf with -d o, '
                      '"PTT end from Dire Wolf").'),
    'dw_adv_basis': ('n = {}, Median {}, p95 {}', 'n = {}, median {}, p95 {}'),
    'dw_adv_other_win': ('(KISS-Einstellungen)', '(KISS settings)'),
    'dw_adv_auto_on': ('(Automatik an)', '(automatic on)'),
    'dw_adv_k_txd': ('TXD (RTT)', 'TXD (RTT)'),
    'dw_adv_k_kiss_txd': ('TXDELAY (KISS)', 'TXDELAY (KISS)'),
    'dw_adv_k_persist': ('Persistence', 'Persistence'),
    'dw_adv_k_slottime': ('Slottime', 'Slottime'),
    'dw_adv_k_t1_min': ('T1 mindestens', 'T1 at least'),
    'dw_adv_k_t2': ('T2', 'T2'),
    'dw_adv_k_maxframe': ('Maxframe', 'Maxframe'),
    'dw_adv_why_txd': ('Dire Wolf tastet im Median so lange vor und nach den Frames.',
                       'Dire Wolf keys this long before and after the frames (median).'),
    'dw_adv_why_kiss_txd_long': ('Dire Wolf tastet länger, als TXDELAY und TXTAIL sagen (eigene conf?).',
                                 'Dire Wolf keys longer than TXDELAY and TXTAIL say (own conf?).'),
    'dw_adv_why_persist': ('Aus der Zahl der in 10 min gehörten Stationen: p ≈ 255/(n+1).',
                           'From the number of stations heard in 10 min: p ≈ 255/(n+1).'),
    'dw_adv_why_hidden': ('Viele Träger ohne dekodierten Rahmen: versteckte Stationen? Persistence und Slottime '
                          'vorsichtiger wählen.',
                          'Many carriers without a decoded frame: hidden stations? Choose persistence and '
                          'slottime more carefully.'),
    'dw_adv_why_t1': ('p95 der Antwortzeit ab Sendeende × 1,5.', 'p95 of the answer time from end of sending × 1.5.'),
    'dw_adv_why_t2_busy': ('Über 10 % unserer RR fielen in einen fremden Träger: T2 länger wählen.',
                           'Over 10 % of our RR fell into a foreign carrier: choose a longer T2.'),
    'dw_adv_why_mf_repeats': ('Über 20 % der I-Frames wurden wiederholt.', 'Over 20 % of the I frames were repeated.'),
    'dw_adv_why_mf_burst': ('Ein volles Bündel dauert länger als die Hälfte von T1.',
                            'A full burst takes longer than half of T1.'),
    # R82: Dire Wolf's FEC transmit in the air time
    'dw_adv_k_fec': ('FEC-Luftzeit', 'FEC air time'),
    'dw_adv_why_fec_ok': ('Die gemessene Sendedauer passt zur FX.25-Luftzeit.',
                          'The measured sending time fits the FX.25 air time.'),
    'dw_adv_why_fec_none': ('Kein FEC-Senden: Luftzeit aus Baudrate und Bytes.',
                            'No FEC transmit: air time from baud rate and bytes.'),
    'dw_adv_why_fec_unknown': ('FX.25 automatisch, IL2P oder unbekannt: Luftzeit ohne FEC-Zuschlag gerechnet.',
                               'FX.25 automatic, IL2P or unknown: air time computed without the FEC addition.'),
    'dw_adv_why_fec_missing': ('Dire Wolf sendet offenbar kein FX.25 (Dire Wolf 1.6 kennt FX25TX in der conf '
                               'nicht, nur -X).',
                               'Dire Wolf seems to send no FX.25 (Dire Wolf 1.6 knows no FX25TX in the conf, '
                               'only -X).'),
    # P99 (2) step 2: dialog "Automatic..." (gui/settings/port_settings/timing_auto_dialog.py)
    'dw_auto_btn': ('Automatik…', 'Automatic…'),
    'dw_auto_title': ('Timing-Automatik', 'Timing automatic'),
    'dw_auto_on': ('Vorschläge automatisch übernehmen', 'Apply the proposals automatically'),
    'dw_auto_hint': ('Nur TXD, T1 mindestens und Maxframe, nur zwischen den Grenzen (leer = nie), höchstens eine '
                     'Änderung je Wert und Stunde. Wirksam nach „Speichern“.',
                     'Only TXD, T1 at least and Maxframe, only between the limits (empty = never), at most one '
                     'change per value and hour. Takes effect after "Save".'),
    'dw_auto_low': ('kleinster', 'lowest'),
    'dw_auto_high': ('größter', 'highest'),
    'dw_auto_log': ('Änderungen der Automatik', 'Changes of the automatic'),
    'dw_auto_undo': ('zurücknehmen', 'undo'),
    'dw_auto_none': ('keine', 'none'),
    'dw_auto_err': ('{}: beide leer oder {} bis {}, kleinster ≤ größter',
                    '{}: both empty or {} to {}, lowest ≤ highest'),
}

# NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_TR_DIREWOLF = {
    # P182: frame GPIO status (NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
    'dw_gs_title': (
        'GPIO-status',
        'État GPIO',
        'Stav GPIO',
        'Stan GPIO',
        'Estado GPIO',
        'Stato GPIO',
        'Состояние GPIO',
        'Стан GPIO',
        'Estado GPIO',
    ),
    'dw_gs_all': (
        'Alle Dire Wolf-poorten',
        'Tous les ports Dire Wolf',
        'Všechny porty Dire Wolf',
        'Wszystkie porty Dire Wolf',
        'Todas as portas Dire Wolf',
        'Tutte le porte Dire Wolf',
        'Все порты Dire Wolf',
        'Усі порти Dire Wolf',
        'Todos los puertos Dire Wolf',
    ),
    'dw_gs_port': (
        'Poort {}',
        'Port {}',
        'Port {}',
        'Port {}',
        'Porta {}',
        'Porta {}',
        'Порт {}',
        'Порт {}',
        'Puerto {}',
    ),
    'dw_gs_none': (
        'Geen poort met Dire Wolf of een eigen GPIO-ingang',
        'Aucun port avec Dire Wolf ou une entrée GPIO propre',
        'Žádný port s Dire Wolf nebo vlastním vstupem GPIO',
        'Brak portu z Dire Wolf lub własnym wejściem GPIO',
        'Nenhuma porta com Dire Wolf ou entrada GPIO própria',
        'Nessuna porta con Dire Wolf o un ingresso GPIO proprio',
        'Нет порта с Dire Wolf или собственным входом GPIO',
        'Немає порту з Dire Wolf або власним входом GPIO',
        'Ningún puerto con Dire Wolf o una entrada GPIO propia',
    ),
    'dw_gs_col_signal': (
        'Signaal',
        'Signal',
        'Signál',
        'Sygnał',
        'Sinal',
        'Segnale',
        'Сигнал',
        'Сигнал',
        'Señal',
    ),
    'dw_gs_col_pin': (
        'Pin',
        'Broche',
        'Pin',
        'Pin',
        'Pino',
        'Pin',
        'Вывод',
        'Вивід',
        'Pin',
    ),
    'dw_gs_col_state': (
        'Toestand',
        'État',
        'Stav',
        'Stan',
        'Estado',
        'Stato',
        'Состояние',
        'Стан',
        'Estado',
    ),
    'dw_gs_col_since': (
        'Sinds',
        'Depuis',
        'Od',
        'Od',
        'Desde',
        'Da',
        'С',
        'З',
        'Desde',
    ),
    'dw_gs_col_changes': (
        'Wissels',
        'Changements',
        'Změny',
        'Zmiany',
        'Mudanças',
        'Cambi',
        'Смены',
        'Зміни',
        'Cambios',
    ),
    'dw_gs_sig_ptt': (
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
        'PTT (Dire Wolf)',
    ),
    'dw_gs_sig_dcd_led': (
        'DCD-led (Dire Wolf)',
        'LED DCD (Dire Wolf)',
        'LED DCD (Dire Wolf)',
        'Dioda DCD (Dire Wolf)',
        'LED DCD (Dire Wolf)',
        'LED DCD (Dire Wolf)',
        'Светодиод DCD (Dire Wolf)',
        'Світлодіод DCD (Dire Wolf)',
        'LED DCD (Dire Wolf)',
    ),
    'dw_gs_sig_txinh': (
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
        'TXINH (Dire Wolf)',
    ),
    'dw_gs_sig_popt_dcd': (
        'DCD-ingang (PoPT)',
        'Entrée DCD (PoPT)',
        'Vstup DCD (PoPT)',
        'Wejście DCD (PoPT)',
        'Entrada DCD (PoPT)',
        'Ingresso DCD (PoPT)',
        'Вход DCD (PoPT)',
        'Вхід DCD (PoPT)',
        'Entrada DCD (PoPT)',
    ),
    'dw_gs_sig_popt_ptt': (
        'PTT-ingang (PoPT)',
        'Entrée PTT (PoPT)',
        'Vstup PTT (PoPT)',
        'Wejście PTT (PoPT)',
        'Entrada PTT (PoPT)',
        'Ingresso PTT (PoPT)',
        'Вход PTT (PoPT)',
        'Вхід PTT (PoPT)',
        'Entrada PTT (PoPT)',
    ),
    'dw_gs_on': (
        'aan',
        'actif',
        'zap.',
        'wł.',
        'ligado',
        'acceso',
        'вкл.',
        'увімк.',
        'activo',
    ),
    'dw_gs_off': (
        'uit',
        'inactif',
        'vyp.',
        'wył.',
        'desligado',
        'spento',
        'выкл.',
        'вимк.',
        'inactivo',
    ),
    'dw_gs_unknown': (
        'onbekend',
        'inconnu',
        'neznámý',
        'nieznany',
        'desconhecido',
        'sconosciuto',
        'неизвестно',
        'невідомо',
        'desconocido',
    ),
    'dw_gs_no_gpio': (
        'geen GPIO',
        'pas de GPIO',
        'bez GPIO',
        'brak GPIO',
        'sem GPIO',
        'nessun GPIO',
        'нет GPIO',
        'немає GPIO',
        'sin GPIO',
    ),
    'dw_gs_stale': (
        'verouderd – geen antwoord',
        'périmé – pas de réponse',
        'zastaralé – bez odpovědi',
        'nieaktualne – brak odpowiedzi',
        'desatualizado – sem resposta',
        'non aggiornato – nessuna risposta',
        'устарело – нет ответа',
        'застаріло – немає відповіді',
        'desactualizado – sin respuesta',
    ),
    'dw_gs_hint_mismatch': (
        'Dire Wolf en de pin spreken elkaar tegen: verkeerde pin of polariteit?',
        'Dire Wolf et la broche se contredisent : mauvaise broche ou polarité ?',
        'Dire Wolf a pin si odporují: špatný pin nebo polarita?',
        'Dire Wolf i pin są niezgodne: zły pin lub polaryzacja?',
        'Dire Wolf e o pino discordam: pino ou polaridade errados?',
        'Dire Wolf e il pin non concordano: pin o polarità sbagliati?',
        'Dire Wolf и вывод расходятся: неверный вывод или полярность?',
        'Dire Wolf і вивід розходяться: неправильний вивід або полярність?',
        'Dire Wolf y el pin no coinciden: ¿pin o polaridad incorrectos?',
    ),
    'dw_gs_hint_fallback': (
        'Ingang niet in gebruik (geweigerd of opgegeven), zie de installatiecontrole',
        'Entrée inutilisée (refusée ou abandonnée), voir la vérification de configuration',
        'Vstup není v provozu (odmítnut nebo vzdán), viz kontrola nastavení',
        'Wejście nieużywane (odrzucone lub porzucone), zobacz kontrolę konfiguracji',
        'Entrada fora de uso (recusada ou abandonada), veja a verificação da configuração',
        'Ingresso non in uso (rifiutato o abbandonato), vedi il controllo della configurazione',
        'Вход не используется (отклонён или оставлен), см. проверку настройки',
        'Вхід не використовується (відхилено або залишено), див. перевірку налаштування',
        'Entrada sin uso (rechazada o abandonada), vea la comprobación de configuración',
    ),
    'dw_gs_hint_no_lines': (
        'Nog geen PTT/DCD-regels van Dire Wolf (TX-bevestiging uit?)',
        'Pas encore de lignes PTT/DCD de Dire Wolf (confirmation TX désactivée ?)',
        'Zatím žádné řádky PTT/DCD od Dire Wolf (potvrzení TX vypnuto?)',
        'Brak jeszcze linii PTT/DCD od Dire Wolf (potwierdzenie TX wyłączone?)',
        'Ainda sem linhas PTT/DCD do Dire Wolf (confirmação TX desligada?)',
        'Ancora nessuna riga PTT/DCD da Dire Wolf (conferma TX spenta?)',
        'Пока нет строк PTT/DCD от Dire Wolf (подтверждение TX выключено?)',
        'Ще немає рядків PTT/DCD від Dire Wolf (підтвердження TX вимкнено?)',
        'Aún no hay líneas PTT/DCD de Dire Wolf (¿confirmación TX desactivada?)',
    ),
    'dw_gs_hint_not_running': (
        'Dire Wolf draait niet',
        'Dire Wolf ne tourne pas',
        'Dire Wolf neběží',
        'Dire Wolf nie działa',
        'Dire Wolf não está em execução',
        'Dire Wolf non è in esecuzione',
        'Dire Wolf не запущен',
        'Dire Wolf не запущено',
        'Dire Wolf no está en ejecución',
    ),
    'dw_gs_no_levels': (
        'Pinniveaus zijn op deze computer niet leesbaar (geen pinctrl)',
        'Les niveaux des broches ne sont pas lisibles sur cet ordinateur (pas de pinctrl)',
        'Úrovně pinů nelze na tomto počítači číst (chybí pinctrl)',
        'Poziomów pinów nie da się odczytać na tym komputerze (brak pinctrl)',
        'Os níveis dos pinos não podem ser lidos neste computador (sem pinctrl)',
        'I livelli dei pin non sono leggibili su questo computer (manca pinctrl)',
        'Уровни выводов на этом компьютере не читаются (нет pinctrl)',
        'Рівні виводів на цьому комп’ютері не читаються (немає pinctrl)',
        'Los niveles de los pines no se pueden leer en este equipo (sin pinctrl)',
    ),
    'dw_gs_open': (
        'Details …',
        'Détails …',
        'Podrobnosti …',
        'Szczegóły …',
        'Detalhes …',
        'Dettagli …',
        'Подробнее …',
        'Докладніше …',
        'Detalles …',
    ),
    # P99 (2) step 2: dialog "Automatic..." (NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
    'dw_auto_btn': ('Automatisch…', 'Automatique…', 'Automatika…', 'Automatyka…', 'Automático…', 'Automatico…',
                    'Автоматика…', 'Автоматика…', 'Automático…'),
    'dw_auto_title': ('Timing-automatiek', 'Timing automatique', 'Automatika časování', 'Automatyka czasów',
                      'Temporização automática', 'Temporizzazione automatica', 'Автоматика таймингов',
                      'Автоматика таймінгів', 'Temporización automática'),
    'dw_auto_on': ('Voorstellen automatisch overnemen', 'Appliquer les propositions automatiquement',
                   'Převzít návrhy automaticky', 'Przejmuj propozycje automatycznie', 'Aplicar as propostas '
                   'automaticamente', 'Applica le proposte automaticamente', 'Применять предложения автоматически',
                   'Застосовувати пропозиції автоматично', 'Aplicar las propuestas automáticamente'),
    'dw_auto_hint': (
        'Alleen TXD, T1 minstens en Maxframe, alleen tussen de grenzen (leeg = nooit), hoogstens één wijziging per '
        'waarde en uur. Geldt na "Opslaan".',
        'Seulement TXD, T1 au moins et Maxframe, seulement entre les limites (vide = jamais), au plus un changement '
        'par valeur et par heure. Effectif après « Enregistrer ».',
        'Jen TXD, T1 nejméně a Maxframe, jen mezi mezemi (prázdné = nikdy), nejvýše jedna změna na hodnotu a '
        'hodinu. Platí po „Uložit“.',
        'Tylko TXD, T1 co najmniej i Maxframe, tylko w granicach (puste = nigdy), najwyżej jedna zmiana na wartość '
        'i godzinę. Działa po „Zapisz”.',
        'Só TXD, T1 no mínimo e Maxframe, só entre os limites (vazio = nunca), no máximo uma alteração por valor e '
        'hora. Válido após "Guardar".',
        'Solo TXD, T1 almeno e Maxframe, solo entro i limiti (vuoto = mai), al massimo una modifica per valore e '
        'ora. Valido dopo "Salva".',
        'Только TXD, T1 не меньше и Maxframe, только в пределах границ (пусто = никогда), не более одного '
        'изменения на значение в час. Действует после «Сохранить».',
        'Лише TXD, T1 щонайменше і Maxframe, лише в межах (порожньо = ніколи), не більше однієї зміни на значення '
        'за годину. Діє після «Зберегти».',
        'Solo TXD, T1 como mínimo y Maxframe, solo entre los límites (vacío = nunca), como máximo un cambio por '
        'valor y hora. Vale tras «Guardar».'),
    'dw_auto_low': ('kleinste', 'minimum', 'nejmenší', 'najmniejsza', 'mínimo', 'minimo', 'наименьшее',
                    'найменше', 'mínimo'),
    'dw_auto_high': ('grootste', 'maximum', 'největší', 'największa', 'máximo', 'massimo', 'наибольшее',
                     'найбільше', 'máximo'),
    'dw_auto_log': ('Wijzigingen van de automatiek', 'Changements de l\'automatique', 'Změny automatiky',
                    'Zmiany automatyki', 'Alterações do automático', 'Modifiche dell\'automatico',
                    'Изменения автоматики', 'Зміни автоматики', 'Cambios del automático'),
    'dw_auto_undo': ('terugdraaien', 'annuler', 'vrátit', 'cofnij', 'desfazer', 'annulla', 'отменить',
                     'скасувати', 'deshacer'),
    'dw_auto_none': ('geen', 'aucun', 'žádné', 'brak', 'nenhuma', 'nessuna', 'нет', 'немає', 'ninguno'),
    'dw_auto_err': ('{}: beide leeg of {} tot {}, kleinste ≤ grootste', '{} : les deux vides ou {} à {}, minimum ≤ '
                    'maximum', '{}: obě prázdné nebo {} až {}, nejmenší ≤ největší', '{}: obie puste lub {} do {}, '
                    'najmniejsza ≤ największa', '{}: ambos vazios ou {} a {}, mínimo ≤ máximo', '{}: entrambi vuoti '
                    'o da {} a {}, minimo ≤ massimo', '{}: оба пусты или от {} до {}, наименьшее ≤ наибольшее',
                    '{}: обидва порожні або від {} до {}, найменше ≤ найбільше', '{}: ambos vacíos o de {} a {}, '
                    'mínimo ≤ máximo'),
    # P99 (2) timing proposal (NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
    'dw_adv_grp': ('Timingvoorstel', 'Proposition de timing', 'Návrh časování', 'Propozycja czasów',
                   'Proposta de temporização', 'Proposta di temporizzazione', 'Предложение таймингов',
                   'Пропозиція таймінгів', 'Propuesta de temporización'),
    'dw_adv_btn': ('overnemen', 'appliquer', 'převzít', 'przejmij', 'aplicar', 'applica', 'применить', 'застосувати',
                   'aplicar'),
    'dw_adv_info': (
        'PoPT meet de eigen uitzendingen van deze poort (TX-bevestiging, Dire Wolf met -d o) en de DCD-regels. Een '
        'voorstel komt pas bij genoeg metingen. "overnemen" zet de waarde alleen in het formulier; "Opslaan" bewaart '
        'haar. TXDELAY wordt nooit korter voorgesteld.',
        'PoPT mesure les émissions propres de ce port (confirmation TX, Dire Wolf avec -d o) et les lignes DCD. Une '
        'proposition ne vient qu\'avec assez de mesures. « appliquer » met seulement la valeur dans le formulaire ; '
        '« Enregistrer » la garde. TXDELAY n\'est jamais proposé plus court.',
        'PoPT měří vlastní vysílání tohoto portu (potvrzení TX, Dire Wolf s -d o) a řádky DCD. Návrh přijde až při '
        'dostatku vzorků. „převzít“ jen vloží hodnotu do formuláře; uloží ji „Uložit“. TXDELAY se nikdy nenavrhuje '
        'kratší.',
        'PoPT mierzy własne nadawanie tego portu (potwierdzenie TX, Dire Wolf z -d o) i linie DCD. Propozycja '
        'pojawia się dopiero przy wystarczającej liczbie próbek. „przejmij” wpisuje wartość tylko do formularza; '
        'zapisuje ją „Zapisz”. TXDELAY nigdy nie jest proponowany krótszy.',
        'O PoPT mede as emissões próprias desta porta (confirmação TX, Dire Wolf com -d o) e as linhas DCD. Uma '
        'proposta só surge com amostras suficientes. "aplicar" só coloca o valor no formulário; "Guardar" grava-o. '
        'O TXDELAY nunca é proposto mais curto.',
        'PoPT misura le trasmissioni proprie di questa porta (conferma TX, Dire Wolf con -d o) e le righe DCD. Una '
        'proposta arriva solo con abbastanza campioni. "applica" mette il valore solo nel modulo; "Salva" lo '
        'memorizza. TXDELAY non viene mai proposto più corto.',
        'PoPT измеряет собственные передачи этого порта (подтверждение TX, Dire Wolf с -d o) и строки DCD. '
        'Предложение появляется только при достаточном числе замеров. «применить» лишь вносит значение в форму; '
        'сохраняет его «Сохранить». TXDELAY никогда не предлагается короче.',
        'PoPT вимірює власні передачі цього порту (підтвердження TX, Dire Wolf з -d o) і рядки DCD. Пропозиція '
        'з\'являється лише за достатньої кількості вимірів. «застосувати» лише вносить значення у форму; зберігає '
        'його «Зберегти». TXDELAY ніколи не пропонується коротшим.',
        'PoPT mide las emisiones propias de este puerto (confirmación TX, Dire Wolf con -d o) y las líneas DCD. Una '
        'propuesta solo llega con suficientes muestras. «aplicar» solo pone el valor en el formulario; «Guardar» lo '
        'almacena. TXDELAY nunca se propone más corto.'),
    'dw_adv_none': ('Niets voor te stellen ({} van {} waarden met genoeg gegevens).',
                    'Rien à proposer ({} sur {} valeurs avec assez de données).',
                    'Nic k návrhu ({} z {} hodnot s dostatkem dat).',
                    'Brak propozycji ({} z {} wartości z wystarczającymi danymi).',
                    'Nada a propor ({} de {} valores com dados suficientes).',
                    'Niente da proporre ({} di {} valori con dati sufficienti).',
                    'Нечего предложить ({} из {} значений с достаточными данными).',
                    'Нічого запропонувати ({} з {} значень із достатніми даними).',
                    'Nada que proponer ({} de {} valores con datos suficientes).'),
    'dw_adv_no_txc': (
        'Geen meting: de TX-bevestiging van de poort loopt niet (Dire Wolf met -d o, "PTT-einde van Dire Wolf").',
        'Pas de mesure : la confirmation TX du port ne tourne pas (Dire Wolf avec -d o, « fin PTT de Dire Wolf »).',
        'Žádné měření: potvrzení TX portu neběží (Dire Wolf s -d o, „konec PTT z Dire Wolf“).',
        'Brak pomiaru: potwierdzenie TX portu nie działa (Dire Wolf z -d o, „koniec PTT z Dire Wolf”).',
        'Sem medição: a confirmação TX da porta não está ativa (Dire Wolf com -d o, "fim de PTT do Dire Wolf").',
        'Nessuna misura: la conferma TX della porta non è attiva (Dire Wolf con -d o, "fine PTT da Dire Wolf").',
        'Нет замеров: подтверждение TX порта не работает (Dire Wolf с -d o, «конец PTT от Dire Wolf»).',
        'Немає вимірів: підтвердження TX порту не працює (Dire Wolf з -d o, «кінець PTT від Dire Wolf»).',
        'Sin medición: la confirmación TX del puerto no funciona (Dire Wolf con -d o, «fin de PTT de Dire Wolf»).'),
    'dw_adv_basis': ('n = {}, mediaan {}, p95 {}', 'n = {}, médiane {}, p95 {}', 'n = {}, medián {}, p95 {}',
                     'n = {}, mediana {}, p95 {}', 'n = {}, mediana {}, p95 {}', 'n = {}, mediana {}, p95 {}',
                     'n = {}, медиана {}, p95 {}', 'n = {}, медіана {}, p95 {}', 'n = {}, mediana {}, p95 {}'),
    'dw_adv_other_win': ('(KISS-instellingen)', '(réglages KISS)', '(nastavení KISS)', '(ustawienia KISS)',
                         '(definições KISS)', '(impostazioni KISS)', '(настройки KISS)', '(налаштування KISS)',
                         '(ajustes KISS)'),
    'dw_adv_auto_on': ('(automatisch aan)', '(automatique activé)', '(automatika zapnuta)', '(automatyka wł.)',
                       '(automático ligado)', '(automatico attivo)', '(автоматика вкл.)', '(автоматика ввімк.)',
                       '(automático activado)'),
    'dw_adv_k_t1_min': ('T1 minstens', 'T1 au moins', 'T1 nejméně', 'T1 co najmniej', 'T1 no mínimo', 'T1 almeno',
                        'T1 не меньше', 'T1 щонайменше', 'T1 como mínimo'),
    'dw_adv_why_txd': ('Dire Wolf sleutelt (mediaan) zo lang voor en na de frames.',
                       'Dire Wolf émet (médiane) aussi longtemps avant et après les trames.',
                       'Dire Wolf klíčuje (medián) tak dlouho před a po rámcích.',
                       'Dire Wolf kluczuje (mediana) tak długo przed i po ramkach.',
                       'O Dire Wolf transmite (mediana) este tempo antes e depois das tramas.',
                       'Dire Wolf trasmette (mediana) così a lungo prima e dopo i frame.',
                       'Dire Wolf держит передачу (медиана) столько до и после кадров.',
                       'Dire Wolf тримає передачу (медіана) стільки до і після кадрів.',
                       'Dire Wolf transmite (mediana) este tiempo antes y después de las tramas.'),
    'dw_adv_why_kiss_txd_long': ('Dire Wolf sleutelt langer dan TXDELAY en TXTAIL zeggen (eigen conf?).',
                                 'Dire Wolf émet plus longtemps que TXDELAY et TXTAIL (conf propre ?).',
                                 'Dire Wolf klíčuje déle, než říkají TXDELAY a TXTAIL (vlastní conf?).',
                                 'Dire Wolf kluczuje dłużej, niż mówią TXDELAY i TXTAIL (własny conf?).',
                                 'O Dire Wolf transmite mais do que dizem TXDELAY e TXTAIL (conf própria?).',
                                 'Dire Wolf trasmette più a lungo di TXDELAY e TXTAIL (conf propria?).',
                                 'Dire Wolf передаёт дольше, чем TXDELAY и TXTAIL (свой conf?).',
                                 'Dire Wolf передає довше, ніж TXDELAY і TXTAIL (власний conf?).',
                                 'Dire Wolf transmite más de lo que dicen TXDELAY y TXTAIL (¿conf propia?).'),
    'dw_adv_why_persist': ('Uit het aantal in 10 min gehoorde stations: p ≈ 255/(n+1).',
                           'D\'après le nombre de stations entendues en 10 min : p ≈ 255/(n+1).',
                           'Z počtu stanic slyšených za 10 min: p ≈ 255/(n+1).',
                           'Z liczby stacji słyszanych w 10 min: p ≈ 255/(n+1).',
                           'Do número de estações ouvidas em 10 min: p ≈ 255/(n+1).',
                           'Dal numero di stazioni udite in 10 min: p ≈ 255/(n+1).',
                           'По числу станций, слышимых за 10 мин: p ≈ 255/(n+1).',
                           'За кількістю станцій, чутних за 10 хв: p ≈ 255/(n+1).',
                           'Por el número de estaciones oídas en 10 min: p ≈ 255/(n+1).'),
    'dw_adv_why_hidden': ('Veel draaggolven zonder gedecodeerd frame: verborgen stations? Persistence en slottime '
                          'voorzichtiger kiezen.',
                          'Beaucoup de porteuses sans trame décodée : stations cachées ? Choisir persistence et '
                          'slottime plus prudemment.',
                          'Mnoho nosných bez dekódovaného rámce: skryté stanice? Volte persistence a slottime '
                          'opatrněji.',
                          'Wiele nośnych bez zdekodowanej ramki: ukryte stacje? Wybierz persistence i slottime '
                          'ostrożniej.',
                          'Muitas portadoras sem trama descodificada: estações ocultas? Escolher persistence e '
                          'slottime com mais cuidado.',
                          'Molte portanti senza frame decodificato: stazioni nascoste? Scegliere persistence e '
                          'slottime con più cautela.',
                          'Много несущих без декодированного кадра: скрытые станции? Выбирайте persistence и '
                          'slottime осторожнее.',
                          'Багато несучих без декодованого кадру: приховані станції? Обирайте persistence і '
                          'slottime обережніше.',
                          'Muchas portadoras sin trama decodificada: ¿estaciones ocultas? Elegir persistence y '
                          'slottime con más cuidado.'),
    'dw_adv_why_t1': ('p95 van de antwoordtijd vanaf zendeinde × 1,5.', 'p95 du temps de réponse depuis la fin '
                      'd\'émission × 1,5.', 'p95 doby odpovědi od konce vysílání × 1,5.',
                      'p95 czasu odpowiedzi od końca nadawania × 1,5.', 'p95 do tempo de resposta desde o fim da '
                      'emissão × 1,5.', 'p95 del tempo di risposta dalla fine della trasmissione × 1,5.',
                      'p95 времени ответа от конца передачи × 1,5.', 'p95 часу відповіді від кінця передачі × 1,5.',
                      'p95 del tiempo de respuesta desde el fin de la emisión × 1,5.'),
    'dw_adv_why_t2_busy': ('Meer dan 10 % van onze RR viel in een vreemde draaggolf: langere T2 kiezen.',
                           'Plus de 10 % de nos RR sont tombés dans une porteuse étrangère : choisir un T2 plus '
                           'long.',
                           'Přes 10 % našich RR padlo do cizí nosné: zvolte delší T2.',
                           'Ponad 10 % naszych RR trafiło w obcą nośną: wybierz dłuższy T2.',
                           'Mais de 10 % dos nossos RR caíram numa portadora alheia: escolher T2 mais longo.',
                           'Oltre il 10 % dei nostri RR è caduto in una portante altrui: scegliere un T2 più lungo.',
                           'Более 10 % наших RR попали в чужую несущую: выберите T2 длиннее.',
                           'Понад 10 % наших RR потрапили в чужу несучу: оберіть довший T2.',
                           'Más del 10 % de nuestros RR cayó en una portadora ajena: elegir un T2 más largo.'),
    'dw_adv_why_mf_repeats': ('Meer dan 20 % van de I-frames werd herhaald.',
                              'Plus de 20 % des trames I ont été répétées.', 'Přes 20 % rámců I se opakovalo.',
                              'Ponad 20 % ramek I powtórzono.', 'Mais de 20 % das tramas I foram repetidas.',
                              'Oltre il 20 % dei frame I è stato ripetuto.', 'Более 20 % I-кадров повторено.',
                              'Понад 20 % I-кадрів повторено.', 'Más del 20 % de las tramas I se repitieron.'),
    'dw_adv_why_mf_burst': ('Een vol pakket duurt langer dan de helft van T1.',
                            'Une salve complète dure plus que la moitié de T1.',
                            'Plný shluk trvá déle než polovina T1.', 'Pełna seria trwa dłużej niż połowa T1.',
                            'Uma rajada completa dura mais de metade de T1.', 'Una raffica completa dura più di '
                            'metà di T1.', 'Полная пачка длится дольше половины T1.',
                            'Повна пачка триває довше за половину T1.', 'Una ráfaga completa dura más de la mitad '
                            'de T1.'),
    'dw_adv_k_fec': ('FEC-zendtijd', 'Temps d’émission FEC', 'Vysílací doba FEC', 'Czas nadawania FEC',
                     'Tempo de emissão FEC', 'Tempo di trasmissione FEC', 'Эфирное время FEC',
                     'Ефірний час FEC', 'Tiempo de emisión FEC'),
    'dw_adv_why_fec_ok': ('De gemeten zendduur past bij de FX.25-zendtijd.',
                          'La durée d’émission mesurée correspond au temps FX.25.',
                          'Naměřená doba vysílání odpovídá době FX.25.',
                          'Zmierzony czas nadawania pasuje do czasu FX.25.',
                          'A duração de emissão medida corresponde ao tempo FX.25.',
                          'La durata di trasmissione misurata corrisponde al tempo FX.25.',
                          'Измеренная длительность передачи соответствует времени FX.25.',
                          'Виміряна тривалість передачі відповідає часу FX.25.',
                          'La duración de emisión medida coincide con el tiempo FX.25.'),
    'dw_adv_why_fec_none': ('Geen FEC-zenden: zendtijd uit baudrate en bytes.',
                            'Pas d’émission FEC : temps à partir du débit et des octets.',
                            'Žádné vysílání FEC: doba z rychlosti a bajtů.',
                            'Brak nadawania FEC: czas z szybkości i bajtów.',
                            'Sem emissão FEC: tempo a partir da taxa e dos bytes.',
                            'Nessuna trasmissione FEC: tempo da baud rate e byte.',
                            'Без передачи FEC: время по скорости и байтам.',
                            'Без передачі FEC: час за швидкістю і байтами.',
                            'Sin emisión FEC: tiempo a partir de la velocidad y los bytes.'),
    'dw_adv_why_fec_unknown': ('FX.25 automatisch, IL2P of onbekend: zendtijd zonder FEC-toeslag berekend.',
                               'FX.25 automatique, IL2P ou inconnu : temps calculé sans supplément FEC.',
                               'FX.25 automaticky, IL2P nebo neznámé: doba bez přirážky FEC.',
                               'FX.25 automatycznie, IL2P lub nieznane: czas bez dodatku FEC.',
                               'FX.25 automático, IL2P ou desconhecido: tempo sem acréscimo FEC.',
                               'FX.25 automatico, IL2P o sconosciuto: tempo senza aggiunta FEC.',
                               'FX.25 автоматически, IL2P или неизвестно: время без надбавки FEC.',
                               'FX.25 автоматично, IL2P або невідомо: час без надбавки FEC.',
                               'FX.25 automático, IL2P o desconocido: tiempo sin el añadido FEC.'),
    'dw_adv_why_fec_missing': ('Dire Wolf zendt blijkbaar geen FX.25 (Dire Wolf 1.6 kent FX25TX in de conf niet, '
                               'alleen -X).',
                               'Dire Wolf n’émet apparemment pas de FX.25 (Dire Wolf 1.6 ne connaît pas FX25TX '
                               'dans la conf, seulement -X).',
                               'Dire Wolf zřejmě nevysílá FX.25 (Dire Wolf 1.6 nezná FX25TX v conf, jen -X).',
                               'Dire Wolf najwyraźniej nie nadaje FX.25 (Dire Wolf 1.6 nie zna FX25TX w conf, '
                               'tylko -X).',
                               'O Dire Wolf parece não emitir FX.25 (o Dire Wolf 1.6 não conhece FX25TX na conf, '
                               'só -X).',
                               'Dire Wolf sembra non trasmettere FX.25 (Dire Wolf 1.6 non conosce FX25TX nella '
                               'conf, solo -X).',
                               'Dire Wolf, похоже, не передаёт FX.25 (Dire Wolf 1.6 не знает FX25TX в conf, '
                               'только -X).',
                               'Dire Wolf, схоже, не передає FX.25 (Dire Wolf 1.6 не знає FX25TX у conf, '
                               'лише -X).',
                               'Dire Wolf parece no emitir FX.25 (Dire Wolf 1.6 no conoce FX25TX en la conf, '
                               'solo -X).'),
    # P99 receive quality (NL, FR, CZ, PL, PT, IT, RU, UA, ESP)
    'dw_rxq_level': ('Ontvangstniveau', 'Niveau de réception', 'Úroveň příjmu', 'Poziom odbioru',
                     'Nível de receção', 'Livello di ricezione', 'Уровень приёма', 'Рівень прийому',
                     'Nivel de recepción'),
    'dw_rxq_fx25': ('Aandeel FX.25', 'Part FX.25', 'Podíl FX.25', 'Udział FX.25', 'Parte FX.25', 'Quota FX.25',
                    'Доля FX.25', 'Частка FX.25', 'Proporción FX.25'),
    'dw_rxq_dec': ('Aandeel decoders', 'Part des décodeurs', 'Podíl dekodérů', 'Udział dekoderów',
                   'Parte dos descodificadores', 'Quota dei decodificatori', 'Доля декодеров', 'Частка декодерів',
                   'Proporción de decodificadores'),
    'dw_rxq_7d': ('Mediaan 7 dagen', 'Médiane sur 7 jours', 'Medián 7 dní', 'Mediana 7 dni', 'Mediana 7 dias',
                  'Mediana 7 giorni', 'Медиана за 7 дней', 'Медіана за 7 днів', 'Mediana 7 días'),
    'dw_rxq_last': ('Laatst gehoord', 'Dernière réception', 'Naposledy slyšeno', 'Ostatnio słyszany',
                    'Última receção', 'Ultima ricezione', 'Последний приём', 'Останній прийом', 'Última recepción'),
    'dw_rxq_hint_fx25': ('{} zendt FX.25, eigen FX.25-zenden staat uit',
                         '{} émet en FX.25, votre émission FX.25 est désactivée',
                         '{} vysílá FX.25, vlastní vysílání FX.25 je vypnuté',
                         '{} nadaje FX.25, własne nadawanie FX.25 jest wyłączone',
                         '{} transmite FX.25, a transmissão FX.25 própria está desligada',
                         '{} trasmette FX.25, la propria trasmissione FX.25 è disattivata',
                         '{} передаёт FX.25, собственная передача FX.25 выключена',
                         '{} передає FX.25, власне передавання FX.25 вимкнено',
                         '{} transmite FX.25, la transmisión FX.25 propia está desactivada'),
    'sec_hint_gpio_dcd': (
        'Poort {port}: DCD-ingang GPIO {pin} niet gebruikt ({why}); de poort neemt DCD uit de Dire Wolf-regels.',
        'Port {port} : entrée DCD GPIO {pin} non utilisée ({why}) ; le port prend le DCD des lignes de Dire Wolf.',
        'Port {port}: vstup DCD GPIO {pin} se nepoužívá ({why}); port bere DCD z řádků Dire Wolfa.',
        'Port {port}: wejście DCD GPIO {pin} nieużywane ({why}); port bierze DCD z linii Dire Wolfa.',
        'Porta {port}: entrada DCD GPIO {pin} não usada ({why}); a porta usa o DCD das linhas do Dire Wolf.',
        'Porta {port}: ingresso DCD GPIO {pin} non usato ({why}); la porta prende il DCD dalle righe di Dire Wolf.',
        'Порт {port}: вход DCD GPIO {pin} не используется ({why}); порт берёт DCD из строк Dire Wolf.',
        'Порт {port}: вхід DCD GPIO {pin} не використовується ({why}); порт бере DCD з рядків Dire Wolf.',
        'Puerto {port}: entrada DCD GPIO {pin} sin usar ({why}); el puerto toma el DCD de las líneas de Dire Wolf.'),
    'gpio_pinwarn_dcd': ('DCD-ingang van {port}', 'entrée DCD de {port}', 'vstup DCD: {port}', 'wejście DCD: {port}',
                         'entrada DCD de {port}', 'ingresso DCD di {port}', 'вход DCD: {port}', 'вхід DCD: {port}',
                         'entrada DCD de {port}'),
    'gpio_pinwarn_dcd_refused': (
        'PoPT neemt deze pin niet. Kies eerst in de instellingen van de poort een andere DCD-bron of een andere pin.',
        'PoPT ne prend pas cette broche. Choisissez d\'abord une autre source DCD ou une autre broche dans les '
        'réglages du port.',
        'PoPT tento pin nepřevezme. Nejdřív v nastavení portu zvolte jiný zdroj DCD nebo jiný pin.',
        'PoPT nie przejmie tego pinu. Najpierw wybierz w ustawieniach portu inne źródło DCD lub inny pin.',
        'O PoPT não usa este pino. Escolha primeiro outra fonte DCD ou outro pino nas definições da porta.',
        'PoPT non prende questo pin. Scegli prima un\'altra sorgente DCD o un altro pin nelle impostazioni '
        'della porta.',
        'PoPT не берёт этот пин. Сначала выберите в настройках порта другой источник DCD или другой пин.',
        'PoPT не бере цей пін. Спершу виберіть у налаштуваннях порту інше джерело DCD або інший пін.',
        'PoPT no toma este pin. Elija primero otra fuente DCD u otro pin en los ajustes del puerto.'),
    'dw_rxq_btn_setting': ('Instelling openen', 'Ouvrir le réglage', 'Otevřít nastavení', 'Otwórz ustawienie',
                           'Abrir definição', 'Apri impostazione', 'Открыть настройку', 'Відкрити налаштування',
                           'Abrir ajuste'),
    'dw_hint_manual': ('Zonder "Met PoPT starten" blijft de poort dicht tot Dire Wolf hier gestart wordt.',
                       'Sans « Démarrer avec PoPT », le port reste fermé jusqu’au démarrage de Dire Wolf ici.',
                       'Bez „Spustit s PoPT“ zůstane port zavřený, dokud zde nespustíte Dire Wolf.',
                       'Bez „Uruchamiaj z PoPT” port pozostaje zamknięty, aż Dire Wolf zostanie tu uruchomiony.',
                       'Sem "Iniciar com o PoPT", a porta fica fechada até o Dire Wolf ser iniciado aqui.',
                       'Senza "Avvia con PoPT" la porta resta chiusa finché Dire Wolf non viene avviato qui.',
                       'Без «Запускать с PoPT» порт закрыт, пока Dire Wolf не запущен здесь.',
                       'Без «Запускати з PoPT» порт закритий, доки Dire Wolf не запущено тут.',
                       'Sin "Iniciar con PoPT", el puerto queda cerrado hasta iniciar Dire Wolf aquí.'),
    'dw_grp_prog': ('Programma (Dire Wolf)', 'Programme (Dire Wolf)', 'Program (Dire Wolf)', 'Program (Dire Wolf)',
                    'Programa (Dire Wolf)', 'Programma (Dire Wolf)', 'Программа (Dire Wolf)', 'Програма (Dire Wolf)',
                    'Programa (Dire Wolf)'),
    'dw_grp_status': ('Status en log', 'État et journal', 'Stav a protokol', 'Stan i dziennik', 'Estado e registo',
                      'Stato e log', 'Состояние и журнал', 'Стан і журнал', 'Estado y registro'),
    'dw_name': ('Instantie', 'Instance', 'Instance', 'Instancja', 'Instância', 'Istanza', 'Экземпляр', 'Екземпляр',
                'Instancia'),
    'dw_exe': ('Programma', 'Programme', 'Program', 'Program', 'Programa', 'Programma', 'Программа', 'Програма',
               'Programa'),
    'dw_extra_args': ('Extra argumenten', 'Arguments supplémentaires', 'Další argumenty', 'Dodatkowe argumenty',
                      'Argumentos extra', 'Argomenti extra', 'Доп. аргументы', 'Дод. аргументи', 'Argumentos extra'),
    'dw_autostart': ('Met PoPT starten', 'Démarrer avec PoPT', 'Spustit s PoPT', 'Uruchamiaj z PoPT',
                     'Iniciar com o PoPT', 'Avvia con PoPT', 'Запускать с PoPT', 'Запускати з PoPT', 'Iniciar con PoPT'),
    'dw_restart': ('Na crash herstarten', 'Redémarrer après un plantage', 'Po pádu znovu spustit',
                   'Uruchom ponownie po awarii', 'Reiniciar após falha', 'Riavvia dopo un crash',
                   'Перезапуск после сбоя', 'Перезапуск після збою', 'Reiniciar tras un fallo'),
    'dw_ready_timeout': ('Wachten op KISS-poort (s)', 'Attente du port KISS (s)', 'Čekat na port KISS (s)',
                         'Czekaj na port KISS (s)', 'Esperar pela porta KISS (s)', 'Attesa porta KISS (s)',
                         'Ожидание порта KISS (с)', 'Очікування порту KISS (с)', 'Esperar el puerto KISS (s)'),
    'dw_restart_backoff': ('Wachttijden voor herstart (s)', 'Attentes avant redémarrage (s)',
                           'Čekání před restartem (s)', 'Czas przed restartem (s)', 'Esperas antes de reiniciar (s)',
                           'Attese prima del riavvio (s)', 'Паузы перед перезапуском (с)',
                           'Паузи перед перезапуском (с)', 'Esperas antes de reiniciar (s)'),
    'dw_restart_max': ('Maximaal herstarts', 'Redémarrages au plus', 'Nejvýše restartů', 'Najwyżej restartów',
                       'No máximo reinícios', 'Al massimo riavvii', 'Не более перезапусков',
                       'Не більше перезапусків', 'Como máximo reinicios'),
    'dw_restart_window': ('… binnen (s)', '… en (s)', '… během (s)', '… w ciągu (s)', '… em (s)', '… entro (s)',
                          '… за (с)', '… за (с)', '… en (s)'),
    'dw_stop_timeout': ('Termijn bij stoppen (s)', 'Délai à l’arrêt (s)', 'Lhůta při ukončení (s)',
                        'Limit przy zatrzymaniu (s)', 'Prazo ao parar (s)', 'Termine all’arresto (s)',
                        'Срок при остановке (с)', 'Термін при зупинці (с)', 'Plazo al detener (s)'),
    'dw_btn_start': ('Starten', 'Démarrer', 'Spustit', 'Uruchom', 'Iniciar', 'Avvia', 'Запустить', 'Запустити',
                     'Iniciar'),
    'dw_btn_stop': ('Stoppen', 'Arrêter', 'Zastavit', 'Zatrzymaj', 'Parar', 'Ferma', 'Остановить', 'Зупинити',
                    'Detener'),
    'dw_btn_restart': ('Herstarten', 'Redémarrer', 'Restartovat', 'Uruchom ponownie', 'Reiniciar', 'Riavvia',
                       'Перезапустить', 'Перезапустити', 'Reiniciar'),
    'dw_log': ('Uitvoer van Dire Wolf', 'Sortie de Dire Wolf', 'Výstup Dire Wolf', 'Wyjście Dire Wolf',
               'Saída do Dire Wolf', 'Output di Dire Wolf', 'Вывод Dire Wolf', 'Вивід Dire Wolf', 'Salida de Dire Wolf'),
    'dw_hint_save': ('Programma-instellingen gelden na "Opslaan"; poort en Dire Wolf herstarten dan.',
                     'Les réglages du programme s’appliquent après « Enregistrer » ; le port et Dire Wolf redémarrent.',
                     'Nastavení programu platí po „Uložit“; port a Dire Wolf se pak restartují.',
                     'Ustawienia programu obowiązują po „Zapisz”; port i Dire Wolf uruchomią się ponownie.',
                     'As definições do programa aplicam-se após "Guardar"; a porta e o Dire Wolf reiniciam.',
                     'Le impostazioni del programma valgono dopo "Salva"; porta e Dire Wolf si riavviano.',
                     'Настройки программы действуют после «Сохранить»; порт и Dire Wolf перезапустятся.',
                     'Налаштування програми діють після «Зберегти»; порт і Dire Wolf перезапустяться.',
                     'Los ajustes del programa se aplican tras "Guardar"; el puerto y Dire Wolf se reinician.'),
    'dw_hint_local': ('Paden alleen hier lokaal, nooit op afstand. PoPT wijzigt direwolf.conf niet.',
                      'Chemins uniquement ici en local, jamais à distance. PoPT ne modifie pas direwolf.conf.',
                      'Cesty jen zde lokálně, nikdy vzdáleně. PoPT direwolf.conf nemění.',
                      'Ścieżki tylko tutaj lokalnie, nigdy zdalnie. PoPT nie zmienia direwolf.conf.',
                      'Caminhos apenas aqui localmente, nunca remotamente. O PoPT não altera o direwolf.conf.',
                      'Percorsi solo qui in locale, mai da remoto. PoPT non modifica direwolf.conf.',
                      'Пути задаются только здесь локально, никогда удалённо. PoPT не меняет direwolf.conf.',
                      'Шляхи лише тут локально, ніколи віддалено. PoPT не змінює direwolf.conf.',
                      'Rutas solo aquí en local, nunca en remoto. PoPT no modifica direwolf.conf.'),
    'dw_hint_no_conf': ('Geen direwolf.conf gekozen.', 'Aucun direwolf.conf choisi.', 'Nevybrán direwolf.conf.',
                        'Nie wybrano direwolf.conf.', 'Nenhum direwolf.conf escolhido.', 'Nessun direwolf.conf scelto.',
                        'direwolf.conf не выбран.', 'direwolf.conf не вибрано.', 'Ningún direwolf.conf elegido.'),
    'dw_hint_channels': ('direwolf.conf heeft de radiokanalen {}: per kanaal een eigen poort met deze KISS-poort en '
                         'zijn KISS-kanaal (KISS-instellingen van de poort).',
                         'direwolf.conf a les canaux radio {} : un port par canal, avec ce port KISS et son canal '
                         'KISS (réglages KISS du port).',
                         'direwolf.conf má rádiové kanály {}: pro každý kanál vlastní port s tímto portem KISS a '
                         'jeho kanálem KISS (nastavení KISS portu).',
                         'direwolf.conf ma kanały radiowe {}: dla każdego kanału osobny port z tym portem KISS i '
                         'jego kanałem KISS (ustawienia KISS portu).',
                         'O direwolf.conf tem os canais de rádio {}: uma porta por canal, com esta porta KISS e o '
                         'seu canal KISS (definições KISS da porta).',
                         'direwolf.conf ha i canali radio {}: una porta per canale, con questa porta KISS e il suo '
                         'canale KISS (impostazioni KISS della porta).',
                         'В direwolf.conf радиоканалы {}: для каждого канала свой порт с этим портом KISS и его '
                         'каналом KISS (настройки KISS порта).',
                         'У direwolf.conf радіоканали {}: для кожного каналу свій порт з цим портом KISS і його '
                         'каналом KISS (налаштування KISS порту).',
                         'direwolf.conf tiene los canales de radio {}: un puerto por canal, con este puerto KISS y '
                         'su canal KISS (ajustes KISS del puerto).'),
    'dw_hint_kissport': ('KISS-poort volgens direwolf.conf: {}', 'Port KISS selon direwolf.conf : {}',
                         'Port KISS podle direwolf.conf: {}', 'Port KISS wg direwolf.conf: {}',
                         'Porta KISS no direwolf.conf: {}', 'Porta KISS in direwolf.conf: {}',
                         'Порт KISS в direwolf.conf: {}', 'Порт KISS у direwolf.conf: {}',
                         'Puerto KISS en direwolf.conf: {}'),
    'dw_hint_gpio': ('PTT via GPIO-pin {} – niet tegelijk in de GPIO-tool van PoPT gebruiken.',
                     'PTT sur la broche GPIO {} – ne pas l’utiliser en même temps dans l’outil GPIO de PoPT.',
                     'PTT přes GPIO pin {} – nepoužívat současně v nástroji GPIO v PoPT.',
                     'PTT na pinie GPIO {} – nie używać jednocześnie w narzędziu GPIO PoPT.',
                     'PTT no pino GPIO {} – não usar ao mesmo tempo na ferramenta GPIO do PoPT.',
                     'PTT sul pin GPIO {} – non usarlo insieme nello strumento GPIO di PoPT.',
                     'PTT на GPIO-пине {} – не использовать одновременно в GPIO-инструменте PoPT.',
                     'PTT на GPIO-піні {} – не використовувати одночасно в GPIO-інструменті PoPT.',
                     'PTT en el pin GPIO {} – no usarlo a la vez en la herramienta GPIO de PoPT.'),
    'dw_err_args': ('Aanhalingsteken niet gesloten', 'Guillemet non fermé', 'Neuzavřené uvozovky',
                    'Niezamknięty cudzysłów', 'Aspas não fechadas', 'Virgolette non chiuse', 'Кавычка не закрыта',
                    'Лапки не закрито', 'Comillas sin cerrar'),
    'dw_st_not_loaded': ('Nog niet geladen – eerst opslaan.', 'Pas encore chargé – enregistrer d’abord.',
                         'Ještě nenačteno – nejprve uložit.', 'Jeszcze nie wczytano – najpierw zapisz.',
                         'Ainda não carregado – guarde primeiro.', 'Non ancora caricato – prima salva.',
                         'Ещё не загружено – сначала сохраните.', 'Ще не завантажено – спершу збережіть.',
                         'Aún no cargado – guarde primero.'),
    'dw_st_stopped': ('Gestopt.', 'Arrêté.', 'Zastaveno.', 'Zatrzymany.', 'Parado.', 'Fermo.', 'Остановлен.',
                      'Зупинено.', 'Detenido.'),
    'dw_st_starting': ('Start, wacht op de KISS-poort …', 'Démarrage, attente du port KISS …',
                       'Spouští se, čeká na port KISS …', 'Uruchamianie, czekanie na port KISS …',
                       'A iniciar, à espera da porta KISS …', 'Avvio, attesa della porta KISS …',
                       'Запуск, ожидание порта KISS …', 'Запуск, очікування порту KISS …',
                       'Iniciando, esperando el puerto KISS …'),
    'dw_st_running': ('Draait.', 'En marche.', 'Běží.', 'Działa.', 'Em execução.', 'In esecuzione.', 'Работает.',
                      'Працює.', 'En marcha.'),
    'dw_st_stopping': ('Wordt gestopt …', 'Arrêt en cours …', 'Ukončuje se …', 'Zatrzymywanie …', 'A parar …',
                       'Arresto in corso …', 'Останавливается …', 'Зупиняється …', 'Deteniendo …'),
    'dw_st_exited': ('Normaal beëindigd.', 'Terminé normalement.', 'Normálně ukončeno.', 'Zakończony normalnie.',
                     'Terminou normalmente.', 'Terminato normalmente.', 'Завершился нормально.',
                     'Завершився нормально.', 'Terminó con normalidad.'),
    'dw_st_crashed': ('Gecrasht.', 'Planté.', 'Spadlo.', 'Awaria.', 'Falhou.', 'Crash.', 'Сбой.', 'Збій.',
                      'Falló.'),
    'dw_st_crashed_wait': ('Gecrasht – herstart over {} s.', 'Planté – redémarrage dans {} s.',
                           'Spadlo – restart za {} s.', 'Awaria – restart za {} s.', 'Falhou – reinício em {} s.',
                           'Crash – riavvio tra {} s.', 'Сбой – перезапуск через {} с.',
                           'Збій – перезапуск через {} с.', 'Falló – reinicio en {} s.'),
    'dw_st_given_up': ('Te veel crashes – opgegeven. Controleer de log en start handmatig.',
                       'Trop de plantages – abandon. Vérifiez le journal et démarrez à la main.',
                       'Příliš mnoho pádů – vzdáno. Zkontrolujte protokol a spusťte ručně.',
                       'Zbyt wiele awarii – poddano się. Sprawdź dziennik i uruchom ręcznie.',
                       'Demasiadas falhas – desistiu. Verifique o registo e inicie à mão.',
                       'Troppi crash – rinuncia. Controlla il log e avvia a mano.',
                       'Слишком много сбоев – остановлено. Проверьте журнал и запустите вручную.',
                       'Забагато збоїв – зупинено. Перевірте журнал і запустіть вручну.',
                       'Demasiados fallos – abandonado. Revise el registro e inicie a mano.'),
    'dw_st_foreign': ('Een ander programma gebruikt de KISS-poort – PoPT gebruikt het, maar start of stopt het niet.',
                      'Un autre programme occupe le port KISS – PoPT l’utilise sans le démarrer ni l’arrêter.',
                      'Port KISS drží jiný program – PoPT ho používá, ale nespouští ani neukončuje.',
                      'Inny program zajmuje port KISS – PoPT go używa, ale nie uruchamia ani nie zatrzymuje.',
                      'Outro programa ocupa a porta KISS – o PoPT usa-o, mas não o inicia nem termina.',
                      'Un altro programma occupa la porta KISS – PoPT lo usa ma non lo avvia né lo ferma.',
                      'Порт KISS занят другой программой – PoPT использует её, но не запускает и не останавливает.',
                      'Порт KISS зайнятий іншою програмою – PoPT використовує її, але не запускає й не зупиняє.',
                      'Otro programa ocupa el puerto KISS – PoPT lo usa, pero no lo inicia ni lo detiene.'),
    'dw_st_failed': ('Starten niet mogelijk.', 'Démarrage impossible.', 'Spuštění není možné.',
                     'Uruchomienie niemożliwe.', 'Início impossível.', 'Avvio non possibile.', 'Запуск невозможен.',
                     'Запуск неможливий.', 'No se puede iniciar.'),
    'dw_uptime': ('Looptijd', 'Durée', 'Doba běhu', 'Czas pracy', 'Tempo ativo', 'Tempo attivo', 'Время работы',
                  'Час роботи', 'Tiempo activo'),
    'dw_restarts': ('Herstarts', 'Redémarrages', 'Restarty', 'Restarty', 'Reinícios', 'Riavvii', 'Перезапуски',
                    'Перезапуски', 'Reinicios'),
    'dw_last_rc': ('Laatste exitcode', 'Dernier code de sortie', 'Poslední návratový kód', 'Ostatni kod wyjścia',
                   'Último código de saída', 'Ultimo codice di uscita', 'Последний код выхода',
                   'Останній код виходу', 'Último código de salida'),
    'dw_last_error': ('Fout', 'Erreur', 'Chyba', 'Błąd', 'Erro', 'Errore', 'Ошибка', 'Помилка', 'Error'),
    'dw_note': ('Opmerking', 'Remarque', 'Poznámka', 'Uwaga', 'Nota', 'Nota', 'Примечание', 'Примітка', 'Nota'),
    'dw_import_review': ('Geïmporteerde externe programma’s starten niet vanzelf, controleer en start ze handmatig: {}',
                         'Les programmes externes importés ne démarrent pas seuls ; vérifiez-les et lancez-les à la main : {}',
                         'Importované externí programy se nespouštějí samy, zkontrolujte je a spusťte ručně: {}',
                         'Zaimportowane programy zewnętrzne nie uruchamiają się same, sprawdź je i uruchom ręcznie: {}',
                         'Programas externos importados não iniciam sozinhos; verifique e inicie manualmente: {}',
                         'I programmi esterni importati non partono da soli, controllali e avviali a mano: {}',
                         'Импортированные внешние программы не запускаются сами, проверьте и запустите вручную: {}',
                         'Імпортовані зовнішні програми не запускаються самі, перевірте й запустіть вручну: {}',
                         'Los programas externos importados no arrancan solos; revíselos e inícielos a mano: {}'),
    'dw_btn_end_leftover': ('Oude instantie beëindigen', 'Arrêter l’ancienne instance', 'Ukončit starou instanci',
                            'Zakończ starą instancję', 'Encerrar instância antiga', 'Termina vecchia istanza',
                            'Завершить старый экземпляр', 'Завершити старий екземпляр', 'Terminar instancia antigua'),
    'dw_ask_end_leftover': ('Dire Wolf van de vorige PoPT-sessie (PID {}) beëindigen?\n\n'
                            'De poort blijft daarna dicht tot Dire Wolf hier gestart wordt.',
                            'Arrêter le Dire Wolf de la session PoPT précédente (PID {}) ?\n\n'
                            'Le port reste ensuite fermé jusqu’au démarrage de Dire Wolf ici.',
                            'Ukončit Dire Wolf z předchozího běhu PoPT (PID {})?\n\n'
                            'Port pak zůstane zavřený, dokud zde nespustíte Dire Wolf.',
                            'Zakończyć Dire Wolf z poprzedniego uruchomienia PoPT (PID {})?\n\n'
                            'Port pozostanie zamknięty, aż Dire Wolf zostanie tu uruchomiony.',
                            'Encerrar o Dire Wolf da execução anterior do PoPT (PID {})?\n\n'
                            'A porta fica fechada até o Dire Wolf ser iniciado aqui.',
                            'Terminare il Dire Wolf della precedente esecuzione di PoPT (PID {})?\n\n'
                            'La porta resta chiusa finché Dire Wolf non viene avviato qui.',
                            'Завершить Dire Wolf от прошлого запуска PoPT (PID {})?\n\n'
                            'Порт останется закрытым, пока Dire Wolf не запущен здесь.',
                            'Завершити Dire Wolf від попереднього запуску PoPT (PID {})?\n\n'
                            'Порт залишиться закритим, доки Dire Wolf не запущено тут.',
                            'Terminar el Dire Wolf de la ejecución anterior de PoPT (PID {})?\n\n'
                            'El puerto queda cerrado hasta iniciar Dire Wolf aquí.'),
    'dw_conf_mode': ('Configuratie', 'Configuration', 'Konfigurace', 'Konfiguracja', 'Configuração', 'Configurazione',
                     'Конфигурация', 'Конфігурація', 'Configuración'),
    'dw_mode_own': ('Eigen direwolf.conf', 'Propre direwolf.conf', 'Vlastní direwolf.conf', 'Własny direwolf.conf',
                    'direwolf.conf própria', 'direwolf.conf propria', 'Свой direwolf.conf', 'Власний direwolf.conf',
                    'direwolf.conf propia'),
    'dw_mode_popt': ('Door PoPT maken', 'Générée par PoPT', 'Vytvoří PoPT', 'Tworzy PoPT', 'Gerada pelo PoPT',
                     'Generata da PoPT', 'Создаёт PoPT', 'Створює PoPT', 'Generada por PoPT'),
    'dw_grp_gen': ('Gemaakte direwolf.conf', 'direwolf.conf générée', 'Vytvořená direwolf.conf',
                   'Utworzony direwolf.conf', 'direwolf.conf gerada', 'direwolf.conf generata',
                   'Созданный direwolf.conf', 'Створений direwolf.conf', 'direwolf.conf generada'),
    'dw_g_adevice': ('RX-audioapparaat', 'Périphérique audio RX', 'Zvukové zařízení RX', 'Urządzenie audio RX',
                     'Dispositivo de áudio RX', 'Dispositivo audio RX', 'Аудиоустройство RX', 'Аудіопристрій RX',
                     'Dispositivo de audio RX'),
    'dw_g_adevice_out': ('TX-audioapparaat', 'Périphérique audio TX', 'Zvukové zařízení TX', 'Urządzenie audio TX',
                         'Dispositivo de áudio TX', 'Dispositivo audio TX', 'Аудиоустройство TX',
                         'Аудіопристрій TX', 'Dispositivo de audio TX'),
    'dw_g_adevice_out_tip': (
        'Leeg = hetzelfde apparaat als RX (één ADEVICE-waarde). Anders schrijft PoPT "ADEVICE RX TX": eerst het '
        'opname-, dan het afspeelapparaat.',
        'Vide = le même périphérique que RX (une seule valeur ADEVICE). Sinon PoPT écrit « ADEVICE RX TX » : '
        "d'abord l'enregistrement, puis la lecture.",
        'Prázdné = stejné zařízení jako RX (jedna hodnota ADEVICE). Jinak PoPT zapíše „ADEVICE RX TX“: nejprve '
        'záznamové, pak přehrávací zařízení.',
        'Puste = to samo urządzenie co RX (jedna wartość ADEVICE). W przeciwnym razie PoPT zapisuje „ADEVICE RX '
        'TX”: najpierw urządzenie nagrywające, potem odtwarzające.',
        'Vazio = o mesmo dispositivo que RX (um valor ADEVICE). Caso contrário, o PoPT escreve "ADEVICE RX TX": '
        'primeiro o de gravação, depois o de reprodução.',
        'Vuoto = lo stesso dispositivo di RX (un solo valore ADEVICE). Altrimenti PoPT scrive "ADEVICE RX TX": '
        'prima il dispositivo di registrazione, poi quello di riproduzione.',
        'Пусто = то же устройство, что и RX (одно значение ADEVICE). Иначе PoPT пишет «ADEVICE RX TX»: сначала '
        'устройство записи, затем воспроизведения.',
        'Порожньо = той самий пристрій, що й RX (одне значення ADEVICE). Інакше PoPT пише «ADEVICE RX TX»: '
        'спершу пристрій запису, потім відтворення.',
        'Vacío = el mismo dispositivo que RX (un valor ADEVICE). Si no, PoPT escribe "ADEVICE RX TX": primero el '
        'de grabación, luego el de reproducción.'),
    'dw_hint_gpio_clash': (
        'GPIO {} wordt al door Dire Wolf-instantie {} gestuurd – twee instanties op één pin storen elkaar bij de '
        'zender. Kies een andere pin.',
        'Le GPIO {} est déjà piloté par l’instance Dire Wolf {} – deux instances sur une broche se gênent à '
        'l’émetteur. Choisissez une autre broche.',
        'GPIO {} už ovládá instance Dire Wolf {} – dvě instance na jednom pinu se u vysílače ruší. Zvolte jiný pin.',
        'GPIO {} jest już sterowany przez instancję Dire Wolf {} – dwie instancje na jednym pinie przeszkadzają '
        'sobie przy nadajniku. Wybierz inny pin.',
        'O GPIO {} já é controlado pela instância Dire Wolf {} – duas instâncias num pino atrapalham-se no '
        'transmissor. Escolha outro pino.',
        'Il GPIO {} è già pilotato dall’istanza Dire Wolf {} – due istanze su un pin si disturbano al '
        'trasmettitore. Scegli un altro pin.',
        'GPIO {} уже управляется экземпляром Dire Wolf {} – два экземпляра на одном выводе мешают друг другу у '
        'передатчика. Выберите другой вывод.',
        'GPIO {} уже керує екземпляр Dire Wolf {} – два екземпляри на одному виводі заважають один одному біля '
        'передавача. Виберіть інший вивід.',
        'El GPIO {} ya lo controla la instancia Dire Wolf {} – dos instancias en un pin se estorban en el '
        'transmisor. Elija otro pin.'),
    'dw_g_dcd_invert': ('DCD omgekeerd', 'DCD inversé', 'DCD invertováno', 'DCD odwrócone', 'DCD invertido',
                        'DCD invertito', 'DCD инвертирован', 'DCD інвертовано', 'DCD invertido'),
    'dw_hint_adevice_old': (
        'Opgeslagen audioapparaat "{}" voldoet niet aan de nieuwe controle (per apparaat alleen letters, cijfers '
        'en : , . _ - =). Het blijft tot een ander wordt gekozen.',
        'Le périphérique audio enregistré « {} » ne passe pas le nouveau contrôle (par périphérique seulement '
        'lettres, chiffres et : , . _ - =). Il reste jusqu’à ce qu’un autre soit choisi.',
        'Uložené zvukové zařízení „{}“ neprojde novou kontrolou (u každého zařízení jen písmena, číslice a '
        ': , . _ - =). Zůstane, dokud nevyberete jiné.',
        'Zapisane urządzenie audio „{}” nie przechodzi nowej kontroli (dla każdego urządzenia tylko litery, cyfry '
        'i : , . _ - =). Pozostaje, dopóki nie zostanie wybrane inne.',
        'O dispositivo de áudio guardado "{}" não passa na nova verificação (por dispositivo apenas letras, '
        'dígitos e : , . _ - =). Fica até ser escolhido outro.',
        'Il dispositivo audio salvato "{}" non supera il nuovo controllo (per dispositivo solo lettere, cifre e '
        ': , . _ - =). Resta finché non se ne sceglie un altro.',
        'Сохранённое аудиоустройство «{}» не проходит новую проверку (для каждого устройства только буквы, цифры '
        'и : , . _ - =). Оно остаётся, пока не выбрано другое.',
        'Збережений аудіопристрій «{}» не проходить нову перевірку (для кожного пристрою лише літери, цифри та '
        ': , . _ - =). Він лишається, доки не вибрано інший.',
        'El dispositivo de audio guardado "{}" no pasa la nueva comprobación (por dispositivo solo letras, dígitos '
        'y : , . _ - =). Se queda hasta que se elija otro.'),
    'dw_g_scan': ('Apparaten zoeken', 'Chercher', 'Hledat zařízení', 'Szukaj urządzeń', 'Procurar dispositivos',
                  'Cerca dispositivi', 'Найти устройства', 'Знайти пристрої', 'Buscar dispositivos'),
    'dw_g_arate': ('Samplefrequentie', "Fréquence d'échantillonnage", 'Vzorkovací frekvence',
                   'Częstotliwość próbkowania', 'Taxa de amostragem', 'Frequenza di campionamento',
                   'Частота дискретизации', 'Частота дискретизації', 'Frecuencia de muestreo'),
    'dw_ptt_none': ('geen (VOX)', 'aucun (VOX)', 'žádné (VOX)', 'brak (VOX)', 'nenhum (VOX)', 'nessuno (VOX)',
                    'нет (VOX)', 'немає (VOX)', 'ninguno (VOX)'),
    'dw_ptt_serial': ('seriële lijn', 'ligne série', 'sériová linka', 'linia szeregowa', 'linha serial',
                      'linea seriale', 'последовательная линия', 'послідовна лінія', 'línea serie'),
    'dw_g_ptt_device': ('PTT-apparaat', 'Périphérique PTT', 'Zařízení PTT', 'Urządzenie PTT', 'Dispositivo PTT',
                        'Dispositivo PTT', 'Устройство PTT', 'Пристрій PTT', 'Dispositivo PTT'),
    'dw_g_ptt_line': ('Lijn', 'Ligne', 'Linka', 'Linia', 'Linha', 'Linea', 'Линия', 'Лінія', 'Línea'),
    'dw_g_ptt_invert': ('PTT omgekeerd', 'PTT inversé', 'PTT invertováno', 'PTT odwrócone', 'PTT invertido',
                        'PTT invertito', 'PTT инвертирован', 'PTT інвертовано', 'PTT invertido'),
    'dw_g_dcd_gpio': ('DCD-GPIO (-1 = uit)', 'GPIO DCD (-1 = arrêt)', 'DCD GPIO (-1 = vyp.)', 'GPIO DCD (-1 = wył.)',
                      'GPIO DCD (-1 = desl.)', 'GPIO DCD (-1 = off)', 'GPIO DCD (-1 = выкл.)', 'GPIO DCD (-1 = вимк.)',
                      'GPIO DCD (-1 = apagado)'),
    'dw_g_dcd_gpio_tip': (
        'Eigen DCD-uitgang van Dire Wolf: PoPT schrijft "DCD GPIO n" in de direwolf.conf en Dire Wolf zet de pin '
        'zolang het een signaal op het kanaal herkent. PoPT leest hem niet. -1 = uit (fabriek). Alleen Linux, nooit '
        'dezelfde pin als PTT. De GPIO-automatisering en de DCD-ingang van een poort nemen deze pin niet. Niet te '
        'verwarren met "Bron kanaal bezet" op het tabblad AX.25. Hulp: HELP DIREWOLF.',
        'Sortie DCD propre à Dire Wolf : PoPT écrit « DCD GPIO n » dans le direwolf.conf et Dire Wolf active la '
        'broche tant qu\'il détecte un signal sur le canal. PoPT ne la lit pas. -1 = arrêt (usine). Linux seulement, '
        'jamais la même broche que le PTT. L\'automatisation GPIO et l\'entrée DCD d\'un port ne prennent pas '
        'cette broche. À ne pas confondre avec « Source canal occupé » dans l\'onglet AX.25. Aide : HELP DIREWOLF.',
        'Vlastní výstup DCD programu Dire Wolf: PoPT zapíše „DCD GPIO n“ do direwolf.conf a Dire Wolf nastaví pin, '
        'dokud na kanálu rozpozná signál. PoPT jej nečte. -1 = vyp. (z výroby). Jen Linux, nikdy stejný pin jako '
        'PTT. GPIO automatizace a vstup DCD portu tento pin neberou. Nezaměňovat se „Zdroj kanál obsazen“ na kartě '
        'AX.25. Nápověda: HELP DIREWOLF.',
        'Własne wyjście DCD programu Dire Wolf: PoPT wpisuje „DCD GPIO n” do direwolf.conf, a Dire Wolf ustawia pin, '
        'dopóki wykrywa sygnał na kanale. PoPT go nie czyta. -1 = wył. (fabrycznie). Tylko Linux, nigdy ten sam pin '
        'co PTT. Automatyka GPIO i wejście DCD portu nie biorą tego pinu. Nie mylić ze „Źródło kanał zajęty” na '
        'karcie AX.25. Pomoc: HELP DIREWOLF.',
        'Saída DCD própria do Dire Wolf: o PoPT escreve "DCD GPIO n" no direwolf.conf e o Dire Wolf ativa o pino '
        'enquanto deteta um sinal no canal. O PoPT não o lê. -1 = desl. (fábrica). Só Linux, nunca o mesmo pino que '
        'o PTT. A automação GPIO e a entrada DCD de uma porta não usam este pino. Não confundir com "Origem canal '
        'ocupado" no separador AX.25. Ajuda: HELP DIREWOLF.',
        'Uscita DCD propria di Dire Wolf: PoPT scrive "DCD GPIO n" nel direwolf.conf e Dire Wolf attiva il pin '
        'finché rileva un segnale sul canale. PoPT non lo legge. -1 = off (fabbrica). Solo Linux, mai lo stesso pin '
        'del PTT. L\'automazione GPIO e l\'ingresso DCD di una porta non prendono questo pin. Da non confondere con '
        '"Sorgente canale occupato" nella scheda AX.25. Aiuto: HELP DIREWOLF.',
        'Собственный выход DCD программы Dire Wolf: PoPT записывает «DCD GPIO n» в direwolf.conf, и Dire Wolf '
        'устанавливает пин, пока распознаёт сигнал в канале. PoPT его не читает. -1 = выкл. (заводская). Только '
        'Linux, никогда тот же пин, что PTT. GPIO-автоматика и вход DCD порта не берут этот пин. Не путать с '
        '«Источник канал занят» на вкладке AX.25. Справка: HELP DIREWOLF.',
        'Власний вихід DCD програми Dire Wolf: PoPT записує «DCD GPIO n» у direwolf.conf, і Dire Wolf встановлює '
        'пін, доки розпізнає сигнал у каналі. PoPT його не читає. -1 = вимк. (заводське). Лише Linux, ніколи той '
        'самий пін, що PTT. GPIO-автоматика і вхід DCD порту не беруть цей пін. Не плутати з «Джерело канал '
        'зайнятий» на вкладці AX.25. Довідка: HELP DIREWOLF.',
        'Salida DCD propia de Dire Wolf: PoPT escribe "DCD GPIO n" en el direwolf.conf y Dire Wolf activa el pin '
        'mientras detecta una señal en el canal. PoPT no lo lee. -1 = apagado (fábrica). Solo Linux, nunca el mismo '
        'pin que el PTT. La automatización GPIO y la entrada DCD de un puerto no toman este pin. No confundir con '
        '"Origen canal ocupado" en la pestaña AX.25. Ayuda: HELP DIREWOLF.'),
    'dw_g_fulldup': ('Full duplex', 'Duplex intégral', 'Plný duplex', 'Pełny dupleks', 'Full duplex',
                     'Full duplex', 'Полный дуплекс', 'Повний дуплекс', 'Dúplex completo'),
    'dw_g_fx25tx': ('FX.25 zenden (0 = uit)', 'Émettre FX.25 (0 = arrêt)', 'Vysílat FX.25 (0 = vyp.)',
                    'Nadawaj FX.25 (0 = wył.)', 'Enviar FX.25 (0 = desl.)', 'Invia FX.25 (0 = off)',
                    'Передавать FX.25 (0 = выкл.)', 'Передавати FX.25 (0 = вимк.)', 'Enviar FX.25 (0 = apagado)'),
    'dw_g_il2ptx': ('IL2P zenden (-1 = uit)', 'Émettre IL2P (-1 = arrêt)', 'Vysílat IL2P (-1 = vyp.)',
                    'Nadawaj IL2P (-1 = wył.)', 'Enviar IL2P (-1 = desl.)', 'Invia IL2P (-1 = off)',
                    'Передавать IL2P (-1 = выкл.)', 'Передавати IL2P (-1 = вимк.)', 'Enviar IL2P (-1 = apagado)'),
    'dw_g_mycall': ('Roepnaam (van de poort)', 'Indicatif (du port)', 'Značka (z portu)', 'Znak (z portu)',
                    'Indicativo (da porta)', 'Nominativo (dalla porta)', 'Позывной (от порта)',
                    'Позивний (від порту)', 'Indicativo (del puerto)'),
    'dw_g_preview': ('Voorbeeld', 'Aperçu', 'Náhled', 'Podgląd', 'Pré-visualização', 'Anteprima', 'Просмотр',
                     'Перегляд', 'Vista previa'),
    'dw_hint_gen': ('PoPT schrijft het bestand naar data/ext_process/<instantie>/direwolf.conf. MYCALL is de eerste '
                    'roepnaam van de poort, KISSPORT de TCP-poort hierboven. Een bestand dat niet van PoPT is, '
                    'wordt nooit overschreven.',
                    'PoPT écrit le fichier dans data/ext_process/<instance>/direwolf.conf. MYCALL est le premier '
                    'indicatif du port, KISSPORT le port TCP ci-dessus. Un fichier non créé par PoPT n’est '
                    'jamais écrasé.',
                    'PoPT zapíše soubor do data/ext_process/<instance>/direwolf.conf. MYCALL je první značka '
                    'portu, KISSPORT je TCP port výše. Soubor, který nevytvořil PoPT, se nikdy nepřepíše.',
                    'PoPT zapisuje plik do data/ext_process/<instancja>/direwolf.conf. MYCALL to pierwszy znak '
                    'portu, KISSPORT to port TCP powyżej. Plik nieutworzony przez PoPT nigdy nie jest nadpisywany.',
                    'O PoPT grava o ficheiro em data/ext_process/<instância>/direwolf.conf. MYCALL é o primeiro '
                    'indicativo da porta, KISSPORT a porta TCP acima. Um ficheiro que não é do PoPT nunca é '
                    'sobrescrito.',
                    'PoPT scrive il file in data/ext_process/<istanza>/direwolf.conf. MYCALL è il primo nominativo '
                    'della porta, KISSPORT la porta TCP sopra. Un file non creato da PoPT non viene mai '
                    'sovrascritto.',
                    'PoPT записывает файл в data/ext_process/<экземпляр>/direwolf.conf. MYCALL — первый позывной '
                    'порта, KISSPORT — TCP-порт выше. Файл, созданный не PoPT, никогда не перезаписывается.',
                    'PoPT записує файл у data/ext_process/<екземпляр>/direwolf.conf. MYCALL — перший позивний '
                    'порту, KISSPORT — TCP-порт вище. Файл, створений не PoPT, ніколи не перезаписується.',
                    'PoPT escribe el archivo en data/ext_process/<instancia>/direwolf.conf. MYCALL es el primer '
                    'indicativo del puerto, KISSPORT el puerto TCP de arriba. Un archivo que no es de PoPT nunca '
                    'se sobrescribe.'),
    'dw_hint_gen_nocall': ('Voor deze poort is nog geen roepnaam (station) gekozen – nodig voor MYCALL.',
                           'Aucun indicatif (station) choisi pour ce port – nécessaire pour MYCALL.',
                           'Pro tento port zatím není zvolena značka (stanice) – nutná pro MYCALL.',
                           'Dla tego portu nie wybrano jeszcze znaku (stacji) – potrzebny dla MYCALL.',
                           'Ainda não há indicativo (estação) para esta porta – necessário para MYCALL.',
                           'Nessun nominativo (stazione) scelto per questa porta – serve per MYCALL.',
                           'Для этого порта ещё не выбран позывной (станция) – нужен для MYCALL.',
                           'Для цього порту ще не вибрано позивний (станцію) – потрібен для MYCALL.',
                           'Aún no hay indicativo (estación) para este puerto – necesario para MYCALL.'),
    'dw_hint_ptt_vox': ('PTT: geen – Dire Wolf schakelt de zender niet zelf (VOX in de set of interface).',
                        'PTT : aucun – Dire Wolf ne commute pas l’émetteur lui-même (VOX du poste ou de l’interface).',
                        'PTT: žádné – Dire Wolf vysílač neklíčuje (VOX ve stanici nebo rozhraní).',
                        'PTT: brak – Dire Wolf sam nie kluczuje nadajnika (VOX w radiu lub interfejsie).',
                        'PTT: nenhum – o Dire Wolf não aciona o emissor (VOX no rádio ou interface).',
                        'PTT: nessuno – Dire Wolf non manda in trasmissione da solo (VOX nella radio o interfaccia).',
                        'PTT: нет – Dire Wolf сам не включает передатчик (VOX в радиостанции или интерфейсе).',
                        'PTT: немає – Dire Wolf сам не вмикає передавач (VOX у радіостанції або інтерфейсі).',
                        'PTT: ninguno – Dire Wolf no activa el transmisor (VOX en la radio o interfaz).'),
    'dw_audio_not_found': ('arecord niet gevonden – vul het audioapparaat met de hand in (bijv. plughw:1,0).',
                           'arecord introuvable – saisissez le périphérique audio à la main (p. ex. plughw:1,0).',
                           'arecord nenalezen – zadejte zvukové zařízení ručně (např. plughw:1,0).',
                           'Nie znaleziono arecord – wpisz urządzenie audio ręcznie (np. plughw:1,0).',
                           'arecord não encontrado – introduza o dispositivo à mão (ex. plughw:1,0).',
                           'arecord non trovato – inserisci il dispositivo audio a mano (es. plughw:1,0).',
                           'arecord не найден – укажите аудиоустройство вручную (напр. plughw:1,0).',
                           'arecord не знайдено – вкажіть аудіопристрій вручну (напр. plughw:1,0).',
                           'arecord no encontrado – escriba el dispositivo a mano (p. ej. plughw:1,0).'),
    'dw_audio_failed': ('Audioapparaten konden niet worden gelezen – vul ze met de hand in.',
                        'Impossible de lire les périphériques audio – saisissez-le à la main.',
                        'Zvuková zařízení nelze načíst – zadejte je ručně.',
                        'Nie udało się odczytać urządzeń audio – wpisz ręcznie.',
                        'Não foi possível ler os dispositivos de áudio – introduza à mão.',
                        'Impossibile leggere i dispositivi audio – inseriscilo a mano.',
                        'Не удалось прочитать аудиоустройства – укажите вручную.',
                        'Не вдалося прочитати аудіопристрої – вкажіть вручну.',
                        'No se pudieron leer los dispositivos de audio – escríbalo a mano.'),
    'dw_audio_none': ('Geen opnameapparaten gevonden.', 'Aucun périphérique d’enregistrement trouvé.',
                      'Nenalezena žádná záznamová zařízení.', 'Nie znaleziono urządzeń nagrywających.',
                      'Nenhum dispositivo de gravação encontrado.', 'Nessun dispositivo di registrazione trovato.',
                      'Устройства записи не найдены.', 'Пристрої запису не знайдено.',
                      'No se encontraron dispositivos de grabación.'),
    'dw_audio_found': ('{} opnameapparaat/-aten gevonden.', '{} périphérique(s) d’enregistrement trouvé(s).',
                       'Nalezeno záznamových zařízení: {}.', 'Znaleziono urządzeń nagrywających: {}.',
                       '{} dispositivo(s) de gravação encontrado(s).', '{} dispositivo/i di registrazione trovato/i.',
                       'Найдено устройств записи: {}.', 'Знайдено пристроїв запису: {}.',
                       '{} dispositivo(s) de grabación encontrado(s).'),
    'dw_audio_found_out': ('{} afspeelapparaat/-aten gevonden.', '{} périphérique(s) de lecture trouvé(s).',
                           'Nalezeno přehrávacích zařízení: {}.', 'Znaleziono urządzeń odtwarzających: {}.',
                           '{} dispositivo(s) de reprodução encontrado(s).',
                           '{} dispositivo/i di riproduzione trovato/i.', 'Найдено устройств воспроизведения: {}.',
                           'Знайдено пристроїв відтворення: {}.', '{} dispositivo(s) de reproducción encontrado(s).'),
    'dw_preview_errors': ('Nog niet te maken: {}', 'Pas encore générable : {}', 'Zatím nelze vytvořit: {}',
                          'Nie można jeszcze utworzyć: {}', 'Ainda não pode ser gerada: {}',
                          'Non ancora generabile: {}', 'Пока нельзя создать: {}', 'Поки не можна створити: {}',
                          'Aún no se puede generar: {}'),
    'dw_g_from_kiss': ('TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – uit de KISS-instellingen '
                       'van de poort (PoPT stuurt ze bij het verbinden ook naar Dire Wolf).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – repris des réglages KISS '
                       'du port (PoPT les envoie aussi à Dire Wolf à la connexion).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – z nastavení KISS portu '
                       '(PoPT je při připojení posílá také do Dire Wolf).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – z ustawień KISS portu '
                       '(PoPT wysyła je też do Dire Wolf przy połączeniu).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – das definições KISS da '
                       'porta (o PoPT também as envia ao Dire Wolf ao ligar).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – dalle impostazioni KISS '
                       'della porta (PoPT le invia anche a Dire Wolf alla connessione).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – из настроек KISS порта '
                       '(PoPT также передаёт их Dire Wolf при подключении).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – з налаштувань KISS порту '
                       '(PoPT також передає їх Dire Wolf під час підключення).',
                       'TXDELAY {0}, PERSIST {1}, SLOTTIME {2}, TXTAIL {3}, FULLDUP {4} – de los ajustes KISS del '
                       'puerto (PoPT también los envía a Dire Wolf al conectar).'),
    # Direwolf monitor (R40); order NL, FR, CZ, PL, PT, IT, RU, UA, ESP
    'dwmon_title': ('Dire Wolf',) * 9,
    'dwmon_none': ('Geen Dire Wolf-poort', 'Aucun port Dire Wolf', 'Žádný port Dire Wolf', 'Brak portu Dire Wolf',
                   'Nenhuma porta Dire Wolf', 'Nessuna porta Dire Wolf', 'Нет порта Dire Wolf', 'Немає порту Dire Wolf',
                   'Ningún puerto Dire Wolf'),
    'dwmon_pause': ('Weergave pauzeren', 'Mettre l’affichage en pause', 'Pozastavit zobrazení',
                    'Wstrzymaj wyświetlanie', 'Pausar a exibição', 'Sospendi la visualizzazione',
                    'Приостановить вывод', 'Призупинити виведення', 'Pausar la visualización'),
    'dwmon_resume': ('Weergave hervatten', 'Reprendre l’affichage', 'Pokračovat v zobrazení',
                     'Wznów wyświetlanie', 'Retomar a exibição', 'Riprendi la visualizzazione',
                     'Продолжить вывод', 'Продовжити виведення', 'Reanudar la visualización'),
    'dwmon_clear': ('Weergave wissen', 'Effacer l’affichage', 'Vymazat zobrazení', 'Wyczyść wyświetlanie',
                    'Limpar a exibição', 'Svuota la visualizzazione', 'Очистить вывод', 'Очистити виведення',
                    'Borrar la visualización'),
    'dwmon_copy': ('Kopiëren', 'Copier', 'Kopírovat', 'Kopiuj', 'Copiar', 'Copia', 'Копировать', 'Копіювати',
                   'Copiar'),
    'dwmon_select_all': ('Alles selecteren', 'Tout sélectionner', 'Vybrat vše', 'Zaznacz wszystko',
                         'Selecionar tudo', 'Seleziona tutto', 'Выделить всё', 'Виділити все', 'Seleccionar todo'),
    'dwmon_more': ('Meer', 'Plus', 'Více', 'Więcej', 'Mais', 'Altro', 'Ещё', 'Ще', 'Más'),
    'dwmon_jump': ('Naar de laatste waarschuwing of fout', 'Vers le dernier avertissement ou la dernière erreur',
                   'K poslednímu varování nebo chybě', 'Do ostatniego ostrzeżenia lub błędu',
                   'Para o último aviso ou erro', 'All’ultimo avviso o errore',
                   'К последнему предупреждению или ошибке', 'До останнього попередження або помилки',
                   'Al último aviso o error'),
    'dwmon_skipped': ('… {} regels overgeslagen', '… {} lignes sautées', '… {} řádků vynecháno',
                      '… {} wierszy pominięto', '… {} linhas saltadas', '… {} righe saltate',
                      '… пропущено строк: {}', '… пропущено рядків: {}', '… {} líneas omitidas'),
    'dwmon_unknown': ('Instantie niet gevonden', 'Instance introuvable', 'Instance nenalezena',
                      'Nie znaleziono instancji', 'Instância não encontrada', 'Istanza non trovata',
                      'Экземпляр не найден', 'Екземпляр не знайдено', 'Instancia no encontrada'),
    'dwmon_foreign': ('Instantie draait buiten PoPT – geen uitvoer', 'L’instance tourne hors de PoPT – pas de sortie',
                      'Instance běží mimo PoPT – žádný výstup', 'Instancja działa poza PoPT – brak wyjścia',
                      'A instância corre fora do PoPT – sem saída', 'L’istanza gira fuori da PoPT – nessun output',
                      'Экземпляр работает вне PoPT – вывода нет', 'Екземпляр працює поза PoPT – виведення немає',
                      'La instancia se ejecuta fuera de PoPT – sin salida'),
    'dwmon_start': ('Start {} · {}', 'Démarrage {} · {}', 'Start {} · {}', 'Start {} · {}', 'Início {} · {}',
                    'Avvio {} · {}', 'Запуск {} · {}', 'Запуск {} · {}', 'Inicio {} · {}'),
    'dwmon_restart_in': ('Herstart over {} s', 'Redémarrage dans {} s', 'Restart za {} s', 'Restart za {} s',
                         'Reinício em {} s', 'Riavvio tra {} s', 'Перезапуск через {} с', 'Перезапуск через {} с',
                         'Reinicio en {} s'),
    'dwmon_st_stopped': ('gestopt', 'arrêté', 'zastaveno', 'zatrzymany', 'parado', 'fermo', 'остановлен',
                         'зупинено', 'detenido'),
    'dwmon_st_starting': ('start', 'démarre', 'startuje', 'uruchamia się', 'a iniciar', 'in avvio', 'запускается',
                          'запускається', 'iniciando'),
    'dwmon_st_running': ('actief', 'en marche', 'běží', 'działa', 'a correr', 'in esecuzione', 'работает',
                         'працює', 'en marcha'),
    'dwmon_st_stopping': ('wordt gestopt', 'arrêt en cours', 'ukončuje se', 'zatrzymuje się', 'a parar',
                          'in arresto', 'останавливается', 'зупиняється', 'deteniéndose'),
    'dwmon_st_exited': ('beëindigd', 'terminé', 'ukončeno', 'zakończony', 'terminado', 'terminato', 'завершён',
                        'завершено', 'terminado'),
    'dwmon_st_crashed': ('gecrasht', 'planté', 'spadl', 'awaria', 'falhou', 'andato in crash', 'аварийно завершён',
                         'аварійно завершено', 'caído'),
    'dwmon_st_given_up': ('opgegeven', 'abandonné', 'vzdáno', 'porzucony', 'desistido', 'rinunciato', 'прекращено',
                          'припинено', 'abandonado'),
    'dwmon_st_foreign': ('extern', 'externe', 'cizí', 'obcy', 'externo', 'esterno', 'чужой', 'сторонній',
                         'externo'),
    'dwmon_st_failed': ('start mislukt', 'échec du démarrage', 'start selhal', 'start nieudany', 'início falhou',
                        'avvio fallito', 'запуск не удался', 'запуск не вдався', 'inicio fallido'),
    # R42 B-0141 (DEV-GUI-2); order NL, FR, CZ, PL, PT, IT, RU, UA, ESP
    'dw_txc': ('TX-bevestiging', 'Confirmation TX', 'Potvrzení TX', 'Potwierdzenie TX', 'Confirmação TX',
               'Conferma TX', 'Подтверждение TX', 'Підтвердження TX', 'Confirmación TX'),
    'dw_txc_off': ('Uit', 'Arrêt', 'Vypnuto', 'Wył.', 'Desligado', 'Spento', 'Выкл.', 'Вимк.', 'Apagado'),
    'dw_txc_ptt': ('PTT-einde van Dire Wolf', 'Fin PTT de Dire Wolf', 'Konec PTT z Dire Wolf',
                   'Koniec PTT z Dire Wolf', 'Fim do PTT do Dire Wolf', 'Fine PTT da Dire Wolf',
                   'Конец PTT от Dire Wolf', 'Кінець PTT від Dire Wolf', 'Fin de PTT de Dire Wolf'),
    'dw_txc_queue_calc': ('Wachtrij + berekening', 'File + calcul', 'Fronta + výpočet', 'Kolejka + obliczenie',
                          'Fila + cálculo', 'Coda + calcolo', 'Очередь + расчёт', 'Черга + розрахунок',
                          'Cola + cálculo'),
    'dw_txc_switch': ('Dire Wolf meldt PTT (-d o)', 'Dire Wolf signale le PTT (-d o)', 'Dire Wolf hlásí PTT (-d o)',
                      'Dire Wolf zgłasza PTT (-d o)', 'Dire Wolf informa o PTT (-d o)',
                      'Dire Wolf segnala il PTT (-d o)', 'Dire Wolf сообщает PTT (-d o)',
                      'Dire Wolf повідомляє PTT (-d o)', 'Dire Wolf informa del PTT (-d o)'),
    'dw_txc_tip': (
        'Vanaf wanneer lopen T1 en de gemeten antwoordtijd?\nUit: vanaf het in de zendbuffer zetten (zoals '
        'voorheen).\nPTT-einde van Dire Wolf: vanaf het einde van de uitzending, zoals Dire Wolf het meldt. Ligt een '
        'frame nog in de TNC (bijv. omdat een ander station zendt), dan wacht T1.\nDaarvoor moet Dire Wolf PTT '
        'melden (vinkje, of -d o in de extra argumenten). Dat schrijft alleen logregels, Dire Wolf zendt niets extra. '
        'Alleen bij halfduplex; zonder melding werkt de poort als met "Uit".',
        'À partir de quand T1 et le temps de réponse mesuré courent-ils ?\nArrêt : dès la mise en file d\'envoi '
        '(comme avant).\nFin PTT de Dire Wolf : à la fin de l\'émission, telle que Dire Wolf la signale. Tant qu\'une '
        'trame est encore dans le TNC (p. ex. une autre station émet), T1 attend.\nPour cela Dire Wolf doit signaler '
        'le PTT (case, ou -d o dans les arguments supplémentaires). Cela n\'écrit que des lignes de journal, Dire '
        'Wolf n\'émet rien de plus. Semi-duplex seulement ; sans signalement le port fonctionne comme avec « Arrêt ».',
        'Od kdy běží T1 a měřená doba odpovědi?\nVypnuto: od zařazení do vysílací fronty (jako dosud).\nKonec PTT '
        'z Dire Wolf: od konce vysílání, jak ho hlásí Dire Wolf. Je-li rámec ještě v TNC (např. vysílá jiná stanice), '
        'T1 čeká.\nDire Wolf proto musí hlásit PTT (zaškrtnutí, nebo -d o v dalších argumentech). Zapisuje to jen '
        'řádky logu, Dire Wolf nevysílá nic navíc. Jen poloduplex; bez hlášení port pracuje jako s „Vypnuto“.',
        'Od kiedy biegną T1 i mierzony czas odpowiedzi?\nWył.: od wstawienia do bufora nadawania (jak dotąd).\n'
        'Koniec PTT z Dire Wolf: od końca nadawania, tak jak zgłasza to Dire Wolf. Gdy ramka jest jeszcze w TNC '
        '(np. nadaje inna stacja), T1 czeka.\nDire Wolf musi więc zgłaszać PTT (zaznaczenie lub -d o w dodatkowych '
        'argumentach). To tylko zapisuje wiersze logu, Dire Wolf nie nadaje nic więcej. Tylko półdupleks; bez '
        'zgłoszenia port działa jak przy „Wył.”.',
        'A partir de quando correm o T1 e o tempo de resposta medido?\nDesligado: desde a entrada no buffer de '
        'envio (como antes).\nFim do PTT do Dire Wolf: desde o fim da transmissão, tal como o Dire Wolf a informa. '
        'Enquanto uma trama ainda está no TNC (p. ex. outra estação transmite), o T1 espera.\nPara isso o Dire Wolf '
        'tem de informar o PTT (visto, ou -d o nos argumentos extra). Isso só escreve linhas de registo, o Dire Wolf '
        'não envia nada a mais. Só em half-duplex; sem informação a porta funciona como com "Desligado".',
        'Da quando partono T1 e il tempo di risposta misurato?\nSpento: dall\'inserimento nel buffer di invio (come '
        'prima).\nFine PTT da Dire Wolf: dalla fine della trasmissione, come la segnala Dire Wolf. Finché una trama '
        'è ancora nel TNC (p. es. trasmette un\'altra stazione), T1 attende.\nPer questo Dire Wolf deve segnalare il '
        'PTT (spunta, o -d o negli argomenti extra). Scrive solo righe di log, Dire Wolf non trasmette nulla in più. '
        'Solo half duplex; senza segnalazione la porta funziona come con "Spento".',
        'С какого момента идут T1 и измеренное время ответа?\nВыкл.: с постановки в буфер передачи (как раньше).\n'
        'Конец PTT от Dire Wolf: с конца передачи, как его сообщает Dire Wolf. Пока кадр ещё в TNC (например, '
        'передаёт другая станция), T1 ждёт.\nДля этого Dire Wolf должен сообщать PTT (галочка или -d o в '
        'дополнительных аргументах). Это пишет только строки журнала, Dire Wolf ничего не передаёт дополнительно. '
        'Только полудуплекс; без сообщения порт работает как при «Выкл.».',
        'З якого моменту йдуть T1 і виміряний час відповіді?\nВимк.: від постановки в буфер передавання (як '
        'раніше).\nКінець PTT від Dire Wolf: від кінця передавання, як його повідомляє Dire Wolf. Поки кадр ще в TNC '
        '(наприклад, передає інша станція), T1 чекає.\nДля цього Dire Wolf має повідомляти PTT (позначка або -d o в '
        'додаткових аргументах). Це пише лише рядки журналу, Dire Wolf нічого не передає додатково. Лише '
        'напівдуплекс; без повідомлення порт працює як при «Вимк.».',
        '¿Desde cuándo corren T1 y el tiempo de respuesta medido?\nApagado: desde que la trama entra en el búfer de '
        'envío (como antes).\nFin de PTT de Dire Wolf: desde el fin de la transmisión, tal como lo informa Dire Wolf. '
        'Mientras una trama sigue en el TNC (p. ej. transmite otra estación), T1 espera.\nPara ello Dire Wolf debe '
        'informar del PTT (casilla, o -d o en los argumentos extra). Solo escribe líneas de registro, Dire Wolf no '
        'envía nada más. Solo semidúplex; sin aviso el puerto funciona como con «Apagado».'),
    'dw_txc_hint_nolines': (
        '"PTT-einde van Dire Wolf" werkt pas als Dire Wolf PTT meldt: vink "Dire Wolf meldt PTT (-d o)" aan.',
        '« Fin PTT de Dire Wolf » ne fonctionne que si Dire Wolf signale le PTT : cochez « Dire Wolf signale le '
        'PTT (-d o) ».',
        '„Konec PTT z Dire Wolf“ funguje až tehdy, když Dire Wolf hlásí PTT: zaškrtněte „Dire Wolf hlásí PTT (-d o)“.',
        '„Koniec PTT z Dire Wolf” działa dopiero, gdy Dire Wolf zgłasza PTT: zaznacz „Dire Wolf zgłasza PTT (-d o)”.',
        '"Fim do PTT do Dire Wolf" só funciona quando o Dire Wolf informa o PTT: marque "Dire Wolf informa o PTT '
        '(-d o)".',
        '"Fine PTT da Dire Wolf" funziona solo se Dire Wolf segnala il PTT: spuntare "Dire Wolf segnala il PTT '
        '(-d o)".',
        '«Конец PTT от Dire Wolf» работает, только когда Dire Wolf сообщает PTT: поставьте галочку «Dire Wolf '
        'сообщает PTT (-d o)».',
        '«Кінець PTT від Dire Wolf» працює, лише коли Dire Wolf повідомляє PTT: позначте «Dire Wolf повідомляє PTT '
        '(-d o)».',
        '«Fin de PTT de Dire Wolf» solo funciona si Dire Wolf informa del PTT: marque «Dire Wolf informa del PTT '
        '(-d o)».'),
    'dw_txc_hint_duplex': (
        'De poort draait KISS-volduplex: daar is geen TX-bevestiging, hij werkt als met "Uit".',
        'Le port est en KISS duplex intégral : pas de confirmation TX, il fonctionne comme avec « Arrêt ».',
        'Port běží v plném duplexu KISS: tam není potvrzení TX, pracuje jako s „Vypnuto“.',
        'Port działa w pełnym dupleksie KISS: nie ma tam potwierdzenia TX, działa jak przy „Wył.”.',
        'A porta está em full duplex KISS: aí não há confirmação TX, funciona como com "Desligado".',
        'La porta è in full duplex KISS: lì non c\'è conferma TX, funziona come con "Spento".',
        'Порт работает в полном дуплексе KISS: там нет подтверждения TX, он работает как при «Выкл.».',
        'Порт працює в повному дуплексі KISS: там немає підтвердження TX, він працює як при «Вимк.».',
        'El puerto funciona en dúplex completo KISS: ahí no hay confirmación TX, funciona como con «Apagado».'),
}


# R79 S2 (KOORDINATION>DIREWOLF-34): the radio's PTT line on a GPIO input as the TX confirmation (AX.25 page, DCD
# block; Dire Wolf tab selection). order: de, en, nl, fr, cs, pl, pt, it, ru, uk, es
_PTT_GPIO = {
    'dw_txc_gpio': ('PTT-Leitung am GPIO', 'PTT line on GPIO', 'PTT-lijn op GPIO', 'Ligne PTT sur GPIO',
                    'Linka PTT na GPIO', 'Linia PTT na GPIO', 'Linha PTT no GPIO', 'Linea PTT su GPIO',
                    'Линия PTT на GPIO', 'Лінія PTT на GPIO', 'Línea PTT en GPIO'),
    't2e_ptt_pin': ('PTT-Eingang (GPIO)', 'PTT input (GPIO)', 'PTT-ingang (GPIO)', 'Entrée PTT (GPIO)',
                    'Vstup PTT (GPIO)', 'Wejście PTT (GPIO)', 'Entrada PTT (GPIO)', 'Ingresso PTT (GPIO)',
                    'Вход PTT (GPIO)', 'Вхід PTT (GPIO)', 'Entrada PTT (GPIO)'),     # DIREWOLF-43: short (1200 px)
    't2e_ptt_pin_tip': (
        'BCM-Nummer des Eingangs mit der PTT-Leitung des Funkgeräts (über Optokoppler), nur lesen. Ein Pin schaltet '
        'die Sendebestätigung auf „PTT-Leitung am GPIO“, -1 wieder aus. Nicht erlaubt: Bus-Pins, Pins des '
        'GPIO-Werkzeugs, PTT/DCD-Pins von Dire Wolf, Pin eines anderen Eingangs.',
        'BCM number of the input with the PTT line of the radio (through an optocoupler), read only. A pin sets the '
        'TX confirmation to "PTT line on GPIO", -1 sets it off again. Not allowed: bus pins, pins of the GPIO tool, '
        'PTT/DCD pins of Dire Wolf, the pin of another input.',
        'BCM-nummer van de ingang met de PTT-lijn van de zender (via optocoupler), alleen lezen. Een pin zet de '
        'TX-bevestiging op „PTT-lijn op GPIO”, -1 weer uit. Niet toegestaan: buspinnen, pinnen van de GPIO-tool, '
        'PTT/DCD-pinnen van Dire Wolf, pin van een andere ingang.',
        "Numéro BCM de l'entrée portant la ligne PTT du poste (via optocoupleur), lecture seule. Une broche met la "
        "confirmation TX sur « Ligne PTT sur GPIO », -1 la désactive. Interdits : broches de bus, broches de "
        "l'outil GPIO, broches PTT/DCD de Dire Wolf, broche d'une autre entrée.",
        'Číslo BCM vstupu s linkou PTT stanice (přes optočlen), jen čtení. Pin přepne potvrzení TX na „Linka PTT '
        'na GPIO“, -1 ho opět vypne. Nepovoleno: piny sběrnice, piny nástroje GPIO, piny PTT/DCD Dire Wolf, pin '
        'jiného vstupu.',
        'Numer BCM wejścia z linią PTT radiostacji (przez transoptor), tylko odczyt. Pin ustawia potwierdzenie TX '
        'na „Linia PTT na GPIO”, -1 je wyłącza. Niedozwolone: piny magistrali, piny narzędzia GPIO, piny PTT/DCD '
        'Dire Wolf, pin innego wejścia.',
        'Número BCM da entrada com a linha PTT do rádio (por optoacoplador), só leitura. Um pino põe a confirmação '
        'TX em «Linha PTT no GPIO», -1 volta a desligar. Não permitido: pinos de barramento, pinos da ferramenta '
        'GPIO, pinos PTT/DCD do Dire Wolf, pino de outra entrada.',
        "Numero BCM dell'ingresso con la linea PTT della radio (tramite optoaccoppiatore), solo lettura. Un pin "
        "imposta la conferma TX su «Linea PTT su GPIO», -1 la spegne. Non ammessi: pin di bus, pin dello "
        "strumento GPIO, pin PTT/DCD di Dire Wolf, pin di un altro ingresso.",
        'Номер BCM входа с линией PTT радиостанции (через оптопару), только чтение. Вывод включает подтверждение '
        'TX «Линия PTT на GPIO», -1 снова выключает. Нельзя: выводы шины, выводы инструмента GPIO, выводы '
        'PTT/DCD Dire Wolf, вывод другого входа.',
        'Номер BCM входу з лінією PTT радіостанції (через оптопару), лише читання. Вивід вмикає підтвердження TX '
        '«Лінія PTT на GPIO», -1 знову вимикає. Не можна: виводи шини, виводи інструмента GPIO, виводи PTT/DCD '
        'Dire Wolf, вивід іншого входу.',
        'Número BCM de la entrada con la línea PTT de la radio (por optoacoplador), solo lectura. Un pin pone la '
        'confirmación TX en «Línea PTT en GPIO», -1 la apaga. No permitido: pines de bus, pines de la herramienta '
        'GPIO, pines PTT/DCD de Dire Wolf, pin de otra entrada.'),
    't2e_ptt_active_low': ('aktiv-tief', 'active low', 'actief laag', 'actif bas', 'aktivní v nule',
                           'aktywny niski', 'ativo baixo', 'attivo basso', 'активный низкий', 'активний низький',
                           'activo bajo'),
    't2e_ptt_active_low_tip': (
        'An: Sender an bei 0 V (Optokoppler mit Pull-up, ab Werk).',
        'On: transmitting at 0 V (optocoupler with pull-up, factory).',
        'Aan: zenden bij 0 V (optocoupler met pull-up, standaard).',
        'Activé : émission à 0 V (optocoupleur avec pull-up, par défaut).',
        'Zapnuto: vysílání při 0 V (optočlen s pull-up, výchozí).',
        'Wł.: nadawanie przy 0 V (transoptor z pull-up, domyślnie).',
        'Ligado: a transmitir a 0 V (optoacoplador com pull-up, predefinição).',
        'Acceso: trasmissione a 0 V (optoaccoppiatore con pull-up, default).',
        'Вкл: передача при 0 В (оптопара с подтяжкой, по умолчанию).',
        'Увімк: передача при 0 В (оптопара з підтяжкою, типово).',
        'Activado: transmitiendo a 0 V (optoacoplador con pull-up, por defecto).'),
    't2e_ptt_debounce': ('Entprellen (ms)', 'Debounce (ms)', 'Ontdenderen (ms)', 'Anti-rebond (ms)',
                         'Odrušení (ms)', 'Eliminacja drgań (ms)', 'Anti-ressalto (ms)', 'Antirimbalzo (ms)',
                         'Антидребезг (мс)', 'Антибрязкіт (мс)', 'Antirrebote (ms)'),
    't2e_ptt_debounce_tip': (
        'So lange muss ein neuer Pegel stehen, bevor er zählt. Ab Werk 5, 0 bis 1000.',
        'A new level must stand this long before it counts. Factory 5, 0 to 1000.',
        'Zo lang moet een nieuw niveau staan voor het telt. Standaard 5, 0 tot 1000.',
        'Durée pendant laquelle un nouveau niveau doit tenir avant de compter. Par défaut 5, 0 à 1000.',
        'Tak dlouho musí nová úroveň trvat, než se počítá. Výchozí 5, 0 až 1000.',
        'Tyle musi trwać nowy poziom, zanim zostanie uznany. Domyślnie 5, 0 do 1000.',
        'Tempo que um novo nível tem de durar antes de contar. Predefinição 5, 0 a 1000.',
        'Per quanto un nuovo livello deve restare prima di contare. Default 5, da 0 a 1000.',
        'Столько должен держаться новый уровень, прежде чем засчитаться. По умолчанию 5, от 0 до 1000.',
        'Стільки має триматися новий рівень, перш ніж зарахуватися. Типово 5, від 0 до 1000.',
        'Tiempo que un nivel nuevo debe mantenerse antes de contar. Por defecto 5, de 0 a 1000.'),
    't2e_err_ptt_dw': (
        'Der verwaltete Dire Wolf schaltet die PTT selbst über GPIO: dort „PTT-Ende von Dire Wolf“ nutzen.',
        'The managed Dire Wolf keys the PTT through GPIO itself: use "PTT end from Dire Wolf" there.',
        'De beheerde Dire Wolf schakelt de PTT zelf via GPIO: gebruik daar „PTT-einde van Dire Wolf”.',
        'Le Dire Wolf géré commande lui-même le PTT par GPIO : utilisez « Fin PTT de Dire Wolf ».',
        'Spravovaný Dire Wolf spíná PTT sám přes GPIO: použijte „Konec PTT z Dire Wolf“.',
        'Zarządzany Dire Wolf sam kluczuje PTT przez GPIO: użyj „Koniec PTT z Dire Wolf”.',
        'O Dire Wolf gerido comanda o PTT por GPIO: use «Fim do PTT do Dire Wolf».',
        'Il Dire Wolf gestito comanda da sé il PTT via GPIO: usare «Fine PTT da Dire Wolf».',
        'Управляемый Dire Wolf сам включает PTT через GPIO: используйте «Конец PTT от Dire Wolf».',
        'Керований Dire Wolf сам вмикає PTT через GPIO: використовуйте «Кінець PTT від Dire Wolf».',
        'El Dire Wolf gestionado conmuta el PTT por GPIO: use «Fin de PTT de Dire Wolf».'),
    't2e_ptt_why_port': ('PTT-Eingang von Port {}', 'PTT input of port {}', 'PTT-ingang van poort {}',
                         'entrée PTT du port {}', 'vstup PTT portu {}', 'wejście PTT portu {}',
                         'entrada PTT da porta {}', 'ingresso PTT della porta {}', 'вход PTT порта {}',
                         'вхід PTT порту {}', 'entrada PTT del puerto {}'),
}
for _key, _texts in _PTT_GPIO.items():
    assert len(_texts) == 11, _key
    _DE_EN[_key] = _texts[:2]
    _TR_DIREWOLF[_key] = _texts[2:]


# KOORDINATION>DIREWOLF-65 (user 29.12.): the check texts of the core in the language of the GUI
# (gui/settings/port_settings/direwolf_msgs.py) and the short hint list of the page. DE, EN, NL, FR, CZ, PL, PT, IT,
# RU, UA, ESP; the field name comes before it ('Programm: fehlt').
_CHECK_TEXTS = {
    'dw_why_missing': ('fehlt', 'missing', 'ontbreekt', 'manquant', 'chybí', 'brak', 'em falta', 'mancante',
                       'не указан', 'не вказано', 'falta'),
    'dw_why_abs': ('vollständiger Pfad nötig (ab /)', 'full path required (from /)', 'volledig pad nodig (vanaf /)',
                   'chemin complet requis (depuis /)', 'nutná úplná cesta (od /)', 'wymagana pełna ścieżka (od /)',
                   'é preciso o caminho completo (a partir de /)', 'serve il percorso completo (da /)',
                   'нужен полный путь (от /)', 'потрібен повний шлях (від /)',
                   'se necesita la ruta completa (desde /)'),
    'dw_why_forbidden': ('„{}“ ist nicht erlaubt', '"{}" is not allowed', '"{}" is niet toegestaan',
                         '« {} » n’est pas autorisé', '„{}“ není povoleno', '„{}” jest niedozwolony',
                         '«{}» não é permitido', '«{}» non è consentito', '«{}» не допускается',
                         '«{}» не дозволено', '«{}» no está permitido'),
    'dw_why_not_found': ('Datei nicht gefunden', 'file not found', 'bestand niet gevonden', 'fichier introuvable',
                         'soubor nenalezen', 'nie znaleziono pliku', 'ficheiro não encontrado', 'file non trovato',
                         'файл не найден', 'файл не знайдено', 'archivo no encontrado'),
    'dw_why_not_exec': ('Datei ist nicht ausführbar', 'file is not executable', 'bestand is niet uitvoerbaar',
                        'le fichier n’est pas exécutable', 'soubor není spustitelný', 'plik nie jest wykonywalny',
                        'o ficheiro não é executável', 'il file non è eseguibile', 'файл не исполняемый',
                        'файл не виконуваний', 'el archivo no es ejecutable'),
    'dw_why_world_write': ('jeder darf das Programm ändern – so startet PoPT es nicht',
                           'anyone may change the program – PoPT does not start it like this',
                           'iedereen mag het programma wijzigen – zo start PoPT het niet',
                           'tout le monde peut modifier le programme – PoPT ne le lance pas ainsi',
                           'program smí měnit kdokoli – takto ho PoPT nespustí',
                           'każdy może zmienić program – PoPT go tak nie uruchomi',
                           'qualquer um pode alterar o programa – assim o PoPT não o inicia',
                           'chiunque può modificare il programma – così PoPT non lo avvia',
                           'программу может изменить любой – так PoPT её не запустит',
                           'програму може змінити будь-хто – так PoPT її не запустить',
                           'cualquiera puede cambiar el programa – así PoPT no lo inicia'),
    'dw_why_folder_write': ('jeder darf in den Ordner des Programms schreiben (es könnte ausgetauscht werden)',
                            'anyone may write to the folder of the program (it could be swapped)',
                            'iedereen mag in de map van het programma schrijven (het kan worden vervangen)',
                            'tout le monde peut écrire dans le dossier du programme (il pourrait être remplacé)',
                            'do složky programu smí zapisovat kdokoli (mohl by být vyměněn)',
                            'każdy może pisać do folderu programu (można go podmienić)',
                            'qualquer um pode escrever na pasta do programa (pode ser trocado)',
                            'chiunque può scrivere nella cartella del programma (potrebbe essere sostituito)',
                            'в папку программы может писать любой (её могут подменить)',
                            'до теки програми може писати будь-хто (її можуть підмінити)',
                            'cualquiera puede escribir en la carpeta del programa (podría sustituirse)'),
    'dw_why_not_file': ('keine normale Datei (Link oder Ordner)', 'not a plain file (link or folder)',
                        'geen gewoon bestand (koppeling of map)', 'pas un fichier ordinaire (lien ou dossier)',
                        'není běžný soubor (odkaz nebo složka)', 'to nie zwykły plik (dowiązanie lub folder)',
                        'não é um ficheiro normal (ligação ou pasta)',
                        'non è un file normale (collegamento o cartella)',
                        'не обычный файл (ссылка или папка)', 'не звичайний файл (посилання або тека)',
                        'no es un archivo normal (enlace o carpeta)'),
    'dw_why_too_large': ('Datei zu groß', 'file too large', 'bestand te groot', 'fichier trop volumineux',
                         'soubor je příliš velký', 'plik jest za duży', 'ficheiro demasiado grande',
                         'file troppo grande',
                         'файл слишком большой', 'файл завеликий', 'archivo demasiado grande'),
    'dw_why_not_readable': ('nicht lesbar', 'not readable', 'niet leesbaar', 'illisible', 'nelze číst',
                            'nie można odczytać', 'não legível', 'non leggibile', 'не читается', 'не читається',
                            'no se puede leer'),
    'dw_why_mycall': ('Rufzeichen des Ports fehlt oder ist ungültig', 'callsign of the port missing or invalid',
                      'roepnaam van de poort ontbreekt of is ongeldig', 'indicatif du port manquant ou invalide',
                      'volací znak portu chybí nebo je neplatný', 'brak znaku portu lub jest nieprawidłowy',
                      'indicativo da porta em falta ou inválido', 'nominativo della porta mancante o non valido',
                      'позывной порта не задан или неверен', 'позивний порту не задано або він хибний',
                      'falta el indicativo del puerto o no es válido'),
    'dw_why_kiss_port': ('TCP-Port des Ports nötig ({}–{}, Dire Wolf nimmt keinen anderen)',
                         'TCP port of the port required ({}–{}, Dire Wolf takes no other)',
                         'TCP-poort van de poort nodig ({}–{}, Dire Wolf neemt geen andere)',
                         'port TCP du port requis ({}–{}, Dire Wolf n’en accepte pas d’autre)',
                         'nutný TCP port portu ({}–{}, Dire Wolf jiný nebere)',
                         'wymagany port TCP portu ({}–{}, Dire Wolf nie przyjmie innego)',
                         'é preciso a porta TCP da porta ({}–{}, o Dire Wolf não aceita outra)',
                         'serve la porta TCP della porta ({}–{}, Dire Wolf non ne accetta altre)',
                         'нужен TCP-порт порта ({}–{}, другой Dire Wolf не примет)',
                         'потрібен TCP-порт порту ({}–{}, іншого Dire Wolf не прийме)',
                         'se necesita el puerto TCP del puerto ({}–{}, Dire Wolf no acepta otro)'),
    'dw_why_kiss_any': ('0 (aus der direwolf.conf) oder 1–65535', '0 (from direwolf.conf) or 1–65535',
                        '0 (uit direwolf.conf) of 1–65535', '0 (depuis direwolf.conf) ou 1–65535',
                        '0 (z direwolf.conf) nebo 1–65535', '0 (z direwolf.conf) lub 1–65535',
                        '0 (do direwolf.conf) ou 1–65535', '0 (da direwolf.conf) o 1–65535',
                        '0 (из direwolf.conf) или 1–65535', '0 (з direwolf.conf) або 1–65535',
                        '0 (de direwolf.conf) o 1–65535'),
    'dw_why_conf_tx': ('Zeile {}: {} – Dire Wolf sendet dann selbst, Rahmen kommen evtl. doppelt',
                       'line {}: {} – Dire Wolf then sends itself, frames may go out twice',
                       'regel {}: {} – Dire Wolf zendt dan zelf, frames gaan mogelijk dubbel uit',
                       'ligne {} : {} – Dire Wolf émet alors lui-même, des trames peuvent partir deux fois',
                       'řádek {}: {} – Dire Wolf pak vysílá sám, rámce mohou odejít dvakrát',
                       'wiersz {}: {} – Dire Wolf nadaje wtedy sam, ramki mogą wyjść podwójnie',
                       'linha {}: {} – o Dire Wolf emite então por si, as tramas podem sair duas vezes',
                       'riga {}: {} – Dire Wolf trasmette allora da sé, i frame possono uscire due volte',
                       'строка {}: {} – Dire Wolf тогда передаёт сам, кадры могут уйти дважды',
                       'рядок {}: {} – Dire Wolf тоді передає сам, кадри можуть піти двічі',
                       'línea {}: {} – Dire Wolf emite entonces por sí mismo, las tramas pueden salir dos veces'),
    'dw_why_conf_kiss_off': ('KISSPORT 0 – kein KISS-TCP-Port, PoPT kann sich nicht verbinden',
                             'KISSPORT 0 – no KISS TCP port, PoPT cannot connect',
                             'KISSPORT 0 – geen KISS-TCP-poort, PoPT kan niet verbinden',
                             'KISSPORT 0 – pas de port TCP KISS, PoPT ne peut pas se connecter',
                             'KISSPORT 0 – žádný port KISS TCP, PoPT se nemůže připojit',
                             'KISSPORT 0 – brak portu KISS TCP, PoPT nie może się połączyć',
                             'KISSPORT 0 – sem porta KISS TCP, o PoPT não consegue ligar-se',
                             'KISSPORT 0 – nessuna porta KISS TCP, PoPT non può collegarsi',
                             'KISSPORT 0 – нет TCP-порта KISS, PoPT не может подключиться',
                             'KISSPORT 0 – немає TCP-порту KISS, PoPT не може під’єднатися',
                             'KISSPORT 0 – sin puerto KISS TCP, PoPT no puede conectarse'),
    'dw_why_conf_kiss_range': ('KISSPORT {} – Dire Wolf nimmt nur {}–{} und öffnet sonst 8001',
                               'KISSPORT {} – Dire Wolf takes only {}–{} and opens 8001 instead',
                               'KISSPORT {} – Dire Wolf neemt alleen {}–{} en opent anders 8001',
                               'KISSPORT {} – Dire Wolf n’accepte que {}–{} et ouvre sinon 8001',
                               'KISSPORT {} – Dire Wolf bere jen {}–{}, jinak otevře 8001',
                               'KISSPORT {} – Dire Wolf przyjmuje tylko {}–{}, inaczej otwiera 8001',
                               'KISSPORT {} – o Dire Wolf só aceita {}–{} e abre 8001 em vez disso',
                               'KISSPORT {} – Dire Wolf accetta solo {}–{} e altrimenti apre 8001',
                               'KISSPORT {} – Dire Wolf принимает только {}–{} и иначе открывает 8001',
                               'KISSPORT {} – Dire Wolf приймає лише {}–{} і інакше відкриває 8001',
                               'KISSPORT {} – Dire Wolf solo acepta {}–{} y si no abre 8001'),
    'dw_why_kiss_differs': ('{} weicht von KISSPORT {} in der direwolf.conf ab',
                            '{} differs from KISSPORT {} in direwolf.conf',
                            '{} wijkt af van KISSPORT {} in direwolf.conf',
                            '{} diffère de KISSPORT {} dans direwolf.conf',
                            '{} se liší od KISSPORT {} v direwolf.conf',
                            '{} różni się od KISSPORT {} w direwolf.conf',
                            '{} difere de KISSPORT {} no direwolf.conf',
                            '{} è diverso da KISSPORT {} in direwolf.conf',
                            '{} отличается от KISSPORT {} в direwolf.conf',
                            '{} відрізняється від KISSPORT {} у direwolf.conf',
                            '{} difiere de KISSPORT {} en direwolf.conf'),
    'dw_why_dcd_gpio': ('-1 (aus) oder GPIO-Nummer 0–999', '-1 (off) or GPIO number 0–999',
                        '-1 (uit) of GPIO-nummer 0–999', '-1 (désactivé) ou numéro GPIO 0–999',
                        '-1 (vypnuto) nebo číslo GPIO 0–999', '-1 (wył.) lub numer GPIO 0–999',
                        '-1 (desligado) ou número GPIO 0–999', '-1 (spento) o numero GPIO 0–999',
                        '-1 (выкл.) или номер GPIO 0–999', '-1 (вимк.) або номер GPIO 0–999',
                        '-1 (apagado) o número GPIO 0–999'),
    'dw_why_range': ('erlaubt: {}–{}', 'allowed: {}–{}', 'toegestaan: {}–{}', 'autorisé : {}–{}',
                     'povoleno: {}–{}', 'dozwolone: {}–{}', 'permitido: {}–{}', 'consentito: {}–{}',
                     'допустимо: {}–{}', 'допустимо: {}–{}', 'permitido: {}–{}'),
    'dw_why_gpio_linux': ('GPIO nur unter Linux', 'GPIO only on Linux', 'GPIO alleen onder Linux',
                          'GPIO uniquement sous Linux', 'GPIO jen v Linuxu', 'GPIO tylko w Linuksie',
                          'GPIO só em Linux', 'GPIO solo su Linux', 'GPIO только в Linux', 'GPIO лише в Linux',
                          'GPIO solo en Linux'),
    'dw_why_same_gpio': ('gleicher GPIO wie PTT', 'same GPIO as PTT', 'zelfde GPIO als PTT',
                         'même GPIO que le PTT', 'stejné GPIO jako PTT', 'ten sam GPIO co PTT',
                         'o mesmo GPIO que o PTT', 'stesso GPIO del PTT', 'тот же GPIO, что и PTT',
                         'той самий GPIO, що й PTT', 'el mismo GPIO que el PTT'),
    'dw_why_fx25': ('0 (aus), 16, 32 oder 64', '0 (off), 16, 32 or 64', '0 (uit), 16, 32 of 64',
                    '0 (désactivé), 16, 32 ou 64', '0 (vypnuto), 16, 32 nebo 64', '0 (wył.), 16, 32 lub 64',
                    '0 (desligado), 16, 32 ou 64', '0 (spento), 16, 32 o 64', '0 (выкл.), 16, 32 или 64',
                    '0 (вимк.), 16, 32 або 64', '0 (apagado), 16, 32 o 64'),
    'dw_why_il2p': ('-1 (aus), 0 oder 1', '-1 (off), 0 or 1', '-1 (uit), 0 of 1', '-1 (désactivé), 0 ou 1',
                    '-1 (vypnuto), 0 nebo 1', '-1 (wył.), 0 lub 1', '-1 (desligado), 0 ou 1', '-1 (spento), 0 o 1',
                    '-1 (выкл.), 0 или 1', '-1 (вимк.), 0 або 1', '-1 (apagado), 0 o 1'),
    'dw_why_fec_both': ('FX.25 und IL2P zusammen geht nicht', 'FX.25 and IL2P together are not possible',
                        'FX.25 en IL2P samen kan niet', 'FX.25 et IL2P ensemble est impossible',
                        'FX.25 a IL2P zároveň nejde', 'FX.25 i IL2P razem są niemożliwe',
                        'FX.25 e IL2P em conjunto não é possível', 'FX.25 e IL2P insieme non è possibile',
                        'FX.25 и IL2P вместе невозможно', 'FX.25 та IL2P разом неможливо',
                        'FX.25 e IL2P juntos no es posible'),
    'dw_why_serial': ('serielle Schnittstelle nötig, z. B. /dev/ttyUSB0 oder COM3',
                      'serial port required, e.g. /dev/ttyUSB0 or COM3',
                      'seriële poort nodig, bijv. /dev/ttyUSB0 of COM3',
                      'port série requis, p. ex. /dev/ttyUSB0 ou COM3',
                      'nutný sériový port, např. /dev/ttyUSB0 nebo COM3',
                      'wymagany port szeregowy, np. /dev/ttyUSB0 lub COM3',
                      'é precisa uma porta série, p. ex. /dev/ttyUSB0 ou COM3',
                      'serve una porta seriale, p. es. /dev/ttyUSB0 o COM3',
                      'нужен последовательный порт, напр. /dev/ttyUSB0 или COM3',
                      'потрібен послідовний порт, напр. /dev/ttyUSB0 або COM3',
                      'se necesita un puerto serie, p. ej. /dev/ttyUSB0 o COM3'),
    'dw_why_hidraw': ('/dev/hidrawN oder leer (automatisch)', '/dev/hidrawN or empty (automatic)',
                      '/dev/hidrawN of leeg (automatisch)', '/dev/hidrawN ou vide (automatique)',
                      '/dev/hidrawN nebo prázdné (automaticky)', '/dev/hidrawN lub puste (automatycznie)',
                      '/dev/hidrawN ou vazio (automático)', '/dev/hidrawN o vuoto (automatico)',
                      '/dev/hidrawN или пусто (автоматически)', '/dev/hidrawN або порожньо (автоматично)',
                      '/dev/hidrawN o vacío (automático)'),
    'dw_why_adevice': ('Audiogerät wie plughw:1,0 oder stdin (Buchstaben, Ziffern, : , . _ - =)',
                       'audio device like plughw:1,0 or stdin (letters, digits, : , . _ - =)',
                       'audioapparaat zoals plughw:1,0 of stdin (letters, cijfers, : , . _ - =)',
                       'périphérique audio comme plughw:1,0 ou stdin (lettres, chiffres, : , . _ - =)',
                       'zvukové zařízení jako plughw:1,0 nebo stdin (písmena, číslice, : , . _ - =)',
                       'urządzenie audio jak plughw:1,0 lub stdin (litery, cyfry, : , . _ - =)',
                       'dispositivo de áudio como plughw:1,0 ou stdin (letras, algarismos, : , . _ - =)',
                       'dispositivo audio come plughw:1,0 o stdin (lettere, cifre, : , . _ - =)',
                       'аудиоустройство вида plughw:1,0 или stdin (буквы, цифры, : , . _ - =)',
                       'аудіопристрій на зразок plughw:1,0 або stdin (літери, цифри, : , . _ - =)',
                       'dispositivo de audio como plughw:1,0 o stdin (letras, dígitos, : , . _ - =)'),
    'dw_why_adevice_out': ('Audiogerät wie plughw:2,0 oder leer (wie RX)', 'audio device like plughw:2,0 or empty '
                           '(same as RX)', 'audioapparaat zoals plughw:2,0 of leeg (zelfde als RX)',
                           'périphérique audio comme plughw:2,0 ou vide (comme RX)',
                           'zvukové zařízení jako plughw:2,0 nebo prázdné (jako RX)',
                           'urządzenie audio jak plughw:2,0 lub puste (jak RX)',
                           'dispositivo de áudio como plughw:2,0 ou vazio (como RX)',
                           'dispositivo audio come plughw:2,0 o vuoto (come RX)',
                           'аудиоустройство вида plughw:2,0 или пусто (как RX)',
                           'аудіопристрій на зразок plughw:2,0 або порожньо (як RX)',
                           'dispositivo de audio como plughw:2,0 o vacío (como RX)'),
    'dw_why_name': ('nur Buchstaben, Ziffern, _ und -, 1–32 Zeichen', "only letters, digits, _ and -, 1–32 characters",
                    'alleen letters, cijfers, _ en -, 1–32 tekens',
                    'seulement lettres, chiffres, _ et -, 1–32 caractères',
                    'jen písmena, číslice, _ a -, 1–32 znaků', 'tylko litery, cyfry, _ i -, 1–32 znaki',
                    'só letras, algarismos, _ e -, 1–32 caracteres', 'solo lettere, cifre, _ e -, 1–32 caratteri',
                    'только буквы, цифры, _ и -, 1–32 знака', 'лише літери, цифри, _ і -, 1–32 знаки',
                    'solo letras, dígitos, _ y -, 1–32 caracteres'),
    'dw_why_backoff': ('1 bis 8 Wartezeiten (s), mit Komma getrennt', '1 to 8 waits (s), separated by commas',
                       '1 tot 8 wachttijden (s), gescheiden door komma’s',
                       '1 à 8 attentes (s), séparées par des virgules', '1 až 8 čekání (s), oddělená čárkou',
                       '1 do 8 czasów oczekiwania (s), oddzielonych przecinkami',
                       '1 a 8 esperas (s), separadas por vírgulas', 'da 1 a 8 attese (s), separate da virgole',
                       'от 1 до 8 пауз (с) через запятую', 'від 1 до 8 пауз (с) через кому',
                       '1 a 8 esperas (s), separadas por comas'),
    'dw_why_ctrl': ('Steuerzeichen sind nicht erlaubt', 'control characters are not allowed',
                    'stuurtekens zijn niet toegestaan', 'caractères de contrôle non autorisés',
                    'řídicí znaky nejsou povoleny', 'znaki sterujące są niedozwolone',
                    'caracteres de controlo não são permitidos', 'caratteri di controllo non consentiti',
                    'управляющие символы не допускаются', 'керівні символи не дозволені',
                    'no se permiten caracteres de control'),
    'dw_why_dash_c': ('-c setzt PoPT selbst (direwolf.conf)', '-c is set by PoPT itself (direwolf.conf)',
                      '-c zet PoPT zelf (direwolf.conf)', '-c est défini par PoPT lui-même (direwolf.conf)',
                      '-c nastavuje PoPT sám (direwolf.conf)', '-c ustawia sam PoPT (direwolf.conf)',
                      '-c é definido pelo próprio PoPT (direwolf.conf)', '-c lo imposta PoPT stesso (direwolf.conf)',
                      '-c задаёт сам PoPT (direwolf.conf)', '-c задає сам PoPT (direwolf.conf)',
                      '-c lo pone PoPT mismo (direwolf.conf)'),
    'dw_why_number': ('Zahl nötig', 'number required', 'getal nodig', 'nombre requis', 'nutné číslo',
                      'wymagana liczba', 'é preciso um número', 'serve un numero', 'нужно число',
                      'потрібне число', 'se necesita un número'),
    'dw_why_one_of': ('erlaubt: {}', 'allowed: {}', 'toegestaan: {}', 'autorisé : {}', 'povoleno: {}',
                      'dozwolone: {}', 'permitido: {}', 'consentito: {}', 'допустимо: {}', 'допустимо: {}',
                      'permitido: {}'),
    'dw_why_either': ('{} oder {}', '{} or {}', '{} of {}', '{} ou {}', '{} nebo {}', '{} lub {}', '{} ou {}',
                      '{} o {}', '{} или {}', '{} або {}', '{} o {}'),
    'dw_why_value': ('Wert ungültig', 'invalid value', 'ongeldige waarde', 'valeur invalide', 'neplatná hodnota',
                     'nieprawidłowa wartość', 'valor inválido', 'valore non valido', 'недопустимое значение',
                     'неприпустиме значення', 'valor no válido'),
    'dw_why_check_failed': ('Prüfung gerade nicht möglich, wird wiederholt', 'check not possible right now, '
                            'it is repeated', 'controle nu niet mogelijk, wordt herhaald',
                            'vérification impossible pour l’instant, elle est relancée',
                            'kontrola teď není možná, opakuje se',
                            'sprawdzenie chwilowo niemożliwe, zostanie powtórzone',
                            'verificação impossível de momento, é repetida',
                            'controllo al momento impossibile, viene ripetuto',
                            'проверка сейчас невозможна, будет повторена',
                            'перевірка зараз неможлива, її буде повторено',
                            'comprobación no posible ahora, se repite'),
    'dw_chk_more': ('{} weitere Hinweise', '{} more hints', 'nog {} opmerkingen', '{} autres remarques',
                    'dalších {} upozornění', 'jeszcze {} uwag', 'mais {} avisos', 'altri {} avvisi',
                    'ещё подсказок: {}', 'ще підказок: {}', '{} avisos más'),
    'dw_chk_more_err': ('{} weitere, davon {} Fehler', '{} more, {} of them errors', 'nog {}, waarvan {} fouten',
                        '{} autres, dont {} erreurs', 'dalších {}, z toho {} chyb', 'jeszcze {}, w tym {} błędów',
                        'mais {}, dos quais {} erros', 'altri {}, di cui {} errori', 'ещё {}, из них ошибок: {}',
                        'ще {}, з них помилок: {}', '{} más, {} de ellos errores'),
    'dw_chk_all': ('Alle anzeigen …', 'Show all …', 'Alles tonen …', 'Tout afficher …', 'Zobrazit vše …',
                   'Pokaż wszystkie …', 'Mostrar tudo …', 'Mostra tutto …', 'Показать все …', 'Показати всі …',
                   'Mostrar todo …'),
    # KOORDINATION>DIREWOLF-65: short label of the port's short name in the header (the long text is its tooltip)
    'port_name_short': ('Kürzel (max. 4):', 'Short name (max. 4):', 'Korte naam (max. 4):', 'Nom court (max. 4) :',
                        'Zkratka (max. 4):', 'Skrót (maks. 4):', 'Nome curto (máx. 4):', 'Nome breve (max. 4):',
                        'Краткое имя (макс. 4):', 'Коротка назва (макс. 4):', 'Nombre corto (máx. 4):'),
    # KOORDINATION>DIREWOLF-66: the inner tabs of the port (group titles dw_grp_gen / dw_grp_status stay)
    'dw_tab_gen': ('direwolf.conf',) * 11,
    'port_tab_expert': ('Experte', 'Expert', 'Expert', 'Expert', 'Expert', 'Ekspert', 'Perito', 'Esperto', 'Эксперт',
                        'Експерт', 'Experto'),
    'dw_tab_status': ('Zustand', 'Status', 'Status', 'État', 'Stav', 'Stan', 'Estado', 'Stato', 'Статус', 'Стан',
                      'Estado'),
    'dw_chk_title': ('Prüfung des Dire-Wolf-Ports', 'Check of the Dire Wolf port', 'Controle van de Dire Wolf-poort',
                     'Vérification du port Dire Wolf', 'Kontrola portu Dire Wolf', 'Sprawdzenie portu Dire Wolf',
                     'Verificação da porta Dire Wolf', 'Controllo della porta Dire Wolf', 'Проверка порта Dire Wolf',
                     'Перевірка порту Dire Wolf', 'Comprobación del puerto Dire Wolf'),
}
# R83 N2 (P182 A): the TX lock between Dire Wolf ports - its dialog (button on the status tab); DE, EN, NL, FR, CZ,
# PL, PT, IT, RU, UA, ESP
# R83 N3: carrier protection - field on the AX.25 page, the state dialog (gui/settings/port_settings/carrier_views)
_CHECK_TEXTS.update({
    't2e_carrier_max': ('Träger max.', 'Carrier max', 'Draaggolf max.', 'Porteuse max', 'Nosná max.', 'Nośna maks.',
                        'Portadora máx.', 'Portante max', 'Несущая макс.', 'Несуча макс.', 'Portadora máx.'),
    't2e_carrier_max_tip': (
        'Dauerträger-Schutz: Sendet der Port länger als so viele Sekunden am Stück, hört PoPT auf zu liefern und '
        'lässt das Gerät die PTT loslassen (eigener Dire Wolf: Neustart, 6PACK: Neusynchronisation). 60 s Pause; '
        'nach 3 Auslösungen in 10 min bleibt der Port gesperrt, bis der Sysop ihn freigibt. Ab Werk 60. 0 = aus, '
        'sonst 5 bis 600.',
        'Carrier protection: if the port transmits longer than this many seconds in one go, PoPT stops delivering '
        'and makes the device let the PTT go (own Dire Wolf: restart, 6PACK: resync). 60 s pause; after 3 trips in '
        '10 min the port stays locked until the sysop releases it. Factory 60. 0 = off, else 5 to 600.',
        'Bescherming tegen continue draaggolf: zendt de poort langer dan zoveel seconden achter elkaar, dan stopt '
        'PoPT met leveren en laat het apparaat de PTT los (eigen Dire Wolf: herstart, 6PACK: hersynchronisatie). '
        '60 s pauze; na 3 keer in 10 min blijft de poort geblokkeerd tot de sysop hem vrijgeeft. Standaard 60. '
        '0 = uit, anders 5 tot 600.',
        'Protection contre la porteuse continue : si le port émet plus de ce nombre de secondes d’affilée, PoPT '
        'cesse de livrer et fait relâcher le PTT (Dire Wolf propre : redémarrage, 6PACK : resynchronisation). '
        'Pause de 60 s ; après 3 déclenchements en 10 min le port reste bloqué jusqu’à libération par le sysop. '
        'Par défaut 60. 0 = arrêt, sinon 5 à 600.',
        'Ochrana proti trvalé nosné: vysílá-li port déle než tolik sekund v kuse, PoPT přestane dodávat a nechá '
        'zařízení pustit PTT (vlastní Dire Wolf: restart, 6PACK: nová synchronizace). Pauza 60 s; po 3 spuštěních '
        'za 10 min zůstane port zablokován, dokud ho sysop neuvolní. Výchozí 60. 0 = vypnuto, jinak 5 až 600.',
        'Ochrona przed ciągłą nośną: jeśli port nadaje dłużej niż tyle sekund bez przerwy, PoPT przestaje '
        'dostarczać i każe urządzeniu puścić PTT (własny Dire Wolf: restart, 6PACK: resynchronizacja). 60 s '
        'przerwy; po 3 zadziałaniach w 10 min port zostaje zablokowany, aż sysop go zwolni. Domyślnie 60. '
        '0 = wył., poza tym 5 do 600.',
        'Proteção contra portadora contínua: se a porta transmitir mais do que estes segundos seguidos, o PoPT '
        'deixa de entregar e faz o aparelho largar o PTT (Dire Wolf próprio: reinício, 6PACK: ressincronização). '
        'Pausa de 60 s; após 3 disparos em 10 min a porta fica bloqueada até o sysop a libertar. Padrão 60. '
        '0 = desligado, senão 5 a 600.',
        'Protezione dalla portante continua: se la porta trasmette più di questi secondi di fila, PoPT smette di '
        'consegnare e fa rilasciare il PTT (Dire Wolf proprio: riavvio, 6PACK: risincronizzazione). Pausa di 60 s; '
        'dopo 3 interventi in 10 min la porta resta bloccata finché il sysop la sblocca. Predefinito 60. '
        '0 = spento, altrimenti da 5 a 600.',
        'Защита от постоянной несущей: если порт передаёт дольше стольких секунд подряд, PoPT прекращает подачу и '
        'заставляет устройство отпустить PTT (свой Dire Wolf: перезапуск, 6PACK: ресинхронизация). Пауза 60 с; '
        'после 3 срабатываний за 10 мин порт заблокирован, пока сисоп его не разблокирует. По умолчанию 60. '
        '0 = выкл., иначе от 5 до 600.',
        'Захист від постійної несучої: якщо порт передає довше стількох секунд поспіль, PoPT припиняє подачу й '
        'змушує пристрій відпустити PTT (свій Dire Wolf: перезапуск, 6PACK: ресинхронізація). Пауза 60 с; після '
        '3 спрацювань за 10 хв порт заблоковано, доки сисоп його не розблокує. Типово 60. 0 = вимк., інакше від 5 '
        'до 600.',
        'Protección contra portadora continua: si el puerto transmite más de estos segundos seguidos, PoPT deja de '
        'entregar y hace que el equipo suelte el PTT (Dire Wolf propio: reinicio, 6PACK: resincronización). Pausa '
        'de 60 s; tras 3 disparos en 10 min el puerto queda bloqueado hasta que el sysop lo libere. Por defecto '
        '60. 0 = apagado, si no 5 a 600.'),
    't2e_err_carrier': ('Träger max.: 0 (aus) oder {} bis {} s', 'Carrier max: 0 (off) or {} to {} s',
                        'Draaggolf max.: 0 (uit) of {} tot {} s', 'Porteuse max : 0 (arrêt) ou {} à {} s',
                        'Nosná max.: 0 (vyp.) nebo {} až {} s', 'Nośna maks.: 0 (wył.) lub {} do {} s',
                        'Portadora máx.: 0 (desligado) ou {} a {} s', 'Portante max: 0 (spento) o da {} a {} s',
                        'Несущая макс.: 0 (выкл.) или от {} до {} с', 'Несуча макс.: 0 (вимк.) або від {} до {} с',
                        'Portadora máx.: 0 (apagado) o {} a {} s'),
    'cg_btn': ('Zustand …', 'State …', 'Toestand …', 'État …', 'Stav …', 'Stan …', 'Estado …', 'Stato …',
               'Статус …', 'Стан …', 'Estado …'),    # RU short: GCV-85, the AX.25 page at 1200x660
    'cg_title': ('Dauerträger-Schutz', 'Carrier protection', 'Bescherming draaggolf', 'Protection porteuse',
                 'Ochrana nosné', 'Ochrona nośnej', 'Proteção da portadora', 'Protezione portante',
                 'Защита от несущей', 'Захист від несучої', 'Protección de portadora'),
    'cg_intro': (
        'Sendet ein Port länger als sein Wert „Träger max.“ am Stück, stoppt PoPT das Senden für 60 s. Nach 3 '
        'Auslösungen in 10 min bleibt der Port gesperrt, bis du ihn hier freigibst.',
        'If a port transmits longer than its "Carrier max" in one go, PoPT stops sending for 60 s. After 3 trips '
        'in 10 min the port stays locked until you release it here.',
        'Zendt een poort langer dan zijn „Draaggolf max.” achter elkaar, dan stopt PoPT het zenden 60 s. Na 3 keer '
        'in 10 min blijft de poort geblokkeerd tot je hem hier vrijgeeft.',
        'Si un port émet plus longtemps que sa « Porteuse max » d’affilée, PoPT arrête l’émission 60 s. Après 3 '
        'déclenchements en 10 min le port reste bloqué jusqu’à ce que tu le libères ici.',
        'Vysílá-li port déle než jeho „Nosná max.“ v kuse, PoPT zastaví vysílání na 60 s. Po 3 spuštěních za '
        '10 min zůstane port zablokován, dokud ho zde neuvolníš.',
        'Jeśli port nadaje dłużej niż jego „Nośna maks.” bez przerwy, PoPT zatrzymuje nadawanie na 60 s. Po 3 '
        'zadziałaniach w 10 min port pozostaje zablokowany, aż go tu zwolnisz.',
        'Se uma porta transmitir mais do que a sua „Portadora máx.” seguida, o PoPT para o envio 60 s. Após 3 '
        'disparos em 10 min a porta fica bloqueada até a libertares aqui.',
        'Se una porta trasmette più a lungo della sua «Portante max» di fila, PoPT ferma l’invio per 60 s. Dopo 3 '
        'interventi in 10 min la porta resta bloccata finché non la sblocchi qui.',
        'Если порт передаёт дольше своего «Несущая макс.» подряд, PoPT останавливает передачу на 60 с. После 3 '
        'срабатываний за 10 мин порт заблокирован, пока ты не разблокируешь его здесь.',
        'Якщо порт передає довше свого «Несуча макс.» поспіль, PoPT зупиняє передачу на 60 с. Після 3 спрацювань '
        'за 10 хв порт заблоковано, доки ти не розблокуєш його тут.',
        'Si un puerto transmite más que su «Portadora máx.» seguida, PoPT detiene el envío 60 s. Tras 3 disparos '
        'en 10 min el puerto queda bloqueado hasta que lo liberes aquí.'),
    'cg_reload': ('Neu lesen', 'Read again', 'Opnieuw lezen', 'Relire', 'Načíst znovu', 'Odczytaj ponownie',
                  'Ler de novo', 'Rileggi', 'Прочитать снова', 'Прочитати знову', 'Leer de nuevo'),
    'cg_loading': ('Lese den Zustand …', 'Reading the state …', 'Toestand lezen …', 'Lecture de l’état …',
                   'Čtu stav …', 'Odczyt stanu …', 'A ler o estado …', 'Lettura dello stato …',
                   'Читаю состояние …', 'Читаю стан …', 'Leyendo el estado …'),
    'cg_none': ('Kein laufender Port mit Dauerträger-Schutz.', 'No running port with carrier protection.',
                'Geen lopende poort met bescherming.', 'Aucun port actif avec protection.',
                'Žádný běžící port s ochranou.', 'Brak działającego portu z ochroną.',
                'Nenhuma porta ativa com proteção.', 'Nessuna porta attiva con protezione.',
                'Нет работающего порта с защитой.', 'Немає робочого порту із захистом.',
                'Ningún puerto activo con protección.'),
    'cg_no_core': ('Keine Verbindung zum Kern.', 'No connection to the core.', 'Geen verbinding met de kern.',
                   'Pas de connexion au cœur.', 'Žádné spojení s jádrem.', 'Brak połączenia z rdzeniem.',
                   'Sem ligação ao núcleo.', 'Nessuna connessione al nucleo.', 'Нет связи с ядром.',
                   'Немає зв’язку з ядром.', 'Sin conexión con el núcleo.'),
    'cg_refused': ('Abgelehnt: {}', 'Refused: {}', 'Geweigerd: {}', 'Refusé : {}', 'Odmítnuto: {}', 'Odrzucono: {}',
                   'Recusado: {}', 'Rifiutato: {}', 'Отклонено: {}', 'Відхилено: {}', 'Rechazado: {}'),
    'cg_release': ('Freigeben', 'Release', 'Vrijgeven', 'Libérer', 'Uvolnit', 'Zwolnij', 'Libertar', 'Sblocca',
                   'Разблокировать', 'Розблокувати', 'Liberar'),
    'cg_released': ('Port {} freigegeben.', 'Port {} released.', 'Poort {} vrijgegeven.', 'Port {} libéré.',
                    'Port {} uvolněn.', 'Port {} zwolniony.', 'Porta {} libertada.', 'Porta {} sbloccata.',
                    'Порт {} разблокирован.', 'Порт {} розблоковано.', 'Puerto {} liberado.'),
    'cg_st_off': ('aus', 'off', 'uit', 'arrêt', 'vypnuto', 'wył.', 'desligado', 'spento', 'выкл.', 'вимк.',
                  'apagado'),
    'cg_st_no_source': ('keine PTT-Quelle, kein Schutz', 'no PTT source, no protection', 'geen PTT-bron, geen '
                        'bescherming', 'pas de source PTT, pas de protection', 'žádný zdroj PTT, bez ochrany',
                        'brak źródła PTT, bez ochrony', 'sem fonte de PTT, sem proteção',
                        'nessuna sorgente PTT, nessuna protezione', 'нет источника PTT, нет защиты',
                        'немає джерела PTT, немає захисту', 'sin fuente de PTT, sin protección'),
    'cg_st_ok': ('an, {max_s} s ({source})', 'on, {max_s} s ({source})', 'aan, {max_s} s ({source})',
                 'actif, {max_s} s ({source})', 'zapnuto, {max_s} s ({source})', 'wł., {max_s} s ({source})',
                 'ligado, {max_s} s ({source})', 'attivo, {max_s} s ({source})', 'вкл., {max_s} с ({source})',
                 'увімк., {max_s} с ({source})', 'activo, {max_s} s ({source})'),
    'cg_st_check': ('ausgelöst, Gegenprobe läuft', 'tripped, counter-check running', 'geactiveerd, controle loopt',
                    'déclenché, contrôle en cours', 'spuštěno, kontrola běží', 'zadziałało, trwa sprawdzenie',
                    'disparado, verificação em curso', 'intervenuto, verifica in corso',
                    'сработала, идёт проверка', 'спрацювала, триває перевірка', 'disparado, comprobación en curso'),
    'cg_st_pause': ('Pause, sendet wieder in {pause_s} s ({trips} in 10 min)',
                    'pause, sends again in {pause_s} s ({trips} in 10 min)',
                    'pauze, zendt weer over {pause_s} s ({trips} in 10 min)',
                    'pause, émet à nouveau dans {pause_s} s ({trips} en 10 min)',
                    'pauza, vysílá znovu za {pause_s} s ({trips} za 10 min)',
                    'przerwa, nadaje znowu za {pause_s} s ({trips} w 10 min)',
                    'pausa, envia de novo em {pause_s} s ({trips} em 10 min)',
                    'pausa, trasmette di nuovo tra {pause_s} s ({trips} in 10 min)',
                    'пауза, снова передаёт через {pause_s} с ({trips} за 10 мин)',
                    'пауза, знову передає через {pause_s} с ({trips} за 10 хв)',
                    'pausa, envía de nuevo en {pause_s} s ({trips} en 10 min)'),
    'cg_st_locked': ('gesperrt nach {trips} Auslösungen, wartet auf Freigabe',
                     'locked after {trips} trips, waits for release',
                     'geblokkeerd na {trips} keer, wacht op vrijgave',
                     'bloqué après {trips} déclenchements, attend la libération',
                     'zablokováno po {trips} spuštěních, čeká na uvolnění',
                     'zablokowany po {trips} zadziałaniach, czeka na zwolnienie',
                     'bloqueada após {trips} disparos, aguarda libertação',
                     'bloccata dopo {trips} interventi, attende lo sblocco',
                     'заблокирован после {trips} срабатываний, ждёт разблокировки',
                     'заблоковано після {trips} спрацювань, чекає розблокування',
                     'bloqueado tras {trips} disparos, espera liberación'),
    'cg_src_dw': ('Dire Wolf', 'Dire Wolf', 'Dire Wolf', 'Dire Wolf', 'Dire Wolf', 'Dire Wolf', 'Dire Wolf',
                  'Dire Wolf', 'Dire Wolf', 'Dire Wolf', 'Dire Wolf'),
    'cg_src_gpio': ('PTT-GPIO', 'PTT GPIO', 'PTT-GPIO', 'GPIO PTT', 'GPIO PTT', 'GPIO PTT', 'GPIO PTT',
                    'GPIO PTT', 'GPIO PTT', 'GPIO PTT', 'GPIO PTT'),
    'cg_src_6pack': ('6PACK', '6PACK', '6PACK', '6PACK', '6PACK', '6PACK', '6PACK', '6PACK', '6PACK', '6PACK',
                     '6PACK'),
    'cg_src_none': ('–', '–', '–', '–', '–', '–', '–', '–', '–', '–', '–'),
    'cg_last': ('zuletzt {held_s} s, vor {min} min, {result}', 'last {held_s} s, {min} min ago, {result}',
                'laatst {held_s} s, {min} min geleden, {result}', 'dernier {held_s} s, il y a {min} min, {result}',
                'naposledy {held_s} s, před {min} min, {result}', 'ostatnio {held_s} s, {min} min temu, {result}',
                'último {held_s} s, há {min} min, {result}', 'ultimo {held_s} s, {min} min fa, {result}',
                'последний {held_s} с, {min} мин назад, {result}',
                'останній {held_s} с, {min} хв тому, {result}',
                'último {held_s} s, hace {min} min, {result}'),
    'cg_res_released': ('beendet', 'ended', 'beëindigd', 'terminée', 'ukončeno', 'zakończona', 'terminada',
                        'terminata', 'снята', 'знято', 'terminada'),
    'cg_res_failed': ('nicht beendet', 'not ended', 'niet beëindigd', 'non terminée', 'neukončeno',
                      'nie zakończona', 'não terminada', 'non terminata', 'не снята', 'не знято',
                      'no terminada'),
    'cg_res_open': ('Gegenprobe läuft', 'counter-check running', 'controle loopt', 'contrôle en cours',
                    'kontrola běží', 'trwa sprawdzenie', 'verificação em curso', 'verifica in corso',
                    'идёт проверка', 'триває перевірка', 'comprobación en curso'),
})
_CHECK_TEXTS.update({
    'dw_tl_btn': ('TX-Sperre …', 'TX lock …', 'TX-blokkering …', 'Verrou TX …', 'Blokace TX …', 'Blokada TX …',
                  'Bloqueio TX …', 'Blocco TX …', 'Блокировка TX …', 'Блокування TX …', 'Bloqueo TX …'),
    'dw_tl_title': ('TX-Sperre zwischen Dire-Wolf-Ports', 'TX lock between Dire Wolf ports',
                    'TX-blokkering tussen Dire Wolf-poorten', 'Verrou TX entre ports Dire Wolf',
                    'Blokace TX mezi porty Dire Wolf', 'Blokada TX między portami Dire Wolf',
                    'Bloqueio TX entre portas Dire Wolf', 'Blocco TX tra porte Dire Wolf',
                    'Блокировка TX между портами Dire Wolf', 'Блокування TX між портами Dire Wolf',
                    'Bloqueo TX entre puertos Dire Wolf'),
    'dw_tl_intro': (
        'Ein Port sendet nicht, solange ein anderer der Regel sendet oder empfängt. PoPT hält seine Frames so lange '
        'zurück. Ab Werk gibt es keine Regel, die Sperre ist aus.',
        'A port does not transmit while another port of the rule transmits or receives. PoPT holds its frames back '
        'meanwhile. Factory: no rule, the lock is off.',
        'Een poort zendt niet zolang een andere poort van de regel zendt of ontvangt. PoPT houdt zijn frames zolang '
        'vast. Af fabriek: geen regel, de blokkering is uit.',
        'Un port n’émet pas tant qu’un autre port de la règle émet ou reçoit. PoPT retient ses trames pendant ce '
        'temps. Par défaut : aucune règle, le verrou est désactivé.',
        'Port nevysílá, dokud jiný port pravidla vysílá nebo přijímá. PoPT mezitím jeho rámce zadrží. Z výroby: '
        'žádné pravidlo, blokace je vypnutá.',
        'Port nie nadaje, dopóki inny port reguły nadaje lub odbiera. PoPT wstrzymuje w tym czasie jego ramki. '
        'Fabrycznie: brak reguły, blokada wyłączona.',
        'Uma porta não transmite enquanto outra porta da regra transmite ou recebe. O PoPT retém as suas tramas '
        'entretanto. De fábrica: sem regra, o bloqueio está desligado.',
        'Una porta non trasmette mentre un’altra porta della regola trasmette o riceve. PoPT trattiene i suoi frame '
        'nel frattempo. Di fabbrica: nessuna regola, il blocco è spento.',
        'Порт не передаёт, пока другой порт правила передаёт или принимает. PoPT пока задерживает его кадры. '
        'Заводская настройка: правил нет, блокировка выключена.',
        'Порт не передає, поки інший порт правила передає або приймає. PoPT тим часом затримує його кадри. '
        'Заводське налаштування: правил немає, блокування вимкнено.',
        'Un puerto no transmite mientras otro puerto de la regla transmite o recibe. PoPT retiene sus tramas '
        'mientras tanto. De fábrica: sin regla, el bloqueo está apagado.'),
    'dw_tl_rules': ('Regeln', 'Rules', 'Regels', 'Règles', 'Pravidla', 'Reguły', 'Regras', 'Regole', 'Правила',
                    'Правила', 'Reglas'),
    'dw_tl_rule': ('Regel', 'Rule', 'Regel', 'Règle', 'Pravidlo', 'Reguła', 'Regra', 'Regola', 'Правило', 'Правило',
                   'Regla'),
    'dw_tl_none': ('Keine Regel – die Sperre ist aus.', 'No rule – the lock is off.',
                   'Geen regel – de blokkering is uit.', 'Aucune règle – le verrou est désactivé.',
                   'Žádné pravidlo – blokace je vypnutá.', 'Brak reguły – blokada wyłączona.',
                   'Sem regra – o bloqueio está desligado.', 'Nessuna regola – il blocco è spento.',
                   'Правил нет – блокировка выключена.', 'Правил немає – блокування вимкнено.',
                   'Sin regla – el bloqueo está apagado.'),
    'dw_tl_off': ('Regel aus', 'rule off', 'regel uit', 'règle désactivée', 'pravidlo vypnuto', 'reguła wyłączona',
                  'regra desligada', 'regola spenta', 'правило выключено', 'правило вимкнено', 'regla apagada'),
    'dw_tl_new': ('Neu', 'New', 'Nieuw', 'Nouvelle', 'Nové', 'Nowa', 'Nova', 'Nuova', 'Новое', 'Нове', 'Nueva'),
    'dw_tl_delete': ('Löschen', 'Delete', 'Verwijderen', 'Supprimer', 'Smazat', 'Usuń', 'Apagar', 'Elimina',
                     'Удалить', 'Видалити', 'Borrar'),
    'dw_tl_on': ('Regel an', 'Rule on', 'Regel aan', 'Règle active', 'Pravidlo zapnuto', 'Reguła włączona',
                 'Regra ligada', 'Regola attiva', 'Правило включено', 'Правило увімкнено', 'Regla activa'),
    'dw_tl_ports': ('Ports (2 bis 8):', 'Ports (2 to 8):', 'Poorten (2 tot 8):', 'Ports (2 à 8) :',
                    'Porty (2 až 8):', 'Porty (2 do 8):', 'Portas (2 a 8):', 'Porte (da 2 a 8):', 'Порты (2–8):',
                    'Порти (2–8):', 'Puertos (2 a 8):'),
    'dw_tl_noports': ('Kein Port mit einem Dire Wolf von PoPT – erst einen anlegen.',
                      'No port with a Dire Wolf of PoPT – set one up first.',
                      'Geen poort met een Dire Wolf van PoPT – maak er eerst een aan.',
                      'Aucun port avec un Dire Wolf de PoPT – créez-en d’abord un.',
                      'Žádný port s Dire Wolf od PoPT – nejprve jeden založte.',
                      'Brak portu z Dire Wolf od PoPT – najpierw go utwórz.',
                      'Nenhuma porta com um Dire Wolf do PoPT – crie primeiro uma.',
                      'Nessuna porta con un Dire Wolf di PoPT – creane prima una.',
                      'Нет порта с Dire Wolf от PoPT – сначала создайте его.',
                      'Немає порту з Dire Wolf від PoPT – спершу створіть його.',
                      'Ningún puerto con un Dire Wolf de PoPT – crea uno primero.'),
    'dw_tl_events': ('Sperrt bei:', 'Locks on:', 'Blokkeert bij:', 'Bloque si :', 'Blokuje při:', 'Blokuje przy:',
                     'Bloqueia com:', 'Blocca con:', 'Блокирует при:', 'Блокує при:', 'Bloquea con:'),
    'dw_tl_ev_tx': ('Senden des anderen', 'the other transmitting', 'zenden van de ander', 'émission de l’autre',
                    'vysílání druhého', 'nadawaniu innego', 'transmissão do outro', 'trasmissione dell’altro',
                    'передаче другого', 'передаванні іншого', 'transmisión del otro'),
    'dw_tl_ev_rx': ('Empfang des anderen', 'the other receiving', 'ontvangst van de ander', 'réception de l’autre',
                    'příjmu druhého', 'odbiorze innego', 'receção do outro', 'ricezione dell’altro',
                    'приёме другого', 'прийманні іншого', 'recepción del otro'),
    'dw_tl_ev_both': ('Senden oder Empfang', 'transmitting or receiving', 'zenden of ontvangst',
                      'émission ou réception', 'vysílání nebo příjmu', 'nadawaniu lub odbiorze',
                      'transmissão ou receção', 'trasmissione o ricezione', 'передаче или приёме',
                      'передаванні або прийманні', 'transmisión o recepción'),
    'dw_tl_direction': ('Richtung:', 'Direction:', 'Richting:', 'Sens :', 'Směr:', 'Kierunek:', 'Sentido:',
                        'Direzione:', 'Направление:', 'Напрямок:', 'Sentido:'),
    'dw_tl_dir_mutual': ('gegenseitig', 'mutual', 'wederzijds', 'mutuel', 'vzájemně', 'wzajemnie', 'mútuo',
                         'reciproco', 'взаимно', 'взаємно', 'mutuo'),
    'dw_tl_dir_one_way': ('nur einer hat Vorrang', 'one has right of way', 'één heeft voorrang',
                          'un seul a la priorité', 'jen jeden má přednost', 'tylko jeden ma pierwszeństwo',
                          'só um tem prioridade', 'solo uno ha la precedenza', 'приоритет у одного',
                          'пріоритет в одного', 'solo uno tiene prioridad'),
    'dw_tl_first': ('Vorrang hat:', 'Right of way:', 'Voorrang:', 'Priorité :', 'Přednost má:', 'Pierwszeństwo:',
                    'Prioridade:', 'Precedenza:', 'Приоритет:', 'Пріоритет:', 'Prioridad:'),
    'dw_tl_first_off': ('(nur bei Vorrang)', '(right of way only)', '(alleen bij voorrang)', '(priorité seulement)',
                        '(jen při přednosti)', '(tylko przy pierwszeństwie)', '(só com prioridade)',
                        '(solo con precedenza)', '(только с приоритетом)', '(лише з пріоритетом)',
                        '(solo con prioridad)'),
    'dw_tl_hold': ('Nachlauf (ms):', 'Hold (ms):', 'Nalooptijd (ms):', 'Maintien (ms) :', 'Doběh (ms):',
                   'Podtrzymanie (ms):', 'Retenção (ms):', 'Mantenimento (ms):', 'Удержание (мс):',
                   'Утримання (мс):', 'Retención (ms):'),
    'dw_tl_max': ('Höchstdauer (ms):', 'Longest (ms):', 'Maximale duur (ms):', 'Durée max. (ms) :',
                  'Nejdéle (ms):', 'Najdłużej (ms):', 'Duração máx. (ms):', 'Durata max. (ms):', 'Не дольше (мс):',
                  'Не довше (мс):', 'Duración máx. (ms):'),
    'dw_tl_state_off': ('Sperre aus (keine Regel an)', 'Lock off (no rule on)', 'Blokkering uit (geen regel aan)',
                        'Verrou désactivé (aucune règle active)', 'Blokace vypnuta (žádné pravidlo)',
                        'Blokada wyłączona (brak aktywnej reguły)', 'Bloqueio desligado (nenhuma regra ligada)',
                        'Blocco spento (nessuna regola attiva)', 'Блокировка выключена (нет правил)',
                        'Блокування вимкнено (немає правил)', 'Bloqueo apagado (ninguna regla activa)'),
    'dw_tl_state_on': ('Sperre an: {} Regel(n)', 'Lock on: {} rule(s)', 'Blokkering aan: {} regel(s)',
                       'Verrou actif : {} règle(s)', 'Blokace zapnuta: pravidel {}', 'Blokada włączona: reguł {}',
                       'Bloqueio ligado: {} regra(s)', 'Blocco attivo: {} regola/e', 'Блокировка включена: правил {}',
                       'Блокування увімкнено: правил {}', 'Bloqueo activo: {} regla(s)'),
    'dw_tl_loading': ('Regeln werden gelesen …', 'Reading the rules …', 'Regels worden gelezen …',
                      'Lecture des règles …', 'Čtou se pravidla …', 'Odczyt reguł …', 'A ler as regras …',
                      'Lettura delle regole …', 'Чтение правил …', 'Читання правил …', 'Leyendo las reglas …'),
    'dw_tl_no_core': ('Ohne Verbindung zum Core – nichts zu lesen oder zu setzen.',
                      'No connection to the core – nothing to read or set.',
                      'Geen verbinding met de core – niets te lezen of in te stellen.',
                      'Pas de connexion au cœur – rien à lire ni à régler.',
                      'Bez spojení s jádrem – nelze nic číst ani nastavit.',
                      'Brak połączenia z rdzeniem – nic do odczytu ani ustawienia.',
                      'Sem ligação ao núcleo – nada a ler nem a definir.',
                      'Nessuna connessione al core – niente da leggere o impostare.',
                      'Нет связи с ядром – нечего читать и задавать.',
                      'Немає зв’язку з ядром – нічого читати й задавати.',
                      'Sin conexión al núcleo – nada que leer ni ajustar.'),
    'dw_tl_refused': ('Nicht gesetzt: {}', 'Not set: {}', 'Niet ingesteld: {}', 'Non réglé : {}',
                      'Nenastaveno: {}', 'Nie ustawiono: {}', 'Não definido: {}', 'Non impostato: {}',
                      'Не задано: {}', 'Не задано: {}', 'No ajustado: {}'),
    'dw_tl_err_ports': ('Regel {}: 2 bis 8 Ports wählen.', 'Rule {}: choose 2 to 8 ports.',
                        'Regel {}: kies 2 tot 8 poorten.', 'Règle {} : choisir 2 à 8 ports.',
                        'Pravidlo {}: zvolte 2 až 8 portů.', 'Reguła {}: wybierz od 2 do 8 portów.',
                        'Regra {}: escolha 2 a 8 portas.', 'Regola {}: scegli da 2 a 8 porte.',
                        'Правило {}: выберите от 2 до 8 портов.', 'Правило {}: виберіть від 2 до 8 портів.',
                        'Regla {}: elige de 2 a 8 puertos.'),
    'dw_tl_err_num': ('Regel {}: {} – erlaubt {}.', 'Rule {}: {} – allowed {}.', 'Regel {}: {} – toegestaan {}.',
                      'Règle {} : {} – autorisé {}.', 'Pravidlo {}: {} – povoleno {}.',
                      'Reguła {}: {} – dozwolone {}.', 'Regra {}: {} – permitido {}.',
                      'Regola {}: {} – consentito {}.', 'Правило {}: {} – допустимо {}.',
                      'Правило {}: {} – дозволено {}.', 'Regla {}: {} – permitido {}.'),
    'dw_tl_max_rules': ('Höchstens {} Regeln.', 'At most {} rules.', 'Hoogstens {} regels.', 'Au plus {} règles.',
                        'Nejvýše {} pravidel.', 'Najwyżej {} reguł.', 'No máximo {} regras.',
                        'Al massimo {} regole.', 'Не более {} правил.', 'Не більше {} правил.',
                        'Como máximo {} reglas.'),
    'dw_tl_locked': ('gesperrt durch Port {}', 'locked by port {}', 'geblokkeerd door poort {}',
                     'bloqué par le port {}', 'blokováno portem {}', 'zablokowany przez port {}',
                     'bloqueado pela porta {}', 'bloccato dalla porta {}', 'заблокирован портом {}',
                     'заблоковано портом {}', 'bloqueado por el puerto {}'),
    'dw_tl_locked_now': ('jetzt gesperrt: {}', 'locked now: {}', 'nu geblokkeerd: {}', 'bloqués maintenant : {}',
                         'nyní blokováno: {}', 'teraz zablokowane: {}', 'bloqueadas agora: {}',
                         'ora bloccate: {}', 'сейчас заблокированы: {}', 'зараз заблоковано: {}',
                         'bloqueados ahora: {}'),
    'dw_tl_free': ('frei', 'free', 'vrij', 'libre', 'volno', 'wolny', 'livre', 'libero', 'свободен', 'вільний',
                   'libre'),
})


for _key, _texts in _CHECK_TEXTS.items():
    assert len(_texts) == 11, _key
    _DE_EN[_key] = _texts[:2]
    _TR_DIREWOLF[_key] = _texts[2:]


# texts of the page that had no translation (shown in English in all nine): NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_TR_DIREWOLF.update({
    'dw_kiss_port': ('TCP-poort (KISSPORT)', 'Port TCP (KISSPORT)', 'TCP port (KISSPORT)', 'Port TCP (KISSPORT)',
                     'Porta TCP (KISSPORT)', 'Porta TCP (KISSPORT)', 'TCP-порт (KISSPORT)', 'TCP-порт (KISSPORT)',
                     'Puerto TCP (KISSPORT)'),
    'dw_g_modem': ('Modem (baud)', 'Modem (bauds)', 'Modem (Bd)', 'Modem (bodów)', 'Modem (baud)', 'Modem (baud)',
                   'Модем (бод)', 'Модем (бод)', 'Módem (baudios)'),
    'dw_hint_conf_wait': ('direwolf.conf wordt gecontroleerd …', 'Vérification du direwolf.conf …',
                          'Kontroluje se direwolf.conf …', 'Sprawdzanie direwolf.conf …',
                          'A verificar o direwolf.conf …',
                          'Controllo del direwolf.conf …', 'Проверка direwolf.conf …', 'Перевірка direwolf.conf …',
                          'Comprobando el direwolf.conf …'),
    'dw_hint_conf_unchecked': ('Geen verbinding met de kern: direwolf.conf niet gecontroleerd.',
                               'Pas de connexion au noyau : direwolf.conf non vérifié.',
                               'Bez spojení s jádrem: direwolf.conf nezkontrolován.',
                               'Brak połączenia z rdzeniem: direwolf.conf niesprawdzony.',
                               'Sem ligação ao núcleo: direwolf.conf não verificado.',
                               'Nessuna connessione al nucleo: direwolf.conf non controllato.',
                               'Нет связи с ядром: direwolf.conf не проверен.',
                               'Немає зв’язку з ядром: direwolf.conf не перевірено.',
                               'Sin conexión con el núcleo: direwolf.conf sin comprobar.'),
    'dw_hint_files_unchecked': ('Zonder kern: programma en bestanden niet gecontroleerd.',
                                'Sans noyau : programme et fichiers non vérifiés.',
                                'Bez jádra: program a soubory nezkontrolovány.',
                                'Bez rdzenia: program i pliki niesprawdzone.',
                                'Sem núcleo: programa e ficheiros não verificados.',
                                'Senza nucleo: programma e file non controllati.',
                                'Без ядра: программа и файлы не проверены.',
                                'Без ядра: програму й файли не перевірено.',
                                'Sin núcleo: programa y archivos sin comprobar.'),
})


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_DIREWOLF.get(key, (en,) * 9))
    return table


STR_TABLE_DIREWOLF = _build()
