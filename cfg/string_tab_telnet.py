"""
Telnet port GUI texts (DEV-Telnet, T4.2/T5), merged into cfg/string_tab.STR_TABLE.

Prefixes: tn_ = telnet access/port, pset_ = port settings window.
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; the other nine languages in _TR_TELNET were translated by an
AI agent and keep placeholders ({}) and technical terms (Telnet, TCP, AX.25, PacLen, NODE).
A key missing in _TR_TELNET falls back to the English text.
"""

_DE_EN = {
    # ------------------------------------------------------------ user DB: telnet access (T4.2)
    'tn_access_title': ('Telnet-Zugang', 'Telnet access'),
    'tn_access_title_base': ('Telnet-Zugang (gilt für {})', 'Telnet access (applies to {})'),
    'tn_access_mode': ('Zugang:', 'Access:'),
    'tn_mode_off': ('kein Telnet-Zugang', 'no telnet access'),
    'tn_mode_password': ('mit Passwort', 'with password'),
    'tn_mode_call': ('nur Rufzeichen (ohne Passwort)', 'call only (no password)'),
    'tn_state_no_entry': ('Kein Eintrag gewählt.', 'No entry selected.'),
    'tn_state_off': ('Kein Telnet-Login möglich.', 'No telnet login possible.'),
    'tn_state_pw_ok': ('Login mit Passwort möglich. Passwort gesetzt am {}.',
                       'Login with password possible. Password set on {}.'),
    'tn_state_pw_nodate': ('Login mit Passwort möglich.', 'Login with password possible.'),
    'tn_state_pw_missing': ('Noch kein Passwort gesetzt – kein Login möglich.',
                            'No password set yet – no login possible.'),
    'tn_state_call': ('Login nur mit Rufzeichen: Wer dieses Rufzeichen eingibt, ist drin.',
                      'Login with call only: anyone who enters this call gets in.'),
    'tn_state_blocked': ('Eintrag gesperrt – kein Telnet-Login.', 'Entry blocked – no telnet login.'),
    'tn_state_unsaved': ('Zugang wird mit „Speichern“ übernommen.', 'The access is applied with "Save".'),
    'tn_pw_set_btn': ('Passwort setzen …', 'Set password …'),
    'tn_pw_clear_btn': ('Passwort entfernen', 'Remove password'),
    'tn_pw_dlg_title': ('Telnet-Passwort für {}', 'Telnet password for {}'),
    'tn_pw_new': ('Neues Passwort:', 'New password:'),
    'tn_pw_repeat': ('Wiederholen:', 'Repeat:'),
    'tn_pw_rules': ('6 bis 128 Zeichen, keine Steuerzeichen, kein Leerzeichen am Anfang oder Ende.',
                    '6 to 128 characters, no control characters, no space at the start or end.'),
    'tn_pw_plain_hint': ('Telnet überträgt das Passwort unverschlüsselt. Nimm ein eigenes Passwort, '
                         'nicht das vom SYS-Login oder von anderen Diensten.',
                         'Telnet sends the password unencrypted. Use a separate password, '
                         'not the one of the SYS login or of other services.'),
    'tn_pw_save': ('Passwort speichern', 'Save password'),
    'tn_pw_mismatch': ('Die beiden Eingaben stimmen nicht überein.', 'The two entries do not match.'),
    'tn_pw_empty': ('Bitte ein Passwort eingeben.', 'Please enter a password.'),
    'tn_pw_short': ('Das Passwort ist zu kurz (mindestens 6 Zeichen).',
                    'The password is too short (at least 6 characters).'),
    'tn_pw_long': ('Das Passwort ist zu lang (höchstens 128 Zeichen).',
                   'The password is too long (at most 128 characters).'),
    'tn_pw_ctrl': ('Das Passwort enthält Steuerzeichen.', 'The password contains control characters.'),
    'tn_pw_space': ('Das Passwort beginnt oder endet mit einem Leerzeichen.',
                    'The password starts or ends with a space.'),
    'tn_pw_call': ('Das Passwort darf das Rufzeichen nicht enthalten.', 'The password must not contain the call.'),
    'tn_err_call': ('Kein gültiges Rufzeichen.', 'Not a valid call.'),
    'tn_err_number': ('Bitte eine ganze Zahl eingeben.', 'Please enter a whole number.'),
    'tn_err_range': ('Erlaubt sind {} bis {}.', 'Allowed are {} to {}.'),
    'tn_err_station': ('Bitte eine Station vom Typ NODE wählen.', 'Please choose a station of type NODE.'),
    'tn_pw_saved': ('Telnet-Passwort für {} gespeichert.', 'Telnet password for {} saved.'),
    'tn_pw_cleared': ('Telnet-Passwort für {} entfernt.', 'Telnet password for {} removed.'),
    'tn_pw_clear_title': ('Passwort entfernen', 'Remove password'),
    'tn_pw_clear_ask': ('Telnet-Passwort von {} entfernen? Der Zugang mit Passwort ist danach aus.',
                        'Remove the telnet password of {}? Access with password is off afterwards.'),
    # ------------------------------------------------------------ port settings, telnet port (T5)
    'pset_type': ('Typ:', 'Type:'),
    'pset_grp_conn': ('Verbindung', 'Connection'),
    'pset_tcp_port': ('TCP-Port:', 'TCP port:'),
    'pset_udp_port': ('UDP-Port:', 'UDP port:'),
    'pset_serial_dev': ('Schnittstelle:', 'Serial port:'),
    'pset_serial_baud': ('Baudrate:', 'Baud rate:'),
    'pset_interface': ('Interface:', 'Interface:'),
    'pset_slave_of': ('Multiport-TNC: Slave von Port {}', 'Multiport TNC: slave of port {}'),
    'pset_mcast': ('AXIP-Multicast', 'AXIP multicast'),
    'pset_serial_flow': ('Flusssteuerung:', 'Flow control:'),
    'pset_kiss_btn': ('KISS-Einstellungen …', 'KISS settings …'),
    'pset_grp_ax25': ('AX.25-Parameter', 'AX.25 parameters'),
    'pset_txd': ('P-TXD:', 'P-TXD:'),
    'pset_baud_timer': ('Baud (für Timer):', 'Baud (for timers):'),
    'pset_t2': ('T2:', 'T2:'),
    'pset_t2_auto': ('T2 automatisch', 'T2 automatic'),
    'pset_t3': ('T3:', 'T3:'),
    'pset_n2': ('N2:', 'N2:'),
    'pset_paclen': ('PacLen:', 'PacLen:'),
    'pset_maxframe': ('MaxFrame:', 'MaxFrame:'),
    'pset_maxframe_auto': ('MaxFrame automatisch', 'MaxFrame automatic'),
    'pset_grp_stations': ('Stationen', 'Stations'),
    'pset_dual_secondary': ('Dual-Port: Port {} ist Sekundär-Port von Port {}. Die Stationen gelten vom Primär-Port.', 'Dual port: port {} is the secondary port of port {}. The stations of the primary port apply.'),
    'pset_no_stations': ('Noch keine Stationen angelegt. Stationen legst du unter „Stationen“ in den Einstellungen an.', 'No stations yet. Create stations in the settings under "Stations".'),
    'pset_bg': ('Hintergrund', 'Background'),
    'pset_state_new': ('Neuer Port – wird mit „Speichern“ angelegt.', 'New port – created with "Save".'),
    'pset_state_not_init': ('Port nicht initialisiert – Einstellungen prüfen und speichern.', 'Port not initialised – check the settings and save.'),
    'pset_state_running': ('Port läuft.', 'Port is running.'),
    'pset_state_not_running': ('Port nicht gestartet – Einstellungen prüfen.', 'Port not started – check the settings.'),
    'pset_err_port': ('Port {}: {}', 'Port {}: {}'),
    'pset_err_title': ('Port-Einstellungen nicht gespeichert', 'Port settings not saved'),
    'pset_err_hint': ('Diese Ports behalten ihre bisherigen Einstellungen. Bitte die Werte korrigieren und erneut speichern.', 'These ports keep their previous settings. Please correct the values and save again.'),
    'tn_bind': ('Bind-Adresse:', 'Bind address:'),
    'tn_hint_bind_all': ('Auf allen Netzwerkschnittstellen erreichbar. Telnet ist unverschlüsselt: für Zugang aus dem Internet besser SSH-Tunnel oder VPN.', 'Reachable on all network interfaces. Telnet is unencrypted: for access from the internet better use an SSH tunnel or VPN.'),
    'tn_hint_bind_local': ('Nur von diesem Rechner erreichbar.', 'Reachable from this computer only.'),
    'tn_hint_bind_addr': ('Nur über diese Adresse erreichbar.', 'Reachable on this address only.'),
    'tn_tab_settings': ('Einstellungen', 'Settings'),
    'tn_tab_limits': ('Grenzen und Weiterverbinden', 'Limits and onward connections'),
    'tn_tab_sessions': ('Sitzungen ({})', 'Sessions ({})'),
    'tn_tab_log': ('Zugriffsprotokoll', 'Access log'),
    'tn_fixed_hint': ('Feste AX.25-Werte des Telnet-Ports: {}.', 'Fixed AX.25 values of the telnet port: {}.'),
    'tn_grp_access': ('Zugang', 'Access'),
    'tn_station': ('Node-Station:', 'Node station:'),
    'tn_no_node': ('Keine Station vom Typ NODE vorhanden. Lege zuerst unter „Stationen“ eine NODE-Station an.', 'No station of type NODE yet. First create a NODE station under "Stations".'),
    'tn_echo_off': ('Passwort beim Tippen verbergen (Telnet-Echo aus)', 'Hide the password while typing (telnet echo off)'),
    'tn_guest_login': ('Unbekannte Rufzeichen ohne Passwort einlassen (Gastzugang)', 'Let unknown calls in without password (guest access)'),
    'tn_show_monitor': ('Telnet-Verkehr im Monitor zeigen', 'Show telnet traffic in the monitor'),
    'tn_takeover_same_ip': ('Neue Anmeldung (gleiche Adresse) übernimmt die Sitzung',
                            'New login (same address) takes over the session'),
    'tn_grp_banner': ('Begrüßung vor dem Login', 'Greeting before the login'),
    'tn_banner_count': ('{}/{} Zeichen', '{}/{} characters'),          # N203
    'tn_banner_cut': ('Die Begrüßung hat {} Zeichen. Gespeichert werden nur die ersten {}, der Rest fällt weg.',
                      'The greeting has {} characters. Only the first {} are saved, the rest is dropped.'),
    'tn_grp_limits': ('Grenzen', 'Limits'),
    'tn_lim_max_sessions': ('Sitzungen gesamt:', 'Sessions in total:'),
    'tn_lim_max_per_ip': ('Sitzungen je IP:', 'Sessions per IP:'),
    'tn_lim_login_timeout': ('Zeit für den Login:', 'Time for the login:'),
    'tn_lim_idle_timeout': ('Trennen nach Leerlauf (0 = nie):', 'Disconnect when idle (0 = never):'),
    'tn_lim_max_attempts': ('Fehlversuche je Verbindung:', 'Failed logins per connection:'),
    'tn_lim_fail_lock_count': ('IP sperren nach Fehllogins:', 'Lock IP after failed logins:'),
    'tn_lim_fail_lock_window': ('… innerhalb von:', '… within:'),
    'tn_lim_fail_lock_time': ('Sperrdauer:', 'Lock time:'),
    'tn_lim_log_retention': ('Protokoll aufbewahren:', 'Keep the access log:'),
    'tn_unit_s': ('s', 's'),
    'tn_unit_days': ('Tage', 'days'),
    'tn_lock_hint': ('Die IP-Sperre ist der eigene Schutz des Ports, solange kein Sicherheitssystem läuft.', 'The IP lock is the port’s own protection while no security system is running.'),
    'tn_grp_link': ('Weiterverbinden', 'Onward connections'),
    'tn_link_all': ('auf allen Funk-Ports erlaubt', 'allowed on all radio ports'),
    'tn_link_some': ('nur auf diesen Ports:', 'only on these ports:'),
    'tn_link_no_ports': ('Keine Funk-Ports vorhanden.', 'No radio ports yet.'),
    'tn_guest_col': ('auch Gäste', 'guests too'),
    'tn_guest_hint_none': ('Gäste und Nutzer mit Zugang „nur Rufzeichen“ erreichen nur die Node-Konsole, keinen Funk-Port.',
                           'Guests and users with access "call only" reach the node console only, no radio port.'),
    'tn_guest_hint_some': ('Gäste und Nutzer mit Zugang „nur Rufzeichen“ dürfen auf Port {} senden – unter einem Rufzeichen, das niemand prüft.',
                           'Guests and users with access "call only" may transmit on port {} – with a call nobody has checked.'),
    'tn_col_call': ('Rufzeichen', 'Call'),
    'tn_col_ip': ('IP-Adresse', 'IP address'),
    'tn_col_since': ('seit', 'since'),
    'tn_col_dur': ('Dauer', 'Duration'),
    'tn_col_rx': ('empfangen (Byte)', 'received (bytes)'),
    'tn_col_tx': ('gesendet (Byte)', 'sent (bytes)'),
    'tn_col_time': ('Zeit', 'Time'),
    'tn_col_event': ('Ereignis', 'Event'),
    'tn_col_detail': ('Details', 'Details'),
    'tn_sess_not_running': ('Der Port läuft nicht – keine Sitzungen.', 'The port is not running – no sessions.'),
    'tn_sess_empty': ('Niemand angemeldet. Angemeldete Telnet-Nutzer erscheinen hier und als Kanal im Hauptfenster.', 'Nobody logged in. Logged in telnet users appear here and as a channel in the main window.'),
    'tn_sess_count': ('{} Telnet-Nutzer angemeldet.', '{} telnet users logged in.'),
    'tn_log_filter': ('Rufzeichen oder IP:', 'Call or IP:'),
    'tn_log_fail_only': ('nur Fehlversuche und Abweisungen', 'only failed logins and rejections'),
    'tn_log_refresh': ('Aktualisieren', 'Refresh'),
    'tn_log_load': ('Aus Datei laden ({} Tage)', 'Load from file ({} days)'),
    'tn_log_loading': ('Lade …', 'Loading …'),
    'tn_log_not_running': ('Port läuft nicht. Ältere Einträge mit „Aus Datei laden“.', 'Port not running. Older entries with "Load from file".'),
    'tn_log_empty': ('Keine Einträge. Hier erscheinen Verbindungen, Logins und Abweisungen dieses Ports.', 'No entries. Connections, logins and rejections of this port appear here.'),
    'tn_log_count': ('{} Einträge (seit Programmstart)', '{} entries (since program start)'),
    'tn_log_count_file': ('{} Einträge aus Datei', '{} entries from file'),
    'tn_log_logout': ('{} angemeldet, empfangen {} B, gesendet {} B', '{} logged in, received {} B, sent {} B'),
    'tn_ev_connect': ('Verbindung', 'Connection'),
    'tn_ev_rejected': ('abgewiesen', 'rejected'),
    'tn_ev_login_ok': ('angemeldet', 'logged in'),
    'tn_ev_login_fail': ('Login fehlgeschlagen', 'login failed'),
    'tn_ev_logout': ('abgemeldet', 'logged out'),
    'tn_rs_bad_pw': ('falsches Passwort', 'wrong password'),
    'tn_rs_unknown': ('unbekanntes Rufzeichen', 'unknown call'),
    'tn_rs_blocked': ('Eintrag gesperrt', 'entry blocked'),
    'tn_rs_call_blocked': ('Rufzeichen auf der Sperrliste', 'call on the block list'),
    'tn_rs_off': ('Telnet-Zugang aus', 'telnet access off'),
    'tn_rs_busy': ('schon angemeldet', 'already logged in'),
    'tn_rs_no_node': ('keine NODE-Station', 'no NODE station'),
    'tn_rs_timeout': ('Zeit abgelaufen', 'time out'),
    'tn_rs_limit': ('zu viele Sitzungen', 'too many sessions'),
    'tn_rs_limit_ip': ('zu viele Sitzungen dieser IP', 'too many sessions of this IP'),
    'tn_rs_banned': ('IP gesperrt (Sicherheitssystem)', 'IP banned (security system)'),
    'tn_rs_locked': ('IP gesperrt nach Fehllogins', 'IP locked after failed logins'),
    'tn_rs_limit_log': ('Tagesgrenze erreicht, weitere Einträge heute nicht protokolliert', 'daily limit reached, further entries today not logged'),
    'tn_rs_probe': ('fremdes Protokoll ({})', 'foreign protocol ({})'),
    # GUI-249: what saving the port settings did, per port (moved from string_tab_qsomenu)
    'pset_eff_title': ('Port-Einstellungen gespeichert',
                     'Port settings saved'),
    'pset_eff_live': ('Port {}: übernommen',
                    'Port {}: taken over'),
    'pset_eff_new_conn': ('Port {}: gilt für neue Verbindungen, laufende Links bleiben',
                        'Port {}: applies to new connections, running links stay as they are'),
    'pset_eff_restart': ('Port {}: wird neu gestartet',
                       'Port {}: restarts'),
    'pset_eff_disco': ('– {} Verbindung(en) getrennt',
                     '– {} connection(s) disconnected'),
    # ------------------------------------------------------------ B25 (R82, DEV-AX25 AX25>GUI-2-12): device keys
    'pset_serial_bytesize': ('Datenbits:', 'Data bits:'),
    'pset_serial_parity': ('Parität:', 'Parity:'),
    'pset_serial_stopbits': ('Stoppbits:', 'Stop bits:'),
    'pset_serial_write_timeout': ('Schreib-Timeout (s):', 'Write timeout (s):'),
    'pset_kiss_banner_wait': ('TNC-Meldung abwarten (ms):', 'Wait for TNC banner (ms):'),
    'pset_kiss_close_wait': ('Warten beim Schließen (ms):', 'Wait at close (ms):'),
    'pset_tcp_send': ('Sende-Timeout (ms):', 'Send timeout (ms):'),
    'pset_err_choice': ('nur {}', 'only {}'),
    'pset_serial_format_tip': (
        'Zeichenformat der seriellen Leitung. Ab Werk 8 N 1. Nur ändern, wenn der TNC ein anderes Format verlangt. '
        'Jede Änderung startet den Port neu.',
        'Character format of the serial line. Default 8 N 1. Change only if the TNC needs another format. '
        'Every change restarts the port.'),
    'pset_serial_rtscts_tip': (
        'Hardware-Flusskontrolle RTS/CTS. Ab Werk aus (wie bisher). Jede Änderung startet den Port neu.',
        'Hardware flow control RTS/CTS. Off by default (as before). Every change restarts the port.'),
    'pset_serial_write_timeout_tip': (
        'So lange darf ein Schreiben zum TNC hängen, dann gilt das Gerät als weg. 0 (ab Werk): aus der Baudrate '
        'berechnet, mindestens 3 s. 0 bis 120.',
        'How long a write to the TNC may block before the device counts as lost. 0 (default): computed from the '
        'baud rate, at least 3 s. 0 to 120.'),
    'pset_kiss_banner_wait_tip': (
        'Nur KISS seriell: so lange wartet PoPT nach dem Öffnen auf die Meldung des TNC. Ab Werk 1000 ms, '
        '0 bis 10000.',
        'KISS serial only: how long PoPT waits for the TNC banner after the open. Default 1000 ms, 0 to 10000.'),
    'pset_kiss_close_wait_tip': (
        'Nur KISS seriell: Wartezeit um den KISS-Endebefehl beim Schließen (halb davor, halb danach). Ab Werk '
        '2000 ms, 0 bis 10000.',
        'KISS serial only: wait around the KISS end command at close (half before, half after). Default 2000 ms, '
        '0 to 10000.'),
    'pset_tcp_send_tip': (
        'Nur KISS-TCP: so lange darf ein Senden zum Server hängen, dann gilt die Verbindung als weg. Ab Werk '
        '200 ms (wie bisher), 50 bis 30000.',
        'KISS TCP only: how long a send to the server may block before the link counts as lost. Default 200 ms '
        '(as before), 50 to 30000.'),
    'pset_type_access_hint': (
        'Typ {}: Werkswerte für den Kanalzugriff {}. Dieser Port behält seine Werte {}.',
        'Type {}: factory channel access values {}. This port keeps its values {}.'),
    'pset_type_access_apply': ('Werkswerte übernehmen', 'Use factory values'),
}

