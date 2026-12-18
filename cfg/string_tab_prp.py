"""
PRP-Admin texts, merged into cfg/string_tab.STR_TABLE.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, plus ESP (index 10, like
string_tab_SP.py).
"""

STR_TABLE_PRP = {
    'prp_admin_run_cmd': (
        'PRP-Admin: Befehle ausführen erlauben (RUN_COMMAND)',
        'PRP-Admin: allow running commands (RUN_COMMAND)',
        'PRP-Admin: uitvoeren van opdrachten toestaan (RUN_COMMAND)',
        'PRP-Admin : autoriser l\'exécution de commandes (RUN_COMMAND)',
        'PRP-Admin: povolit spouštění příkazů (RUN_COMMAND)',
        'PRP-Admin: zezwól na wykonywanie poleceń (RUN_COMMAND)',
        'PRP-Admin: permitir executar comandos (RUN_COMMAND)',
        'PRP-Admin: consenti l\'esecuzione di comandi (RUN_COMMAND)',
        'PRP-Admin: разрешить выполнение команд (RUN_COMMAND)',
        'PRP-Admin: дозволити виконання команд (RUN_COMMAND)',
        'PRP-Admin: permitir ejecutar comandos (RUN_COMMAND)',
    ),
    'prp_admin_run_cmd_hint': (
        'Achtung: Ein eingeloggter PRP-Admin kann damit Programme auf diesem Rechner starten. '
        'Rufzeichen sind auf Funk fälschbar. Nur mit Whitelist verwenden.',
        'Warning: a logged-in PRP admin can start programs on this computer. '
        'Callsigns can be spoofed on air. Use with a whitelist only.',
        'Let op: een ingelogde PRP-admin kan hiermee programma\'s op deze computer starten. '
        'Roepnamen kunnen via de radio worden vervalst. Alleen met een whitelist gebruiken.',
        'Attention : un admin PRP connecté peut lancer des programmes sur cet ordinateur. '
        'Les indicatifs peuvent être usurpés sur l\'air. À utiliser uniquement avec une liste blanche.',
        'Pozor: přihlášený PRP admin může spouštět programy na tomto počítači. '
        'Volací znaky lze na pásmu podvrhnout. Používejte pouze s whitelistem.',
        'Uwaga: zalogowany admin PRP może uruchamiać programy na tym komputerze. '
        'Znaki wywoławcze można sfałszować w eterze. Używaj tylko z białą listą.',
        'Atenção: um admin PRP autenticado pode iniciar programas neste computador. '
        'Indicativos podem ser falsificados no ar. Use apenas com uma lista branca.',
        'Attenzione: un admin PRP autenticato può avviare programmi su questo computer. '
        'I nominativi possono essere falsificati via radio. Usare solo con una whitelist.',
        'Внимание: вошедший PRP-админ может запускать программы на этом компьютере. '
        'Позывные в эфире можно подделать. Используйте только с белым списком.',
        'Увага: PRP-адмін, що увійшов, може запускати програми на цьому комп\'ютері. '
        'Позивні в ефірі можна підробити. Використовуйте лише з білим списком.',
        'Atención: un admin PRP autenticado puede iniciar programas en este ordenador. '
        'Los indicativos pueden falsificarse en el aire. Úselo solo con una lista blanca.',
    ),
    'prp_admin_run_cmd_whitelist': (
        'Erlaubte Befehle (Leerzeichen-getrennt, leer = alle):',
        'Allowed commands (space separated, empty = all):',
        'Toegestane opdrachten (gescheiden door spaties, leeg = alle):',
        'Commandes autorisées (séparées par des espaces, vide = toutes) :',
        'Povolené příkazy (oddělené mezerou, prázdné = všechny):',
        'Dozwolone polecenia (oddzielone spacją, puste = wszystkie):',
        'Comandos permitidos (separados por espaço, vazio = todos):',
        'Comandi consentiti (separati da spazi, vuoto = tutti):',
        'Разрешённые команды (через пробел, пусто = все):',
        'Дозволені команди (через пробіл, порожньо = всі):',
        'Comandos permitidos (separados por espacios, vacío = todos):',
    ),
}


