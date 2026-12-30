"""
Texts of DEV-GUI from R83 that belong to no config area (as cfg/string_tab_gui_r82.py): PRIO 184 rest. Full rows,
11 languages: DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES.
"""

# PRIO 184 (rest a): line wrap switches of QSO and monitor - menu View and Settings > General > Display
_FULL_P184_WRAP = {
    'gui_wrap_qso': ('QSO-Umbruch bei 100 Zeichen', 'QSO wrap at 100 characters', 'QSO-afbreking bij 100 tekens',
                         'Retour QSO à 100 caractères', 'Zalomení QSO na 100 znaků', 'Zawijanie QSO po 100 znakach',
                         'Quebra QSO em 100 caracteres', 'A capo QSO a 100 caratteri', 'Перенос QSO на 100 символах',
                         'Перенос QSO на 100 символах', 'Salto QSO a 100 caracteres'),
    'gui_wrap_qso_tip': (
        'An: Eine QSO-Zeile bricht nach 100 Zeichen um (wie bisher). Aus: Sie bricht erst am Fensterrand um.',
        'On: a QSO line breaks after 100 characters (as before). Off: it wraps at the window edge only.',
        'Aan: een QSO-regel breekt af na 100 tekens (zoals voorheen). Uit: pas aan de vensterrand.',
        'Activé : une ligne QSO revient à la ligne après 100 caractères (comme avant). Désactivé : au bord de la '
        'fenêtre seulement.',
        'Zapnuto: řádek QSO se zalomí po 100 znacích (jako dosud). Vypnuto: až na okraji okna.',
        'Wł.: linia QSO łamie się po 100 znakach (jak dotąd). Wył.: dopiero na krawędzi okna.',
        'Ligado: uma linha QSO quebra após 100 caracteres (como antes). Desligado: só na borda da janela.',
        'Attivo: una riga QSO va a capo dopo 100 caratteri (come prima). Spento: solo al bordo della finestra.',
        'Вкл.: строка QSO переносится после 100 символов (как раньше). Выкл.: только у края окна.',
        'Увімк.: рядок QSO переноситься після 100 символів (як раніше). Вимк.: лише біля краю вікна.',
        'Activado: una línea QSO salta tras 100 caracteres (como antes). Desactivado: solo en el borde de la '
        'ventana.'),
    'gui_wrap_mon': ('Monitor-Zeilenumbruch', 'Monitor line wrap', 'Monitor-regelafbreking',
                         'Retour à la ligne moniteur', 'Zalamování monitoru', 'Zawijanie monitora',
                         'Quebra de linha do monitor', 'A capo del monitor', 'Перенос строк монитора',
                         'Перенос рядків монітора', 'Ajuste de línea del monitor'),
    'gui_wrap_mon_tip': (
        'An: Monitorzeilen brechen am Fensterrand um (wie bisher). Aus: kein Umbruch, waagerechter Rollbalken.',
        'On: monitor lines wrap at the window edge (as before). Off: no wrap, a horizontal scroll bar.',
        'Aan: monitorregels breken af aan de vensterrand (zoals voorheen). Uit: geen afbreking, horizontale '
        'schuifbalk.',
        'Activé : les lignes du moniteur reviennent à la ligne au bord de la fenêtre (comme avant). Désactivé : '
        'pas de retour, barre de défilement horizontale.',
        'Zapnuto: řádky monitoru se zalamují na okraji okna (jako dosud). Vypnuto: bez zalomení, vodorovný '
        'posuvník.',
        'Wł.: linie monitora zawijają się na krawędzi okna (jak dotąd). Wył.: bez zawijania, poziomy pasek '
        'przewijania.',
        'Ligado: as linhas do monitor quebram na borda da janela (como antes). Desligado: sem quebra, barra de '
        'rolagem horizontal.',
        'Attivo: le righe del monitor vanno a capo al bordo della finestra (come prima). Spento: nessun a capo, '
        'barra di scorrimento orizzontale.',
        'Вкл.: строки монитора переносятся у края окна (как раньше). Выкл.: без переноса, горизонтальная '
        'полоса прокрутки.',
        'Увімк.: рядки монітора переносяться біля краю вікна (як раніше). Вимк.: без переносу, горизонтальна '
        'смуга прокрутки.',
        'Activado: las líneas del monitor saltan en el borde de la ventana (como antes). Desactivado: sin salto, '
        'barra de desplazamiento horizontal.'),
}