# NL, FR, CZ, PL, PT, IT, RU, UA, ES
_TR_TELNET = {
    'tn_access_title': (
        'Telnet-toegang', 'Accès Telnet', 'Přístup Telnet', 'Dostęp Telnet', 'Acesso Telnet',
        'Accesso Telnet', 'Доступ по Telnet', 'Доступ через Telnet', 'Acceso Telnet'),
    'tn_access_title_base': (
        'Telnet-toegang (geldt voor {})', 'Accès Telnet (s’applique à {})', 'Přístup Telnet (platí pro {})',
        'Dostęp Telnet (dotyczy {})', 'Acesso Telnet (vale para {})', 'Accesso Telnet (vale per {})',
        'Доступ по Telnet (для {})', 'Доступ через Telnet (для {})', 'Acceso Telnet (vale para {})'),
    'tn_access_mode': (
        'Toegang:', 'Accès :', 'Přístup:', 'Dostęp:', 'Acesso:', 'Accesso:', 'Доступ:', 'Доступ:', 'Acceso:'),
    'tn_mode_off': (
        'geen Telnet-toegang', 'pas d’accès Telnet', 'bez přístupu Telnet', 'brak dostępu Telnet',
        'sem acesso Telnet', 'nessun accesso Telnet', 'нет доступа по Telnet', 'без доступу через Telnet',
        'sin acceso Telnet'),
    'tn_mode_password': (
        'met wachtwoord', 'avec mot de passe', 's heslem', 'z hasłem', 'com senha', 'con password',
        'с паролем', 'з паролем', 'con contraseña'),
    'tn_mode_call': (
        'alleen roepnaam (zonder wachtwoord)', 'indicatif seul (sans mot de passe)', 'jen značka (bez hesla)',
        'tylko znak (bez hasła)', 'só indicativo (sem senha)', 'solo nominativo (senza password)',
        'только позывной (без пароля)', 'лише позивний (без пароля)', 'solo indicativo (sin contraseña)'),
    'tn_state_no_entry': (
        'Geen item gekozen.', 'Aucune entrée choisie.', 'Není vybrán žádný záznam.', 'Nie wybrano wpisu.',
        'Nenhuma entrada escolhida.', 'Nessuna voce scelta.', 'Запись не выбрана.', 'Запис не вибрано.',
        'Ninguna entrada elegida.'),
    'tn_state_off': (
        'Geen Telnet-login mogelijk.', 'Aucune connexion Telnet possible.', 'Přihlášení přes Telnet není možné.',
        'Logowanie przez Telnet niemożliwe.', 'Nenhum login Telnet possível.', 'Nessun login Telnet possibile.',
        'Вход по Telnet невозможен.', 'Вхід через Telnet неможливий.', 'Ningún inicio de sesión Telnet posible.'),
    'tn_state_pw_ok': (
        'Login met wachtwoord mogelijk. Wachtwoord ingesteld op {}.',
        'Connexion avec mot de passe possible. Mot de passe défini le {}.',
        'Přihlášení s heslem je možné. Heslo nastaveno {}.',
        'Logowanie z hasłem możliwe. Hasło ustawiono {}.',
        'Login com senha possível. Senha definida em {}.',
        'Login con password possibile. Password impostata il {}.',
        'Вход с паролем возможен. Пароль задан {}.',
        'Вхід з паролем можливий. Пароль задано {}.',
        'Inicio de sesión con contraseña posible. Contraseña fijada el {}.'),
    'tn_state_pw_nodate': (
        'Login met wachtwoord mogelijk.', 'Connexion avec mot de passe possible.', 'Přihlášení s heslem je možné.',
        'Logowanie z hasłem możliwe.', 'Login com senha possível.', 'Login con password possibile.',
        'Вход с паролем возможен.', 'Вхід з паролем можливий.', 'Inicio de sesión con contraseña posible.'),
    'tn_state_pw_missing': (
        'Nog geen wachtwoord ingesteld – geen login mogelijk.',
        'Aucun mot de passe défini – connexion impossible.',
        'Heslo ještě není nastaveno – přihlášení není možné.',
        'Hasło jeszcze nie ustawione – logowanie niemożliwe.',
        'Ainda sem senha – login impossível.',
        'Nessuna password impostata – login impossibile.',
        'Пароль ещё не задан – вход невозможен.',
        'Пароль ще не задано – вхід неможливий.',
        'Aún sin contraseña – inicio de sesión imposible.'),
    'tn_state_call': (
        'Login alleen met roepnaam: wie deze roepnaam invoert, komt binnen.',
        'Connexion avec l’indicatif seul : quiconque saisit cet indicatif entre.',
        'Přihlášení jen značkou: kdo zadá tuto značku, je přihlášen.',
        'Logowanie samym znakiem: kto poda ten znak, wchodzi.',
        'Login só com indicativo: quem digitar este indicativo entra.',
        'Login con il solo nominativo: chi inserisce questo nominativo entra.',
        'Вход только по позывному: любой, кто введёт этот позывной, войдёт.',
        'Вхід лише за позивним: будь-хто, хто введе цей позивний, увійде.',
        'Acceso solo con indicativo: quien escriba este indicativo entra.'),
    'tn_state_blocked': (
        'Item geblokkeerd – geen Telnet-login.', 'Entrée bloquée – pas de connexion Telnet.',
        'Záznam zablokován – žádné přihlášení přes Telnet.', 'Wpis zablokowany – brak logowania Telnet.',
        'Entrada bloqueada – sem login Telnet.', 'Voce bloccata – nessun login Telnet.',
        'Запись заблокирована – вход по Telnet невозможен.', 'Запис заблоковано – вхід через Telnet неможливий.',
        'Entrada bloqueada – sin acceso Telnet.'),
    'tn_state_unsaved': (
        'De toegang wordt met "Opslaan" overgenomen.', 'L’accès est appliqué avec « Enregistrer ».',
        'Přístup se použije tlačítkem „Uložit“.', 'Dostęp zostanie zastosowany przyciskiem „Zapisz”.',
        'O acesso é aplicado com "Guardar".', 'L’accesso viene applicato con "Salva".',
        'Доступ применяется кнопкой «Сохранить».', 'Доступ застосовується кнопкою «Зберегти».',
        'El acceso se aplica con "Guardar".'),
    'tn_pw_set_btn': (
        'Wachtwoord instellen …', 'Définir le mot de passe …', 'Nastavit heslo …', 'Ustaw hasło …',
        'Definir senha …', 'Imposta password …', 'Задать пароль …', 'Задати пароль …', 'Fijar contraseña …'),
    'tn_pw_clear_btn': (
        'Wachtwoord verwijderen', 'Supprimer le mot de passe', 'Odstranit heslo', 'Usuń hasło',
        'Remover senha', 'Rimuovi password', 'Удалить пароль', 'Видалити пароль', 'Quitar contraseña'),
    'tn_pw_dlg_title': (
        'Telnet-wachtwoord voor {}', 'Mot de passe Telnet pour {}', 'Heslo Telnet pro {}',
        'Hasło Telnet dla {}', 'Senha Telnet para {}', 'Password Telnet per {}', 'Пароль Telnet для {}',
        'Пароль Telnet для {}', 'Contraseña Telnet para {}'),
    'tn_pw_new': (
        'Nieuw wachtwoord:', 'Nouveau mot de passe :', 'Nové heslo:', 'Nowe hasło:', 'Nova senha:',
        'Nuova password:', 'Новый пароль:', 'Новий пароль:', 'Nueva contraseña:'),
    'tn_pw_repeat': (
        'Herhalen:', 'Répéter :', 'Zopakovat:', 'Powtórz:', 'Repetir:', 'Ripeti:', 'Повторить:',
        'Повторити:', 'Repetir:'),
    'tn_pw_rules': (
        '6 tot 128 tekens, geen stuurtekens, geen spatie aan het begin of einde.',
        '6 à 128 caractères, sans caractères de contrôle, sans espace au début ni à la fin.',
        '6 až 128 znaků, žádné řídicí znaky, žádná mezera na začátku ani na konci.',
        '6 do 128 znaków, bez znaków sterujących, bez spacji na początku i końcu.',
        '6 a 128 caracteres, sem caracteres de controlo, sem espaço no início ou no fim.',
        'Da 6 a 128 caratteri, senza caratteri di controllo, senza spazi all’inizio o alla fine.',
        'От 6 до 128 символов, без управляющих символов, без пробела в начале и в конце.',
        'Від 6 до 128 символів, без керівних символів, без пробілу на початку й у кінці.',
        'De 6 a 128 caracteres, sin caracteres de control, sin espacio al principio ni al final.'),
    'tn_pw_plain_hint': (
        'Telnet verstuurt het wachtwoord onversleuteld. Gebruik een apart wachtwoord, '
        'niet dat van de SYS-login of van andere diensten.',
        'Telnet transmet le mot de passe en clair. Utilisez un mot de passe distinct, '
        'pas celui de la connexion SYS ni d’autres services.',
        'Telnet přenáší heslo nešifrovaně. Použijte samostatné heslo, '
        'ne heslo pro SYS ani pro jiné služby.',
        'Telnet przesyła hasło bez szyfrowania. Użyj osobnego hasła, '
        'nie tego z logowania SYS ani z innych usług.',
        'O Telnet envia a senha sem cifra. Use uma senha própria, '
        'não a do login SYS nem de outros serviços.',
        'Telnet trasmette la password in chiaro. Usa una password separata, '
        'non quella del login SYS o di altri servizi.',
        'Telnet передаёт пароль без шифрования. Используйте отдельный пароль, '
        'не от входа SYS и не от других служб.',
        'Telnet передає пароль без шифрування. Використовуйте окремий пароль, '
        'не від входу SYS і не від інших служб.',
        'Telnet envía la contraseña sin cifrar. Usa una contraseña propia, '
        'no la del acceso SYS ni la de otros servicios.'),
    'tn_pw_save': (
        'Wachtwoord opslaan', 'Enregistrer le mot de passe', 'Uložit heslo', 'Zapisz hasło', 'Guardar senha',
        'Salva password', 'Сохранить пароль', 'Зберегти пароль', 'Guardar contraseña'),
    'tn_pw_mismatch': (
        'De twee invoeren komen niet overeen.', 'Les deux saisies ne correspondent pas.',
        'Obě zadání se neshodují.', 'Oba wpisy nie są zgodne.', 'As duas entradas não coincidem.',
        'I due inserimenti non coincidono.', 'Два ввода не совпадают.', 'Два введення не збігаються.',
        'Las dos entradas no coinciden.'),
    'tn_pw_empty': (
        'Voer een wachtwoord in.', 'Veuillez saisir un mot de passe.', 'Zadejte prosím heslo.',
        'Wpisz hasło.', 'Introduza uma senha.', 'Inserisci una password.', 'Введите пароль.',
        'Введіть пароль.', 'Escribe una contraseña.'),
    'tn_pw_short': (
        'Het wachtwoord is te kort (minstens 6 tekens).', 'Le mot de passe est trop court (au moins 6 caractères).',
        'Heslo je příliš krátké (nejméně 6 znaků).', 'Hasło jest za krótkie (co najmniej 6 znaków).',
        'A senha é curta demais (pelo menos 6 caracteres).', 'La password è troppo corta (almeno 6 caratteri).',
        'Пароль слишком короткий (не менее 6 символов).', 'Пароль занадто короткий (щонайменше 6 символів).',
        'La contraseña es demasiado corta (al menos 6 caracteres).'),
    'tn_pw_long': (
        'Het wachtwoord is te lang (hoogstens 128 tekens).', 'Le mot de passe est trop long (128 caractères au plus).',
        'Heslo je příliš dlouhé (nejvýše 128 znaků).', 'Hasło jest za długie (najwyżej 128 znaków).',
        'A senha é longa demais (no máximo 128 caracteres).', 'La password è troppo lunga (al massimo 128 caratteri).',
        'Пароль слишком длинный (не более 128 символов).', 'Пароль занадто довгий (щонайбільше 128 символів).',
        'La contraseña es demasiado larga (como máximo 128 caracteres).'),
    'tn_pw_ctrl': (
        'Het wachtwoord bevat stuurtekens.', 'Le mot de passe contient des caractères de contrôle.',
        'Heslo obsahuje řídicí znaky.', 'Hasło zawiera znaki sterujące.', 'A senha contém caracteres de controlo.',
        'La password contiene caratteri di controllo.', 'Пароль содержит управляющие символы.',
        'Пароль містить керівні символи.', 'La contraseña contiene caracteres de control.'),
    'tn_pw_space': (
        'Het wachtwoord begint of eindigt met een spatie.', 'Le mot de passe commence ou finit par une espace.',
        'Heslo začíná nebo končí mezerou.', 'Hasło zaczyna się lub kończy spacją.',
        'A senha começa ou termina com um espaço.', 'La password inizia o finisce con uno spazio.',
        'Пароль начинается или заканчивается пробелом.', 'Пароль починається або закінчується пробілом.',
        'La contraseña empieza o termina con un espacio.'),
    'tn_pw_call': (
        'Het wachtwoord mag de call niet bevatten.', "Le mot de passe ne doit pas contenir l'indicatif.",
        'Heslo nesmí obsahovat značku.', 'Hasło nie może zawierać znaku wywoławczego.',
        'A senha não pode conter o indicativo.', 'La password non deve contenere il nominativo.',
        'Пароль не должен содержать позывной.', 'Пароль не повинен містити позивний.',
        'La contraseña no debe contener el indicativo.'),
    'tn_err_call': (
        'Geen geldige roepnaam.', 'Indicatif non valide.', 'Neplatná značka.', 'Nieprawidłowy znak.',
        'Indicativo inválido.', 'Nominativo non valido.', 'Недопустимый позывной.', 'Недійсний позивний.',
        'Indicativo no válido.'),
    'tn_err_number': (
        'Voer een geheel getal in.', 'Veuillez saisir un nombre entier.', 'Zadejte celé číslo.',
        'Wpisz liczbę całkowitą.', 'Introduza um número inteiro.', 'Inserisci un numero intero.',
        'Введите целое число.', 'Введіть ціле число.', 'Escribe un número entero.'),
    'tn_err_range': (
        'Toegestaan: {} tot {}.', 'Valeurs permises : {} à {}.', 'Povoleno je {} až {}.',
        'Dozwolone: od {} do {}.', 'Permitido: {} a {}.', 'Consentiti: da {} a {}.',
        'Допустимо: от {} до {}.', 'Дозволено: від {} до {}.', 'Permitido: de {} a {}.'),
    'tn_err_station': (
        'Kies een station van het type NODE.', 'Veuillez choisir une station de type NODE.',
        'Vyberte stanici typu NODE.', 'Wybierz stację typu NODE.', 'Escolha uma estação do tipo NODE.',
        'Scegli una stazione di tipo NODE.', 'Выберите станцию типа NODE.', 'Виберіть станцію типу NODE.',
        'Elige una estación de tipo NODE.'),
    'tn_pw_saved': (
        'Telnet-wachtwoord voor {} opgeslagen.', 'Mot de passe Telnet de {} enregistré.',
        'Heslo Telnet pro {} uloženo.', 'Zapisano hasło Telnet dla {}.', 'Senha Telnet de {} guardada.',
        'Password Telnet di {} salvata.', 'Пароль Telnet для {} сохранён.', 'Пароль Telnet для {} збережено.',
        'Contraseña Telnet de {} guardada.'),
    'tn_pw_cleared': (
        'Telnet-wachtwoord voor {} verwijderd.', 'Mot de passe Telnet de {} supprimé.',
        'Heslo Telnet pro {} odstraněno.', 'Usunięto hasło Telnet dla {}.', 'Senha Telnet de {} removida.',
        'Password Telnet di {} rimossa.', 'Пароль Telnet для {} удалён.', 'Пароль Telnet для {} видалено.',
        'Contraseña Telnet de {} quitada.'),
    'tn_pw_clear_title': (
        'Wachtwoord verwijderen', 'Supprimer le mot de passe', 'Odstranit heslo', 'Usuń hasło', 'Remover senha',
        'Rimuovi password', 'Удалить пароль', 'Видалити пароль', 'Quitar contraseña'),
    'tn_pw_clear_ask': (
        'Telnet-wachtwoord van {} verwijderen? Toegang met wachtwoord is daarna uit.',
        'Supprimer le mot de passe Telnet de {} ? L’accès avec mot de passe sera ensuite désactivé.',
        'Odstranit heslo Telnet stanice {}? Přístup s heslem pak bude vypnut.',
        'Usunąć hasło Telnet dla {}? Dostęp z hasłem zostanie wtedy wyłączony.',
        'Remover a senha Telnet de {}? O acesso com senha fica desligado.',
        'Rimuovere la password Telnet di {}? L’accesso con password sarà poi disattivato.',
        'Удалить пароль Telnet для {}? Доступ с паролем после этого выключен.',
        'Видалити пароль Telnet для {}? Доступ з паролем після цього вимкнено.',
        '¿Quitar la contraseña Telnet de {}? El acceso con contraseña queda desactivado.'),
    # ------------------------------------------------------------ port settings, telnet port (T5)
    'pset_type': ('Type:', 'Type :', 'Typ:', 'Typ:', 'Tipo:', 'Tipo:', 'Тип:', 'Тип:', 'Tipo:'),
    'pset_grp_conn': ('Verbinding', 'Connexion', 'Připojení', 'Połączenie', 'Ligação', 'Connessione', 'Подключение', 'Підключення', 'Conexión'),
    'pset_tcp_port': ('TCP-poort:', 'Port TCP :', 'Port TCP:', 'Port TCP:', 'Porta TCP:', 'Porta TCP:', 'TCP-порт:', 'TCP-порт:', 'Puerto TCP:'),
    'pset_udp_port': ('UDP-poort:', 'Port UDP :', 'Port UDP:', 'Port UDP:', 'Porta UDP:', 'Porta UDP:', 'UDP-порт:', 'UDP-порт:', 'Puerto UDP:'),
    'pset_serial_dev': ('Seriële poort:', 'Port série :', 'Sériový port:', 'Port szeregowy:', 'Porta série:', 'Porta seriale:', 'Последовательный порт:', 'Послідовний порт:', 'Puerto serie:'),
    'pset_serial_baud': ('Baudrate:', 'Débit (bauds) :', 'Rychlost (baud):', 'Prędkość (baud):', 'Velocidade (baud):', 'Velocità (baud):', 'Скорость (бод):', 'Швидкість (бод):', 'Velocidad (baudios):'),
    'pset_interface': ('Interface:', 'Interface :', 'Rozhraní:', 'Interfejs:', 'Interface:', 'Interfaccia:', 'Интерфейс:', 'Інтерфейс:', 'Interfaz:'),
    'pset_slave_of': ('Multiport-TNC: slave van poort {}', 'TNC multiport : esclave du port {}', 'Vícekanálový TNC: podřízený portu {}', 'TNC wieloportowy: podrzędny portu {}', 'TNC multiporta: escravo da porta {}', 'TNC multiporta: slave della porta {}', 'Многопортовый TNC: ведомый порта {}', 'Багатопортовий TNC: підлеглий порту {}', 'TNC multipuerto: esclavo del puerto {}'),
    'pset_mcast': ('AXIP-multicast', 'Multicast AXIP', 'AXIP multicast', 'Multicast AXIP', 'Multicast AXIP', 'Multicast AXIP', 'AXIP-мультикаст', 'AXIP-мультикаст', 'Multicast AXIP'),
    'pset_serial_flow': ('Flow control:', 'Contrôle de flux :', 'Řízení toku:', 'Kontrola przepływu:', 'Controlo de fluxo:', 'Controllo di flusso:', 'Управление потоком:', 'Керування потоком:', 'Control de flujo:'),
    'pset_kiss_btn': ('KISS-instellingen …', 'Réglages KISS …', 'Nastavení KISS …', 'Ustawienia KISS …', 'Definições KISS …', 'Impostazioni KISS …', 'Настройки KISS …', 'Налаштування KISS …', 'Ajustes KISS …'),
    'pset_grp_ax25': ('AX.25-parameters', 'Paramètres AX.25', 'Parametry AX.25', 'Parametry AX.25', 'Parâmetros AX.25', 'Parametri AX.25', 'Параметры AX.25', 'Параметри AX.25', 'Parámetros AX.25'),
    'pset_txd': ('P-TXD:', 'P-TXD :', 'P-TXD:', 'P-TXD:', 'P-TXD:', 'P-TXD:', 'P-TXD:', 'P-TXD:', 'P-TXD:'),
    'pset_baud_timer': ('Baud (voor timers):', 'Bauds (pour les temporisateurs) :', 'Baud (pro časovače):', 'Baud (dla timerów):', 'Baud (para temporizadores):', 'Baud (per i timer):', 'Бод (для таймеров):', 'Бод (для таймерів):', 'Baudios (para temporizadores):'),
    'pset_t2': ('T2:', 'T2 :', 'T2:', 'T2:', 'T2:', 'T2:', 'T2:', 'T2:', 'T2:'),
    'pset_t2_auto': ('T2 automatisch', 'T2 automatique', 'T2 automaticky', 'T2 automatycznie', 'T2 automático', 'T2 automatico', 'T2 автоматически', 'T2 автоматично', 'T2 automático'),
    'pset_t3': ('T3:', 'T3 :', 'T3:', 'T3:', 'T3:', 'T3:', 'T3:', 'T3:', 'T3:'),
    'pset_n2': ('N2:', 'N2 :', 'N2:', 'N2:', 'N2:', 'N2:', 'N2:', 'N2:', 'N2:'),
    'pset_paclen': ('PacLen:', 'PacLen :', 'PacLen:', 'PacLen:', 'PacLen:', 'PacLen:', 'PacLen:', 'PacLen:', 'PacLen:'),
    'pset_maxframe': ('MaxFrame:', 'MaxFrame :', 'MaxFrame:', 'MaxFrame:', 'MaxFrame:', 'MaxFrame:', 'MaxFrame:', 'MaxFrame:', 'MaxFrame:'),
    'pset_maxframe_auto': ('MaxFrame automatisch', 'MaxFrame automatique', 'MaxFrame automaticky', 'MaxFrame automatycznie', 'MaxFrame automático', 'MaxFrame automatico', 'MaxFrame автоматически', 'MaxFrame автоматично', 'MaxFrame automático'),
    'pset_grp_stations': ('Stations', 'Stations', 'Stanice', 'Stacje', 'Estações', 'Stazioni', 'Станции', 'Станції', 'Estaciones'),
    'pset_dual_secondary': ('Dual-poort: poort {} is de secundaire poort van poort {}. De stations van de primaire poort gelden.', 'Double port : le port {} est le port secondaire du port {}. Les stations du port primaire s’appliquent.', 'Dvojitý port: port {} je sekundární port portu {}. Platí stanice primárního portu.', 'Port podwójny: port {} jest portem wtórnym portu {}. Obowiązują stacje portu głównego.', 'Porta dupla: a porta {} é a porta secundária da porta {}. Valem as estações da porta primária.', 'Porta doppia: la porta {} è la porta secondaria della porta {}. Valgono le stazioni della porta primaria.', 'Двойной порт: порт {} – вторичный порт порта {}. Действуют станции основного порта.', 'Подвійний порт: порт {} – вторинний порт порту {}. Діють станції основного порту.', 'Puerto doble: el puerto {} es el puerto secundario del puerto {}. Valen las estaciones del puerto primario.'),
    'pset_no_stations': ('Nog geen stations. Maak stations aan in de instellingen onder "Stations".', 'Pas encore de stations. Créez-les dans les réglages sous « Stations ».', 'Zatím žádné stanice. Vytvořte je v nastavení v části „Stanice“.', 'Brak stacji. Utwórz je w ustawieniach w zakładce „Stacje”.', 'Ainda sem estações. Crie-as nas definições em "Estações".', 'Nessuna stazione. Creale nelle impostazioni alla voce "Stazioni".', 'Станций пока нет. Создайте их в настройках в разделе «Станции».', 'Станцій ще немає. Створіть їх у налаштуваннях у розділі «Станції».', 'Aún no hay estaciones. Créalas en los ajustes en "Estaciones".'),
    'pset_bg': ('Achtergrond', 'Fond', 'Pozadí', 'Tło', 'Fundo', 'Sfondo', 'Фон', 'Тло', 'Fondo'),
    'pset_state_new': ('Nieuwe poort – wordt met "Opslaan" aangemaakt.', 'Nouveau port – créé avec « Enregistrer ».', 'Nový port – vytvoří se tlačítkem „Uložit“.', 'Nowy port – zostanie utworzony przyciskiem „Zapisz”.', 'Porta nova – criada com "Guardar".', 'Nuova porta – creata con "Salva".', 'Новый порт – создаётся кнопкой «Сохранить».', 'Новий порт – створюється кнопкою «Зберегти».', 'Puerto nuevo – se crea con "Guardar".'),
    'pset_state_not_init': ('Poort niet geïnitialiseerd – controleer de instellingen en sla op.', 'Port non initialisé – vérifiez les réglages et enregistrez.', 'Port není inicializován – zkontrolujte nastavení a uložte.', 'Port nie został zainicjowany – sprawdź ustawienia i zapisz.', 'Porta não inicializada – verifique as definições e guarde.', 'Porta non inizializzata – controlla le impostazioni e salva.', 'Порт не инициализирован – проверьте настройки и сохраните.', 'Порт не ініціалізовано – перевірте налаштування й збережіть.', 'Puerto sin inicializar – revisa los ajustes y guarda.'),
    'pset_state_running': ('Poort is actief.', 'Le port fonctionne.', 'Port běží.', 'Port działa.', 'A porta está ativa.', 'La porta è attiva.', 'Порт работает.', 'Порт працює.', 'El puerto está activo.'),
    'pset_state_not_running': ('Poort niet gestart – controleer de instellingen.', 'Port non démarré – vérifiez les réglages.', 'Port není spuštěn – zkontrolujte nastavení.', 'Port nie uruchomiony – sprawdź ustawienia.', 'Porta não iniciada – verifique as definições.', 'Porta non avviata – controlla le impostazioni.', 'Порт не запущен – проверьте настройки.', 'Порт не запущено – перевірте налаштування.', 'Puerto no iniciado – revisa los ajustes.'),
    'pset_err_port': ('Poort {}: {}', 'Port {} : {}', 'Port {}: {}', 'Port {}: {}', 'Porta {}: {}', 'Porta {}: {}', 'Порт {}: {}', 'Порт {}: {}', 'Puerto {}: {}'),
    'pset_err_title': ('Poortinstellingen niet opgeslagen', 'Réglages du port non enregistrés', 'Nastavení portu neuloženo', 'Ustawienia portu nie zapisane', 'Definições da porta não guardadas', 'Impostazioni della porta non salvate', 'Настройки порта не сохранены', 'Налаштування порту не збережено', 'Ajustes del puerto no guardados'),
    'pset_err_hint': ('Deze poorten houden hun vorige instellingen. Corrigeer de waarden en sla opnieuw op.', 'Ces ports gardent leurs réglages précédents. Corrigez les valeurs et enregistrez à nouveau.', 'Tyto porty si ponechají dosavadní nastavení. Opravte hodnoty a uložte znovu.', 'Te porty zachowują dotychczasowe ustawienia. Popraw wartości i zapisz ponownie.', 'Estas portas mantêm as definições anteriores. Corrija os valores e guarde de novo.', 'Queste porte mantengono le impostazioni precedenti. Correggi i valori e salva di nuovo.', 'Эти порты сохраняют прежние настройки. Исправьте значения и сохраните снова.', 'Ці порти зберігають попередні налаштування. Виправте значення й збережіть знову.', 'Estos puertos conservan sus ajustes anteriores. Corrige los valores y guarda de nuevo.'),
    'tn_bind': ('Bind-adres:', 'Adresse d’écoute :', 'Adresa naslouchání:', 'Adres nasłuchu:', 'Endereço de escuta:', 'Indirizzo di ascolto:', 'Адрес привязки:', 'Адреса прив’язки:', 'Dirección de escucha:'),
    'tn_hint_bind_all': ('Bereikbaar op alle netwerkinterfaces. Telnet is onversleuteld: gebruik voor toegang via internet liever een SSH-tunnel of VPN.', 'Accessible sur toutes les interfaces réseau. Telnet n’est pas chiffré : depuis Internet, préférez un tunnel SSH ou un VPN.', 'Dostupné na všech síťových rozhraních. Telnet není šifrovaný: pro přístup z internetu raději tunel SSH nebo VPN.', 'Dostępny na wszystkich interfejsach sieciowych. Telnet nie jest szyfrowany: do dostępu z internetu lepiej tunel SSH lub VPN.', 'Acessível em todas as interfaces de rede. O Telnet não é cifrado: para acesso pela internet use antes um túnel SSH ou VPN.', 'Raggiungibile su tutte le interfacce di rete. Telnet non è cifrato: per l’accesso da internet meglio un tunnel SSH o una VPN.', 'Доступен на всех сетевых интерфейсах. Telnet не шифруется: для доступа из интернета лучше SSH-туннель или VPN.', 'Доступний на всіх мережевих інтерфейсах. Telnet не шифрується: для доступу з інтернету краще SSH-тунель або VPN.', 'Accesible en todas las interfaces de red. Telnet no está cifrado: para acceder desde internet mejor un túnel SSH o una VPN.'),
    'tn_hint_bind_local': ('Alleen bereikbaar vanaf deze computer.', 'Accessible uniquement depuis cet ordinateur.', 'Dostupné jen z tohoto počítače.', 'Dostępny tylko z tego komputera.', 'Acessível só a partir deste computador.', 'Raggiungibile solo da questo computer.', 'Доступен только с этого компьютера.', 'Доступний лише з цього комп’ютера.', 'Accesible solo desde este ordenador.'),
    'tn_hint_bind_addr': ('Alleen bereikbaar via dit adres.', 'Accessible uniquement par cette adresse.', 'Dostupné jen přes tuto adresu.', 'Dostępny tylko pod tym adresem.', 'Acessível só por este endereço.', 'Raggiungibile solo a questo indirizzo.', 'Доступен только по этому адресу.', 'Доступний лише за цією адресою.', 'Accesible solo en esta dirección.'),
    'tn_tab_settings': ('Instellingen', 'Réglages', 'Nastavení', 'Ustawienia', 'Definições', 'Impostazioni', 'Настройки', 'Налаштування', 'Ajustes'),
    'tn_tab_limits': ('Limieten en doorverbinden', 'Limites et connexions sortantes', 'Limity a další spojení', 'Limity i dalsze połączenia', 'Limites e ligações seguintes', 'Limiti e connessioni in uscita', 'Ограничения и соединения', 'Обмеження та з’єднання', 'Límites y conexiones salientes'),
    'tn_tab_sessions': ('Sessies ({})', 'Sessions ({})', 'Relace ({})', 'Sesje ({})', 'Sessões ({})', 'Sessioni ({})', 'Сеансы ({})', 'Сеанси ({})', 'Sesiones ({})'),
    'tn_tab_log': ('Toegangslog', 'Journal d’accès', 'Protokol přístupů', 'Dziennik dostępu', 'Registo de acessos', 'Registro accessi', 'Журнал доступа', 'Журнал доступу', 'Registro de accesos'),
    'tn_fixed_hint': ('Vaste AX.25-waarden van de Telnet-poort: {}.', 'Valeurs AX.25 fixes du port Telnet : {}.', 'Pevné hodnoty AX.25 portu Telnet: {}.', 'Stałe wartości AX.25 portu Telnet: {}.', 'Valores AX.25 fixos da porta Telnet: {}.', 'Valori AX.25 fissi della porta Telnet: {}.', 'Фиксированные значения AX.25 порта Telnet: {}.', 'Фіксовані значення AX.25 порту Telnet: {}.', 'Valores AX.25 fijos del puerto Telnet: {}.'),
    'tn_grp_access': ('Toegang', 'Accès', 'Přístup', 'Dostęp', 'Acesso', 'Accesso', 'Доступ', 'Доступ', 'Acceso'),
    'tn_station': ('Node-station:', 'Station node :', 'Stanice node:', 'Stacja node:', 'Estação node:', 'Stazione node:', 'Станция node:', 'Станція node:', 'Estación node:'),
    'tn_no_node': ('Geen station van het type NODE. Maak eerst onder "Stations" een NODE-station aan.', 'Aucune station de type NODE. Créez d’abord une station NODE sous « Stations ».', 'Žádná stanice typu NODE. Nejprve vytvořte stanici NODE v části „Stanice“.', 'Brak stacji typu NODE. Najpierw utwórz stację NODE w zakładce „Stacje”.', 'Nenhuma estação do tipo NODE. Crie primeiro uma estação NODE em "Estações".', 'Nessuna stazione di tipo NODE. Crea prima una stazione NODE in "Stazioni".', 'Нет станции типа NODE. Сначала создайте станцию NODE в разделе «Станции».', 'Немає станції типу NODE. Спочатку створіть станцію NODE у розділі «Станції».', 'No hay estación de tipo NODE. Crea primero una estación NODE en "Estaciones".'),
    'tn_echo_off': ('Wachtwoord verbergen tijdens typen (Telnet-echo uit)', 'Masquer le mot de passe à la saisie (écho Telnet coupé)', 'Skrýt heslo při psaní (echo Telnet vypnuto)', 'Ukryj hasło podczas pisania (echo Telnet wył.)', 'Ocultar a senha ao escrever (eco Telnet desligado)', 'Nascondi la password durante la digitazione (eco Telnet spento)', 'Скрывать пароль при вводе (эхо Telnet выкл.)', 'Приховувати пароль під час введення (ехо Telnet вимк.)', 'Ocultar la contraseña al escribir (eco Telnet apagado)'),
    'tn_guest_login': ('Onbekende roepnamen zonder wachtwoord toelaten (gasttoegang)', 'Laisser entrer les indicatifs inconnus sans mot de passe (accès invité)', 'Pustit neznámé značky bez hesla (přístup hosta)', 'Wpuszczaj nieznane znaki bez hasła (dostęp gościa)', 'Deixar entrar indicativos desconhecidos sem senha (acesso de convidado)', 'Fai entrare nominativi sconosciuti senza password (accesso ospite)', 'Впускать неизвестные позывные без пароля (гостевой доступ)', 'Впускати невідомі позивні без пароля (гостьовий доступ)', 'Dejar entrar indicativos desconocidos sin contraseña (acceso de invitado)'),
    'tn_show_monitor': ('Telnet-verkeer in de monitor tonen', 'Afficher le trafic Telnet dans le moniteur', 'Zobrazit provoz Telnet v monitoru', 'Pokaż ruch Telnet w monitorze', 'Mostrar o tráfego Telnet no monitor', 'Mostra il traffico Telnet nel monitor', 'Показывать трафик Telnet в мониторе', 'Показувати трафік Telnet у моніторі', 'Mostrar el tráfico Telnet en el monitor'),
    'tn_takeover_same_ip': ('Nieuwe aanmelding (zelfde adres) neemt de sessie over', 'Nouvelle connexion (même adresse) reprend la session', 'Nové přihlášení (stejná adresa) převezme relaci', 'Nowe logowanie (ten sam adres) przejmuje sesję', 'Novo início (mesmo endereço) assume a sessão', 'Nuovo accesso (stesso indirizzo) subentra alla sessione', 'Новый вход (тот же адрес) заменяет сеанс', 'Новий вхід (та сама адреса) перебирає сеанс', 'Nuevo inicio (misma dirección) sustituye la sesión'),
    'tn_banner_count': ('{}/{} tekens', '{}/{} caractères', '{}/{} znaků', '{}/{} znaków', '{}/{} caracteres', '{}/{} caratteri', '{}/{} символов', '{}/{} символів', '{}/{} caracteres'),
    'tn_banner_cut': ('De begroeting heeft {} tekens. Alleen de eerste {} worden opgeslagen, de rest vervalt.', "Le message d’accueil a {} caractères. Seuls les {} premiers sont enregistrés, le reste est perdu.", 'Uvítání má {} znaků. Uloží se jen prvních {}, zbytek odpadne.', 'Powitanie ma {} znaków. Zapisanych zostanie tylko pierwszych {}, reszta przepada.', 'A saudação tem {} caracteres. Só os primeiros {} são guardados, o resto perde-se.', 'Il benvenuto ha {} caratteri. Vengono salvati solo i primi {}, il resto va perso.', 'В приветствии {} символов. Сохраняются только первые {}, остальное отбрасывается.', 'Привітання має {} символів. Зберігаються лише перші {}, решта відкидається.', 'El saludo tiene {} caracteres. Solo se guardan los primeros {}, el resto se pierde.'),
    'tn_grp_banner': ('Begroeting vóór de login', 'Message d’accueil avant la connexion', 'Uvítání před přihlášením', 'Powitanie przed logowaniem', 'Saudação antes do login', 'Benvenuto prima del login', 'Приветствие перед входом', 'Привітання перед входом', 'Saludo antes del inicio de sesión'),
    'tn_grp_limits': ('Limieten', 'Limites', 'Limity', 'Limity', 'Limites', 'Limiti', 'Ограничения', 'Обмеження', 'Límites'),
    'tn_lim_max_sessions': ('Sessies totaal:', 'Sessions au total :', 'Relací celkem:', 'Sesji łącznie:', 'Sessões no total:', 'Sessioni in totale:', 'Всего сеансов:', 'Усього сеансів:', 'Sesiones en total:'),
    'tn_lim_max_per_ip': ('Sessies per IP:', 'Sessions par IP :', 'Relací na IP:', 'Sesji na IP:', 'Sessões por IP:', 'Sessioni per IP:', 'Сеансов на IP:', 'Сеансів на IP:', 'Sesiones por IP:'),
    'tn_lim_login_timeout': ('Tijd voor de login:', 'Délai de connexion :', 'Čas na přihlášení:', 'Czas na logowanie:', 'Tempo para o login:', 'Tempo per il login:', 'Время на вход:', 'Час на вхід:', 'Tiempo para el inicio de sesión:'),
    'tn_lim_idle_timeout': ('Verbreken bij inactiviteit (0 = nooit):', 'Déconnexion après inactivité (0 = jamais) :', 'Odpojit po nečinnosti (0 = nikdy):', 'Rozłącz po bezczynności (0 = nigdy):', 'Desligar após inatividade (0 = nunca):', 'Disconnetti dopo inattività (0 = mai):', 'Отключать при простое (0 = никогда):', 'Відключати при простої (0 = ніколи):', 'Desconectar por inactividad (0 = nunca):'),
    'tn_lim_max_attempts': ('Mislukte logins per verbinding:', 'Échecs par connexion :', 'Neúspěšných pokusů na spojení:', 'Nieudanych prób na połączenie:', 'Tentativas falhadas por ligação:', 'Tentativi falliti per connessione:', 'Неудачных попыток на соединение:', 'Невдалих спроб на з’єднання:', 'Intentos fallidos por conexión:'),
    'tn_lim_fail_lock_count': ('IP blokkeren na mislukte logins:', 'Bloquer l’IP après échecs :', 'Zablokovat IP po neúspěšných pokusech:', 'Blokuj IP po nieudanych logowaniach:', 'Bloquear IP após logins falhados:', 'Blocca IP dopo login falliti:', 'Блокировать IP после неудачных входов:', 'Блокувати IP після невдалих входів:', 'Bloquear IP tras accesos fallidos:'),
    'tn_lim_fail_lock_window': ('… binnen:', '… en l’espace de :', '… během:', '… w ciągu:', '… no espaço de:', '… entro:', '… в течение:', '… протягом:', '… en un plazo de:'),
    'tn_lim_fail_lock_time': ('Blokkeerduur:', 'Durée du blocage :', 'Doba blokování:', 'Czas blokady:', 'Duração do bloqueio:', 'Durata del blocco:', 'Время блокировки:', 'Час блокування:', 'Duración del bloqueo:'),
    'tn_lim_log_retention': ('Log bewaren:', 'Conserver le journal :', 'Uchovávat protokol:', 'Przechowuj dziennik:', 'Guardar o registo:', 'Conserva il registro:', 'Хранить журнал:', 'Зберігати журнал:', 'Conservar el registro:'),
    'tn_unit_s': ('s', 's', 's', 's', 's', 's', 'с', 'с', 's'),
    'tn_unit_days': ('dagen', 'jours', 'dní', 'dni', 'dias', 'giorni', 'дней', 'днів', 'días'),
    'tn_lock_hint': ('De IP-blokkering is de eigen bescherming van de poort zolang er geen beveiligingssysteem draait.', 'Le blocage d’IP est la protection propre du port tant qu’aucun système de sécurité ne fonctionne.', 'Blokování IP je vlastní ochrana portu, dokud neběží bezpečnostní systém.', 'Blokada IP to własna ochrona portu, dopóki nie działa system bezpieczeństwa.', 'O bloqueio de IP é a proteção própria da porta enquanto não houver sistema de segurança.', 'Il blocco IP è la protezione propria della porta finché non è attivo un sistema di sicurezza.', 'Блокировка IP – собственная защита порта, пока не работает система безопасности.', 'Блокування IP – власний захист порту, поки не працює система безпеки.', 'El bloqueo de IP es la protección propia del puerto mientras no funcione un sistema de seguridad.'),
    'tn_grp_link': ('Doorverbinden', 'Connexions sortantes', 'Další spojení', 'Dalsze połączenia', 'Ligações seguintes', 'Connessioni in uscita', 'Дальнейшие соединения', 'Подальші з’єднання', 'Conexiones salientes'),
    'tn_link_all': ('toegestaan op alle radiopoorten', 'permises sur tous les ports radio', 'povoleno na všech rádiových portech', 'dozwolone na wszystkich portach radiowych', 'permitidas em todas as portas de rádio', 'consentite su tutte le porte radio', 'разрешены на всех радиопортах', 'дозволені на всіх радіопортах', 'permitidas en todos los puertos de radio'),
    'tn_link_some': ('alleen op deze poorten:', 'uniquement sur ces ports :', 'jen na těchto portech:', 'tylko na tych portach:', 'só nestas portas:', 'solo su queste porte:', 'только на этих портах:', 'лише на цих портах:', 'solo en estos puertos:'),
    'tn_link_no_ports': ('Geen radiopoorten.', 'Aucun port radio.', 'Žádné rádiové porty.', 'Brak portów radiowych.', 'Nenhuma porta de rádio.', 'Nessuna porta radio.', 'Радиопортов нет.', 'Радіопортів немає.', 'No hay puertos de radio.'),
    'tn_guest_col': ('ook gasten', 'invités aussi', 'i hosté', 'także goście', 'também convidados', 'anche ospiti', 'и гости', 'і гості', 'también invitados'),
    'tn_guest_hint_none': ('Gasten en gebruikers met toegang "alleen roepnaam" bereiken alleen de node-console, geen radiopoort.',
                           'Les invités et les utilisateurs avec accès « indicatif seul » n\'atteignent que la console du nœud, aucun port radio.',
                           'Hosté a uživatelé s přístupem „jen značka“ se dostanou jen do konzole uzlu, na žádný rádiový port.',
                           'Goście i użytkownicy z dostępem „tylko znak“ mają dostęp tylko do konsoli węzła, nie do portów radiowych.',
                           'Convidados e utilizadores com acesso "só indicativo" só chegam à consola do nó, a nenhuma porta de rádio.',
                           'Ospiti e utenti con accesso "solo nominativo" raggiungono solo la console del nodo, nessuna porta radio.',
                           'Гости и пользователи с доступом «только позывной» попадают только в консоль узла, не на радиопорты.',
                           'Гості та користувачі з доступом «лише позивний» потрапляють лише в консоль вузла, не на радіопорти.',
                           'Los invitados y usuarios con acceso "solo indicativo" solo llegan a la consola del nodo, a ningún puerto de radio.'),
    'tn_guest_hint_some': ('Gasten en gebruikers met toegang "alleen roepnaam" mogen op poort {} zenden – met een roepnaam die niemand controleert.',
                           'Les invités et les utilisateurs avec accès « indicatif seul » peuvent émettre sur le port {} – avec un indicatif que personne ne vérifie.',
                           'Hosté a uživatelé s přístupem „jen značka“ smí vysílat na portu {} – pod značkou, kterou nikdo neověřil.',
                           'Goście i użytkownicy z dostępem „tylko znak“ mogą nadawać na porcie {} – pod znakiem, którego nikt nie sprawdza.',
                           'Convidados e utilizadores com acesso "só indicativo" podem transmitir na porta {} – com um indicativo que ninguém verifica.',
                           'Ospiti e utenti con accesso "solo nominativo" possono trasmettere sulla porta {} – con un nominativo che nessuno verifica.',
                           'Гости и пользователи с доступом «только позывной» могут передавать на порту {} – под позывным, который никто не проверял.',
                           'Гості та користувачі з доступом «лише позивний» можуть передавати на порту {} – під позивним, який ніхто не перевіряв.',
                           'Los invitados y usuarios con acceso "solo indicativo" pueden transmitir en el puerto {} – con un indicativo que nadie comprueba.'),
    'tn_col_call': ('Roepnaam', 'Indicatif', 'Značka', 'Znak', 'Indicativo', 'Nominativo', 'Позывной', 'Позивний', 'Indicativo'),
    'tn_col_ip': ('IP-adres', 'Adresse IP', 'Adresa IP', 'Adres IP', 'Endereço IP', 'Indirizzo IP', 'IP-адрес', 'IP-адреса', 'Dirección IP'),
    'tn_col_since': ('sinds', 'depuis', 'od', 'od', 'desde', 'da', 'с', 'з', 'desde'),
    'tn_col_dur': ('Duur', 'Durée', 'Trvání', 'Czas', 'Duração', 'Durata', 'Длительность', 'Тривалість', 'Duración'),
    'tn_col_rx': ('ontvangen (bytes)', 'reçu (octets)', 'přijato (bajty)', 'odebrano (bajty)', 'recebido (bytes)', 'ricevuti (byte)', 'принято (байт)', 'отримано (байт)', 'recibido (bytes)'),
    'tn_col_tx': ('verzonden (bytes)', 'envoyé (octets)', 'odesláno (bajty)', 'wysłano (bajty)', 'enviado (bytes)', 'inviati (byte)', 'отправлено (байт)', 'надіслано (байт)', 'enviado (bytes)'),
    'tn_col_time': ('Tijd', 'Heure', 'Čas', 'Czas', 'Hora', 'Ora', 'Время', 'Час', 'Hora'),
    'tn_col_event': ('Gebeurtenis', 'Événement', 'Událost', 'Zdarzenie', 'Evento', 'Evento', 'Событие', 'Подія', 'Evento'),
    'tn_col_detail': ('Details', 'Détails', 'Podrobnosti', 'Szczegóły', 'Detalhes', 'Dettagli', 'Подробности', 'Подробиці', 'Detalles'),
    'tn_sess_not_running': ('De poort is niet actief – geen sessies.', 'Le port ne fonctionne pas – aucune session.', 'Port neběží – žádné relace.', 'Port nie działa – brak sesji.', 'A porta não está ativa – sem sessões.', 'La porta non è attiva – nessuna sessione.', 'Порт не работает – сеансов нет.', 'Порт не працює – сеансів немає.', 'El puerto no está activo – sin sesiones.'),
    'tn_sess_empty': ('Niemand aangemeld. Aangemelde Telnet-gebruikers verschijnen hier en als kanaal in het hoofdvenster.', 'Personne n’est connecté. Les utilisateurs Telnet connectés apparaissent ici et comme canal dans la fenêtre principale.', 'Nikdo není přihlášen. Přihlášení uživatelé Telnet se zobrazí zde a jako kanál v hlavním okně.', 'Nikt nie jest zalogowany. Zalogowani użytkownicy Telnet pojawią się tutaj i jako kanał w oknie głównym.', 'Ninguém ligado. Os utilizadores Telnet ligados aparecem aqui e como canal na janela principal.', 'Nessuno connesso. Gli utenti Telnet connessi compaiono qui e come canale nella finestra principale.', 'Никто не вошёл. Вошедшие пользователи Telnet появятся здесь и как канал в главном окне.', 'Ніхто не ввійшов. Користувачі Telnet, що ввійшли, з’являться тут і як канал у головному вікні.', 'Nadie conectado. Los usuarios Telnet conectados aparecen aquí y como canal en la ventana principal.'),
    'tn_sess_count': ('{} Telnet-gebruikers aangemeld.', '{} utilisateurs Telnet connectés.', 'Přihlášeno uživatelů Telnet: {}.', 'Zalogowanych użytkowników Telnet: {}.', '{} utilizadores Telnet ligados.', '{} utenti Telnet connessi.', 'Вошло пользователей Telnet: {}.', 'Увійшло користувачів Telnet: {}.', '{} usuarios Telnet conectados.'),
    'tn_log_filter': ('Roepnaam of IP:', 'Indicatif ou IP :', 'Značka nebo IP:', 'Znak lub IP:', 'Indicativo ou IP:', 'Nominativo o IP:', 'Позывной или IP:', 'Позивний або IP:', 'Indicativo o IP:'),
    'tn_log_fail_only': ('alleen mislukte logins en weigeringen', 'seulement échecs et refus', 'jen neúspěšné pokusy a odmítnutí', 'tylko nieudane logowania i odrzucenia', 'só falhas e recusas', 'solo tentativi falliti e rifiuti', 'только неудачные входы и отказы', 'лише невдалі входи й відмови', 'solo fallos y rechazos'),
    'tn_log_refresh': ('Vernieuwen', 'Actualiser', 'Obnovit', 'Odśwież', 'Atualizar', 'Aggiorna', 'Обновить', 'Оновити', 'Actualizar'),
    'tn_log_load': ('Uit bestand laden ({} dagen)', 'Charger depuis le fichier ({} jours)', 'Načíst ze souboru ({} dní)', 'Wczytaj z pliku ({} dni)', 'Carregar do ficheiro ({} dias)', 'Carica da file ({} giorni)', 'Загрузить из файла ({} дней)', 'Завантажити з файлу ({} днів)', 'Cargar desde archivo ({} días)'),
    'tn_log_loading': ('Laden …', 'Chargement …', 'Načítání …', 'Wczytywanie …', 'A carregar …', 'Caricamento …', 'Загрузка …', 'Завантаження …', 'Cargando …'),
    'tn_log_not_running': ('Poort niet actief. Oudere items via "Uit bestand laden".', 'Port arrêté. Entrées plus anciennes avec « Charger depuis le fichier ».', 'Port neběží. Starší záznamy přes „Načíst ze souboru“.', 'Port nie działa. Starsze wpisy przez „Wczytaj z pliku”.', 'Porta parada. Entradas antigas com "Carregar do ficheiro".', 'Porta ferma. Voci più vecchie con "Carica da file".', 'Порт не работает. Старые записи – «Загрузить из файла».', 'Порт не працює. Старіші записи – «Завантажити з файлу».', 'Puerto detenido. Entradas antiguas con "Cargar desde archivo".'),
    'tn_log_empty': ('Geen items. Verbindingen, logins en weigeringen van deze poort verschijnen hier.', 'Aucune entrée. Les connexions, ouvertures de session et refus de ce port apparaissent ici.', 'Žádné záznamy. Zde se zobrazí spojení, přihlášení a odmítnutí tohoto portu.', 'Brak wpisów. Tutaj pojawiają się połączenia, logowania i odrzucenia tego portu.', 'Sem entradas. Ligações, logins e recusas desta porta aparecem aqui.', 'Nessuna voce. Qui compaiono connessioni, login e rifiuti di questa porta.', 'Записей нет. Здесь появляются соединения, входы и отказы этого порта.', 'Записів немає. Тут з’являються з’єднання, входи й відмови цього порту.', 'Sin entradas. Aquí aparecen las conexiones, inicios de sesión y rechazos de este puerto.'),
    'tn_log_count': ('{} items (sinds programmastart)', '{} entrées (depuis le démarrage)', '{} záznamů (od spuštění programu)', '{} wpisów (od uruchomienia programu)', '{} entradas (desde o arranque)', '{} voci (dall’avvio del programma)', '{} записей (с запуска программы)', '{} записів (від запуску програми)', '{} entradas (desde el inicio del programa)'),
    'tn_log_count_file': ('{} items uit bestand', '{} entrées du fichier', '{} záznamů ze souboru', '{} wpisów z pliku', '{} entradas do ficheiro', '{} voci da file', '{} записей из файла', '{} записів із файлу', '{} entradas del archivo'),
    'tn_log_logout': ('{} aangemeld, ontvangen {} B, verzonden {} B', '{} connecté, reçu {} o, envoyé {} o', '{} přihlášen, přijato {} B, odesláno {} B', '{} zalogowany, odebrano {} B, wysłano {} B', '{} ligado, recebido {} B, enviado {} B', '{} connesso, ricevuti {} B, inviati {} B', '{} в сети, принято {} Б, отправлено {} Б', '{} у мережі, отримано {} Б, надіслано {} Б', '{} conectado, recibido {} B, enviado {} B'),
    'tn_ev_connect': ('Verbinding', 'Connexion', 'Spojení', 'Połączenie', 'Ligação', 'Connessione', 'Соединение', 'З’єднання', 'Conexión'),
    'tn_ev_rejected': ('geweigerd', 'refusée', 'odmítnuto', 'odrzucono', 'recusada', 'rifiutata', 'отклонено', 'відхилено', 'rechazada'),
    'tn_ev_login_ok': ('aangemeld', 'connecté', 'přihlášen', 'zalogowany', 'ligado', 'connesso', 'вход выполнен', 'вхід виконано', 'conectado'),
    'tn_ev_login_fail': ('login mislukt', 'échec de connexion', 'přihlášení selhalo', 'logowanie nieudane', 'login falhado', 'login fallito', 'вход не удался', 'вхід не вдався', 'inicio fallido'),
    'tn_ev_logout': ('afgemeld', 'déconnecté', 'odhlášen', 'wylogowany', 'desligado', 'disconnesso', 'выход', 'вихід', 'desconectado'),
    'tn_rs_bad_pw': ('verkeerd wachtwoord', 'mauvais mot de passe', 'špatné heslo', 'złe hasło', 'senha errada', 'password errata', 'неверный пароль', 'невірний пароль', 'contraseña incorrecta'),
    'tn_rs_unknown': ('onbekende roepnaam', 'indicatif inconnu', 'neznámá značka', 'nieznany znak', 'indicativo desconhecido', 'nominativo sconosciuto', 'неизвестный позывной', 'невідомий позивний', 'indicativo desconocido'),
    'tn_rs_blocked': ('item geblokkeerd', 'entrée bloquée', 'záznam zablokován', 'wpis zablokowany', 'entrada bloqueada', 'voce bloccata', 'запись заблокирована', 'запис заблоковано', 'entrada bloqueada'),
    'tn_rs_call_blocked': ('roepnaam op de blokkeerlijst', 'indicatif sur la liste de blocage', 'značka na seznamu blokovaných', 'znak na liście blokad', 'indicativo na lista de bloqueio', 'nominativo nella lista di blocco', 'позывной в списке блокировки', 'позивний у списку блокування', 'indicativo en la lista de bloqueo'),
    'tn_rs_off': ('Telnet-toegang uit', 'accès Telnet désactivé', 'přístup Telnet vypnut', 'dostęp Telnet wyłączony', 'acesso Telnet desligado', 'accesso Telnet disattivato', 'доступ по Telnet выключен', 'доступ через Telnet вимкнено', 'acceso Telnet desactivado'),
    'tn_rs_busy': ('al aangemeld', 'déjà connecté', 'již přihlášen', 'już zalogowany', 'já ligado', 'già connesso', 'уже в сети', 'уже в мережі', 'ya conectado'),
    'tn_rs_no_node': ('geen NODE-station', 'pas de station NODE', 'žádná stanice NODE', 'brak stacji NODE', 'sem estação NODE', 'nessuna stazione NODE', 'нет станции NODE', 'немає станції NODE', 'sin estación NODE'),
    'tn_rs_timeout': ('tijd verstreken', 'délai dépassé', 'vypršel čas', 'przekroczono czas', 'tempo esgotado', 'tempo scaduto', 'время истекло', 'час вичерпано', 'tiempo agotado'),
    'tn_rs_limit': ('te veel sessies', 'trop de sessions', 'příliš mnoho relací', 'za dużo sesji', 'sessões a mais', 'troppe sessioni', 'слишком много сеансов', 'забагато сеансів', 'demasiadas sesiones'),
    'tn_rs_limit_ip': ('te veel sessies van dit IP', 'trop de sessions de cette IP', 'příliš mnoho relací z této IP', 'za dużo sesji z tego IP', 'sessões a mais deste IP', 'troppe sessioni da questo IP', 'слишком много сеансов с этого IP', 'забагато сеансів з цього IP', 'demasiadas sesiones de esta IP'),
    'tn_rs_banned': ('IP geblokkeerd (beveiligingssysteem)', 'IP bannie (système de sécurité)', 'IP zablokována (bezpečnostní systém)', 'IP zablokowane (system bezpieczeństwa)', 'IP bloqueado (sistema de segurança)', 'IP bloccato (sistema di sicurezza)', 'IP заблокирован (система безопасности)', 'IP заблоковано (система безпеки)', 'IP bloqueada (sistema de seguridad)'),
    'tn_rs_locked': ('IP geblokkeerd na mislukte logins', 'IP bloquée après des échecs', 'IP zablokována po neúspěšných pokusech', 'IP zablokowane po nieudanych logowaniach', 'IP bloqueado após falhas', 'IP bloccato dopo login falliti', 'IP заблокирован после неудачных входов', 'IP заблоковано після невдалих входів', 'IP bloqueada tras fallos'),
    'tn_rs_limit_log': ('daglimiet bereikt, verdere items vandaag niet gelogd', 'limite journalière atteinte, entrées suivantes non journalisées', 'denní limit dosažen, další záznamy dnes nezapsány', 'dzienny limit osiągnięty, kolejne wpisy dziś nie są zapisywane', 'limite diário atingido, registos seguintes não guardados hoje', 'limite giornaliero raggiunto, altre voci oggi non registrate', 'дневной лимит достигнут, дальнейшие записи сегодня не сохраняются', 'денний ліміт досягнуто, подальші записи сьогодні не зберігаються', 'límite diario alcanzado, más entradas hoy no se registran'),
    'tn_rs_probe': ('vreemd protocol ({})', 'protocole étranger ({})', 'cizí protokol ({})', 'obcy protokół ({})', 'protocolo estranho ({})', 'protocollo estraneo ({})', 'чужой протокол ({})', 'чужий протокол ({})', 'protocolo ajeno ({})'),
    # GUI-249: NL, FR, CZ, PL, PT, IT, RU, UA, ES
    'pset_eff_title': (
        'Poortinstellingen opgeslagen',
        'Réglages du port enregistrés',
        'Nastavení portu uloženo',
        'Ustawienia portu zapisane',
        'Definições da porta guardadas',
        'Impostazioni della porta salvate',
        'Настройки порта сохранены',
        'Налаштування порту збережено',
        'Ajustes del puerto guardados'),
    'pset_eff_live': (
        'Poort {}: overgenomen',
        'Port {} : appliqué',
        'Port {}: převzato',
        'Port {}: przejęto',
        'Porta {}: aplicado',
        'Porta {}: applicato',
        'Порт {}: применено',
        'Порт {}: застосовано',
        'Puerto {}: aplicado'),
    'pset_eff_new_conn': (
        'Poort {}: geldt voor nieuwe verbindingen, lopende links blijven',
        'Port {} : vaut pour les nouvelles connexions, les liens en cours restent',
        'Port {}: platí pro nová spojení, běžící linky zůstávají',
        'Port {}: dotyczy nowych połączeń, trwające linki zostają',
        'Porta {}: vale para novas ligações, as ligações em curso ficam',
        'Porta {}: vale per le nuove connessioni, i link in corso restano',
        'Порт {}: действует для новых соединений, текущие линки остаются',
        'Порт {}: діє для нових з’єднань, поточні лінки лишаються',
        'Puerto {}: vale para conexiones nuevas, los enlaces en curso siguen'),
    'pset_eff_restart': (
        'Poort {}: wordt opnieuw gestart',
        'Port {} : redémarre',
        'Port {}: restartuje se',
        'Port {}: uruchamia się ponownie',
        'Porta {}: reinicia',
        'Porta {}: si riavvia',
        'Порт {}: перезапускается',
        'Порт {}: перезапускається',
        'Puerto {}: se reinicia'),
    'pset_eff_disco': (
        '– {} verbinding(en) verbroken',
        '– {} connexion(s) coupée(s)',
        '– {} spojení odpojeno',
        '– rozłączono połączenia: {}',
        '– {} ligação(ões) desligada(s)',
        '– {} connessione/i interrotta/e',
        '– отключено соединений: {}',
        '– від’єднано з’єднань: {}',
        '– {} conexión(es) cortada(s)'),
    # B25 (R82): device keys of the port settings
    'pset_serial_bytesize': ('Databits:', 'Bits de données :', 'Datové bity:', 'Bity danych:', 'Bits de dados:',
                             'Bit di dati:', 'Биты данных:', 'Біти даних:', 'Bits de datos:'),
    'pset_serial_parity': ('Pariteit:', 'Parité :', 'Parita:', 'Parzystość:', 'Paridade:', 'Parità:', 'Чётность:',
                           'Парність:', 'Paridad:'),
    'pset_serial_stopbits': ('Stopbits:', 'Bits d’arrêt :', 'Stop bity:', 'Bity stopu:', 'Bits de paragem:',
                             'Bit di stop:', 'Стоп-биты:', 'Стоп-біти:', 'Bits de parada:'),
    'pset_serial_write_timeout': ('Schrijf-timeout (s):', 'Timeout d’écriture (s) :', 'Timeout zápisu (s):',
                                  'Timeout zapisu (s):', 'Timeout de escrita (s):', 'Timeout di scrittura (s):',
                                  'Таймаут записи (с):', 'Таймаут запису (с):', 'Timeout de escritura (s):'),
    'pset_kiss_banner_wait': ('Wachten op TNC-melding (ms):', 'Attente bannière TNC (ms) :',
                              'Čekat na hlášení TNC (ms):', 'Czekaj na baner TNC (ms):', 'Esperar banner do TNC (ms):',
                              'Attesa banner TNC (ms):', 'Ждать баннер TNC (мс):', 'Чекати банер TNC (мс):',
                              'Esperar banner del TNC (ms):'),
    'pset_kiss_close_wait': ('Wachten bij sluiten (ms):', 'Attente à la fermeture (ms) :', 'Čekat při zavření (ms):',
                             'Czekaj przy zamknięciu (ms):', 'Esperar ao fechar (ms):', 'Attesa alla chiusura (ms):',
                             'Ждать при закрытии (мс):', 'Чекати при закритті (мс):', 'Esperar al cerrar (ms):'),
    'pset_tcp_send': ('Verzend-timeout (ms):', 'Timeout d’envoi (ms) :', 'Timeout odeslání (ms):',
                      'Timeout wysyłania (ms):', 'Timeout de envio (ms):', 'Timeout di invio (ms):',
                      'Таймаут отправки (мс):', 'Таймаут надсилання (мс):', 'Timeout de envío (ms):'),
    'pset_err_choice': ('alleen {}', 'seulement {}', 'jen {}', 'tylko {}', 'apenas {}', 'solo {}', 'только {}',
                        'лише {}', 'solo {}'),
    'pset_serial_format_tip': (
        'Tekenformaat van de seriële lijn. Standaard 8 N 1. Alleen wijzigen als de TNC een ander formaat vraagt. '
        'Elke wijziging herstart de poort.',
        'Format des caractères de la ligne série. Par défaut 8 N 1. À modifier seulement si le TNC exige un autre '
        'format. Chaque modification redémarre le port.',
        'Formát znaků sériové linky. Výchozí 8 N 1. Měňte jen tehdy, když TNC vyžaduje jiný formát. Každá změna '
        'port restartuje.',
        'Format znaków linii szeregowej. Domyślnie 8 N 1. Zmieniaj tylko, gdy TNC wymaga innego formatu. Każda '
        'zmiana restartuje port.',
        'Formato de caracteres da linha série. Predefinido 8 N 1. Alterar só se o TNC exigir outro formato. Cada '
        'alteração reinicia a porta.',
        'Formato dei caratteri della linea seriale. Predefinito 8 N 1. Cambiare solo se il TNC richiede un altro '
        'formato. Ogni modifica riavvia la porta.',
        'Формат символов последовательной линии. По умолчанию 8 N 1. Менять только, если TNC требует другой '
        'формат. Каждое изменение перезапускает порт.',
        'Формат символів послідовної лінії. Типово 8 N 1. Змінюйте лише, якщо TNC вимагає інший формат. Кожна '
        'зміна перезапускає порт.',
        'Formato de caracteres de la línea serie. Por defecto 8 N 1. Cambiar solo si el TNC exige otro formato. '
        'Cada cambio reinicia el puerto.'),
    'pset_serial_rtscts_tip': (
        'Hardware-flowcontrol RTS/CTS. Standaard uit (zoals voorheen). Elke wijziging herstart de poort.',
        'Contrôle de flux matériel RTS/CTS. Désactivé par défaut (comme avant). Chaque modification redémarre le port.',
        'Hardwarové řízení toku RTS/CTS. Výchozí vypnuto (jako dosud). Každá změna port restartuje.',
        'Sprzętowa kontrola przepływu RTS/CTS. Domyślnie wyłączona (jak dotąd). Każda zmiana restartuje port.',
        'Controlo de fluxo por hardware RTS/CTS. Desligado por predefinição (como antes). Cada alteração reinicia '
        'a porta.',
        'Controllo di flusso hardware RTS/CTS. Disattivato per impostazione predefinita (come prima). Ogni modifica '
        'riavvia la porta.',
        'Аппаратное управление потоком RTS/CTS. По умолчанию выключено (как раньше). Каждое изменение '
        'перезапускает порт.',
        'Апаратне керування потоком RTS/CTS. Типово вимкнено (як раніше). Кожна зміна перезапускає порт.',
        'Control de flujo por hardware RTS/CTS. Desactivado por defecto (como antes). Cada cambio reinicia el puerto.'),
    'pset_serial_write_timeout_tip': (
        'Zo lang mag schrijven naar de TNC blokkeren, daarna geldt het apparaat als weg. 0 (standaard): berekend '
        'uit de baudrate, minstens 3 s. 0 tot 120.',
        'Durée pendant laquelle une écriture vers le TNC peut bloquer avant que l’appareil soit considéré comme '
        'perdu. 0 (par défaut) : calculé d’après le débit, au moins 3 s. 0 à 120.',
        'Jak dlouho smí zápis do TNC viset, než se zařízení považuje za ztracené. 0 (výchozí): vypočteno z '
        'přenosové rychlosti, nejméně 3 s. 0 až 120.',
        'Jak długo zapis do TNC może się blokować, zanim urządzenie uznane zostanie za utracone. 0 (domyślnie): '
        'obliczone z prędkości, co najmniej 3 s. 0 do 120.',
        'Quanto tempo uma escrita para o TNC pode bloquear antes de o dispositivo contar como perdido. 0 '
        '(predefinido): calculado a partir do baud rate, pelo menos 3 s. 0 a 120.',
        'Per quanto una scrittura verso il TNC può bloccarsi prima che il dispositivo sia considerato perso. 0 '
        '(predefinito): calcolato dal baud rate, almeno 3 s. Da 0 a 120.',
        'Сколько запись в TNC может зависать, прежде чем устройство считается потерянным. 0 (по умолчанию): '
        'вычисляется по скорости, не менее 3 с. От 0 до 120.',
        'Скільки запис до TNC може зависати, перш ніж пристрій вважається втраченим. 0 (типово): обчислюється за '
        'швидкістю, щонайменше 3 с. Від 0 до 120.',
        'Cuánto puede bloquearse una escritura al TNC antes de que el dispositivo se dé por perdido. 0 (por '
        'defecto): calculado a partir del baud rate, al menos 3 s. De 0 a 120.'),
    'pset_kiss_banner_wait_tip': (
        'Alleen KISS serieel: zo lang wacht PoPT na het openen op de melding van de TNC. Standaard 1000 ms, '
        '0 tot 10000.',
        'KISS série seulement : durée d’attente de la bannière du TNC après l’ouverture. Par défaut 1000 ms, '
        '0 à 10000.',
        'Jen sériový KISS: jak dlouho PoPT po otevření čeká na hlášení TNC. Výchozí 1000 ms, 0 až 10000.',
        'Tylko KISS szeregowy: jak długo PoPT po otwarciu czeka na baner TNC. Domyślnie 1000 ms, 0 do 10000.',
        'Só KISS série: quanto tempo o PoPT espera pelo banner do TNC após abrir. Predefinido 1000 ms, 0 a 10000.',
        'Solo KISS seriale: quanto PoPT attende il banner del TNC dopo l’apertura. Predefinito 1000 ms, da 0 a '
        '10000.',
        'Только последовательный KISS: сколько PoPT ждёт баннер TNC после открытия. По умолчанию 1000 мс, '
        'от 0 до 10000.',
        'Лише послідовний KISS: скільки PoPT чекає на банер TNC після відкриття. Типово 1000 мс, від 0 до 10000.',
        'Solo KISS serie: cuánto espera PoPT el banner del TNC tras abrir. Por defecto 1000 ms, de 0 a 10000.'),
    'pset_kiss_close_wait_tip': (
        'Alleen KISS serieel: wachttijd rond het KISS-eindcommando bij het sluiten (half ervoor, half erna). '
        'Standaard 2000 ms, 0 tot 10000.',
        'KISS série seulement : attente autour de la commande de fin KISS à la fermeture (moitié avant, moitié '
        'après). Par défaut 2000 ms, 0 à 10000.',
        'Jen sériový KISS: čekání kolem příkazu ukončení KISS při zavření (půl před, půl po). Výchozí 2000 ms, '
        '0 až 10000.',
        'Tylko KISS szeregowy: czekanie wokół polecenia końca KISS przy zamknięciu (połowa przed, połowa po). '
        'Domyślnie 2000 ms, 0 do 10000.',
        'Só KISS série: espera em torno do comando de fim KISS ao fechar (metade antes, metade depois). '
        'Predefinido 2000 ms, 0 a 10000.',
        'Solo KISS seriale: attesa attorno al comando di fine KISS alla chiusura (metà prima, metà dopo). '
        'Predefinito 2000 ms, da 0 a 10000.',
        'Только последовательный KISS: ожидание вокруг команды завершения KISS при закрытии (половина до, '
        'половина после). По умолчанию 2000 мс, от 0 до 10000.',
        'Лише послідовний KISS: очікування навколо команди завершення KISS при закритті (половина до, половина '
        'після). Типово 2000 мс, від 0 до 10000.',
        'Solo KISS serie: espera alrededor del comando de fin KISS al cerrar (mitad antes, mitad después). Por '
        'defecto 2000 ms, de 0 a 10000.'),
    'pset_tcp_send_tip': (
        'Alleen KISS TCP: zo lang mag verzenden naar de server blokkeren, daarna geldt de verbinding als weg. '
        'Standaard 200 ms (zoals voorheen), 50 tot 30000.',
        'KISS TCP seulement : durée pendant laquelle un envoi vers le serveur peut bloquer avant que la liaison '
        'soit considérée comme perdue. Par défaut 200 ms (comme avant), 50 à 30000.',
        'Jen KISS TCP: jak dlouho smí odeslání na server viset, než se spojení považuje za ztracené. Výchozí '
        '200 ms (jako dosud), 50 až 30000.',
        'Tylko KISS TCP: jak długo wysyłanie do serwera może się blokować, zanim połączenie uznane zostanie za '
        'utracone. Domyślnie 200 ms (jak dotąd), 50 do 30000.',
        'Só KISS TCP: quanto tempo um envio para o servidor pode bloquear antes de a ligação contar como perdida. '
        'Predefinido 200 ms (como antes), 50 a 30000.',
        'Solo KISS TCP: per quanto un invio al server può bloccarsi prima che il collegamento sia considerato '
        'perso. Predefinito 200 ms (come prima), da 50 a 30000.',
        'Только KISS TCP: сколько отправка на сервер может зависать, прежде чем связь считается потерянной. '
        'По умолчанию 200 мс (как раньше), от 50 до 30000.',
        'Лише KISS TCP: скільки надсилання на сервер може зависати, перш ніж зв’язок вважається втраченим. '
        'Типово 200 мс (як раніше), від 50 до 30000.',
        'Solo KISS TCP: cuánto puede bloquearse un envío al servidor antes de que el enlace se dé por perdido. '
        'Por defecto 200 ms (como antes), de 50 a 30000.'),
    'pset_type_access_hint': (
        'Type {}: fabriekswaarden voor de kanaaltoegang {}. Deze poort houdt zijn waarden {}.',
        'Type {} : valeurs d’usine de l’accès au canal {}. Ce port garde ses valeurs {}.',
        'Typ {}: tovární hodnoty přístupu ke kanálu {}. Tento port si ponechá své hodnoty {}.',
        'Typ {}: fabryczne wartości dostępu do kanału {}. Ten port zachowuje swoje wartości {}.',
        'Tipo {}: valores de fábrica do acesso ao canal {}. Esta porta mantém os seus valores {}.',
        'Tipo {}: valori di fabbrica dell’accesso al canale {}. Questa porta mantiene i suoi valori {}.',
        'Тип {}: заводские значения доступа к каналу {}. Этот порт сохраняет свои значения {}.',
        'Тип {}: заводські значення доступу до каналу {}. Цей порт зберігає свої значення {}.',
        'Tipo {}: valores de fábrica del acceso al canal {}. Este puerto conserva sus valores {}.'),
    'pset_type_access_apply': ('Fabriekswaarden overnemen', 'Reprendre les valeurs d’usine', 'Převzít tovární hodnoty',
                               'Przejmij wartości fabryczne', 'Usar valores de fábrica', 'Usa valori di fabbrica',
                               'Взять заводские значения', 'Взяти заводські значення', 'Usar valores de fábrica'),
}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_TELNET.get(key, (en,) * 9))
    return table


STR_TABLE_TELNET = _build()
