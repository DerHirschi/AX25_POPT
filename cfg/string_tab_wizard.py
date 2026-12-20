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
        'Beim Start von PoPT bekommt das Modem die KISS-Einstellungen. Gesendet wird erst, wenn du eine Verbindung aufbaust.',
        'When PoPT starts, the modem gets the KISS settings. It transmits only when you connect.',
        'Bij het starten van PoPT krijgt de modem de KISS-instellingen. Er wordt pas gezonden als je verbinding maakt.'),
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
    'wz_done_next': ('Tipp: Weitere Ports, Baken und APRS findest du unter Einstellungen.',
                     'Tip: more ports, beacons and APRS are in the settings.',
                     'Tip: meer poorten, bakens en APRS vind je in de instellingen.'),
}


def _build() -> dict:
    table = {}
    for key, (de, en, nl) in _DE_EN_NL.items():
        table[key] = (de, en, nl) + (en,) * 8
    return table


STR_TABLE_WIZARD = _build()