# PRIO 184 (rest d): date format of the GUI - Settings > General > Location & units
_FULL_P184_DATE = {
    'gui_date_fmt': ('Datumsformat', 'Date format', 'Datumnotatie', 'Format de date', 'Formát data',
                         'Format daty', 'Formato de data', 'Formato data', 'Формат даты', 'Формат дати',
                         'Formato de fecha'),
    'gui_date_fmt_tip': (
        'Nur für die Anzeige in der GUI. CLI, Texte an Partner, Baken und Logs bleiben deutsch.',
        'For what the GUI shows only. CLI, texts to partners, beacons and logs stay German.',
        'Alleen voor wat de GUI toont. CLI, teksten aan partners, bakens en logs blijven Duits.',
        'Seulement pour l’affichage de la GUI. CLI, textes aux partenaires, balises et journaux restent en allemand.',
        'Jen pro zobrazení v GUI. CLI, texty partnerům, majáky a logy zůstávají německy.',
        'Tylko dla tego, co pokazuje GUI. CLI, teksty do partnerów, beacony i logi zostają po niemiecku.',
        'Só para o que a GUI mostra. CLI, textos aos parceiros, beacons e logs ficam em alemão.',
        'Solo per ciò che mostra la GUI. CLI, testi ai partner, beacon e log restano in tedesco.',
        'Только для показа в GUI. CLI, тексты партнёрам, маяки и логи остаются по-немецки.',
        'Лише для показу в GUI. CLI, тексти партнерам, маяки й логи лишаються німецькою.',
        'Solo para lo que muestra la GUI. CLI, textos a los socios, balizas y registros siguen en alemán.'),
}


# PRIO 184 (rest c): window 'Command log' (gui/cmdlog) - Settings menu, admin only
_FULL_P184_CMDLOG = {
    'cl_win_title': ('Befehls-Log', 'Command log', 'Commandolog', 'Journal des commandes', 'Log příkazů',
                     'Log poleceń', 'Log de comandos', 'Log dei comandi', 'Журнал команд', 'Журнал команд',
                     'Registro de comandos'),
    'cl_source': ('Quelle', 'Source', 'Bron', 'Source', 'Zdroj', 'Źródło', 'Fonte', 'Fonte', 'Источник', 'Джерело',
                  'Origen'),
    'cl_live': ('Seit Start (live)', 'Since start (live)', 'Sinds start (live)', 'Depuis le démarrage (live)',
                'Od startu (live)', 'Od startu (live)', 'Desde o início (live)', "Dall'avvio (live)",
                'С запуска (live)', 'Від запуску (live)', 'Desde el inicio (live)'),
    'cl_only_bbs': ('nur BBS', 'BBS only', 'alleen BBS', 'BBS seulement', 'jen BBS', 'tylko BBS', 'só BBS',
                    'solo BBS', 'только BBS', 'лише BBS', 'solo BBS'),
    'cl_res': ('Ergebnis', 'Result', 'Resultaat', 'Résultat', 'Výsledek', 'Wynik', 'Resultado', 'Esito',
               'Результат', 'Результат', 'Resultado'),
    'cl_res_all': ('alle', 'all', 'alle', 'tous', 'vše', 'wszystkie', 'todos', 'tutti', 'все', 'усі', 'todos'),
    'cl_text': ('Suche', 'Search', 'Zoeken', 'Recherche', 'Hledat', 'Szukaj', 'Procurar', 'Cerca', 'Поиск', 'Пошук',
                'Buscar'),
    'cl_older': ('Ältere laden', 'Load older', 'Oudere laden', 'Charger plus anciens', 'Načíst starší',
                 'Wczytaj starsze', 'Carregar antigos', 'Carica precedenti', 'Загрузить старые', 'Завантажити старші',
                 'Cargar anteriores'),
    'cl_c_time': ('Zeit', 'Time', 'Tijd', 'Heure', 'Čas', 'Czas', 'Hora', 'Ora', 'Время', 'Час', 'Hora'),
    'cl_c_port': ('Port',) * 11,
    'cl_c_ch': ('CH',) * 11,
    'cl_c_call': ('Call',) * 11,
    'cl_c_cli': ('CLI',) * 11,
    'cl_c_cmd': ('Befehl', 'Command', 'Commando', 'Commande', 'Příkaz', 'Polecenie', 'Comando', 'Comando',
                 'Команда', 'Команда', 'Comando'),
    'cl_c_args': ('Argumente', 'Arguments', 'Argumenten', 'Arguments', 'Argumenty', 'Argumenty', 'Argumentos',
                  'Argomenti', 'Аргументы', 'Аргументи', 'Argumentos'),
    'cl_c_res': ('Ergebnis', 'Result', 'Resultaat', 'Résultat', 'Výsledek', 'Wynik', 'Resultado', 'Esito',
                 'Результат', 'Результат', 'Resultado'),
    'cl_c_sysop': ('Sysop',) * 11,
    'cl_c_ip': ('IP',) * 11,
    'cl_st_rows': ('{n} Zeilen', '{n} rows', '{n} regels', '{n} lignes', '{n} řádků', '{n} wierszy', '{n} linhas',
                   '{n} righe', '{n} строк', '{n} рядків', '{n} filas'),
    'cl_st_loading': ('lädt …', 'loading …', 'laden …', 'chargement …', 'načítá se …', 'wczytywanie …',
                      'a carregar …', 'caricamento …', 'загрузка …', 'завантаження …', 'cargando …'),
    'cl_st_more': ('ältere vorhanden', 'older ones there', 'oudere aanwezig', 'plus anciens disponibles',
                   'jsou starší', 'są starsze', 'há mais antigos', 'ce ne sono di precedenti', 'есть старые',
                   'є старші', 'hay anteriores'),
    'cl_st_gap': ('{n} live ausgelassen (zu viele/s) – Neu laden zeigt sie',
                  '{n} left out live (too many/s) – Reload shows them',
                  '{n} live overgeslagen (te veel/s) – Opnieuw laden toont ze',
                  '{n} omises en direct (trop/s) – Recharger les montre',
                  '{n} vynecháno živě (příliš mnoho/s) – Znovu načíst je ukáže',
                  '{n} pominięto na żywo (za dużo/s) – Wczytaj ponownie je pokaże',
                  '{n} omitidas ao vivo (demasiadas/s) – Recarregar mostra-as',
                  '{n} omesse dal vivo (troppe/s) – Ricarica le mostra',
                  '{n} пропущено вживую (слишком много/с) – Перезагрузка покажет их',
                  '{n} пропущено наживо (забагато/с) – Перезавантаження покаже їх',
                  '{n} omitidas en vivo (demasiadas/s) – Recargar las muestra'),
    'cl_st_error': ('Fehler: {e}', 'Error: {e}', 'Fout: {e}', 'Erreur : {e}', 'Chyba: {e}', 'Błąd: {e}',
                    'Erro: {e}', 'Errore: {e}', 'Ошибка: {e}', 'Помилка: {e}', 'Error: {e}'),
    'cl_st_no_core': ('keine Verbindung zum Kern', 'no connection to the core', 'geen verbinding met de kern',
                      'pas de connexion au noyau', 'žádné spojení s jádrem', 'brak połączenia z rdzeniem',
                      'sem ligação ao núcleo', 'nessuna connessione al nucleo', 'нет связи с ядром',
                      "немає зв'язку з ядром", 'sin conexión con el núcleo'),
}


