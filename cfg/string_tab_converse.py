"""
Converse settings GUI texts (DEV-Converse), merged into cfg/string_tab.STR_TABLE.

Prefix cv_ = settings tab "Converse" (gui/settings/guiConverseSettings.py), plus the tab name.
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; the other nine languages in _TR_CONVERSE were translated by an
AI agent and keep placeholders ({}) and technical terms. A key missing there falls back to English.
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
    'cv_web_hostnet': ('Web-Nutzer im Host-Netz', 'Web users in the host network'),
    'cv_axip_hint': ('AXIP-Partner: Die IP-Adresse kommt aus der User-DB (AXIP) oder der MH-Liste, '
                     'wie bei jeder AXIP-Verbindung. Telnet-Ports sind für Host-Links nicht geeignet.',
                     'AXIP partners: the IP address comes from the user DB (AXIP) or the MH list, '
                     'as for every AXIP connection. Telnet ports are not suitable for host links.'),
    # ------------------------------------------------------------ partner editor
    'cv_partner': ('Partner', 'Partner'),
    'cv_name': ('Name', 'Name'),
    'cv_name_hint': ('leer = Rufzeichen ohne SSID', 'empty = call without SSID'),
    'cv_cond_no_call': ('Host-Links: kein Node-Rufzeichen eingestellt', 'Host links: no node call set'),
    'cv_cond_wrong_host': ('Partner {}: nennt sich {}, eingetragen ist ein anderer Name',
                           'Partner {}: calls itself {}, another name is set'),
    'cv_cond_host_in_use': ('Partner {}: den Namen {} hat schon ein anderer Link',
                            'Partner {}: the name {} is used by another link'),
    'cv_cond_no_l4': ('Partner {}: NET/ROM nicht verfügbar', 'Partner {}: NET/ROM not available'),
    'cv_cond_locked': ('Partner {}: gesperrt (Schleife erkannt)', 'Partner {}: locked (loop detected)'),
    'cv_cond_held': ('Partner {}: vom Sysop getrennt, bis „Neu aufbauen“', 'Partner {}: disconnected by the sysop until "Reconnect"'),
    'cv_cond_down': ('Partner {}: keine Verbindung ({})', 'Partner {}: not connected ({})'),
    'cv_cond_learned': ('Partner {}: Converse-Name {} übernommen', 'Partner {}: converse name {} taken over'),
    'cv_cond_more': (' (+{} weitere)', ' (+{} more)'),
    'cv_host_col': ('Converse-Name', 'Converse name'),
    'cv_host_auto': ('(automatisch)', '(automatic)'),
    'cv_host_hint': ('leer = automatisch: wird beim ersten Link vom Partner übernommen',
                     'empty = automatic: taken from the partner at the first link'),
    'cv_take_host': ('Namen übernehmen', 'Take name over'),
    'cv_state_wrong_host': ('falscher Name: Partner nennt sich {}', 'wrong name: partner calls itself {}'),
    'cv_call': ('Rufzeichen', 'Callsign'),
    'cv_mode': ('Art', 'Type'),
    'cv_mode_l2': ('anrufen (AX.25)', 'call (AX.25)'),
    'cv_mode_l4': ('anrufen (NET/ROM)', 'call (NET/ROM)'),
    'cv_mode_l4_na': ('anrufen (NET/ROM, Weg noch nicht verfügbar)', 'call (NET/ROM, not available yet)'),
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
    'cv_state_held': ('angehalten (Sysop)', 'held (sysop)'),
    'cv_state_no_l4': ('NET/ROM-Weg noch nicht verfügbar', 'NET/ROM not available yet'),
    'cv_state_master_off': ('aus (Host-Links aus)', 'off (host links off)'),
    'cv_master_off_warn': ('{} Partner aktiv, aber die Host-Links sind ausgeschaltet: '
                           'Es wird niemand angerufen oder angenommen.',
                           '{} partner(s) active, but host links are switched off: '
                           'nobody is called or accepted.'),
    'cv_ask_title': ('Host-Links einschalten?', 'Switch on host links?'),
    'cv_ask_text': ('{} Partner sind aktiv, aber der Hauptschalter „Host-Links einschalten“ ist aus. '
                    'So passiert nichts.\n\n'
                    'Jetzt einschalten?\n\n'
                    'Ja: PoPT ruft die aktiven Partner mit dem Node-Rufzeichen an, sendet dort „convers“ und '
                    'danach das Host-Protokoll (/HOST). Partner dürfen auch hier anrufen. Über die Links gehen '
                    'Nutzer, Kanäle und Texte dieses Converse an die Partner und weiter in deren Netz.\n\n'
                    'Nein: Es wird so gespeichert, und die Host-Links bleiben aus.',
                    '{} partner(s) are active, but the master switch "Enable host links" is off. '
                    'Then nothing happens.\n\n'
                    'Switch it on now?\n\n'
                    'Yes: PoPT calls the active partners with the node call, sends "convers" there and then '
                    'the host protocol (/HOST). Partners may call here too. The links carry the users, '
                    'channels and texts of this converse to the partners and on into their network.\n\n'
                    'No: saved as it is, the host links stay off.'),
    'cv_status': ('Zustand:', 'State:'),
    'cv_sum_off': ('aus', 'off'),
    'cv_sum_none': ('ein, kein Partner aktiv', 'on, no partner active'),
    'cv_sum_up': ('verbunden ({} von {})', 'connected ({} of {})'),
    'cv_sum_connecting': ('baut auf ({} von {} verbunden)', 'connecting ({} of {} connected)'),
    'cv_sum_error': ('Fehler ({} von {} verbunden): {}', 'error ({} of {} connected): {}'),
    'cv_sum_nodata': ('kein Zustand (Converse läuft nicht)', 'no state (converse not running)'),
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

_TR_CONVERSE = {
    # order: NL, FR, CZ, PL, PT, IT, RU, UA, ESP (translated by an AI agent; placeholders and terms kept)
    'cv_local': ('Converse op deze node', 'Converse sur ce nœud', 'Converse na tomto uzlu', 'Converse na tym węźle',
                 'Converse neste nó', 'Converse su questo nodo', 'Converse на этом узле', 'Converse на цьому вузлі',
                 'Converse en este nodo'),
    'cv_rate': ('Floodbeveiliging per gebruiker:', 'Anti-flood par utilisateur :', 'Ochrana proti zahlcení na uživatele:',
                'Ochrona przed zalewem na użytkownika:', 'Proteção contra flood por utilizador:',
                'Protezione flood per utente:', 'Защита от флуда на пользователя:', 'Захист від флуду на користувача:',
                'Protección contra flood por usuario:'),
    'cv_rate_lines': ('regels in', 'lignes en', 'řádků za', 'linii w', 'linhas em', 'righe in', 'строк за', 'рядків за',
                      'líneas en'),
    'cv_rate_window': ('seconden (0 regels = uit)', 'secondes (0 ligne = désactivé)', 'sekund (0 řádků = vypnuto)',
                       'sekund (0 linii = wyłączone)', 'segundos (0 linhas = desligado)', 'secondi (0 righe = spento)',
                       'секунд (0 строк = выкл.)', 'секунд (0 рядків = вимк.)', 'segundos (0 líneas = apagado)'),
    'cv_hosts': ('Host-links (ping-pong naar andere Converse-hosts)', 'Liens hôtes (ping-pong vers d\'autres hôtes Converse)',
                 'Host-linky (ping-pong k dalším hostům Converse)', 'Łącza hostów (ping-pong do innych hostów Converse)',
                 'Ligações de host (ping-pong para outros hosts Converse)', 'Link host (ping-pong verso altri host Converse)',
                 'Хост-линки (пинг-понг к другим хостам Converse)', 'Хост-лінки (пінг-понг до інших хостів Converse)',
                 'Enlaces de host (ping-pong a otros hosts Converse)'),
    'cv_host_enabled': ('Host-links inschakelen', 'Activer les liens hôtes', 'Zapnout host-linky', 'Włącz łącza hostów',
                        'Ativar ligações de host', 'Attiva i link host', 'Включить хост-линки', 'Увімкнути хост-лінки',
                        'Activar enlaces de host'),
    'cv_host_enabled_hint': (
        'Standaard uit. Uit: geen partner wordt gebeld of aangenomen; de items blijven bewaard.',
        'Désactivé par défaut. Désactivé : aucun partenaire n\'est appelé ni accepté ; les entrées sont conservées.',
        'Ve výchozím stavu vypnuto. Vypnuto: žádný partner se nevolá ani nepřijímá; záznamy zůstávají.',
        'Domyślnie wyłączone. Wyłączone: żaden partner nie jest wywoływany ani przyjmowany; wpisy pozostają.',
        'Desligado por defeito. Desligado: nenhum parceiro é chamado ou aceite; as entradas são mantidas.',
        'Spento di fabbrica. Spento: nessun partner viene chiamato o accettato; le voci restano.',
        'По умолчанию выключено. Выкл.: ни один партнёр не вызывается и не принимается; записи сохраняются.',
        'Типово вимкнено. Вимк.: жоден партнер не викликається й не приймається; записи зберігаються.',
        'Apagado por defecto. Apagado: no se llama ni se acepta a ningún socio; las entradas se conservan.'),
    'cv_hostname': ('Hostnaam:', 'Nom d\'hôte :', 'Název hostu:', 'Nazwa hosta:', 'Nome do host:', 'Nome host:',
                    'Имя хоста:', 'Ім\'я хоста:', 'Nombre de host:'),
    'cv_hostname_hint': (
        'leeg = roepnaam van de node zonder SSID; 4 tot 9 tekens a-z 0-9 . -',
        'vide = indicatif du nœud sans SSID ; 4 à 9 caractères a-z 0-9 . -',
        'prázdné = značka uzlu bez SSID; 4 až 9 znaků a-z 0-9 . -',
        'puste = znak węzła bez SSID; 4 do 9 znaków a-z 0-9 . -',
        'vazio = indicativo do nó sem SSID; 4 a 9 caracteres a-z 0-9 . -',
        'vuoto = nominativo del nodo senza SSID; da 4 a 9 caratteri a-z 0-9 . -',
        'пусто = позывной узла без SSID; от 4 до 9 символов a-z 0-9 . -',
        'порожньо = позивний вузла без SSID; від 4 до 9 символів a-z 0-9 . -',
        'vacío = indicativo del nodo sin SSID; 4 a 9 caracteres a-z 0-9 . -'),
    'cv_ssid': ('SSID bij het bellen:', 'SSID à l\'appel :', 'SSID při volání:', 'SSID przy wywołaniu:',
                'SSID ao chamar:', 'SSID in chiamata:', 'SSID при вызове:', 'SSID під час виклику:', 'SSID al llamar:'),
    'cv_trace': ('Protocollog naar kanaal 32767 (alleen voor tests)', 'Trace du protocole vers le canal 32767 (tests seulement)',
                 'Záznam protokolu do kanálu 32767 (jen pro testy)', 'Zapis protokołu do kanału 32767 (tylko do testów)',
                 'Registo do protocolo no canal 32767 (só para testes)', 'Traccia del protocollo sul canale 32767 (solo test)',
                 'Трассировка протокола в канал 32767 (только для тестов)',
                 'Трасування протоколу в канал 32767 (лише для тестів)',
                 'Traza del protocolo al canal 32767 (solo para pruebas)'),
    'cv_web_hostnet': ('Webgebruikers in het hostnet', 'Utilisateurs web dans le réseau des hôtes',
                       'Weboví uživatelé v síti hostů', 'Użytkownicy WWW w sieci hostów',
                       'Utilizadores web na rede de hosts', 'Utenti web nella rete degli host',
                       'Веб-пользователи в сети хостов', 'Веб-користувачі в мережі хостів',
                       'Usuarios web en la red de hosts'),
    'cv_axip_hint': (
        'AXIP-partners: het IP-adres komt uit de gebruikers-DB (AXIP) of de MH-lijst, zoals bij elke AXIP-verbinding. '
        'Telnet-poorten zijn niet geschikt voor host-links.',
        'Partenaires AXIP : l\'adresse IP vient de la base utilisateurs (AXIP) ou de la liste MH, comme pour toute '
        'connexion AXIP. Les ports Telnet ne conviennent pas aux liens hôtes.',
        'Partneři AXIP: IP adresa pochází z databáze uživatelů (AXIP) nebo ze seznamu MH, jako u každého spojení AXIP. '
        'Porty Telnet nejsou pro host-linky vhodné.',
        'Partnerzy AXIP: adres IP pochodzi z bazy użytkowników (AXIP) lub listy MH, jak przy każdym połączeniu AXIP. '
        'Porty Telnet nie nadają się do łączy hostów.',
        'Parceiros AXIP: o endereço IP vem da base de utilizadores (AXIP) ou da lista MH, como em qualquer ligação AXIP. '
        'As portas Telnet não servem para ligações de host.',
        'Partner AXIP: l\'indirizzo IP viene dal DB utenti (AXIP) o dalla lista MH, come per ogni connessione AXIP. '
        'Le porte Telnet non sono adatte ai link host.',
        'Партнёры AXIP: IP-адрес берётся из базы пользователей (AXIP) или списка MH, как для любого соединения AXIP. '
        'Порты Telnet для хост-линков не подходят.',
        'Партнери AXIP: IP-адреса береться з бази користувачів (AXIP) або списку MH, як для будь-якого з\'єднання AXIP. '
        'Порти Telnet для хост-лінків не підходять.',
        'Socios AXIP: la dirección IP viene de la base de usuarios (AXIP) o de la lista MH, como en toda conexión AXIP. '
        'Los puertos Telnet no sirven para enlaces de host.'),
    'cv_partner': ('Partner', 'Partenaire', 'Partner', 'Partner', 'Parceiro', 'Partner', 'Партнёр', 'Партнер', 'Socio'),
    'cv_name': ('Naam', 'Nom', 'Název', 'Nazwa', 'Nome', 'Nome', 'Имя', 'Ім\'я', 'Nombre'),
    'cv_host_col': ('Converse-naam', 'Nom converse', 'Název converse', 'Nazwa converse', 'Nome converse',
                    'Nome converse', 'Имя converse', 'Ім\'я converse', 'Nombre converse'),
    'cv_host_auto': ('(automatisch)', '(automatique)', '(automaticky)', '(automatycznie)', '(automático)',
                     '(automatico)', '(автоматически)', '(автоматично)', '(automático)'),
    'cv_host_hint': ('leeg = automatisch: bij de eerste link van de partner overgenomen',
                     'vide = automatique : repris du partenaire au premier lien',
                     'prázdné = automaticky: převezme se od partnera při prvním spojení',
                     'puste = automatycznie: przejęte od partnera przy pierwszym łączu',
                     'vazio = automático: tomado do parceiro no primeiro link',
                     'vuoto = automatico: preso dal partner al primo link',
                     'пусто = автоматически: берётся у партнёра при первом линке',
                     'порожньо = автоматично: береться від партнера при першому лінку',
                     'vacío = automático: se toma del socio en el primer enlace'),
    'cv_take_host': ('Naam overnemen', 'Reprendre le nom', 'Převzít název', 'Przejmij nazwę', 'Usar o nome',
                     'Usa il nome', 'Принять имя', 'Прийняти ім\'я', 'Tomar el nombre'),
    'cv_state_wrong_host': ('verkeerde naam: partner noemt zich {}', 'nom erroné : le partenaire s\'appelle {}',
                            'chybný název: partner se jmenuje {}', 'zła nazwa: partner nazywa się {}',
                            'nome errado: o parceiro chama-se {}', 'nome errato: il partner si chiama {}',
                            'неверное имя: партнёр называет себя {}', 'хибне ім\'я: партнер називає себе {}',
                            'nombre erróneo: el socio se llama {}'),
    'cv_cond_no_call': ('Host-links: geen node-roepnaam ingesteld', 'Liens hôte : aucun indicatif de nœud',
                        'Hostitelské linky: není nastavena značka uzlu', 'Łącza hostów: brak znaku węzła',
                        'Links de host: sem indicativo do nó', 'Link host: nessun nominativo del nodo',
                        'Хост-линки: не задан позывной узла', 'Хост-лінки: не задано позивний вузла',
                        'Enlaces host: sin indicativo de nodo'),
    'cv_cond_wrong_host': ('Partner {}: noemt zich {}, er is een andere naam ingesteld',
                           'Partenaire {} : s\'appelle {}, un autre nom est saisi',
                           'Partner {}: jmenuje se {}, zadán je jiný název',
                           'Partner {}: nazywa się {}, wpisano inną nazwę',
                           'Parceiro {}: chama-se {}, está definido outro nome',
                           'Partner {}: si chiama {}, è impostato un altro nome',
                           'Партнёр {}: называет себя {}, задано другое имя',
                           'Партнер {}: називає себе {}, задано інше ім\'я',
                           'Socio {}: se llama {}, hay otro nombre puesto'),
    'cv_cond_host_in_use': ('Partner {}: de naam {} heeft al een andere link',
                            'Partenaire {} : le nom {} est déjà pris par un autre lien',
                            'Partner {}: název {} už má jiné spojení',
                            'Partner {}: nazwę {} ma już inne łącze',
                            'Parceiro {}: o nome {} já é usado por outro link',
                            'Partner {}: il nome {} è già usato da un altro link',
                            'Партнёр {}: имя {} уже у другого линка',
                            'Партнер {}: ім\'я {} вже має інший лінк',
                            'Socio {}: el nombre {} ya lo usa otro enlace'),
    'cv_cond_no_l4': ('Partner {}: NET/ROM niet beschikbaar', 'Partenaire {} : NET/ROM non disponible',
                      'Partner {}: NET/ROM není k dispozici', 'Partner {}: NET/ROM niedostępny',
                      'Parceiro {}: NET/ROM indisponível', 'Partner {}: NET/ROM non disponibile',
                      'Партнёр {}: NET/ROM недоступен', 'Партнер {}: NET/ROM недоступний',
                      'Socio {}: NET/ROM no disponible'),
    'cv_cond_held': ('Partner {}: door de sysop verbroken, tot "Opnieuw opbouwen"',
                     'Partenaire {} : déconnecté par le sysop jusqu\'à « Reconnecter »',
                     'Partner {}: odpojen sysopem do „Znovu spojit“',
                     'Partner {}: rozłączony przez sysopa do „Połącz ponownie“',
                     'Parceiro {}: desligado pelo sysop até "Religar"',
                     'Partner {}: disconnesso dal sysop fino a "Riconnetti"',
                     'Партнёр {}: отключён сисопом до «Переподключить»',
                     'Партнер {}: відключено сисопом до «Перепідключити»',
                     'Socio {}: desconectado por el sysop hasta "Reconectar"'),
    'cv_cond_locked': ('Partner {}: geblokkeerd (lus herkend)', 'Partenaire {} : bloqué (boucle détectée)',
                       'Partner {}: zablokován (zjištěna smyčka)', 'Partner {}: zablokowany (wykryto pętlę)',
                       'Parceiro {}: bloqueado (laço detetado)', 'Partner {}: bloccato (anello rilevato)',
                       'Партнёр {}: заблокирован (обнаружена петля)', 'Партнер {}: заблоковано (виявлено петлю)',
                       'Socio {}: bloqueado (bucle detectado)'),
    'cv_cond_down': ('Partner {}: geen verbinding ({})', 'Partenaire {} : pas connecté ({})',
                     'Partner {}: nespojeno ({})', 'Partner {}: brak połączenia ({})',
                     'Parceiro {}: sem ligação ({})', 'Partner {}: non connesso ({})',
                     'Партнёр {}: нет соединения ({})', 'Партнер {}: немає з\'єднання ({})',
                     'Socio {}: sin conexión ({})'),
    'cv_cond_learned': ('Partner {}: converse-naam {} overgenomen', 'Partenaire {} : nom converse {} repris',
                        'Partner {}: název converse {} převzat', 'Partner {}: nazwa converse {} przejęta',
                        'Parceiro {}: nome converse {} adotado', 'Partner {}: nome converse {} acquisito',
                        'Партнёр {}: имя converse {} принято', 'Партнер {}: ім\'я converse {} прийнято',
                        'Socio {}: nombre converse {} adoptado'),
    'cv_cond_more': (' (+{} meer)', ' (+{} autres)', ' (+{} další)', ' (+{} więcej)', ' (+{} mais)',
                     ' (+{} altri)', ' (+{} ещё)', ' (+{} ще)', ' (+{} más)'),
    'cv_name_hint': ('leeg = roepnaam zonder SSID', 'vide = indicatif sans SSID', 'prázdné = značka bez SSID',
                     'puste = znak bez SSID', 'vazio = indicativo sem SSID', 'vuoto = nominativo senza SSID',
                     'пусто = позывной без SSID', 'порожньо = позивний без SSID', 'vacío = indicativo sin SSID'),
    'cv_call': ('Roepnaam', 'Indicatif', 'Značka', 'Znak', 'Indicativo', 'Nominativo', 'Позывной', 'Позивний', 'Indicativo'),
    'cv_mode': ('Soort', 'Type', 'Druh', 'Rodzaj', 'Tipo', 'Tipo', 'Тип', 'Тип', 'Tipo'),
    'cv_mode_l2': ('bellen (AX.25)', 'appeler (AX.25)', 'volat (AX.25)', 'wywołaj (AX.25)', 'chamar (AX.25)',
                   'chiama (AX.25)', 'вызывать (AX.25)', 'викликати (AX.25)', 'llamar (AX.25)'),
    'cv_mode_l4': ('bellen (NET/ROM)', 'appeler (NET/ROM)', 'volat (NET/ROM)', 'wywołaj (NET/ROM)',
                   'chamar (NET/ROM)', 'chiama (NET/ROM)', 'вызывать (NET/ROM)', 'викликати (NET/ROM)',
                   'llamar (NET/ROM)'),
    'cv_mode_l4_na': ('bellen (NET/ROM, nog niet beschikbaar)', 'appeler (NET/ROM, pas encore disponible)',
                      'volat (NET/ROM, zatím nedostupné)', 'wywołaj (NET/ROM, jeszcze niedostępne)',
                      'chamar (NET/ROM, ainda indisponível)', 'chiama (NET/ROM, non ancora disponibile)',
                      'вызывать (NET/ROM, пока недоступно)', 'викликати (NET/ROM, ще недоступно)',
                      'llamar (NET/ROM, aún no disponible)'),
    'cv_state_no_l4': ('NET/ROM nog niet beschikbaar', 'NET/ROM pas encore disponible', 'NET/ROM zatím nedostupné',
                       'NET/ROM jeszcze niedostępny', 'NET/ROM ainda indisponível', 'NET/ROM non ancora disponibile',
                       'NET/ROM пока недоступен', 'NET/ROM ще недоступний', 'NET/ROM aún no disponible'),
    'cv_mode_accept': ('alleen aannemen', 'accepter seulement', 'jen přijímat', 'tylko przyjmuj', 'só aceitar',
                       'solo accetta', 'только принимать', 'лише приймати', 'solo aceptar'),
    'cv_port': ('Poort', 'Port', 'Port', 'Port', 'Porta', 'Porta', 'Порт', 'Порт', 'Puerto'),
    'cv_via': ('via (digi\'s)', 'via (digis)', 'přes (digi)', 'przez (digi)', 'via (digis)', 'via (digi)',
               'через (диги)', 'через (дигі)', 'vía (digis)'),
    'cv_via_hint': (
        'roepnamen gescheiden door spaties, hoogstens 7; alleen bij bellen via AX.25',
        'indicatifs séparés par des espaces, 7 au plus ; seulement pour un appel AX.25',
        'značky oddělené mezerami, nejvýše 7; jen při volání přes AX.25',
        'znaki oddzielone spacjami, najwyżej 7; tylko przy wywołaniu przez AX.25',
        'indicativos separados por espaços, no máximo 7; só ao chamar por AX.25',
        'nominativi separati da spazi, al massimo 7; solo chiamando via AX.25',
        'позывные через пробел, не более 7; только при вызове по AX.25',
        'позивні через пробіл, не більше 7; лише під час виклику через AX.25',
        'indicativos separados por espacios, como máximo 7; solo al llamar por AX.25'),
    'cv_active': ('actief', 'actif', 'aktivní', 'aktywny', 'ativo', 'attivo', 'активен', 'активний', 'activo'),
    'cv_set': ('Overnemen', 'Appliquer', 'Použít', 'Zastosuj', 'Aplicar', 'Applica', 'Применить', 'Застосувати', 'Aplicar'),
    'cv_new': ('Nieuw', 'Nouveau', 'Nový', 'Nowy', 'Novo', 'Nuovo', 'Новый', 'Новий', 'Nuevo'),
    'cv_remove': ('Verwijderen', 'Supprimer', 'Odebrat', 'Usuń', 'Remover', 'Rimuovi', 'Удалить', 'Видалити', 'Quitar'),
    'cv_empty': ('Geen partners ingesteld.', 'Aucun partenaire configuré.', 'Žádní partneři nejsou nastaveni.',
                 'Brak skonfigurowanych partnerów.', 'Nenhum parceiro configurado.', 'Nessun partner configurato.',
                 'Партнёры не настроены.', 'Партнерів не налаштовано.', 'Ningún socio configurado.'),
    'cv_state': ('Toestand', 'État', 'Stav', 'Stan', 'Estado', 'Stato', 'Состояние', 'Стан', 'Estado'),
    'cv_yes': ('ja', 'oui', 'ano', 'tak', 'sim', 'sì', 'да', 'так', 'sí'),
    'cv_no': ('nee', 'non', 'ne', 'nie', 'não', 'no', 'нет', 'ні', 'no'),
    'cv_state_new': ('nieuw (bij opslaan)', 'nouveau (à l\'enregistrement)', 'nový (při uložení)', 'nowy (po zapisaniu)',
                     'novo (ao guardar)', 'nuovo (al salvataggio)', 'новый (при сохранении)', 'новий (під час збереження)',
                     'nuevo (al guardar)'),
    'cv_state_up': ('verbonden', 'connecté', 'spojeno', 'połączony', 'ligado', 'connesso', 'соединён', 'з\'єднано',
                    'conectado'),
    'cv_state_connecting': ('maakt verbinding', 'connexion en cours', 'navazuje spojení', 'łączenie', 'a ligar',
                            'in connessione', 'соединяется', 'з\'єднується', 'conectando'),
    'cv_state_idle': ('verbroken', 'déconnecté', 'rozpojeno', 'rozłączony', 'desligado', 'disconnesso', 'разъединён',
                      'роз\'єднано', 'desconectado'),
    'cv_state_off': ('uit', 'désactivé', 'vypnuto', 'wyłączony', 'desligado', 'spento', 'выкл.', 'вимк.', 'apagado'),
    'cv_state_held': ('aangehouden (sysop)', 'suspendu (sysop)', 'pozastaveno (sysop)', 'wstrzymany (sysop)',
                      'retido (sysop)', 'sospeso (sysop)', 'удержан (сисоп)', 'утримано (сисоп)',
                      'retenido (sysop)'),
    'cv_state_locked': ('geblokkeerd (lus)', 'bloqué (boucle)', 'zablokováno (smyčka)', 'zablokowany (pętla)',
                        'bloqueado (laço)', 'bloccato (loop)', 'заблокирован (петля)', 'заблоковано (петля)',
                        'bloqueado (bucle)'),
    'cv_unsaved': ('Wijzigingen gelden met "Opslaan" of "OK".', 'Les modifications s\'appliquent avec « Enregistrer » ou « OK ».',
                   'Změny platí po „Uložit“ nebo „OK“.', 'Zmiany obowiązują po „Zapisz” lub „OK”.',
                   'As alterações aplicam-se com "Guardar" ou "OK".', 'Le modifiche valgono con "Salva" o "OK".',
                   'Изменения вступают в силу по «Сохранить» или «OK».',
                   'Зміни діють після «Зберегти» або «OK».', 'Los cambios se aplican con "Guardar" u "OK".'),
    'cv_err_range': ('Voer een getal van {} tot {} in.', 'Saisissez un nombre de {} à {}.', 'Zadejte číslo od {} do {}.',
                     'Podaj liczbę od {} do {}.', 'Introduza um número de {} a {}.', 'Inserisci un numero da {} a {}.',
                     'Введите число от {} до {}.', 'Введіть число від {} до {}.', 'Introduce un número de {} a {}.'),
    'cv_err_hostname': (
        'Ongeldige hostnaam: 4 tot 9 tekens a-z 0-9 . - met minstens één letter.',
        'Nom d\'hôte invalide : 4 à 9 caractères a-z 0-9 . - dont au moins une lettre.',
        'Neplatný název hostu: 4 až 9 znaků a-z 0-9 . - s alespoň jedním písmenem.',
        'Nieprawidłowa nazwa hosta: 4 do 9 znaków a-z 0-9 . - z co najmniej jedną literą.',
        'Nome de host inválido: 4 a 9 caracteres a-z 0-9 . - com pelo menos uma letra.',
        'Nome host non valido: da 4 a 9 caratteri a-z 0-9 . - con almeno una lettera.',
        'Неверное имя хоста: от 4 до 9 символов a-z 0-9 . - и хотя бы одна буква.',
        'Невірне ім\'я хоста: від 4 до 9 символів a-z 0-9 . - і хоча б одна літера.',
        'Nombre de host no válido: 4 a 9 caracteres a-z 0-9 . - con al menos una letra.'),
    'cv_err_call': ('Ongeldige roepnaam.', 'Indicatif invalide.', 'Neplatná značka.', 'Nieprawidłowy znak.',
                    'Indicativo inválido.', 'Nominativo non valido.', 'Неверный позывной.', 'Невірний позивний.',
                    'Indicativo no válido.'),
    'cv_err_name': ('Ongeldige naam: tot 15 tekens a-z 0-9 . -', 'Nom invalide : jusqu\'à 15 caractères a-z 0-9 . -',
                    'Neplatný název: až 15 znaků a-z 0-9 . -', 'Nieprawidłowa nazwa: do 15 znaków a-z 0-9 . -',
                    'Nome inválido: até 15 caracteres a-z 0-9 . -', 'Nome non valido: fino a 15 caratteri a-z 0-9 . -',
                    'Неверное имя: до 15 символов a-z 0-9 . -', 'Невірне ім\'я: до 15 символів a-z 0-9 . -',
                    'Nombre no válido: hasta 15 caracteres a-z 0-9 . -'),
    'cv_state_master_off': ('uit (host-links uit)', 'désactivé (liens hôtes désactivés)', 'vypnuto (host-linky vypnuty)',
                            'wył. (łącza hostów wyłączone)', 'desligado (links de host desligados)',
                            'spento (link host spenti)', 'выкл. (хост-линки выключены)',
                            'вимк. (хост-лінки вимкнені)', 'apagado (enlaces de host apagados)'),
    'cv_master_off_warn': (
        '{} partner(s) actief, maar host-links zijn uitgeschakeld: niemand wordt gebeld of aangenomen.',
        '{} partenaire(s) actif(s), mais les liens hôtes sont désactivés : personne n\'est appelé ni accepté.',
        '{} partner(ů) aktivní, ale host-linky jsou vypnuté: nikdo se nevolá ani nepřijímá.',
        '{} partner(ów) aktywnych, ale łącza hostów są wyłączone: nikt nie jest wywoływany ani przyjmowany.',
        '{} parceiro(s) ativo(s), mas os links de host estão desligados: ninguém é chamado nem aceito.',
        '{} partner attivi, ma i link host sono spenti: nessuno viene chiamato o accettato.',
        'Активных партнёров: {}, но хост-линки выключены: никто не вызывается и не принимается.',
        'Активних партнерів: {}, але хост-лінки вимкнені: нікого не викликають і не приймають.',
        '{} socio(s) activo(s), pero los enlaces de host están apagados: no se llama ni se acepta a nadie.'),
    'cv_ask_title': ('Host-links inschakelen?', 'Activer les liens hôtes ?', 'Zapnout host-linky?',
                     'Włączyć łącza hostów?', 'Ligar os links de host?', 'Accendere i link host?',
                     'Включить хост-линки?', 'Увімкнути хост-лінки?', '¿Encender los enlaces de host?'),
    'cv_ask_text': (
        '{} partner(s) zijn actief, maar de hoofdschakelaar "Host-links inschakelen" staat uit. '
        'Dan gebeurt er niets.\n\nNu inschakelen?\n\n'
        'Ja: PoPT belt de actieve partners met de node-roepnaam, stuurt daar "convers" en daarna het '
        'hostprotocol (/HOST). Partners mogen ook hierheen bellen. De links brengen gebruikers, kanalen en '
        'teksten van deze converse naar de partners en verder in hun netwerk.\n\n'
        'Nee: zo opgeslagen, de host-links blijven uit.',
        '{} partenaire(s) actif(s), mais l\'interrupteur principal « Activer les liens hôtes » est désactivé. '
        'Alors rien ne se passe.\n\nL\'activer maintenant ?\n\n'
        'Oui : PoPT appelle les partenaires actifs avec l\'indicatif du nœud, y envoie « convers » puis le '
        'protocole hôte (/HOST). Les partenaires peuvent aussi appeler ici. Les liens transmettent les '
        'utilisateurs, canaux et textes de ce converse aux partenaires et dans leur réseau.\n\n'
        'Non : enregistré tel quel, les liens hôtes restent désactivés.',
        '{} partner(ů) je aktivních, ale hlavní vypínač „Zapnout host-linky“ je vypnutý. '
        'Pak se nic nestane.\n\nZapnout teď?\n\n'
        'Ano: PoPT volá aktivní partnery značkou uzlu, pošle tam „convers“ a potom hostitelský protokol '
        '(/HOST). Partneři smí volat i sem. Linky přenášejí uživatele, kanály a texty tohoto converse '
        'k partnerům a dál do jejich sítě.\n\n'
        'Ne: uloží se tak, host-linky zůstanou vypnuté.',
        '{} partner(ów) jest aktywnych, ale główny przełącznik „Włącz łącza hostów” jest wyłączony. '
        'Wtedy nic się nie dzieje.\n\nWłączyć teraz?\n\n'
        'Tak: PoPT wywołuje aktywnych partnerów znakiem węzła, wysyła tam „convers”, a potem protokół '
        'hosta (/HOST). Partnerzy mogą też dzwonić tutaj. Łącza przenoszą użytkowników, kanały i teksty '
        'tego converse do partnerów i dalej do ich sieci.\n\n'
        'Nie: zapisane tak, łącza hostów pozostają wyłączone.',
        '{} parceiro(s) ativo(s), mas o interruptor principal "Ligar links de host" está desligado. '
        'Assim nada acontece.\n\nLigar agora?\n\n'
        'Sim: o PoPT chama os parceiros ativos com o indicativo do nó, envia lá "convers" e depois o '
        'protocolo de host (/HOST). Os parceiros também podem chamar aqui. Os links levam utilizadores, '
        'canais e textos deste converse aos parceiros e para a rede deles.\n\n'
        'Não: guardado assim, os links de host ficam desligados.',
        '{} partner attivi, ma l\'interruttore principale "Accendi i link host" è spento. '
        'Così non succede nulla.\n\nAccenderlo ora?\n\n'
        'Sì: PoPT chiama i partner attivi con il nominativo del nodo, invia lì "convers" e poi il '
        'protocollo host (/HOST). Anche i partner possono chiamare qui. I link portano utenti, canali e '
        'testi di questo converse ai partner e nella loro rete.\n\n'
        'No: salvato così, i link host restano spenti.',
        'Активных партнёров: {}, но главный выключатель «Включить хост-линки» выключен. '
        'Тогда ничего не происходит.\n\nВключить сейчас?\n\n'
        'Да: PoPT вызывает активных партнёров позывным узла, отправляет там «convers», затем '
        'хост-протокол (/HOST). Партнёры тоже могут вызывать сюда. Линки передают пользователей, каналы '
        'и тексты этого converse партнёрам и дальше в их сеть.\n\n'
        'Нет: сохранено как есть, хост-линки остаются выключенными.',
        'Активних партнерів: {}, але головний вимикач «Увімкнути хост-лінки» вимкнений. '
        'Тоді нічого не відбувається.\n\nУвімкнути зараз?\n\n'
        'Так: PoPT викликає активних партнерів позивним вузла, надсилає там «convers», потім '
        'хост-протокол (/HOST). Партнери теж можуть викликати сюди. Лінки передають користувачів, канали '
        'і тексти цього converse партнерам і далі в їхню мережу.\n\n'
        'Ні: збережено як є, хост-лінки залишаються вимкненими.',
        '{} socio(s) activo(s), pero el interruptor principal "Encender enlaces de host" está apagado. '
        'Así no pasa nada.\n\n¿Encenderlo ahora?\n\n'
        'Sí: PoPT llama a los socios activos con el indicativo del nodo, envía allí "convers" y después el '
        'protocolo de host (/HOST). Los socios también pueden llamar aquí. Los enlaces llevan usuarios, '
        'canales y textos de este converse a los socios y a su red.\n\n'
        'No: se guarda así, los enlaces de host siguen apagados.'),
    'cv_status': ('Toestand:', 'État :', 'Stav:', 'Stan:', 'Estado:', 'Stato:', 'Состояние:', 'Стан:', 'Estado:'),
    'cv_sum_off': ('uit', 'désactivé', 'vypnuto', 'wył.', 'desligado', 'spento', 'выкл.', 'вимк.', 'apagado'),
    'cv_sum_none': ('aan, geen partner actief', 'activé, aucun partenaire actif', 'zapnuto, žádný partner aktivní',
                    'wł., brak aktywnego partnera', 'ligado, nenhum parceiro ativo', 'acceso, nessun partner attivo',
                    'вкл., нет активных партнёров', 'увімк., немає активних партнерів',
                    'encendido, ningún socio activo'),
    'cv_sum_up': ('verbonden ({} van {})', 'connecté ({} sur {})', 'spojeno ({} z {})', 'połączono ({} z {})',
                  'ligado ({} de {})', 'connesso ({} di {})', 'соединено ({} из {})', 'з\'єднано ({} з {})',
                  'conectado ({} de {})'),
    'cv_sum_connecting': ('bezig ({} van {} verbonden)', 'connexion ({} sur {} connectés)',
                          'navazuje se ({} z {} spojeno)', 'łączenie ({} z {} połączonych)',
                          'a ligar ({} de {} ligados)', 'in connessione ({} di {} connessi)',
                          'соединение ({} из {} соединены)', 'з\'єднання ({} з {} з\'єднані)',
                          'conectando ({} de {} conectados)'),
    'cv_sum_error': ('fout ({} van {} verbonden): {}', 'erreur ({} sur {} connectés) : {}',
                     'chyba ({} z {} spojeno): {}', 'błąd ({} z {} połączonych): {}',
                     'erro ({} de {} ligados): {}', 'errore ({} di {} connessi): {}',
                     'ошибка ({} из {} соединены): {}', 'помилка ({} з {} з\'єднані): {}',
                     'error ({} de {} conectados): {}'),
    'cv_sum_nodata': ('geen toestand (converse draait niet)', 'pas d\'état (converse non démarré)',
                      'žádný stav (converse neběží)', 'brak stanu (converse nie działa)',
                      'sem estado (converse não está a correr)', 'nessuno stato (converse non attivo)',
                      'нет состояния (converse не запущен)', 'немає стану (converse не запущено)',
                      'sin estado (converse no está en marcha)'),
    'cv_err_name_used': ('De naam {} is al in gebruik.', 'Le nom {} est déjà utilisé.', 'Název {} je již použit.',
                         'Nazwa {} jest już zajęta.', 'O nome {} já está em uso.', 'Il nome {} è già in uso.',
                         'Имя {} уже занято.', 'Ім\'я {} вже зайняте.', 'El nombre {} ya está en uso.'),
    'cv_err_too_many': ('Hoogstens {} partners.', '{} partenaires au plus.', 'Nejvýše {} partnerů.',
                        'Najwyżej {} partnerów.', 'No máximo {} parceiros.', 'Al massimo {} partner.',
                        'Не более {} партнёров.', 'Не більше {} партнерів.', 'Como máximo {} socios.'),
    'cv_err_via': ('Ongeldige digi\'s (hoogstens 7 roepnamen).', 'Digis invalides (7 indicatifs au plus).',
                   'Neplatná digi (nejvýše 7 značek).', 'Nieprawidłowe digi (najwyżej 7 znaków).',
                   'Digis inválidos (no máximo 7 indicativos).', 'Digi non validi (al massimo 7 nominativi).',
                   'Неверные диги (не более 7 позывных).', 'Невірні дигі (не більше 7 позивних).',
                   'Digis no válidos (como máximo 7 indicativos).'),
    'cv_err_port': ('Kies een poort.', 'Choisissez un port.', 'Vyberte port.', 'Wybierz port.', 'Escolha uma porta.',
                    'Scegli una porta.', 'Выберите порт.', 'Виберіть порт.', 'Elige un puerto.'),
    'cv_err_mode': ('Kies de soort.', 'Choisissez le type.', 'Vyberte druh.', 'Wybierz rodzaj.', 'Escolha o tipo.',
                    'Scegli il tipo.', 'Выберите тип.', 'Виберіть тип.', 'Elige el tipo.'),
}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_CONVERSE.get(key, (en,) * 9))
    return table


STR_TABLE_CONVERSE = _build()
