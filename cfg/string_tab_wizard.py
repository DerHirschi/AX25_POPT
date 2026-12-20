"""
Wizard texts (DEV-Wizard), merged into cfg/string_tab.STR_TABLE. Prefix: wz_.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN/NL written by hand; the other languages use the English text until they are translated
(plan §4.6, question 9).
Placeholders {} stay in every language. Example values in help texts are made up (RFC 5737, MD1ABC).
"""

_DE_EN_NL = {
    # ------------------------------------------------------------ frame / buttons
    'wz_btn_back': ('◀ Zurück', '◀ Back', '◀ Terug'),
    'wz_btn_next': ('Weiter ▶', 'Next ▶', 'Volgende ▶'),
    'wz_btn_cancel': ('Abbrechen', 'Cancel', 'Annuleren'),
    'wz_btn_finish': ('✔ Fertig – speichern', '✔ Finish – save', '✔ Klaar – opslaan'),
    'wz_btn_close': ('Schließen', 'Close', 'Sluiten'),
    'wz_step_x_of_y': ('Schritt {} von {}', 'Step {} of {}', 'Stap {} van {}'),
    'wz_step_preview': ('Überblick', 'Summary', 'Overzicht'),
    'wz_step_done': ('Fertig', 'Done', 'Klaar'),
    'wz_cancel_ask_title': ('Einrichtung abbrechen?', 'Cancel the setup?', 'Instelling annuleren?'),
    'wz_cancel_ask': ('Es wird nichts gespeichert.', 'Nothing will be saved.', 'Er wordt niets opgeslagen.'),
    'wz_cancel_ask_first': (
        'Es wird nichts gespeichert. PoPT startet ohne Einrichtung,\n'
        'der Assistent erscheint beim nächsten Start wieder.',
        'Nothing will be saved. PoPT starts without setup,\n'
        'the assistant shows up again on the next start.',
        'Er wordt niets opgeslagen. PoPT start zonder instellingen,\n'
        'de assistent verschijnt bij de volgende start opnieuw.'),
    'wz_preview_intro': ('Das wird jetzt gespeichert:', 'This will be saved now:', 'Dit wordt nu opgeslagen:'),
    'wz_preview_radio': ('Senden auf Funk – nur wenn du es ankreuzt:', 'Transmitting on air – only if you tick it:',
                         'Zenden via de radio – alleen als je het aanvinkt:'),
    'wz_preview_no_radio': ('Dieser Assistent schaltet keine Bake, keinen Digipeater und keinen Forward ein.',
                            'This assistant switches on no beacon, no digipeater and no forward.',
                            'Deze assistent schakelt geen baken, geen digipeater en geen forward in.'),
    'wz_note_kiss_init': (
        'Beim Start von PoPT bekommt der TNC die KISS-Einstellungen (TXD, Persistenz …). '
        'Manche TNCs schalten dabei kurz den Sender ein.',
        'When PoPT starts, the TNC gets the KISS settings (TXD, persistence …). '
        'Some TNCs key the transmitter briefly while doing so.',
        'Bij het starten van PoPT krijgt de TNC de KISS-instellingen (TXD, persistentie …). '
        'Sommige TNC\'s schakelen daarbij kort de zender in.'),
    'wz_note_modem': (
        'Beim Start von PoPT bekommt das Modem die KISS-Einstellungen. Gesendet wird, wenn du eine Verbindung '
        'aufbaust oder dich jemand connectet – PoPT antwortet dann auf deinem Rufzeichen.',
        'When PoPT starts, the modem gets the KISS settings. It transmits when you connect or when someone '
        'connects to you – PoPT then answers on your call.',
        'Bij het starten van PoPT krijgt de modem de KISS-instellingen. Er wordt gezonden als je verbinding maakt '
        'of als iemand met jou verbindt – PoPT antwoordt dan op je roepnaam.'),
    'wz_note_kernel': (
        'Gesendet wird, wenn du eine Verbindung aufbaust oder dich jemand connectet – PoPT antwortet dann auf '
        'deinem Rufzeichen.',
        'It transmits when you connect or when someone connects to you – PoPT then answers on your call.',
        'Er wordt gezonden als je verbinding maakt of als iemand met jou verbindt – PoPT antwoordt dan op je '
        'roepnaam.'),
    'wz_note_axip_all': (
        'UDP-Port {} lauscht auf allen Netzwerk-Schnittstellen (0.0.0.0). Aus dem Internet ist er nur erreichbar, '
        'wenn dein Router ihn weiterleitet.',
        'UDP port {} listens on all network interfaces (0.0.0.0). It is reachable from the internet only if '
        'your router forwards it.',
        'UDP-poort {} luistert op alle netwerkinterfaces (0.0.0.0). Vanaf het internet is hij alleen bereikbaar '
        'als je router hem doorstuurt.'),
    'wz_done_ok': ('Geschafft! Alles ist gespeichert.', 'Done! Everything is saved.', 'Gelukt! Alles is opgeslagen.'),
    'wz_done_fail': ('Nicht alles hat geklappt:', 'Not everything worked:', 'Niet alles is gelukt:'),
    'wz_area_general': ('Allgemein', 'General', 'Algemeen'),
    'wz_area_station': ('Station', 'Station', 'Station'),
    'wz_area_port': ('Port', 'Port', 'Poort'),
    'wz_probe_running': ('prüfe …', 'checking …', 'controleren …'),
    'wz_probe_sends_ask': ('Bei dieser Prüfung wird das Gerät kurz angesprochen. Manche TNCs schalten dabei den Sender ein.\nJetzt prüfen?',
                           'This check talks to the device briefly. Some TNCs key the transmitter while doing so.\nCheck now?',
                           'Deze controle spreekt het apparaat kort aan. Sommige TNC\'s schakelen daarbij de zender in.\nNu controleren?'),
    'wz_probe_override': ('Trotzdem weiter', 'Continue anyway', 'Toch doorgaan'),
    # ------------------------------------------------------------ errors
    'wz_err_required': ('Bitte ausfüllen.', 'Please fill in.', 'Graag invullen.'),
    'wz_err_call': ('„{}“ ist kein gültiges Rufzeichen (2–6 Zeichen A–Z/0–9, optional -SSID 0–15).',
                    '"{}" is not a valid call (2–6 characters A–Z/0–9, optional -SSID 0–15).',
                    '"{}" is geen geldige roepnaam (2–6 tekens A–Z/0–9, optioneel -SSID 0–15).'),
    'wz_err_locator': ('„{}“ ist kein gültiger Locator (z. B. JO62QM).', '"{}" is not a valid locator (e.g. JO62QM).',
                       '"{}" is geen geldige locator (bijv. JO62QM).'),
    'wz_err_locator_short': ('„{}“ ist zu ungenau – bitte 6 Stellen (z. B. JO62QM) oder leer lassen.',
                             '"{}" is too coarse – please use 6 characters (e.g. JO62QM) or leave it empty.',
                             '"{}" is te grof – gebruik 6 tekens (bijv. JO62QM) of laat het leeg.'),
    'wz_err_port_number': ('Bitte eine Zahl von {} bis {}.', 'Please a number from {} to {}.',
                           'Graag een getal van {} tot {}.'),
    'wz_err_host': ('„{}“ ist keine gültige Adresse.', '"{}" is not a valid address.', '"{}" is geen geldig adres.'),
    'wz_err_text': ('Höchstens {} Zeichen, eine Zeile.', 'At most {} characters, one line.',
                    'Maximaal {} tekens, één regel.'),
    'wz_err_probe': ('Die Prüfung ist fehlgeschlagen.', 'The check failed.', 'De controle is mislukt.'),
    'wz_probe_error': ('Prüfung nicht möglich: {}', 'Check not possible: {}', 'Controle niet mogelijk: {}'),
    'wz_apply_error': ('Fehler beim Speichern: {}', 'Error while saving: {}', 'Fout bij opslaan: {}'),
    # ------------------------------------------------------------ W1 first start
    'wz_fs_title': ('PoPT einrichten', 'Set up PoPT', 'PoPT instellen'),
    'wz_fs_welcome_title': ('Willkommen', 'Welcome', 'Welkom'),
    'wz_fs_welcome_help': (
        'Willkommen bei PoPT! In wenigen Schritten richtest du deine Station ein.\n'
        'Alles lässt sich später in den Einstellungen ändern.',
        'Welcome to PoPT! A few steps set up your station.\n'
        'Everything can be changed later in the settings.',
        'Welkom bij PoPT! In een paar stappen stel je je station in.\n'
        'Alles kan later in de instellingen worden gewijzigd.'),
    'wz_lang': ('Sprache', 'Language', 'Taal'),
    'wz_theme': ('Aussehen', 'Look', 'Uiterlijk'),
    'wz_fs_station_title': ('Deine Station', 'Your station', 'Jouw station'),
    'wz_fs_station_help': (
        'Dein Rufzeichen ist deine Adresse im Packet-Radio-Netz.',
        'Your call is your address in the packet radio network.',
        'Je roepnaam is je adres in het packet-radionetwerk.'),
    'wz_call': ('Rufzeichen', 'Call', 'Roepnaam'),
    'wz_call_help': ('z. B. MD1ABC oder MD1ABC-1', 'e.g. MD1ABC or MD1ABC-1', 'bijv. MD1ABC of MD1ABC-1'),
    'wz_name': ('Vorname', 'First name', 'Voornaam'),
    'wz_locator': ('Locator', 'Locator', 'Locator'),
    'wz_locator_help': ('6 Stellen, z. B. JO62QM (für Entfernungen und Karte)',
                        '6 characters, e.g. JO62QM (for distances and the map)',
                        '6 tekens, bijv. JO62QM (voor afstanden en kaart)'),
    'wz_qth': ('QTH (Ort)', 'QTH (town)', 'QTH (plaats)'),
    'wz_fs_way_title': ('Verbindung', 'Connection', 'Verbinding'),
    'wz_fs_way_help': ('Wie kommst du ins Packet-Radio-Netz?', 'How do you reach the packet radio network?',
                       'Hoe bereik je het packet-radionetwerk?'),
    'wz_fs_way': ('Verbindungsart', 'Kind of connection', 'Soort verbinding'),
    'wz_way_serial': ('Funkgerät mit TNC', 'Radio with a TNC', 'Radio met een TNC'),
    'wz_way_serial_help': ('TNC am seriellen oder USB-Anschluss (KISS), z. B. TNC2, TNC-Pi',
                           'TNC on a serial or USB port (KISS), e.g. TNC2, TNC-Pi',
                           'TNC op een seriële of USB-poort (KISS), bijv. TNC2, TNC-Pi'),
    'wz_way_modem': ('Soundkarten-Modem', 'Sound card modem', 'Geluidskaartmodem'),
    'wz_way_modem_help': ('z. B. Direwolf – KISS über TCP, auf diesem Rechner oder im LAN',
                          'e.g. Direwolf – KISS over TCP, on this computer or in the LAN',
                          'bijv. Direwolf – KISS via TCP, op deze computer of in het LAN'),
    'wz_way_axip': ('Über das Internet (AXIP)', 'Over the internet (AXIP)', 'Via het internet (AXIP)'),
    'wz_way_axip_help': ('Verbindung zu einem Knoten über UDP, ganz ohne Funkgerät',
                         'Link to a node over UDP, no radio needed',
                         'Verbinding met een knooppunt via UDP, zonder radio'),
    'wz_way_later': ('Später einrichten', 'Set up later', 'Later instellen'),
    'wz_way_later_help': ('Erst einmal ohne Port starten', 'Start without a port for now',
                          'Voorlopig zonder poort starten'),
    'wz_fs_serial_title': ('TNC anschließen', 'Connect the TNC', 'TNC aansluiten'),
    'wz_fs_serial_help': (
        'Der TNC muss im KISS-Modus sein. Unter Linux braucht dein Benutzer meist die Gruppe „dialout“.',
        'The TNC must be in KISS mode. On Linux your user usually needs the group "dialout".',
        'De TNC moet in KISS-modus staan. Onder Linux heeft je gebruiker meestal de groep "dialout" nodig.'),
    'wz_serial_dev': ('Anschluss', 'Device', 'Aansluiting'),
    'wz_serial_dev_help': ('z. B. /dev/ttyUSB0 oder COM3', 'e.g. /dev/ttyUSB0 or COM3', 'bijv. /dev/ttyUSB0 of COM3'),
    'wz_serial_baud': ('Geschwindigkeit (Baud)', 'Speed (baud)', 'Snelheid (baud)'),
    'wz_port_name': ('Name des Ports', 'Port name', 'Naam van de poort'),
    'wz_fs_modem_title': ('Soundkarten-Modem', 'Sound card modem', 'Geluidskaartmodem'),
    'wz_fs_modem_help': (
        'PoPT verbindet sich mit dem KISS-Port des Modems. Bei Direwolf steht er in direwolf.conf (KISSPORT, Standard 8001).',
        'PoPT connects to the KISS port of the modem. For Direwolf it is in direwolf.conf (KISSPORT, default 8001).',
        'PoPT verbindt met de KISS-poort van de modem. Bij Direwolf staat die in direwolf.conf (KISSPORT, standaard 8001).'),
    'wz_host': ('Adresse', 'Address', 'Adres'),
    'wz_modem_host_help': ('127.0.0.1 = dieser Rechner', '127.0.0.1 = this computer', '127.0.0.1 = deze computer'),
    'wz_tcp_port': ('TCP-Port', 'TCP port', 'TCP-poort'),
    'wz_modem_port_help': ('Direwolf: 8001', 'Direwolf: 8001', 'Direwolf: 8001'),
    'wz_modem_note': ('Das Modem muss nicht jetzt laufen – PoPT verbindet sich beim Start.',
                      'The modem need not run now – PoPT connects when it starts.',
                      'De modem hoeft nu niet te draaien – PoPT verbindt bij het starten.'),
    'wz_fs_axip_title': ('Internet (AXIP)', 'Internet (AXIP)', 'Internet (AXIP)'),
    'wz_fs_axip_help': (
        'PoPT wartet auf diesem UDP-Port auf AX.25-Pakete, auf allen Netzwerk-Schnittstellen. '
        'Die Gegenstelle (Knoten) muss deine Adresse kennen.',
        'PoPT waits for AX.25 packets on this UDP port, on all network interfaces. '
        'The other side (node) must know your address.',
        'PoPT wacht op deze UDP-poort op AX.25-pakketten, op alle netwerkinterfaces. '
        'De tegenpartij (knooppunt) moet je adres kennen.'),
    'wz_udp_port': ('UDP-Port', 'UDP port', 'UDP-poort'),
    'wz_axip_port_help': ('Im Router ggf. freigeben', 'Open it in your router if needed',
                          'Zo nodig openzetten in je router'),
    'wz_axip_note': ('Die Adresse des Knotens gibst du beim Verbinden an (Call + IP:Port).',
                     'You enter the node address when you connect (call + IP:port).',
                     'Het adres van het knooppunt geef je op bij het verbinden (call + IP:poort).'),
    # preview lines
    'wz_ch_lang': ('Sprache', 'Language', 'Taal'),
    'wz_ch_call': ('Rufzeichen (Sysop)', 'Call (sysop)', 'Roepnaam (sysop)'),
    'wz_ch_name': ('Name', 'Name', 'Naam'),
    'wz_ch_locator': ('Locator', 'Locator', 'Locator'),
    'wz_ch_qth': ('QTH', 'QTH', 'QTH'),
    'wz_ch_no_port': ('Kein Port – später unter Einstellungen ▸ Ports', 'No port – later in Settings ▸ Ports',
                      'Geen poort – later via Instellingen ▸ Poorten'),
    'wz_ch_port': ('Neuer Port ({}, {})', 'New port ({}, {})', 'Nieuwe poort ({}, {})'),
    # results
    'wz_res_station': ('Station {} gespeichert', 'Station {} saved', 'Station {} opgeslagen'),
    'wz_res_station_fail': ('Station {} nicht gespeichert', 'Station {} not saved', 'Station {} niet opgeslagen'),
    'wz_res_port': ('Port {} „{}“ angelegt – er startet mit PoPT', 'Port {} "{}" created – it starts with PoPT',
                    'Poort {} "{}" aangemaakt – hij start met PoPT'),
    'wz_res_port_fail': ('Port {} nicht angelegt', 'Port {} not created', 'Poort {} niet aangemaakt'),
    'wz_res_backup': ('Sicherung der bisherigen Einstellungen: {}', 'Backup of the previous settings: {}',
                      'Back-up van de vorige instellingen: {}'),
    'wz_res_no_port_id': ('Kein freier Port-Platz', 'No free port slot', 'Geen vrije poortplaats'),
    'wz_done_next': ('Tipp: Weitere Ports und Baken richtest du unter Einstellungen › Einrichtung & Assistenten '
                     'ein – dort prüft PoPT auch deine Einrichtung.',
                     'Tip: set up more ports and beacons under Settings › Setup & assistants – PoPT also checks '
                     'your setup there.',
                     'Tip: meer poorten en bakens stel je in onder Instellingen › Instelling & assistenten – daar '
                     'controleert PoPT ook je instelling.'),
    # ------------------------------------------------------------ W2 add a port
    'wz_pw_title': ('Port hinzufügen', 'Add a port', 'Poort toevoegen'),
    'wz_pw_menu': ('Port-Assistent …', 'Port assistant …', 'Poort-assistent …'),
    'wz_pw_kind_title': ('Was möchtest du anschließen?', 'What do you want to connect?', 'Wat wil je aansluiten?'),
    'wz_pw_kind_help': ('Wähle die Art des neuen Ports. Alles Weitere kannst du später in den Port-Einstellungen ändern.',
                        'Choose the kind of the new port. Everything else can be changed later in the port settings.',
                        'Kies het soort nieuwe poort. De rest kun je later in de poortinstellingen wijzigen.'),
    'wz_pw_kind': ('Art', 'Kind', 'Soort'),
    'wz_pw_telnet': ('Telnet-Zugang', 'Telnet access', 'Telnet-toegang'),
    'wz_pw_telnet_help': ('Andere melden sich per Telnet an deinem Node an.',
                          'Others log in to your node via Telnet.',
                          'Anderen loggen via Telnet in op je node.'),
    'wz_pw_kernel': ('Linux-AX.25', 'Linux AX.25', 'Linux AX.25'),
    'wz_pw_kernel_help': ('Eine fertige AX.25-Schnittstelle des Systems (z. B. ax0).',
                          'A ready AX.25 interface of the system (e.g. ax0).',
                          'Een kant-en-klare AX.25-interface van het systeem (bijv. ax0).'),
    'wz_pw_telnet_title': ('Telnet-Zugang', 'Telnet access', 'Telnet-toegang'),
    'wz_pw_telnet_step_help': (
        'Auf welcher Adresse und welchem TCP-Port nimmt PoPT Telnet-Verbindungen an? '
        '127.0.0.1 erlaubt nur Verbindungen von diesem Rechner.',
        'On which address and TCP port does PoPT accept Telnet connections? '
        '127.0.0.1 allows connections from this computer only.',
        'Op welk adres en welke TCP-poort accepteert PoPT Telnet-verbindingen? '
        '127.0.0.1 staat alleen verbindingen van deze computer toe.'),
    'wz_pw_tn_bind': ('Adresse', 'Address', 'Adres'),
    'wz_pw_tn_bind_help': ('0.0.0.0 = von überall erreichbar', '0.0.0.0 = reachable from everywhere',
                           '0.0.0.0 = overal bereikbaar'),
    'wz_pw_tn_station': ('Node-Station', 'Node station', 'Node-station'),
    'wz_pw_tn_station_help': ('Telnet-Nutzer landen an diesem Node.', 'Telnet users arrive at this node.',
                              'Telnet-gebruikers komen bij deze node uit.'),
    'wz_pw_tn_no_node': ('Es gibt noch keine Station vom Typ NODE. Lege sie zuerst unter Einstellungen ▸ Stationen an.',
                         'There is no station of type NODE yet. Create one first in Settings ▸ Stations.',
                         'Er is nog geen station van het type NODE. Maak die eerst aan via Instellingen ▸ Stations.'),
    'wz_pw_tn_guest': ('Gast-Anmeldung erlauben', 'Allow guest login', 'Gastaanmelding toestaan'),
    'wz_pw_kernel_title': ('Linux-AX.25-Schnittstelle', 'Linux AX.25 interface', 'Linux AX.25-interface'),
    'wz_pw_kernel_step_help': (
        'PoPT nutzt eine Schnittstelle, die das System schon eingerichtet hat (kissattach, ax25-tools).',
        'PoPT uses an interface the system has already set up (kissattach, ax25-tools).',
        'PoPT gebruikt een interface die het systeem al heeft ingesteld (kissattach, ax25-tools).'),
    'wz_pw_kernel_iface': ('Schnittstelle', 'Interface', 'Interface'),
    'wz_pw_stations_title': ('Stationen auf dem Port', 'Stations on the port', 'Stations op de poort'),
    'wz_pw_stations_help': ('Welche deiner Stationen sollen auf diesem Port erreichbar sein?',
                            'Which of your stations shall be reachable on this port?',
                            'Welke van je stations moeten op deze poort bereikbaar zijn?'),
    'wz_pw_stations': ('Stationen', 'Stations', 'Stations'),
    'wz_pw_no_stations': ('Es gibt noch keine Station. Lege sie unter Einstellungen ▸ Stationen an.',
                          'There is no station yet. Create one in Settings ▸ Stations.',
                          'Er is nog geen station. Maak er een aan via Instellingen ▸ Stations.'),
    'wz_pw_name_title': ('Name des Ports', 'Name of the port', 'Naam van de poort'),
    'wz_pw_start_now': ('Port jetzt starten (PoPT kann dann auf Funk antworten)',
                        'Start the port now (PoPT may then answer on air)',
                        'Poort nu starten (PoPT kan dan via de radio antwoorden)'),
    'wz_pr_check': ('Prüfen', 'Check', 'Controleren'),
    'wz_btn_anyway': ('Trotzdem weiter', 'Go on anyway', 'Toch doorgaan'),
    'wz_pr_serial_ok': ('{} ist da.', '{} is there.', '{} is aanwezig.'),
    'wz_pr_serial_missing': ('{} gibt es (noch) nicht – ist der TNC eingesteckt?',
                             '{} does not exist (yet) – is the TNC plugged in?',
                             '{} bestaat (nog) niet – is de TNC aangesloten?'),
    'wz_pr_serial_perm': ('Kein Zugriff auf {} – unter Linux meist: Benutzer in die Gruppe dialout.',
                          'No access to {} – on Linux usually: add the user to the group dialout.',
                          'Geen toegang tot {} – onder Linux meestal: gebruiker in de groep dialout.'),
    'wz_pr_tcp_ok': ('Modem auf {}:{} antwortet.', 'Modem at {}:{} answers.', 'Modem op {}:{} antwoordt.'),
    'wz_pr_tcp_refused': ('{}:{} lehnt ab – läuft das Modem (z. B. Direwolf)?',
                          '{}:{} refuses – is the modem (e.g. Direwolf) running?',
                          '{}:{} weigert – draait het modem (bijv. Direwolf)?'),
    'wz_pr_tcp_timeout': ('{}:{} antwortet nicht.', '{}:{} does not answer.', '{}:{} antwoordt niet.'),
    'wz_pr_tcp_error': ('{}:{} nicht erreichbar ({}).', '{}:{} not reachable ({}).', '{}:{} niet bereikbaar ({}).'),
    'wz_pr_bind_ok': ('Port {} ist frei.', 'Port {} is free.', 'Poort {} is vrij.'),
    'wz_pr_bind_busy': ('Port {} ist schon belegt (anderes Programm).', 'Port {} is already in use (other program).',
                        'Poort {} is al in gebruik (ander programma).'),
    'wz_pr_bind_perm': ('Port {} darf nicht benutzt werden (unter 1024 nur mit Rechten).',
                        'Port {} may not be used (below 1024 only with rights).',
                        'Poort {} mag niet gebruikt worden (onder 1024 alleen met rechten).'),
    'wz_pr_kernel_ok': ('Schnittstelle {} ist da.', 'Interface {} is there.', 'Interface {} is aanwezig.'),
    'wz_pr_kernel_missing': ('Schnittstelle {} gibt es (noch) nicht.', 'Interface {} does not exist (yet).',
                             'Interface {} bestaat (nog) niet.'),
    'wz_pr_skip_own': ('Nicht geprüft – das benutzt schon Port {}.', 'Not checked – port {} already uses this.',
                       'Niet gecontroleerd – poort {} gebruikt dit al.'),
    'wz_pr_kernel_linux_only': ('Nur unter Linux.', 'Linux only.', 'Alleen onder Linux.'),
    'wz_err_port_used': ('Das nutzt schon Port {} „{}“.', 'Port {} "{}" already uses this.',
                         'Poort {} "{}" gebruikt dit al.'),
    'wz_err_no_node': ('Bitte eine Node-Station wählen.', 'Please choose a node station.',
                       'Kies een node-station.'),
    'wz_err_no_station': ('Bitte mindestens eine Station wählen.', 'Please choose at least one station.',
                          'Kies minstens één station.'),
    'wz_note_telnet_open': (
        'Der Telnet-Port {} ist von anderen Rechnern erreichbar. Gib ihn im Router nur frei, '
        'wenn du das willst, und vergib Passwörter.',
        'The Telnet port {} is reachable from other computers. Only open it in the router if you want that, '
        'and set passwords.',
        'De Telnet-poort {} is bereikbaar vanaf andere computers. Open hem alleen in de router als je dat wilt, '
        'en stel wachtwoorden in.'),
    'wz_note_telnet_local': ('Telnet ist nur von diesem Rechner erreichbar (127.0.0.1).',
                             'Telnet is reachable from this computer only (127.0.0.1).',
                             'Telnet is alleen bereikbaar vanaf deze computer (127.0.0.1).'),
    'wz_note_telnet_guest': ('Gäste können sich ohne Passwort anmelden.', 'Guests can log in without a password.',
                             'Gasten kunnen zonder wachtwoord inloggen.'),
    'wz_note_telnet_pw': ('Passwörter für Telnet-Nutzer vergibst du in der Benutzer-Datenbank.',
                          'Passwords for Telnet users are set in the user database.',
                          'Wachtwoorden voor Telnet-gebruikers stel je in de gebruikersdatabase in.'),
    'wz_note_port_start': ('Der Port startet gleich nach dem Speichern.', 'The port starts right after saving.',
                           'De poort start direct na het opslaan.'),
    'wz_ch_port_id': ('Port-Nummer', 'Port number', 'Poortnummer'),
    'wz_ch_tn_station': ('Node-Station', 'Node station', 'Node-station'),
    'wz_ch_tn_guest': ('Gast-Anmeldung', 'Guest login', 'Gastaanmelding'),
    'wz_ch_stations': ('Stationen', 'Stations', 'Stations'),
    'wz_res_port_saved': ('Port {} „{}“ gespeichert', 'Port {} "{}" saved', 'Poort {} "{}" opgeslagen'),
    'wz_res_port_next_start': ('Port {} startet beim nächsten Start von PoPT.', 'Port {} starts with the next start of PoPT.',
                               'Poort {} start bij de volgende start van PoPT.'),
    'wz_res_port_starting': ('Port {} wird gestartet …', 'Port {} is starting …', 'Poort {} wordt gestart …'),
    'wz_res_port_running': ('Port {} läuft.', 'Port {} is running.', 'Poort {} draait.'),
    'wz_res_port_not_running': ('Port {} läuft (noch) nicht – sieh in den Port-Einstellungen und im Log nach.',
                                'Port {} is not running (yet) – look at the port settings and the log.',
                                'Poort {} draait (nog) niet – kijk in de poortinstellingen en het log.'),
    # ------------------------------------------------------------ W3 beacon
    'wz_bw_menu': ('Baken-Assistent …', 'Beacon assistant …', 'Baken-assistent …'),
    'wz_bw_title': ('Bake einrichten', 'Set up a beacon', 'Baken instellen'),
    'wz_area_beacon': ('Bake', 'Beacon', 'Baken'),
    'wz_bw_port_title': ('Auf welchem Port soll die Bake laufen?', 'On which port should the beacon run?',
                         'Op welke poort moet het baken lopen?'),
    'wz_bw_port_help': ('Eine Bake ist ein kurzer Text, den PoPT in festen Abständen als UI-Paket aussendet – '
                        'z. B. dein Rufzeichen, dein QTH und wie man dich erreicht.',
                        'A beacon is a short text PoPT sends at fixed intervals as a UI packet – '
                        'e.g. your call, your QTH and how to reach you.',
                        'Een baken is een korte tekst die PoPT op vaste tijden als UI-pakket uitzendt – '
                        'bijv. je roepnaam, je QTH en hoe men je bereikt.'),
    'wz_bw_port': ('Port', 'Port', 'Poort'),
    'wz_bw_no_port_info': ('Es gibt noch keinen Port. Richte zuerst einen Port ein (Einstellungen › Port-Assistent).',
                           'There is no port yet. Set up a port first (Settings › Port assistant).',
                           'Er is nog geen poort. Stel eerst een poort in (Instellingen › Poort-assistent).'),
    'wz_err_bw_no_port': ('Ohne Port kann keine Bake laufen.', 'A beacon needs a port.',
                          'Zonder poort kan er geen baken lopen.'),
    'wz_bw_call_title': ('Mit welchem Rufzeichen?', 'With which call?', 'Met welke roepnaam?'),
    'wz_bw_call_help': ('Die Bake wird mit einem deiner eigenen Rufzeichen gesendet. Angeboten werden die Stationen '
                        'dieses Ports.',
                        'The beacon is sent with one of your own calls. The stations of this port are offered.',
                        'Het baken wordt met een van je eigen roepnamen verzonden. De stations van deze poort '
                        'worden aangeboden.'),
    'wz_bw_own_call': ('Absender', 'Sender', 'Afzender'),
    'wz_bw_no_station_info': ('Es gibt noch keine eigene Station. Lege zuerst eine Station an.',
                              'There is no own station yet. Create a station first.',
                              'Er is nog geen eigen station. Maak eerst een station aan.'),
    'wz_err_bw_no_station': ('Ohne eigenes Rufzeichen kann keine Bake laufen.', 'A beacon needs an own call.',
                             'Zonder eigen roepnaam kan er geen baken lopen.'),
    'wz_bw_dest_title': ('An wen geht die Bake?', 'Who is the beacon addressed to?', 'Aan wie is het baken gericht?'),
    'wz_bw_dest_help': ('Das Ziel ist nur eine Adresse im Paket, keine Verbindung. Üblich ist BEACON oder ID. '
                        'Über Digipeater (Via) erreicht die Bake mehr Stationen, belegt aber auch mehr Funkzeit.',
                        'The destination is only an address in the packet, not a connection. BEACON or ID is usual. '
                        'Via digipeaters the beacon reaches more stations, but it also takes more air time.',
                        'De bestemming is alleen een adres in het pakket, geen verbinding. Gebruikelijk is BEACON '
                        'of ID. Via digipeaters bereikt het baken meer stations, maar het kost ook meer zendtijd.'),
    'wz_bw_dest': ('Ziel', 'Destination', 'Bestemming'),
    'wz_bw_dest_hint': ('z. B. BEACON', 'e.g. BEACON', 'bijv. BEACON'),
    'wz_bw_via': ('Via (optional)', 'Via (optional)', 'Via (optioneel)'),
    'wz_bw_via_hint': ('Rufzeichen mit Leerzeichen getrennt, z. B. MD2DIG. Leer = direkt.',
                       'Calls separated by spaces, e.g. MD2DIG. Empty = direct.',
                       'Roepnamen gescheiden door spaties, bijv. MD2DIG. Leeg = direct.'),
    'wz_err_bw_vias': ('Höchstens {} Via-Rufzeichen.', 'At most {} via calls.', 'Hoogstens {} via-roepnamen.'),
    'wz_bw_text_title': ('Was soll in der Bake stehen?', 'What should the beacon say?', 'Wat moet er in het baken staan?'),
    'wz_bw_text_help': ('Kurz halten: jede Bake belegt den Kanal. Variablen wie $ver oder $date füllt PoPT '
                        'beim Senden aus.',
                        'Keep it short: every beacon takes the channel. Variables like $ver or $date are filled in '
                        'by PoPT when sending.',
                        'Houd het kort: elk baken bezet het kanaal. Variabelen zoals $ver of $date vult PoPT in '
                        'bij het zenden.'),
    'wz_bw_text': ('Text', 'Text', 'Tekst'),
    'wz_bw_text_hint': ('Höchstens 256 Byte (nach dem Ausfüllen der Variablen).',
                        'At most 256 bytes (after the variables are filled in).',
                        'Hoogstens 256 bytes (na het invullen van de variabelen).'),
    'wz_bw_text_vars': ('Variablen: $ver (PoPT-Version), $date, $time, $uptime, $portNr, $parmPacLen, $parmMaxFrame',
                        'Variables: $ver (PoPT version), $date, $time, $uptime, $portNr, $parmPacLen, $parmMaxFrame',
                        'Variabelen: $ver (PoPT-versie), $date, $time, $uptime, $portNr, $parmPacLen, $parmMaxFrame'),
    'wz_err_bw_text_long': ('Der Text ist {} Byte lang, erlaubt sind {}.', 'The text is {} bytes long, {} are allowed.',
                            'De tekst is {} bytes lang, {} zijn toegestaan.'),
    'wz_bw_interval_title': ('Wie oft soll die Bake gesendet werden?', 'How often should the beacon be sent?',
                             'Hoe vaak moet het baken worden verzonden?'),
    'wz_bw_interval_help': ('Rücksicht auf den Kanal: nicht öfter als alle 10 Minuten, 30 Minuten sind ein guter Wert. '
                            'Feinere Zeitpläne gibt es später in den Baken-Einstellungen.',
                            'Be kind to the channel: not more often than every 10 minutes, 30 minutes is a good value. '
                            'Finer schedules are in the beacon settings later.',
                            'Houd rekening met het kanaal: niet vaker dan elke 10 minuten, 30 minuten is een goede '
                            'waarde. Fijnere schema\'s vind je later in de bakeninstellingen.'),
    'wz_bw_interval': ('Abstand', 'Interval', 'Interval'),
    'wz_bw_min_10': ('alle 10 Minuten', 'every 10 minutes', 'elke 10 minuten'),
    'wz_bw_min_20': ('alle 20 Minuten', 'every 20 minutes', 'elke 20 minuten'),
    'wz_bw_min_30': ('alle 30 Minuten (empfohlen)', 'every 30 minutes (recommended)', 'elke 30 minuten (aanbevolen)'),
    'wz_bw_min_60': ('jede Stunde', 'every hour', 'elk uur'),
    'wz_bw_enable_now': ('Bake jetzt einschalten (sendet auf Funk)', 'Switch the beacon on now (transmits on air)',
                         'Baken nu inschakelen (zendt via de radio)'),
    'wz_ch_bw_port': ('Port', 'Port', 'Poort'),
    'wz_ch_bw_from_to': ('Von > An', 'From > To', 'Van > Aan'),
    'wz_ch_bw_interval': ('Abstand (Minuten)', 'Interval (minutes)', 'Interval (minuten)'),
    'wz_ch_bw_text': ('Text ({}/{} Byte)', 'Text ({}/{} bytes)', 'Tekst ({}/{} bytes)'),
    'wz_ch_bw_state': ('Eingeschaltet', 'Switched on', 'Ingeschakeld'),
    'wz_note_bw_radio': ('Ohne Haken wird die Bake ausgeschaltet gespeichert.',
                         'Without the tick the beacon is saved switched off.',
                         'Zonder vinkje wordt het baken uitgeschakeld opgeslagen.'),
    'wz_note_bw_switch_off': ('Alle Baken sind global abgeschaltet (Hauptfenster) – auch diese sendet erst nach dem '
                              'Einschalten dort.',
                              'All beacons are switched off globally (main window) – this one too only transmits '
                              'once that is switched on.',
                              'Alle bakens zijn globaal uitgeschakeld (hoofdvenster) – ook dit baken zendt pas als '
                              'die schakelaar aan staat.'),
    'wz_note_bw_same': ('Es gibt schon eine Bake mit demselben Port, Absender und Ziel. Die neue kommt dazu, die '
                        'alte bleibt.',
                        'There already is a beacon with the same port, sender and destination. The new one is added, '
                        'the old one stays.',
                        'Er is al een baken met dezelfde poort, afzender en bestemming. Het nieuwe komt erbij, het '
                        'oude blijft.'),
    'wz_note_bw_vars': ('Einige Variablen kann PoPT erst beim Senden ausfüllen; sie stehen hier noch als $…',
                        'Some variables can only be filled in by PoPT when sending; they still show as $… here.',
                        'Sommige variabelen kan PoPT pas bij het zenden invullen; ze staan hier nog als $…'),
    'wz_note_bw_settings_open': ('Ein Einstellungsfenster ist offen. Schließe es ohne Speichern, sonst überschreibt '
                                 'es die neue Bake.',
                                 'A settings window is open. Close it without saving, otherwise it overwrites the '
                                 'new beacon.',
                                 'Er is een instellingenvenster open. Sluit het zonder op te slaan, anders '
                                 'overschrijft het het nieuwe baken.'),
    'wz_res_bw_saved': ('Bake {} > {} auf Port {} gespeichert', 'Beacon {} > {} on port {} saved',
                        'Baken {} > {} op poort {} opgeslagen'),
    'wz_res_bw_on': ('Die Bake ist eingeschaltet und sendet alle {} Minuten.',
                     'The beacon is switched on and transmits every {} minutes.',
                     'Het baken is ingeschakeld en zendt elke {} minuten.'),
    'wz_res_bw_off': ('Die Bake ist ausgeschaltet. Einschalten: Einstellungen › Baken.',
                      'The beacon is switched off. To switch it on: Settings › Beacons.',
                      'Het baken is uitgeschakeld. Inschakelen: Instellingen › Bakens.'),
    # ------------------------------------------------------------ S9 setup check / assistants
    'wz_sc_menu': ('Einrichtung & Assistenten …', 'Setup & assistants …', 'Instelling & assistenten …'),
    'wz_sc_title': ('Einrichtung & Assistenten', 'Setup & assistants', 'Instelling & assistenten'),
    'wz_sc_help': ('Hier startest du die Assistenten. Darunter prüft PoPT deine Einrichtung auf Lücken und Risiken – '
                   'es wird nichts geändert und nichts gesendet.',
                   'Start the assistants here. Below, PoPT checks your setup for gaps and risks – nothing is changed '
                   'and nothing is sent.',
                   'Hier start je de assistenten. Daaronder controleert PoPT je instelling op gaten en risico\'s – '
                   'er wordt niets gewijzigd en niets verzonden.'),
    'wz_sc_assistants': ('Assistenten', 'Assistants', 'Assistenten'),
    'wz_sc_port_help': ('TNC, Soundkarten-Modem, AXIP, Telnet oder Linux-AX.25 anschließen',
                        'Connect a TNC, sound card modem, AXIP, Telnet or Linux AX.25',
                        'TNC, geluidskaartmodem, AXIP, Telnet of Linux-AX.25 aansluiten'),
    'wz_sc_beacon_help': ('Eine Text-Bake anlegen (ausgeschaltet, bis du sie einschaltest)',
                          'Create a text beacon (switched off until you switch it on)',
                          'Een tekstbaken aanmaken (uit tot je het inschakelt)'),
    'wz_sc_check': ('Prüfung der Einrichtung', 'Setup check', 'Controle van de instelling'),
    'wz_sc_again': ('↻ Neu prüfen', '↻ Check again', '↻ Opnieuw controleren'),
    'wz_sc_all_ok': ('Alles in Ordnung – nichts gefunden.', 'All fine – nothing found.', 'Alles in orde – niets gevonden.'),
    'wz_sc_summary': ('{} Fehler, {} Warnungen, {} Hinweise', '{} errors, {} warnings, {} notes',
                      '{} fouten, {} waarschuwingen, {} opmerkingen'),
    'wz_sc_fix_port': ('Port-Assistent', 'Port assistant', 'Poort-assistent'),
    'wz_sc_fix_beacon': ('Baken-Assistent', 'Beacon assistant', 'Baken-assistent'),
    'wz_sc_fix_settings': ('Einstellungen', 'Settings', 'Instellingen'),
    'wz_ck_no_station': ('Es gibt keine eigene Station (Rufzeichen). Ohne Station kann PoPT nicht verbinden.',
                         'There is no own station (call). Without a station PoPT cannot connect.',
                         'Er is geen eigen station (roepnaam). Zonder station kan PoPT niet verbinden.'),
    'wz_ck_no_port': ('Es gibt keinen Port – PoPT hat keine Verbindung nach außen.',
                      'There is no port – PoPT has no connection to the outside.',
                      'Er is geen poort – PoPT heeft geen verbinding naar buiten.'),
    'wz_ck_station_no_port': ('Station {} hängt an keinem Port und ist darum nicht erreichbar.',
                              'Station {} is on no port and therefore cannot be reached.',
                              'Station {} hangt aan geen enkele poort en is daarom niet bereikbaar.'),
    'wz_ck_port_no_station': ('Port {} „{}“ hat keine Station – niemand kann über ihn verbinden.',
                              'Port {} "{}" has no station – nobody can connect through it.',
                              'Poort {} "{}" heeft geen station – niemand kan erover verbinden.'),
    'wz_ck_port_unknown_call': ('Port {} „{}“ nennt Station {}, die es nicht (mehr) gibt.',
                                'Port {} "{}" names station {}, which does not exist (any more).',
                                'Poort {} "{}" noemt station {}, die niet (meer) bestaat.'),
    'wz_ck_port_clash': ('Port {} und Port {} nutzen dasselbe Gerät bzw. denselben Netz-Port – einer von beiden '
                         'startet nicht.',
                         'Port {} and port {} use the same device or network port – one of them does not start.',
                         'Poort {} en poort {} gebruiken hetzelfde apparaat of dezelfde netwerkpoort – een van beide '
                         'start niet.'),
    'wz_ck_telnet_no_node': ('Telnet-Port {} „{}“ hat keine Node-Station – Anmeldungen gehen ins Leere.',
                             'Telnet port {} "{}" has no node station – logins go nowhere.',
                             'Telnet-poort {} "{}" heeft geen node-station – aanmeldingen lopen nergens heen.'),
    'wz_ck_telnet_open_guest': ('Telnet-Port {} „{}“ ist von anderen Rechnern erreichbar und lässt Gäste ohne '
                                'Passwort herein.',
                                'Telnet port {} "{}" can be reached from other computers and lets guests in '
                                'without a password.',
                                'Telnet-poort {} "{}" is bereikbaar vanaf andere computers en laat gasten zonder '
                                'wachtwoord binnen.'),
    'wz_ck_telnet_open': ('Telnet-Port {} „{}“ ist von anderen Rechnern erreichbar – vergib Passwörter in der '
                          'Benutzer-Datenbank.',
                          'Telnet port {} "{}" can be reached from other computers – set passwords in the user '
                          'database.',
                          'Telnet-poort {} "{}" is bereikbaar vanaf andere computers – stel wachtwoorden in in de '
                          'gebruikersdatabase.'),
    'wz_ck_beacon_call': ('Bake {} > {} (Port {}): der Absender ist keine eigene Station.',
                          'Beacon {} > {} (port {}): the sender is not an own station.',
                          'Baken {} > {} (poort {}): de afzender is geen eigen station.'),
    'wz_ck_beacon_port': ('Bake {} > {}: Port {} gibt es nicht.', 'Beacon {} > {}: port {} does not exist.',
                          'Baken {} > {}: poort {} bestaat niet.'),
    'wz_ck_beacon_often': ('Bake {} > {} (Port {}) sendet alle {} Minuten – bitte nicht öfter als alle 10 Minuten.',
                           'Beacon {} > {} (port {}) transmits every {} minutes – please not more often than every '
                           '10 minutes.',
                           'Baken {} > {} (poort {}) zendt elke {} minuten – graag niet vaker dan elke 10 minuten.'),
    'wz_ck_beacon_empty': ('Bake {} > {} (Port {}) ist eingeschaltet, hat aber keinen Text.',
                           'Beacon {} > {} (port {}) is switched on but has no text.',
                           'Baken {} > {} (poort {}) is ingeschakeld maar heeft geen tekst.'),
    'wz_ck_beacon_switch_off': ('Baken sind eingeschaltet, aber global abgeschaltet (Hauptfenster) – sie senden nicht.',
                                'Beacons are switched on but switched off globally (main window) – they do not '
                                'transmit.',
                                'Bakens zijn ingeschakeld maar globaal uitgeschakeld (hoofdvenster) – ze zenden niet.'),
    'wz_ck_no_locator': ('Kein Locator eingetragen – Entfernungen und Karte bleiben leer.',
                         'No locator set – distances and the map stay empty.',
                         'Geen locator ingesteld – afstanden en kaart blijven leeg.'),
    'wz_ck_bad_locator': ('Locator „{}“ ist ungültig oder zu kurz (6 Zeichen, z. B. JO62QM).',
                          'Locator "{}" is invalid or too short (6 characters, e.g. JO62QM).',
                          'Locator "{}" is ongeldig of te kort (6 tekens, bijv. JO62QM).'),
    'wz_ck_igate_rf': ('APRS-I-Gate sendet Pakete aus dem Internet auf Funk (IS→RF). Prüfe, ob du das willst.',
                       'The APRS I-Gate sends packets from the internet on air (IS→RF). Check that you want this.',
                       'De APRS-I-Gate zendt pakketten van internet via de radio (IS→RF). Controleer of je dat wilt.'),
}


def _build() -> dict:
    table = {}
    for key, (de, en, nl) in _DE_EN_NL.items():
        table[key] = (de, en, nl) + (en,) * 8
    return table


STR_TABLE_WIZARD = _build()
