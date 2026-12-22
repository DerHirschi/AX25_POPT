"""
Rights GUI texts (DEV-Rechte, R5': notes and report in the rights level editor), merged into cfg/string_tab.STR_TABLE.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; the other nine languages in _TR_RIGHTS were translated by an AI agent and keep
the placeholders ({}) and the names of levels and rights ('all', 'basic', 'admin', prp_admin).
A key missing in _TR_RIGHTS falls back to the English text.
"""

_DE_EN = {
    # ------------------------------------------------------------ notes per level (core.rights.legacy.level_notes)
    'rights_note_default': ('Standardstufe: gilt für alle Stationen ohne eigene Rechte.',
                            'Default level: applies to every station without own rights.'),
    'rights_note_minimal': ('Grundlage aller Rechte „Custom“ je Rufzeichen; Ersatz für eine fehlende Stufe.',
                            'Base of all "Custom" rights per call; fallback for a missing level.'),
    'rights_note_telnet_guest': ('Gilt fest für anonyme Telnet-Gäste, auch hinter lokalen Links.',
                                 'Applies to anonymous telnet guests, also behind local links.'),
    'rights_note_all_no_login': ("'all' ohne Login gibt nur die Befehle der Stufe 'basic' (ohne Login).",
                                 "'all' without login gives only the commands of the level 'basic' (without login)."),
    'rights_note_all_with_login': ("'all' gibt nach dem SYS-Login alle Befehle und Funktionen.",
                                   "'all' gives every command and function after the SYS login."),
    'rights_note_no_prp_admin': ("PRP-Admin gibt es nur in der Stufe 'admin' – hier zählt prp_admin nicht.",
                                 "PRP admin exists only in the level 'admin' – prp_admin does not count here."),
    # ------------------------------------------------------------ notes per entry (core.rights.legacy.entry_notes)
    'rights_note_blocked': ('Gesperrt: kein Fernzugriff, gleich welche Rechte.',
                            'Blocked: no remote access, whatever the rights.'),
    'rights_note_from_base': ('Keine eigenen Rechte: Es gelten die des Basis-Calls {}.',
                              'No own rights: those of the base call {} apply.'),
    'rights_note_from_default': ("Keine eigenen Rechte: Es gilt die Standardstufe '{}'.",
                                 "No own rights: the default level '{}' applies."),
    'rights_note_custom_base': ("Custom: Zusätzlich gelten die Befehle der Stufe 'minimal'.",
                                "Custom: the commands of the level 'minimal' apply as well."),
    # ------------------------------------------------------------ report (core.rights.legacy.all_report)
    'rights_report_btn': ('Bericht …', 'Report …'),
    'rights_report_title': ("Rechte über 'all'", "Rights through 'all'"),
    'rights_report_no_login': ("Ohne Login über 'all' (= Liste von 'basic'):",
                               "Without login through 'all' (= list of 'basic'):"),
    'rights_report_with_login': ("Nach dem SYS-Login alles über 'all':", "Everything after the SYS login through 'all':"),
    'rights_report_default': ("{} Einträge ohne eigene Rechte folgen der Standardstufe '{}'.",
                              "{} entries without own rights follow the default level '{}'."),
    'rights_report_none': ('keine', 'none'),
    'rights_report_more': ('… und {} weitere', '… and {} more'),
    # ------------------------------------------------------------ command rights list (gui/gui_classes/guiCL_cmd_rights.py)
    'cmd_rights_filter': ('Filter:', 'Filter:'),
    'cmd_rights_all_groups': ('Alle Gruppen', 'All groups'),
    'cmd_rights_all': ('Alle', 'All'),
    'cmd_rights_none': ('Keine', 'None'),
    'cmd_rights_col_cmd': ('Befehl / Recht', 'Command / right'),
    'cmd_rights_col_group': ('Gruppe', 'Group'),
    'cmd_rights_count': ('{} von {} erlaubt', '{} of {} allowed'),
    'cmd_rights_info': ('Doppelklick oder Leertaste schaltet die markierten Zeilen. „Alle“ und „Keine“ gelten für die '
                        'angezeigten Zeilen (Filter und Gruppe). (✓) = schon ohne Login erlaubt.',
                        'Double click or space switches the selected rows. "All" and "None" apply to the rows shown '
                        '(filter and group). (✓) = already allowed without login.'),
    # ------------------------------------------------------------ groups (CLI help areas, cli/cli_help/registry.py)
    'rights_group_general': ('Allgemein', 'General'),
    'rights_group_node': ('Node / Connect', 'Node / connect'),
    'rights_group_mh': ('MH / gehört', 'MH / heard'),
    'rights_group_stat': ('Statistik', 'Statistics'),
    'rights_group_info': ('Info', 'Info'),
    'rights_group_user': ('Benutzerdaten', 'User data'),
    'rights_group_aprs': ('APRS', 'APRS'),
    'rights_group_cli': ('CLI-Einstellungen', 'CLI settings'),
    'rights_group_game': ('Spiele', 'Games'),
    'rights_group_routing': ('Routing', 'Routing'),
    'rights_group_ip': ('IP', 'IP'),
    'rights_group_bbs': ('BBS / Mail', 'BBS / mail'),
    'rights_group_mcast': ('Multicast', 'Multicast'),
    'rights_group_conv': ('Converse', 'Converse'),
    'rights_group_sysop': ('Sysop', 'Sysop'),
    'rights_group_prp': ('PRP-Funktionen', 'PRP functions'),
    'rights_group_function': ('Sysop-Rechte ohne SYS', 'Sysop rights without SYS'),
    # ------------------------------------------------------------ F-RM1: writing rights without login (warning)
    'rights_note_no_login_write': (
        'Achtung: Schreibende Funktionsrechte ohne Login gelten ohne Passwort auf jedem Weg; ein Rufzeichen ist '
        'auf Funk/AXIP fälschbar.',
        'Caution: writing function rights without login count without a password on every way; a call can be '
        'faked on radio/AXIP.'),
    'rights_no_login_write_title': ('Recht ohne Login', 'Right without login'),
    'rights_no_login_write_ask': (
        'Diese Rechte ohne Login vergeben?\n\n{}\n\nSie gelten ohne Passwort auf jedem Weg; ein Rufzeichen ist '
        'auf Funk/AXIP fälschbar. Sicherer ist die Liste „Mit Login“.',
        'Give these rights without login?\n\n{}\n\nThey count without a password on every way; a call can be '
        'faked on radio/AXIP. The list "with login" is safer.'),
    # ------------------------------------------------------------ function rights shown in the editor (R41, BBS)
    # 'func_right_' + key of cli_const.CLI_FUNCTION_RIGHTS; a key without a text here shows the German text there
    'func_right_routing_sysop': ('Routing ändern ohne SYS (routing_sysop)', 'Change routing without SYS (routing_sysop)'),
    'func_right_security_sysop': ('Security ohne SYS: ansehen, sperren und entsperren (security_sysop)',
                                  'Security without SYS: view, block and unblock (security_sysop)'),
    'func_right_mesh_console': ('Mesh-Konsole ohne SYS (mesh_console)', 'Mesh console without SYS (mesh_console)'),
    'func_right_file_sysop': ('Dateibereich: Uploads freigeben (file_sysop)', 'File area: release uploads (file_sysop)'),
    'func_right_station_text': ('Stationstext-Varianten umschalten ohne SYS (station_text)',
                                'Switch station text variants without SYS (station_text)'),
    'func_right_bbs_hold_view': ('BBS: gehaltene Mails ansehen ohne SYS (bbs_hold_view)',
                                 'BBS: view held mails without SYS (bbs_hold_view)'),
    'func_right_bbs_hold_release': ('BBS: gehaltene Mails freigeben ohne SYS (bbs_hold_release)',
                                    'BBS: release held mails without SYS (bbs_hold_release)'),
    'func_right_bbs_hold_discard': ('BBS: gehaltene Mails verwerfen ohne SYS (bbs_hold_discard)',
                                    'BBS: discard held mails without SYS (bbs_hold_discard)'),
    'func_right_sched_view': ('Zeitplaner: Aufgaben ansehen ohne SYS (sched_view)',
                              'Scheduler: view tasks without SYS (sched_view)'),
    'func_right_sched_admin': ('Zeitplaner: auslösen, aussetzen und fortsetzen ohne SYS (sched_admin)',
                               'Scheduler: trigger, pause and resume without SYS (sched_admin)'),
    'func_right_beacon_sysop': ('Baken setzen und ändern ohne SYS (beacon_sysop)',
                                'Set and change beacons without SYS (beacon_sysop)'),
}

# NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_TR_RIGHTS = {
    'rights_note_default': (
        'Standaardniveau: geldt voor alle stations zonder eigen rechten.',
        'Niveau par défaut : s’applique à toutes les stations sans droits propres.',
        'Výchozí úroveň: platí pro všechny stanice bez vlastních práv.',
        'Poziom domyślny: dotyczy wszystkich stacji bez własnych praw.',
        'Nível padrão: vale para todas as estações sem direitos próprios.',
        'Livello predefinito: vale per tutte le stazioni senza diritti propri.',
        'Уровень по умолчанию: действует для всех станций без собственных прав.',
        'Рівень за замовчуванням: діє для всіх станцій без власних прав.',
        'Nivel predeterminado: se aplica a todas las estaciones sin derechos propios.'),
    'rights_note_minimal': (
        'Basis van alle "Custom"-rechten per roepnaam; vervanging voor een ontbrekend niveau.',
        'Base de tous les droits « Custom » par indicatif ; remplace un niveau manquant.',
        'Základ všech práv „Custom“ pro volací značku; náhrada za chybějící úroveň.',
        'Podstawa wszystkich praw „Custom” dla znaku; zastępstwo brakującego poziomu.',
        'Base de todos os direitos "Custom" por indicativo; substitui um nível em falta.',
        'Base di tutti i diritti "Custom" per nominativo; sostituisce un livello mancante.',
        'Основа всех прав «Custom» по позывному; замена отсутствующего уровня.',
        'Основа всіх прав «Custom» за позивним; заміна відсутнього рівня.',
        'Base de todos los derechos "Custom" por indicativo; sustituye a un nivel que falta.'),
    'rights_note_telnet_guest': (
        'Geldt vast voor anonieme Telnet-gasten, ook achter lokale links.',
        'S’applique aux invités Telnet anonymes, même derrière des liens locaux.',
        'Platí pevně pro anonymní hosty Telnet, i za místními linkami.',
        'Dotyczy anonimowych gości Telnet, także za lokalnymi łączami.',
        'Vale fixamente para convidados Telnet anónimos, também atrás de ligações locais.',
        'Vale per gli ospiti Telnet anonimi, anche dietro collegamenti locali.',
        'Действует для анонимных гостей Telnet, также за локальными связями.',
        'Діє для анонімних гостей Telnet, також за локальними зв’язками.',
        'Se aplica a los invitados Telnet anónimos, también detrás de enlaces locales.'),
    'rights_note_all_no_login': (
        "'all' zonder login geeft alleen de commando's van niveau 'basic' (zonder login).",
        "'all' sans connexion ne donne que les commandes du niveau 'basic' (sans connexion).",
        "'all' bez přihlášení dává jen příkazy úrovně 'basic' (bez přihlášení).",
        "'all' bez logowania daje tylko polecenia poziomu 'basic' (bez logowania).",
        "'all' sem login dá apenas os comandos do nível 'basic' (sem login).",
        "'all' senza login dà solo i comandi del livello 'basic' (senza login).",
        "'all' без входа даёт только команды уровня 'basic' (без входа).",
        "'all' без входу дає лише команди рівня 'basic' (без входу).",
        "'all' sin inicio de sesión da solo los comandos del nivel 'basic' (sin inicio de sesión)."),
    'rights_note_all_with_login': (
        "'all' geeft na de SYS-login alle commando's en functies.",
        "'all' donne toutes les commandes et fonctions après la connexion SYS.",
        "'all' dává po přihlášení SYS všechny příkazy a funkce.",
        "'all' daje po zalogowaniu SYS wszystkie polecenia i funkcje.",
        "'all' dá todos os comandos e funções após o login SYS.",
        "'all' dà tutti i comandi e le funzioni dopo il login SYS.",
        "'all' даёт после входа SYS все команды и функции.",
        "'all' дає після входу SYS усі команди та функції.",
        "'all' da todos los comandos y funciones tras el inicio de sesión SYS."),
    'rights_note_no_prp_admin': (
        "PRP-admin bestaat alleen in niveau 'admin' – prp_admin telt hier niet.",
        "L’admin PRP n’existe que dans le niveau 'admin' – prp_admin ne compte pas ici.",
        "PRP admin existuje jen v úrovni 'admin' – prp_admin se zde nepočítá.",
        "Admin PRP istnieje tylko na poziomie 'admin' – prp_admin tu się nie liczy.",
        "O admin PRP só existe no nível 'admin' – prp_admin não conta aqui.",
        "L’admin PRP esiste solo nel livello 'admin' – prp_admin qui non conta.",
        "PRP-админ есть только на уровне 'admin' – prp_admin здесь не учитывается.",
        "PRP-адмін є лише на рівні 'admin' – prp_admin тут не враховується.",
        "El admin PRP solo existe en el nivel 'admin' – prp_admin no cuenta aquí."),
    'rights_note_blocked': (
        'Geblokkeerd: geen toegang op afstand, ongeacht de rechten.',
        'Bloqué : aucun accès à distance, quels que soient les droits.',
        'Blokováno: žádný vzdálený přístup bez ohledu na práva.',
        'Zablokowany: brak zdalnego dostępu, niezależnie od praw.',
        'Bloqueado: sem acesso remoto, sejam quais forem os direitos.',
        'Bloccato: nessun accesso remoto, qualunque siano i diritti.',
        'Заблокирован: нет удалённого доступа, независимо от прав.',
        'Заблоковано: немає віддаленого доступу, незалежно від прав.',
        'Bloqueado: sin acceso remoto, sean cuales sean los derechos.'),
    'rights_note_from_base': (
        'Geen eigen rechten: die van de basisroepnaam {} gelden.',
        'Pas de droits propres : ceux de l’indicatif de base {} s’appliquent.',
        'Žádná vlastní práva: platí práva základní značky {}.',
        'Brak własnych praw: obowiązują prawa znaku podstawowego {}.',
        'Sem direitos próprios: valem os do indicativo base {}.',
        'Nessun diritto proprio: valgono quelli del nominativo base {}.',
        'Нет собственных прав: действуют права основного позывного {}.',
        'Немає власних прав: діють права основного позивного {}.',
        'Sin derechos propios: se aplican los del indicativo base {}.'),
    'rights_note_from_default': (
        "Geen eigen rechten: het standaardniveau '{}' geldt.",
        "Pas de droits propres : le niveau par défaut '{}' s’applique.",
        "Žádná vlastní práva: platí výchozí úroveň '{}'.",
        "Brak własnych praw: obowiązuje poziom domyślny '{}'.",
        "Sem direitos próprios: vale o nível padrão '{}'.",
        "Nessun diritto proprio: vale il livello predefinito '{}'.",
        "Нет собственных прав: действует уровень по умолчанию '{}'.",
        "Немає власних прав: діє рівень за замовчуванням '{}'.",
        "Sin derechos propios: se aplica el nivel predeterminado '{}'."),
    'rights_note_custom_base': (
        "Custom: de commando's van niveau 'minimal' gelden ook.",
        "Custom : les commandes du niveau 'minimal' s’appliquent aussi.",
        "Custom: platí také příkazy úrovně 'minimal'.",
        "Custom: obowiązują też polecenia poziomu 'minimal'.",
        "Custom: valem também os comandos do nível 'minimal'.",
        "Custom: valgono anche i comandi del livello 'minimal'.",
        "Custom: также действуют команды уровня 'minimal'.",
        "Custom: також діють команди рівня 'minimal'.",
        "Custom: también se aplican los comandos del nivel 'minimal'."),
    'rights_report_btn': (
        'Rapport …', 'Rapport …', 'Přehled …', 'Raport …', 'Relatório …', 'Rapporto …', 'Отчёт …', 'Звіт …',
        'Informe …'),
    'rights_report_title': (
        "Rechten via 'all'", "Droits via 'all'", "Práva přes 'all'", "Prawa przez 'all'", "Direitos via 'all'",
        "Diritti tramite 'all'", "Права через 'all'", "Права через 'all'", "Derechos mediante 'all'"),
    'rights_report_no_login': (
        "Zonder login via 'all' (= lijst van 'basic'):",
        "Sans connexion via 'all' (= liste de 'basic') :",
        "Bez přihlášení přes 'all' (= seznam 'basic'):",
        "Bez logowania przez 'all' (= lista 'basic'):",
        "Sem login via 'all' (= lista de 'basic'):",
        "Senza login tramite 'all' (= elenco di 'basic'):",
        "Без входа через 'all' (= список 'basic'):",
        "Без входу через 'all' (= список 'basic'):",
        "Sin inicio de sesión mediante 'all' (= lista de 'basic'):"),
    'rights_report_with_login': (
        "Alles na de SYS-login via 'all':",
        "Tout après la connexion SYS via 'all' :",
        "Vše po přihlášení SYS přes 'all':",
        "Wszystko po zalogowaniu SYS przez 'all':",
        "Tudo após o login SYS via 'all':",
        "Tutto dopo il login SYS tramite 'all':",
        "Всё после входа SYS через 'all':",
        "Усе після входу SYS через 'all':",
        "Todo tras el inicio de sesión SYS mediante 'all':"),
    'rights_report_default': (
        "{} items zonder eigen rechten volgen het standaardniveau '{}'.",
        "{} entrées sans droits propres suivent le niveau par défaut '{}'.",
        "{} záznamů bez vlastních práv se řídí výchozí úrovní '{}'.",
        "{} wpisów bez własnych praw podlega poziomowi domyślnemu '{}'.",
        "{} entradas sem direitos próprios seguem o nível padrão '{}'.",
        "{} voci senza diritti propri seguono il livello predefinito '{}'.",
        "{} записей без собственных прав следуют уровню по умолчанию '{}'.",
        "{} записів без власних прав слідують рівню за замовчуванням '{}'.",
        "{} entradas sin derechos propios siguen el nivel predeterminado '{}'."),
    'rights_report_none': (
        'geen', 'aucun', 'žádné', 'brak', 'nenhum', 'nessuno', 'нет', 'немає', 'ninguno'),
    'rights_report_more': (
        '… en {} meer', '… et {} de plus', '… a {} dalších', '… i {} więcej', '… e mais {}', '… e altri {}',
        '… и ещё {}', '… і ще {}', '… y {} más'),
    'cmd_rights_filter': ('Filter:', 'Filtre :', 'Filtr:', 'Filtr:', 'Filtro:', 'Filtro:', 'Фильтр:', 'Фільтр:',
                          'Filtro:'),
    'cmd_rights_all_groups': ('Alle groepen', 'Tous les groupes', 'Všechny skupiny', 'Wszystkie grupy',
                              'Todos os grupos', 'Tutti i gruppi', 'Все группы', 'Усі групи', 'Todos los grupos'),
    'cmd_rights_all': ('Alle', 'Tous', 'Vše', 'Wszystkie', 'Todos', 'Tutti', 'Все', 'Усі', 'Todos'),
    'cmd_rights_none': ('Geen', 'Aucun', 'Nic', 'Żadne', 'Nenhum', 'Nessuno', 'Ничего', 'Нічого', 'Ninguno'),
    'cmd_rights_col_cmd': ('Commando / recht', 'Commande / droit', 'Příkaz / právo', 'Polecenie / prawo',
                           'Comando / direito', 'Comando / diritto', 'Команда / право', 'Команда / право',
                           'Comando / derecho'),
    'cmd_rights_col_group': ('Groep', 'Groupe', 'Skupina', 'Grupa', 'Grupo', 'Gruppo', 'Группа', 'Група', 'Grupo'),
    'cmd_rights_count': ('{} van {} toegestaan', '{} sur {} autorisés', '{} z {} povoleno', '{} z {} dozwolonych',
                         '{} de {} permitidos', '{} di {} consentiti', 'разрешено {} из {}', 'дозволено {} з {}',
                         '{} de {} permitidos'),
    'cmd_rights_info': (
        'Dubbelklik of spatie schakelt de gemarkeerde regels. "Alle" en "Geen" gelden voor de getoonde regels '
        '(filter en groep). (✓) = al toegestaan zonder login.',
        'Double-clic ou espace bascule les lignes sélectionnées. « Tous » et « Aucun » valent pour les lignes '
        'affichées (filtre et groupe). (✓) = déjà autorisé sans connexion.',
        'Dvojklik nebo mezerník přepne označené řádky. „Vše“ a „Nic“ platí pro zobrazené řádky (filtr a skupina). '
        '(✓) = již povoleno bez přihlášení.',
        'Podwójne kliknięcie lub spacja przełącza zaznaczone wiersze. „Wszystkie” i „Żadne” dotyczą widocznych '
        'wierszy (filtr i grupa). (✓) = już dozwolone bez logowania.',
        'Duplo clique ou espaço alterna as linhas selecionadas. "Todos" e "Nenhum" valem para as linhas mostradas '
        '(filtro e grupo). (✓) = já permitido sem login.',
        'Doppio clic o spazio commuta le righe selezionate. "Tutti" e "Nessuno" valgono per le righe mostrate '
        '(filtro e gruppo). (✓) = già consentito senza login.',
        'Двойной щелчок или пробел переключает выбранные строки. «Все» и «Ничего» действуют на показанные строки '
        '(фильтр и группа). (✓) = уже разрешено без входа.',
        'Подвійний клік або пробіл перемикає вибрані рядки. «Усі» та «Нічого» діють на показані рядки '
        '(фільтр і група). (✓) = вже дозволено без входу.',
        'Doble clic o espacio cambia las filas seleccionadas. "Todos" y "Ninguno" valen para las filas mostradas '
        '(filtro y grupo). (✓) = ya permitido sin inicio de sesión.'),
    'rights_group_general': ('Algemeen', 'Général', 'Obecné', 'Ogólne', 'Geral', 'Generale', 'Общее', 'Загальне',
                             'General'),
    'rights_group_node': ('Node / connect', 'Nœud / connexion', 'Uzel / spojení', 'Węzeł / połączenie',
                          'Nó / ligação', 'Nodo / connessione', 'Узел / соединение', 'Вузол / з’єднання',
                          'Nodo / conexión'),
    'rights_group_mh': ('MH / gehoord', 'MH / entendus', 'MH / slyšené', 'MH / słyszane', 'MH / ouvidos',
                        'MH / ascoltati', 'MH / слышимые', 'MH / чуті', 'MH / escuchados'),
    'rights_group_stat': ('Statistiek', 'Statistiques', 'Statistika', 'Statystyka', 'Estatísticas', 'Statistiche',
                          'Статистика', 'Статистика', 'Estadísticas'),
    'rights_group_user': ('Gebruikersgegevens', 'Données utilisateur', 'Uživatelská data', 'Dane użytkownika',
                          'Dados do utilizador', 'Dati utente', 'Данные пользователя', 'Дані користувача',
                          'Datos de usuario'),
    'rights_group_cli': ('CLI-instellingen', 'Réglages CLI', 'Nastavení CLI', 'Ustawienia CLI', 'Definições CLI',
                         'Impostazioni CLI', 'Настройки CLI', 'Налаштування CLI', 'Ajustes CLI'),
    'rights_group_game': ('Spellen', 'Jeux', 'Hry', 'Gry', 'Jogos', 'Giochi', 'Игры', 'Ігри', 'Juegos'),
    'rights_group_bbs': ('BBS / mail', 'BBS / courrier', 'BBS / pošta', 'BBS / poczta', 'BBS / correio',
                         'BBS / posta', 'BBS / почта', 'BBS / пошта', 'BBS / correo'),
    'rights_group_prp': ('PRP-functies', 'Fonctions PRP', 'Funkce PRP', 'Funkcje PRP', 'Funções PRP', 'Funzioni PRP',
                         'Функции PRP', 'Функції PRP', 'Funciones PRP'),
    'rights_group_function': ('Sysop-rechten zonder SYS', 'Droits sysop sans SYS', 'Práva sysopa bez SYS',
                              'Prawa sysopa bez SYS', 'Direitos de sysop sem SYS', 'Diritti sysop senza SYS',
                              'Права сисопа без SYS', 'Права сисопа без SYS', 'Derechos de sysop sin SYS'),
    'rights_note_no_login_write': (
        'Let op: schrijvende functierechten zonder login gelden zonder wachtwoord op elke weg; een roepnaam is '
        'via radio/AXIP te vervalsen.',
        'Attention : les droits de fonction en écriture sans connexion valent sans mot de passe sur toute voie ; '
        'un indicatif peut être falsifié par radio/AXIP.',
        'Pozor: zapisovací funkční práva bez přihlášení platí bez hesla na každé cestě; volací znak lze přes '
        'rádio/AXIP podvrhnout.',
        'Uwaga: prawa funkcji zapisujących bez logowania działają bez hasła na każdej drodze; znak wywoławczy '
        'można podrobić przez radio/AXIP.',
        'Atenção: direitos de função de escrita sem login valem sem palavra-passe em qualquer via; um indicativo '
        'pode ser falsificado por rádio/AXIP.',
        'Attenzione: i diritti di funzione in scrittura senza login valgono senza password su ogni via; un '
        'nominativo è falsificabile via radio/AXIP.',
        'Внимание: изменяющие функциональные права без входа действуют без пароля на любом пути; позывной '
        'можно подделать по радио/AXIP.',
        'Увага: змінні функціональні права без входу діють без пароля на будь-якому шляху; позивний можна '
        'підробити по радіо/AXIP.',
        'Atención: los derechos de función de escritura sin inicio de sesión valen sin contraseña por cualquier '
        'vía; un indicativo se puede falsificar por radio/AXIP.'),
    'rights_no_login_write_title': ('Recht zonder login', 'Droit sans connexion', 'Právo bez přihlášení',
                                    'Prawo bez logowania', 'Direito sem login', 'Diritto senza login',
                                    'Право без входа', 'Право без входу', 'Derecho sin inicio de sesión'),
    'rights_no_login_write_ask': (
        'Deze rechten zonder login geven?\n\n{}\n\nZe gelden zonder wachtwoord op elke weg; een roepnaam is via '
        'radio/AXIP te vervalsen. De lijst "met login" is veiliger.',
        'Donner ces droits sans connexion ?\n\n{}\n\nIls valent sans mot de passe sur toute voie ; un indicatif '
        'peut être falsifié par radio/AXIP. La liste « avec connexion » est plus sûre.',
        'Udělit tato práva bez přihlášení?\n\n{}\n\nPlatí bez hesla na každé cestě; volací znak lze přes '
        'rádio/AXIP podvrhnout. Bezpečnější je seznam „s přihlášením“.',
        'Nadać te prawa bez logowania?\n\n{}\n\nDziałają bez hasła na każdej drodze; znak wywoławczy można '
        'podrobić przez radio/AXIP. Bezpieczniejsza jest lista „z logowaniem”.',
        'Dar estes direitos sem login?\n\n{}\n\nValem sem palavra-passe em qualquer via; um indicativo pode '
        'ser falsificado por rádio/AXIP. A lista "com login" é mais segura.',
        'Dare questi diritti senza login?\n\n{}\n\nValgono senza password su ogni via; un nominativo è '
        'falsificabile via radio/AXIP. La lista "con login" è più sicura.',
        'Выдать эти права без входа?\n\n{}\n\nОни действуют без пароля на любом пути; позывной можно '
        'подделать по радио/AXIP. Список «со входом» надёжнее.',
        'Надати ці права без входу?\n\n{}\n\nВони діють без пароля на будь-якому шляху; позивний можна '
        'підробити по радіо/AXIP. Список «з входом» надійніший.',
        '¿Dar estos derechos sin inicio de sesión?\n\n{}\n\nValen sin contraseña por cualquier vía; un '
        'indicativo se puede falsificar por radio/AXIP. La lista "con inicio de sesión" es más segura.'),
    'func_right_routing_sysop': (
        'Routing wijzigen zonder SYS (routing_sysop)', 'Modifier le routage sans SYS (routing_sysop)',
        'Měnit směrování bez SYS (routing_sysop)', 'Zmieniać routing bez SYS (routing_sysop)',
        'Alterar o encaminhamento sem SYS (routing_sysop)', 'Modificare il routing senza SYS (routing_sysop)',
        'Изменять маршрутизацию без SYS (routing_sysop)', 'Змінювати маршрутизацію без SYS (routing_sysop)',
        'Cambiar el enrutamiento sin SYS (routing_sysop)'),
    'func_right_security_sysop': (
        'Beveiliging zonder SYS: bekijken, blokkeren en deblokkeren (security_sysop)',
        'Sécurité sans SYS : voir, bloquer et débloquer (security_sysop)',
        'Zabezpečení bez SYS: zobrazit, blokovat a odblokovat (security_sysop)',
        'Bezpieczeństwo bez SYS: przeglądać, blokować i odblokowywać (security_sysop)',
        'Segurança sem SYS: ver, bloquear e desbloquear (security_sysop)',
        'Sicurezza senza SYS: vedere, bloccare e sbloccare (security_sysop)',
        'Безопасность без SYS: просмотр, блокировка и разблокировка (security_sysop)',
        'Безпека без SYS: перегляд, блокування і розблокування (security_sysop)',
        'Seguridad sin SYS: ver, bloquear y desbloquear (security_sysop)'),
    'func_right_mesh_console': (
        'Mesh-console zonder SYS (mesh_console)', 'Console mesh sans SYS (mesh_console)',
        'Mesh konzole bez SYS (mesh_console)', 'Konsola mesh bez SYS (mesh_console)',
        'Consola mesh sem SYS (mesh_console)', 'Console mesh senza SYS (mesh_console)',
        'Mesh-консоль без SYS (mesh_console)', 'Mesh-консоль без SYS (mesh_console)',
        'Consola mesh sin SYS (mesh_console)'),
    'func_right_file_sysop': (
        'Bestandsgebied: uploads vrijgeven (file_sysop)', 'Zone de fichiers : libérer les envois (file_sysop)',
        'Oblast souborů: uvolnit nahrané soubory (file_sysop)', 'Obszar plików: zwalniać przesłane pliki (file_sysop)',
        'Área de ficheiros: libertar envios (file_sysop)', 'Area file: rilasciare i caricamenti (file_sysop)',
        'Файловая область: выпуск загрузок (file_sysop)', 'Файлова область: випуск завантажень (file_sysop)',
        'Área de archivos: liberar subidas (file_sysop)'),
    'func_right_station_text': (
        'Stationstekstvarianten omschakelen zonder SYS (station_text)',
        'Changer les variantes du texte de station sans SYS (station_text)',
        'Přepínat varianty textu stanice bez SYS (station_text)',
        'Przełączać warianty tekstu stacji bez SYS (station_text)',
        'Alternar variantes do texto da estação sem SYS (station_text)',
        'Cambiare le varianti del testo di stazione senza SYS (station_text)',
        'Переключать варианты текста станции без SYS (station_text)',
        'Перемикати варіанти тексту станції без SYS (station_text)',
        'Cambiar las variantes del texto de estación sin SYS (station_text)'),
    'func_right_bbs_hold_view': (
        'BBS: vastgehouden mails bekijken zonder SYS (bbs_hold_view)',
        'BBS : voir les mails retenus sans SYS (bbs_hold_view)',
        'BBS: zobrazit zadržené zprávy bez SYS (bbs_hold_view)',
        'BBS: przeglądać wstrzymane wiadomości bez SYS (bbs_hold_view)',
        'BBS: ver mensagens retidas sem SYS (bbs_hold_view)',
        'BBS: vedere i messaggi trattenuti senza SYS (bbs_hold_view)',
        'BBS: просмотр задержанных писем без SYS (bbs_hold_view)',
        'BBS: перегляд затриманих листів без SYS (bbs_hold_view)',
        'BBS: ver correos retenidos sin SYS (bbs_hold_view)'),
    'func_right_bbs_hold_release': (
        'BBS: vastgehouden mails vrijgeven zonder SYS (bbs_hold_release)',
        'BBS : libérer les mails retenus sans SYS (bbs_hold_release)',
        'BBS: uvolnit zadržené zprávy bez SYS (bbs_hold_release)',
        'BBS: zwalniać wstrzymane wiadomości bez SYS (bbs_hold_release)',
        'BBS: libertar mensagens retidas sem SYS (bbs_hold_release)',
        'BBS: rilasciare i messaggi trattenuti senza SYS (bbs_hold_release)',
        'BBS: выпуск задержанных писем без SYS (bbs_hold_release)',
        'BBS: випуск затриманих листів без SYS (bbs_hold_release)',
        'BBS: liberar correos retenidos sin SYS (bbs_hold_release)'),
    'func_right_bbs_hold_discard': (
        'BBS: vastgehouden mails weggooien zonder SYS (bbs_hold_discard)',
        'BBS : rejeter les mails retenus sans SYS (bbs_hold_discard)',
        'BBS: zahodit zadržené zprávy bez SYS (bbs_hold_discard)',
        'BBS: odrzucać wstrzymane wiadomości bez SYS (bbs_hold_discard)',
        'BBS: descartar mensagens retidas sem SYS (bbs_hold_discard)',
        'BBS: scartare i messaggi trattenuti senza SYS (bbs_hold_discard)',
        'BBS: удаление задержанных писем без SYS (bbs_hold_discard)',
        'BBS: видалення затриманих листів без SYS (bbs_hold_discard)',
        'BBS: descartar correos retenidos sin SYS (bbs_hold_discard)'),
    'func_right_sched_view': (
        'Planner: taken bekijken zonder SYS (sched_view)', 'Planificateur : voir les tâches sans SYS (sched_view)',
        'Plánovač: zobrazit úlohy bez SYS (sched_view)', 'Harmonogram: przeglądać zadania bez SYS (sched_view)',
        'Agendador: ver tarefas sem SYS (sched_view)', 'Pianificatore: vedere le attività senza SYS (sched_view)',
        'Планировщик: просмотр задач без SYS (sched_view)', 'Планувальник: перегляд завдань без SYS (sched_view)',
        'Planificador: ver tareas sin SYS (sched_view)'),
    'func_right_sched_admin': (
        'Planner: starten, pauzeren en hervatten zonder SYS (sched_admin)',
        'Planificateur : déclencher, suspendre et reprendre sans SYS (sched_admin)',
        'Plánovač: spustit, pozastavit a obnovit bez SYS (sched_admin)',
        'Harmonogram: uruchamiać, wstrzymywać i wznawiać bez SYS (sched_admin)',
        'Agendador: disparar, suspender e retomar sem SYS (sched_admin)',
        'Pianificatore: avviare, sospendere e riprendere senza SYS (sched_admin)',
        'Планировщик: запуск, приостановка и возобновление без SYS (sched_admin)',
        'Планувальник: запуск, призупинення і відновлення без SYS (sched_admin)',
        'Planificador: disparar, suspender y reanudar sin SYS (sched_admin)'),
    'func_right_beacon_sysop': (
        'Bakens instellen en wijzigen zonder SYS (beacon_sysop)',
        'Définir et modifier les balises sans SYS (beacon_sysop)',
        'Nastavit a měnit majáky bez SYS (beacon_sysop)',
        'Ustawiać i zmieniać beacony bez SYS (beacon_sysop)',
        'Definir e alterar balizas sem SYS (beacon_sysop)',
        'Impostare e modificare i beacon senza SYS (beacon_sysop)',
        'Задавать и изменять маяки без SYS (beacon_sysop)',
        'Задавати і змінювати маяки без SYS (beacon_sysop)',
        'Definir y cambiar balizas sin SYS (beacon_sysop)'),
}


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_RIGHTS.get(key, (en,) * 9))
    return table


STR_TABLE_RIGHTS = _build()