# PRIO 184 (rest b1): the active station text variant in the side frame's global tab
_FULL_P184_VARIANT = {
    'gtab_glb_var': ('Text',) * 4 + ('Text', 'Tekst', 'Texto', 'Testo', 'Текст', 'Текст', 'Texto'),
    'gtab_glb_var_auto': ('Auto',) * 11,
    'gtab_glb_var_tip': (
        'Aktive Variante von C-, Bye-, Info- und News-Text (wie TEXT VAR). Auto: nach Zeitplan und Port.',
        'Active variant of C, bye, info and news text (as TEXT VAR). Auto: by schedule and port.',
        'Actieve variant van C-, bye-, info- en newstekst (zoals TEXT VAR). Auto: volgens schema en poort.',
        'Variante active des textes C, bye, info et news (comme TEXT VAR). Auto : selon horaire et port.',
        'Aktivní varianta C-, bye-, info- a news-textu (jako TEXT VAR). Auto: podle plánu a portu.',
        'Aktywny wariant tekstu C, bye, info i news (jak TEXT VAR). Auto: wg harmonogramu i portu.',
        'Variante ativa do texto C, bye, info e news (como TEXT VAR). Auto: por horário e porta.',
        'Variante attiva del testo C, bye, info e news (come TEXT VAR). Auto: secondo orario e porta.',
        'Активный вариант C-, bye-, info- и news-текста (как TEXT VAR). Auto: по расписанию и порту.',
        'Активний варіант C-, bye-, info- і news-тексту (як TEXT VAR). Auto: за розкладом і портом.',
        'Variante activa del texto C, bye, info y news (como TEXT VAR). Auto: según horario y puerto.'),
    'gtab_glb_var_now': ('{call}: {variant}',) * 11,
    'gtab_glb_var_by_cli': ('per CLI', 'by CLI', 'via CLI', 'par la CLI', 'přes CLI', 'przez CLI', 'pela CLI',
                            'dalla CLI', 'через CLI', 'через CLI', 'por CLI'),
    'gtab_glb_var_by_gui': ('per GUI', 'by GUI', 'via GUI', 'par la GUI', 'přes GUI', 'przez GUI', 'pela GUI',
                            'dalla GUI', 'через GUI', 'через GUI', 'por GUI'),
    'gtab_glb_var_by_afk': ('AFK',) * 11,
}