# ======================================================================
# PRP-Admin-Fenster (gui/prp/admin, Phase 5)
# Vorläufig DE/EN; die übrigen Sprachen fallen auf EN zurück, bis die Texte feststehen.
# ======================================================================
def _L(de, en, nl=None, fr=None, cz=None, pl=None, pt=None, it=None, ru=None, ua=None, es=None):
    return (de, en, nl or en, fr or en, cz or en, pl or en, pt or en, it or en, ru or en, ua or en, es or en)


STR_TABLE_PRP.update({
    # Fenster, Stationen
    'prpa_win_title':          _L('PRP-Admin', 'PRP admin'),
    'prpa_stations':           _L('Stationen', 'Stations'),
    'prpa_ch':                 _L('CH {}', 'CH {}'),
    'prpa_empty_title':        _L('Keine PRP-Verbindung', 'No PRP connection'),
    'prpa_empty_text':         _L('Verbinde dich im QSO-Fenster mit einer PoPT-Station. Sobald die Verbindung '
                                  'steht, erscheint sie links. Nach Handshake und Anmeldung kannst du sie hier '
                                  'verwalten.',
                                  'Connect to a PoPT station in the QSO window. Once connected it shows up on '
                                  'the left. After handshake and login you can manage it here.'),
    'prpa_gate_title':         _L('Erst Handshake, dann Verwaltung', 'Handshake first, then administration'),
    'prpa_gate_text':          _L('Diese Station spricht PRP, der Handshake fehlt noch. Starte ihn links. '
                                  'Danach meldest du dich an und kannst die Station hier verwalten.',
                                  'This station speaks PRP, but the handshake is missing. Start it on the left. '
                                  'Then log in and manage the station here.'),
    'prpa_tab_overview':       _L('Übersicht', 'Overview'),
    'prpa_tab_config':         _L('Konfiguration', 'Configuration'),
    'prpa_tab_users':          _L('Benutzer', 'Users'),
    'prpa_tab_logs':           _L('Logs', 'Logs'),
    'prpa_tab_files':          _L('Dateien', 'Files'),
    'prpa_tab_system':         _L('System', 'System'),
    'prpa_tab_console':        _L('Konsole', 'Console'),
    # Zustand
    'prpa_state_none':         _L('PRP-Verbindung ohne Handshake', 'PRP connection without handshake'),
    'prpa_state_handshake':    _L('Handshake ok, nicht angemeldet', 'Handshake ok, not logged in'),
    'prpa_state_logged_in':    _L('Angemeldet, Adminrecht noch nicht geprüft',
                                  'Logged in, admin right not checked yet'),
    'prpa_state_admin_ok':     _L('Angemeldet, Adminrecht bestätigt', 'Logged in, admin right confirmed'),
    'prpa_state_admin_nack':   _L('Angemeldet, aber ohne Adminrecht auf dieser Station',
                                  'Logged in, but no admin right on this station'),
    'prpa_rate_measured':      _L('{} bit/s gemessen', '{} bit/s measured'),
    'prpa_rate_estimated':     _L('≈ {} bit/s geschätzt', '≈ {} bit/s estimated'),
    'prpa_btn_handshake':      _L('Handshake starten', 'Start handshake'),
    'prpa_btn_login':          _L('Anmelden', 'Log in'),
    'prpa_btn_logout':         _L('Abmelden', 'Log out'),
    'prpa_hint_handshake_wait': _L('Handshake läuft …', 'Handshake in progress …'),
    'prpa_hint_login':         _L('Meldet dich mit dem PRP-Passwort aus der Benutzerdatenbank an.',
                                  'Logs in with the PRP password from the user database.'),
    'prpa_hint_login_wait':    _L('Anmeldung läuft …', 'Login in progress …'),
    # Allgemein
    'prpa_load':               _L('Laden', 'Load'),
    'prpa_refresh':            _L('Aktualisieren', 'Refresh'),
    'prpa_cancel':             _L('Abbrechen', 'Cancel'),
    'prpa_yes':                _L('ja', 'yes'),
    'prpa_no':                 _L('nein', 'no'),
    'prpa_decimal_sep':        _L(',', '.'),
    'prpa_cost':               _L('≈ {}', '≈ {}'),
    'prpa_not_loaded':         _L('Noch nicht abgerufen', 'Not loaded yet'),
    'prpa_loaded_age':         _L('Stand: {}, {} übertragen', 'As of {}, {} transferred'),
    'prpa_age_now':            _L('gerade eben', 'just now'),
    'prpa_age_min':            _L('vor {} min', '{} min ago'),
    'prpa_age_h':              _L('vor {} h', '{} h ago'),
    'prpa_age_d':              _L('vor {} Tagen', '{} days ago'),
    'prpa_ask_cost_title':     _L('Lange Übertragung', 'Long transfer'),
    'prpa_ask_cost':           _L('{}: etwa {}, das dauert auf diesem Link rund {}. '
                                  'Der Funkkanal ist so lange belegt. Trotzdem senden?',
                                  '{}: about {}, which takes roughly {} on this link. '
                                  'The channel is busy that long. Send anyway?'),
    'prpa_send_failed':        _L('{} wurde nicht gesendet: {}', '{} was not sent: {}'),
    'prpa_error_reason':       _L('Fehler: {}', 'Error: {}'),
    'prpa_err_job':            _L('{} fehlgeschlagen: {}', '{} failed: {}'),
    'prpa_err_nack':           _L('{} abgelehnt: auf dieser Station fehlt dir das Adminrecht',
                                  '{} refused: you have no admin right on this station'),
    'prpa_confirm_type_call':  _L('Zur Bestätigung das Rufzeichen eingeben ({}):',
                                  'Type the callsign to confirm ({}):'),
    # Kanalstreifen / Aufträge
    'prpa_ch_total':           _L('alles gesendet in ≈ {}', 'all sent in ≈ {}'),
    'prpa_ch_now':             _L('jetzt', 'now'),
    'prpa_ch_free':            _L('Kanal frei, nichts wartet', 'Channel free, nothing waiting'),
    'prpa_ch_rx':              _L('Empfang', 'Receiving'),
    'prpa_ch_open':            _L('Sendet', 'Sending'),
    'prpa_ch_prio':            _L('Prio', 'Prio'),
    'prpa_ch_cli':             _L('CLI', 'CLI'),
    'prpa_ch_stream':          _L('Stream', 'Stream'),
    'prpa_job_queued':         _L('wartet auf Sendung', 'waiting to send'),
    'prpa_job_sent':           _L('gesendet, Antwort seit {} ausstehend', 'sent, waiting {} for reply'),
    'prpa_job_receiving':      _L('empfange {} von {}', 'receiving {} of {}'),
    'prpa_job_eta':            _L('noch ≈ {}', '≈ {} left'),
    'prpa_job_cancelled':      _L('{} abgebrochen', '{} cancelled'),
    'prpa_job_sysinfo':        _L('Systemdaten abrufen', 'Load system data'),
    'prpa_job_ping':           _L('Laufzeit messen', 'Measure round trip'),
    'prpa_job_logs':           _L('Log {} abrufen ({} Zeilen)', 'Load log {} ({} lines)'),
    'prpa_job_cfg_list':       _L('Konfigurationsbereiche abrufen', 'Load configuration sections'),
    'prpa_job_cfg_get':        _L('Konfiguration {} abrufen', 'Load configuration {}'),
    'prpa_job_cfg_set':        _L('{} setzen', 'Set {}'),
    'prpa_job_udb_list':       _L('Benutzerliste abrufen', 'Load user list'),
    'prpa_job_udb_get':        _L('Benutzer {} abrufen', 'Load user {}'),
    'prpa_job_udb_set':        _L('Benutzer {} ändern', 'Change user {}'),
    'prpa_job_console':        _L('Konsole: {}', 'Console: {}'),
    'prpa_job_file_info':      _L('Datei {} prüfen', 'Check file {}'),
    'prpa_job_file_chunk':     _L('Datei, Teil {} von {}', 'File, part {} of {}'),
    # Übersicht
    'prpa_ov_system':          _L('Station', 'Station'),
    'prpa_ov_popt':            _L('PoPT-Version', 'PoPT version'),
    'prpa_ov_host':            _L('Rechner', 'Host'),
    'prpa_ov_platform':        _L('System', 'System'),
    'prpa_ov_uptime':          _L('Läuft seit', 'Up for'),
    'prpa_ov_uptime_val':      _L('{} Tage, {} h', '{} days, {} h'),
    'prpa_ov_memory':          _L('Arbeitsspeicher', 'Memory'),
    'prpa_ov_disk':            _L('Speicherplatz', 'Disk'),
    'prpa_ov_free_of':         _L('{} frei von {}', '{} free of {}'),
    'prpa_ov_link':            _L('Verbindung', 'Link'),
    'prpa_ov_ping':            _L('Laufzeit messen', 'Measure round trip'),
    'prpa_ov_ping_hint':       _L('Ein kurzes Paket hin und zurück, etwa 60 Byte.',
                                  'One short packet there and back, about 60 bytes.'),
    'prpa_ov_rtt':             _L('Laufzeit hin und zurück', 'Round trip'),
    'prpa_ov_clock':           _L('Uhr der Station', 'Station clock'),
    'prpa_ov_clock_val':       _L('{} s gegenüber dieser Uhr', '{} s against this clock'),
    'prpa_ov_cli_esc':         _L('CLI hat Vorrang (ESC-Modus)', 'CLI has priority (ESC mode)'),
    'prpa_ov_tx':              _L('Letzte Sendung', 'Last transmission'),
    'prpa_ov_tx_val':          _L('{} statt {} ({} % gespart)', '{} instead of {} ({} % saved)'),
    'prpa_ov_stream':          _L('Stream zurückgestellt', 'Stream deferred'),
    'prpa_ov_stream_val':      _L('{} × für CLI unterbrochen, {} Pakete verworfen',
                                  'interrupted {} × for CLI, {} packets dropped'),
    'prpa_ov_stream_none':     _L('nie', 'never'),
    # Editor
    'prpa_cfg_sections':       _L('Bereiche', 'Sections'),
    'prpa_udb_calls':          _L('Rufzeichen', 'Callsigns'),
    'prpa_ed_empty_title':     _L('Noch nichts abgerufen', 'Nothing loaded yet'),
    'prpa_ed_empty_cfg':       _L('Lade links die Liste der Bereiche. Danach wird jeder Bereich erst beim '
                                  'Anklicken übertragen.',
                                  'Load the list of sections on the left. Each section is then transferred '
                                  'only when you open it.'),
    'prpa_ed_empty_udb':       _L('Lade links die Liste der Rufzeichen. Danach wird jeder Eintrag erst beim '
                                  'Anklicken übertragen.',
                                  'Load the list of callsigns on the left. Each entry is then transferred '
                                  'only when you open it.'),
    'prpa_ed_pick':            _L('Bereich auswählen', 'Pick an entry'),
    'prpa_ed_pick_udb':        _L('Rufzeichen auswählen', 'Pick a callsign'),
    'prpa_ed_pick_hint':       _L('Grau = noch nicht übertragen. Ein Klick lädt den Eintrag.',
                                  'Grey = not transferred yet. A click loads the entry.'),
    'prpa_ed_loading':         _L('Wird übertragen …', 'Transferring …'),
    'prpa_ed_reload_dirty':    _L('Erst Änderungen senden oder verwerfen, dann aktualisieren.',
                                  'Send or discard your changes before refreshing.'),
    'prpa_ed_too_big':         _L('{} Einträge, zu viele zum Bearbeiten hier', '{} entries, too many to edit here'),
    'prpa_ed_too_long':        _L('{} Zeichen, zu lang zum Bearbeiten hier', '{} characters, too long to edit here'),
    'prpa_ed_changes':         _L('{} Änderung(en), noch nicht gesendet', '{} change(s), not sent yet'),
    'prpa_ed_no_changes':      _L('Keine Änderungen', 'No changes'),
    'prpa_ed_invalid':         _L('{} Feld(er) mit ungültigem Wert', '{} field(s) with an invalid value'),
    'prpa_ed_send':            _L('Änderungen senden', 'Send changes'),
    'prpa_ed_discard':         _L('Verwerfen', 'Discard'),
    'prpa_ed_saved':           _L('{}: übernommen', '{}: applied'),
    # Logs
    'prpa_logs_src':           _L('Log', 'Log'),
    'prpa_logs_lines':         _L('Zeilen', 'Lines'),
    'prpa_logs_fetch':         _L('Abrufen', 'Load'),
    'prpa_logs_filter':        _L('Filtern', 'Filter'),
    'prpa_logs_empty':         _L('Noch nicht abgerufen. Filtern kostet keine Sendezeit.',
                                  'Not loaded yet. Filtering costs no airtime.'),
    'prpa_logs_clear':         _L('Logs löschen', 'Delete logs'),
    'prpa_logs_clear_txt':     _L('Löscht alte Logdateien auf der Station, offene bleiben.',
                                  'Deletes old log files on the station, open ones stay.'),
    'prpa_logs_clear_confirm': _L('Alle geschlossenen Logdateien "{}" auf der Station werden gelöscht. '
                                  'Das lässt sich nicht rückgängig machen.',
                                  'All closed "{}" log files on the station are deleted. This cannot be undone.'),
    'prpa_logs_cleared':       _L('{} Logdatei(en) gelöscht, {} offene behalten',
                                  '{} log file(s) deleted, {} open kept'),
    # Dateien
    'prpa_files_folder':       _L('Ordner', 'Folder'),
    'prpa_files_up':           _L('Nach oben', 'Up'),
    'prpa_files_mtime':        _L('Geändert', 'Modified'),
    'prpa_files_pick':         _L('Datei auswählen', 'Pick a file'),
    'prpa_files_empty_hint':   _L('Lade den Ordner, um seinen Inhalt zu sehen. Jeder Ordner wird nur einmal '
                                  'übertragen; Doppelklick öffnet Ordner, Rücktaste geht nach oben.',
                                  'Load the folder to see its contents. Each folder is transferred only once; '
                                  'double-click opens a folder, Backspace goes up.'),
    'prpa_files_folder_empty': _L('Der Ordner ist leer.', 'The folder is empty.'),
    'prpa_files_truncated':    _L('Nur die ersten {} von {} Einträgen übertragen. Gib einen Unterordner '
                                  'in der Ordnerzeile ein, um gezielter zu suchen.',
                                  'Only the first {} of {} entries were transferred. Type a subfolder in '
                                  'the folder line to narrow it down.'),
    'prpa_files_list_unsupported': _L('Die Station kennt den Dateibrowser noch nicht (ältere PoPT-Version). '
                                      'Gib den Dateipfad in der Ordnerzeile direkt ein.',
                                      'The station does not support the file browser yet (older PoPT). '
                                      'Type the file path into the folder line.'),
    'prpa_job_file_list':      _L('Ordner {} abrufen', 'Load folder {}'),
    'prpa_files_name':         _L('Datei', 'File'),
    'prpa_files_size':         _L('Größe', 'Size'),
    'prpa_files_size_val':     _L('{} in {} Teilen', '{} in {} parts'),
    'prpa_files_time':         _L('Sendezeit', 'Airtime'),
    'prpa_files_download':     _L('Herunterladen', 'Download'),
    'prpa_files_stop':         _L('Download abbrechen', 'Stop download'),
    'prpa_files_save_as':      _L('Speichern unter', 'Save as'),
    'prpa_files_started':      _L('Download {} gestartet, ≈ {}', 'Download of {} started, ≈ {}'),
    'prpa_files_progress':     _L('Teil {} von {}, {} empfangen, noch ≈ {}',
                                  'part {} of {}, {} received, ≈ {} left'),
    'prpa_files_done':         _L('{} gespeichert ({} in {})', '{} saved ({} in {})'),
    'prpa_files_crc':          _L('Teil {} beschädigt angekommen. Download abgebrochen, bitte neu starten.',
                                  'Part {} arrived damaged. Download stopped, please start again.'),
    'prpa_files_stopped':      _L('Download abgebrochen. Bereits empfangene Teile wurden verworfen.',
                                  'Download stopped. Parts already received were discarded.'),
    'prpa_files_aborted_station': _L('Download abgebrochen: andere Station gewählt.',
                                     'Download stopped: another station was selected.'),
    # System
    'prpa_sys_title':          _L('Aktionen auf der Station', 'Actions on the station'),
    'prpa_sys_intro':          _L('Wirkt sofort auf die Station und ihre Nutzer. '
                                  'Du bestätigst jede Aktion durch Eintippen des Rufzeichens.',
                                  'Takes effect on the station and its users at once. '
                                  'You confirm each action by typing the callsign.'),
    'prpa_sys_disco':          _L('Alle trennen', 'Disconnect all'),
    'prpa_sys_disco_txt':      _L('Trennt alle Verbindungen der Station, auch diese.',
                                  'Disconnects every connection of the station, this one included.'),
    'prpa_sys_restart':        _L('PoPT neu starten', 'Restart PoPT'),
    'prpa_sys_restart_txt':    _L('Startet PoPT neu, alle Verbindungen dort brechen ab.',
                                  'Restarts PoPT, all its connections drop.'),
    'prpa_sys_reboot':         _L('Rechner neu starten', 'Reboot computer'),
    'prpa_sys_reboot_txt':     _L('Einige Minuten nicht erreichbar.',
                                  'Unreachable for a few minutes.'),
    'prpa_sys_shutdown':       _L('Rechner herunterfahren', 'Shut down computer'),
    'prpa_sys_shutdown_txt':   _L('Erst wieder erreichbar, wenn ihn jemand vor Ort einschaltet.',
                                  'Only back when someone switches it on locally.'),
    'prpa_sys_done':           _L('{}: Station hat bestätigt', '{}: confirmed by the station'),
    'prpa_cmd_title':          _L('Befehl ausführen', 'Run command'),
    'prpa_cmd_hint':           _L('Nur möglich, wenn die Station es in ihren PRP-Einstellungen erlaubt. '
                                  'Ausgabe höchstens 2000 Zeichen, Zeitlimit 30 s.',
                                  'Only possible if the station allows it in its PRP settings. '
                                  'Output up to 2000 characters, 30 s time limit.'),
    'prpa_cmd_disabled':       _L('Auf dieser Station ist "Befehl ausführen" nicht freigegeben.',
                                  '"Run command" is not enabled on this station.'),
    'prpa_cmd_run':            _L('Befehl ausführen', 'Run command'),
    'prpa_cmd_confirm':        _L('Führt auf der Station aus: {}', 'Runs on the station: {}'),
    'prpa_cmd_truncated':      _L('[Ausgabe gekürzt]', '[output truncated]'),
    'prpa_cmd_rc':             _L('Rückgabewert {}', 'Exit code {}'),
    # Konsole
    'prpa_con_send':           _L('Senden', 'Send'),
    'prpa_con_hint':           _L('Zum Beispiel: SYS_INFO  oder  GET_CONFIG op=get key=gui. '
                                  'Tab ergänzt, Pfeiltasten blättern.',
                                  'For example: SYS_INFO  or  GET_CONFIG op=get key=gui. '
                                  'Tab completes, arrow keys browse history.'),
    'prpa_con_unknown':        _L('Unbekannte Anfrage {}. Tab zeigt die möglichen.',
                                  'Unknown request {}. Press Tab to list them.'),
    'prpa_con_bad_args':       _L('Parameter als key=wert oder als JSON-Objekt angeben.',
                                  'Give parameters as key=value or as a JSON object.'),
    'prpa_con_dangerous':      _L('Ändernde und folgenreiche Anfragen gehen nur über ihre Tabs '
                                  '(Konfiguration, Benutzer, Logs, System).',
                                  'Changing and far-reaching requests only go through their tabs '
                                  '(Configuration, Users, Logs, System).'),
    'prpa_con_meta':           _L('{}: {} empfangen nach {}', '{}: {} received after {}'),
})