# PRIO 184 (rest b2): the AFK variant - Settings > Station > Texts > Ports & schedule
_FULL_P184_AFK = {
    'stx_afk': ('AFK',) * 11,
    'stx_afk_min': ('min',) * 11,
    'stx_afk_tip': (
        'Diese Variante setzt PoPT, wenn so viele Minuten keine Taste und keine Maus in einem PoPT-Fenster benutzt '
        'wurde (auch Fern-GUI). Bei der nächsten Eingabe wieder Auto. Eine von Hand gesetzte Variante bleibt. '
        'Ohne GUI kein AFK. „-“ = aus.',
        'PoPT sets this variant after that many minutes without a key or the mouse in a PoPT window (remote GUI '
        'too). Back to auto with the next input. A variant set by hand stays. No GUI, no AFK. "-" = off.',
        'PoPT zet deze variant na zoveel minuten zonder toets of muis in een PoPT-venster (ook remote GUI). '
        'Bij de volgende invoer weer Auto. Een met de hand gezette variant blijft. Zonder GUI geen AFK. "-" = uit.',
        'PoPT active cette variante après autant de minutes sans touche ni souris dans une fenêtre PoPT (GUI '
        'distante aussi). Retour à Auto à la prochaine saisie. Une variante choisie à la main reste. Sans GUI pas '
        "d'AFK. « - » = arrêt.",
        'PoPT nastaví tuto variantu po tolika minutách bez klávesy a myši v okně PoPT (i vzdálené GUI). Při '
        'dalším vstupu zpět Auto. Ručně nastavená varianta zůstane. Bez GUI žádné AFK. „-“ = vypnuto.',
        'PoPT ustawia ten wariant po tylu minutach bez klawisza i myszy w oknie PoPT (także zdalne GUI). Przy '
        'następnym wejściu znów Auto. Wariant ustawiony ręcznie zostaje. Bez GUI brak AFK. „-” = wył.',
        'O PoPT ativa esta variante após tantos minutos sem tecla nem rato numa janela PoPT (também GUI remota). '
        'Na próxima entrada volta a Auto. Uma variante definida à mão fica. Sem GUI não há AFK. "-" = desligado.',
        'PoPT imposta questa variante dopo tanti minuti senza tasti né mouse in una finestra PoPT (anche GUI '
        "remota). Al prossimo input torna Auto. Una variante scelta a mano resta. Senza GUI niente AFK. «-» = spento.",
        'PoPT включает этот вариант через столько минут без клавиш и мыши в окне PoPT (и удалённый GUI). При '
        'следующем вводе снова Auto. Вариант, выбранный вручную, остаётся. Без GUI нет AFK. «-» = выкл.',
        'PoPT вмикає цей варіант через стільки хвилин без клавіш і миші у вікні PoPT (і віддалений GUI). При '
        'наступному введенні знову Auto. Варіант, вибраний вручну, лишається. Без GUI немає AFK. «-» = вимк.',
        'PoPT activa esta variante tras tantos minutos sin tecla ni ratón en una ventana de PoPT (también GUI '
        'remota). Con la siguiente entrada vuelve a Auto. Una variante elegida a mano se queda. Sin GUI no hay AFK. '
        '«-» = apagado.'),
    'stx_err_afk_variant': ('AFK: Variante fehlt', 'AFK: variant missing', 'AFK: variant ontbreekt',
                            'AFK : variante absente', 'AFK: varianta chybí', 'AFK: brak wariantu',
                            'AFK: variante em falta', 'AFK: variante mancante', 'AFK: нет варианта',
                            'AFK: немає варіанта', 'AFK: falta la variante'),
    'stx_err_afk_min': ('AFK: {}–{} min', 'AFK: {}–{} min', 'AFK: {}–{} min', 'AFK : {}–{} min', 'AFK: {}–{} min',
                        'AFK: {}–{} min', 'AFK: {}–{} min', 'AFK: {}–{} min', 'AFK: {}–{} мин', 'AFK: {}–{} хв',
                        'AFK: {}–{} min'),
}


STR_TABLE_GUI_R83 = {}
for _part in (_FULL_P184_WRAP, _FULL_P184_DATE, _FULL_P184_CMDLOG, _FULL_P184_VARIANT, _FULL_P184_AFK):
    STR_TABLE_GUI_R83.update(_part)
