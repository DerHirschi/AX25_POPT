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


# PRIO 184 (rest e): the window 'Plot export' (menu Network, after the planner) - gui/plot_export
_FULL_P184_PLOT_WIN = {
    'pe_win_title': ('Plot-Export', 'Plot export', 'Plot-export', 'Export de graphiques', 'Export grafů',
                     'Eksport wykresów', 'Exportar gráficos', 'Esporta grafici', 'Экспорт графиков',
                     'Експорт графіків', 'Exportar gráficos'),
    'pe_task': ('Aufgabe', 'Task', 'Taak', 'Tâche', 'Úloha', 'Zadanie', 'Tarefa', 'Attività', 'Задача', 'Завдання',
                'Tarea'),
    'pe_c_name': ('Name', 'Name', 'Naam', 'Nom', 'Název', 'Nazwa', 'Nome', 'Nome', 'Имя', 'Назва', 'Nombre'),
    'pe_c_kind': ('Plot', 'Plot', 'Plot', 'Graphique', 'Graf', 'Wykres', 'Gráfico', 'Grafico', 'График', 'Графік',
                  'Gráfico'),
    'pe_c_period': ('Zeitraum', 'Period', 'Periode', 'Période', 'Období', 'Okres', 'Período', 'Periodo', 'Период',
                    'Період', 'Periodo'),
    'pe_c_fmt': ('Format', 'Format', 'Formaat', 'Format', 'Formát', 'Format', 'Formato', 'Formato', 'Формат',
                 'Формат', 'Formato'),
    'pe_c_keep': ('Behalten', 'Keep', 'Bewaren', 'Garder', 'Ponechat', 'Zachowaj', 'Manter', 'Tieni', 'Хранить',
                  'Зберігати', 'Conservar'),
    'pe_c_on': ('Aktiv', 'On', 'Aan', 'Actif', 'Zapnuto', 'Wł.', 'Ativo', 'Attivo', 'Вкл.', 'Увімк.', 'Activo'),
    'pe_port': ('Port', 'Port', 'Poort', 'Port', 'Port', 'Port', 'Porta', 'Porta', 'Порт', 'Порт', 'Puerto'),
    'pe_port_tip': (
        '-1 = alle Ports (Port-Statistik) bzw. der erste Port mit MH-Daten (MH-Routen). Für Forward-Pfade ohne '
        'Bedeutung.',
        '-1 = all ports (port statistics) or the first port with MH data (MH routes). Not used for forward paths.',
        '-1 = alle poorten (poortstatistiek) of de eerste poort met MH-gegevens (MH-routes). Niet gebruikt voor '
        'forward-paden.',
        '-1 = tous les ports (statistiques) ou le premier port avec des données MH (routes MH). Sans effet pour les '
        'chemins de forward.',
        '-1 = všechny porty (statistika portů) nebo první port s daty MH (trasy MH). Pro cesty forwardu nepoužito.',
        '-1 = wszystkie porty (statystyka portów) lub pierwszy port z danymi MH (trasy MH). Nieużywane dla ścieżek '
        'forwardu.',
        '-1 = todas as portas (estatística) ou a primeira porta com dados MH (rotas MH). Sem efeito nos caminhos de '
        'forward.',
        '-1 = tutte le porte (statistica porte) o la prima porta con dati MH (rotte MH). Non usato per i percorsi '
        'di forward.',
        '-1 = все порты (статистика портов) или первый порт с данными MH (маршруты MH). Для путей форварда не '
        'используется.',
        '-1 = усі порти (статистика портів) або перший порт із даними MH (маршрути MH). Для шляхів форварду не '
        'використовується.',
        '-1 = todos los puertos (estadística) o el primer puerto con datos MH (rutas MH). Sin efecto en las rutas '
        'de forward.'),
    'pe_keep_tip': (
        'So viele neueste Dateien dieser Aufgabe bleiben im Ordner, ältere löscht PoPT (SD-Karten). Andere Dateien '
        'im Ordner bleiben.',
        'This many newest files of the task stay in its folder, PoPT removes older ones (SD cards). Other files in '
        'the folder stay.',
        'Zoveel nieuwste bestanden van de taak blijven in de map, oudere wist PoPT (SD-kaarten). Andere bestanden '
        'blijven.',
        'Autant de fichiers les plus récents restent dans le dossier, PoPT efface les plus anciens (cartes SD). Les '
        'autres fichiers restent.',
        'Tolik nejnovějších souborů úlohy zůstane ve složce, starší PoPT smaže (SD karty). Jiné soubory zůstanou.',
        'Tyle najnowszych plików zadania zostaje w folderze, starsze PoPT usuwa (karty SD). Inne pliki zostają.',
        'Ficam na pasta tantos ficheiros mais recentes da tarefa, o PoPT apaga os mais antigos (cartões SD). '
        'Outros ficheiros ficam.',
        'Restano nella cartella tanti file più recenti dell\'attività, PoPT elimina i più vecchi (schede SD). Gli '
        'altri file restano.',
        'Столько новейших файлов задачи остаётся в папке, старые PoPT удаляет (SD-карты). Другие файлы остаются.',
        'Стільки найновіших файлів завдання лишається в теці, старші PoPT видаляє (SD-карти). Інші файли лишаються.',
        'Quedan en la carpeta tantos archivos más recientes de la tarea, PoPT borra los más antiguos (tarjetas SD). '
        'Los demás archivos se quedan.'),
    'pe_kind_port_stat': ('Port-Statistik', 'Port statistics', 'Poortstatistiek', 'Statistiques des ports',
                          'Statistika portů', 'Statystyka portów', 'Estatística de portas', 'Statistica porte',
                          'Статистика портов', 'Статистика портів', 'Estadística de puertos'),
    'pe_kind_mh_paths': ('MH-Routen', 'MH routes', 'MH-routes', 'Routes MH', 'Trasy MH', 'Trasy MH', 'Rotas MH',
                         'Rotte MH', 'Маршруты MH', 'Маршрути MH', 'Rutas MH'),
    'pe_kind_fwd_paths': ('Forward-Pfade', 'Forward paths', 'Forward-paden', 'Chemins de forward',
                          'Cesty forwardu', 'Ścieżki forwardu', 'Caminhos de forward', 'Percorsi di forward',
                          'Пути форварда', 'Шляхи форварду', 'Rutas de forward'),
    'pe_period_day': ('Tag', 'Day', 'Dag', 'Jour', 'Den', 'Dzień', 'Dia', 'Giorno', 'День', 'День', 'Día'),
    'pe_period_week': ('Woche', 'Week', 'Week', 'Semaine', 'Týden', 'Tydzień', 'Semana', 'Settimana', 'Неделя',
                       'Тиждень', 'Semana'),
    'pe_period_month': ('Monat', 'Month', 'Maand', 'Mois', 'Měsíc', 'Miesiąc', 'Mês', 'Mese', 'Месяц', 'Місяць',
                        'Mes'),
    'pe_new': ('Neu', 'New', 'Nieuw', 'Nouveau', 'Nová', 'Nowe', 'Nova', 'Nuova', 'Новая', 'Нове', 'Nueva'),
    'pe_delete': ('Löschen', 'Delete', 'Wissen', 'Supprimer', 'Smazat', 'Usuń', 'Apagar', 'Elimina', 'Удалить',
                  'Видалити', 'Borrar'),
    'pe_schedule': ('Zeitplan …', 'Schedule …', 'Planning …', 'Planning …', 'Plán …', 'Harmonogram …',
                    'Agenda …', 'Pianificazione …', 'Расписание …', 'Розклад …', 'Horario …'),
    'pe_now': ('Jetzt exportieren', 'Export now', 'Nu exporteren', 'Exporter', 'Exportovat', 'Eksportuj',
               'Exportar já', 'Esporta ora', 'Экспорт сейчас', 'Експорт зараз', 'Exportar ya'),
    'pe_now_tip': (
        'Startet die gespeicherte Aufgabe einmal sofort (Planer). Das Ergebnis steht im Planer-Verlauf.',
        'Runs the saved task once now (planner). The result is in the planner history.',
        'Start de opgeslagen taak nu één keer (planner). Het resultaat staat in de plannergeschiedenis.',
        'Lance une fois la tâche enregistrée (planificateur). Le résultat est dans l\'historique.',
        'Spustí uloženou úlohu jednou hned (plánovač). Výsledek je v historii plánovače.',
        'Uruchamia zapisane zadanie raz teraz (planista). Wynik jest w historii planisty.',
        'Corre a tarefa guardada uma vez agora (planeador). O resultado está no histórico.',
        'Avvia ora una volta l\'attività salvata (pianificatore). Il risultato è nella cronologia.',
        'Запускает сохранённую задачу один раз сейчас (планировщик). Результат в истории планировщика.',
        'Запускає збережене завдання один раз зараз (планувальник). Результат в історії планувальника.',
        'Ejecuta una vez ahora la tarea guardada (planificador). El resultado está en el historial.'),
    'pe_now_sent': ('gestartet, Ergebnis im Planer', 'started, result in the planner',
                    'gestart, resultaat in de planner',
                    'lancé, résultat dans le planificateur', 'spuštěno, výsledek v plánovači',
                    'uruchomiono, wynik w planiście', 'iniciado, resultado no planeador',
                    'avviato, risultato nel pianificatore', 'запущено, результат в планировщике',
                    'запущено, результат у планувальнику', 'iniciado, resultado en el planificador'),
    'pe_now_refused': ('nicht gesendet (keine Verbindung oder Rechte)', 'not sent (no connection or rights)',
                       'niet verzonden (geen verbinding of rechten)', 'non envoyé (pas de connexion ou de droits)',
                       'neodesláno (žádné spojení nebo práva)', 'nie wysłano (brak połączenia lub praw)',
                       'não enviado (sem ligação ou direitos)', 'non inviato (nessuna connessione o diritti)',
                       'не отправлено (нет связи или прав)', 'не надіслано (немає зʼєднання або прав)',
                       'no enviado (sin conexión o derechos)'),
    'pe_saved': ('gespeichert', 'saved', 'opgeslagen', 'enregistré', 'uloženo', 'zapisano', 'guardado', 'salvato',
                 'сохранено', 'збережено', 'guardado'),
    'pe_save_failed': ('nicht gespeichert', 'not saved', 'niet opgeslagen', 'non enregistré', 'neuloženo',
                       'nie zapisano', 'não guardado', 'non salvato', 'не сохранено', 'не збережено', 'no guardado'),
    # GCV-45 siblings (BBS / APRS settings): a save the core refused or that was not sent - said in a dialog, no praise
    'cfg_save_not_saved': (
        '{win}: NICHT gespeichert - {why}',
        '{win}: NOT saved - {why}',
        '{win}: NIET opgeslagen - {why}',
        '{win} : PAS enregistré - {why}',
        '{win}: NEULOŽENO - {why}',
        '{win}: NIE zapisano - {why}',
        '{win}: NÃO guardado - {why}',
        '{win}: NON salvato - {why}',
        '{win}: НЕ сохранено - {why}',
        '{win}: НЕ збережено - {why}',
        '{win}: NO guardado - {why}'),
    'pe_unsaved': ('geändert, noch nicht gespeichert', 'changed, not saved yet', 'gewijzigd, nog niet opgeslagen',
                   'modifié, pas encore enregistré', 'změněno, zatím neuloženo', 'zmieniono, jeszcze nie zapisano',
                   'alterado, ainda não guardado', 'modificato, non ancora salvato', 'изменено, ещё не сохранено',
                   'змінено, ще не збережено', 'cambiado, aún no guardado'),
    'pe_full': ('höchstens 20 Aufgaben', 'at most 20 tasks', 'hoogstens 20 taken', '20 tâches au plus',
                'nejvýše 20 úloh', 'najwyżej 20 zadań', 'no máximo 20 tarefas', 'al massimo 20 attività',
                'не более 20 задач', 'не більше 20 завдань', 'como máximo 20 tareas'),
    'pe_err_name': ('Name: 1–{} Zeichen A–Z, 0–9, _ oder -', 'name: 1–{} characters A–Z, 0–9, _ or -',
                    'naam: 1–{} tekens A–Z, 0–9, _ of -', 'nom : 1–{} caractères A–Z, 0–9, _ ou -',
                    'název: 1–{} znaků A–Z, 0–9, _ nebo -', 'nazwa: 1–{} znaków A–Z, 0–9, _ lub -',
                    'nome: 1–{} caracteres A–Z, 0–9, _ ou -', 'nome: 1–{} caratteri A–Z, 0–9, _ o -',
                    'имя: 1–{} символов A–Z, 0–9, _ или -', 'назва: 1–{} символів A–Z, 0–9, _ або -',
                    'nombre: 1–{} caracteres A–Z, 0–9, _ o -'),
    'pe_err_twice': ('Name {} doppelt', 'name {} twice', 'naam {} dubbel', 'nom {} en double', 'název {} dvakrát',
                     'nazwa {} dwa razy', 'nome {} repetido', 'nome {} doppio', 'имя {} дважды', 'назва {} двічі',
                     'nombre {} repetido'),
    'pe_err_keep': ('Behalten: {}–{}', 'keep: {}–{}', 'bewaren: {}–{}', 'garder : {}–{}', 'ponechat: {}–{}',
                    'zachowaj: {}–{}', 'manter: {}–{}', 'tieni: {}–{}', 'хранить: {}–{}', 'зберігати: {}–{}',
                    'conservar: {}–{}'),
    'pe_err_port': ('Port: {}–{}', 'port: {}–{}', 'poort: {}–{}', 'port : {}–{}', 'port: {}–{}', 'port: {}–{}',
                    'porta: {}–{}', 'porta: {}–{}', 'порт: {}–{}', 'порт: {}–{}', 'puerto: {}–{}'),
}

# user find R83 (routing window, net overview): 'only routes over measured links' seemed to do nothing - the count
# line says what it hid, or that every route is measured (a line of its own; the leading ' · ' is dropped there)
_FULL_R83_MEASURED = {
    'rt_net_measured_hidden': (
        ' · ungemessen ausgeblendet: {dests} Ziele, {routes} Routen',
        ' · hidden as unmeasured: {dests} destinations, {routes} routes',
        ' · ongemeten verborgen: {dests} bestemmingen, {routes} routes',
        ' · masqués (non mesurés) : {dests} destinations, {routes} routes',
        ' · skryto jako neměřené: {dests} cílů, {routes} tras',
        ' · ukryte jako niemierzone: {dests} celów, {routes} tras',
        ' · ocultos por não medidos: {dests} destinos, {routes} rotas',
        ' · nascosti perché non misurati: {dests} destinazioni, {routes} rotte',
        ' · скрыто как неизмеренные: {dests} назначений, {routes} маршрутов',
        ' · приховано як невиміряні: {dests} призначень, {routes} маршрутів',
        ' · ocultos por no medidos: {dests} destinos, {routes} rutas'),
    'rt_net_measured_all': (
        ' · alle Routen über gemessene Links',
        ' · all routes over measured links',
        ' · alle routes over gemeten links',
        ' · toutes les routes passent par des links mesurés',
        ' · všechny trasy přes měřené linky',
        ' · wszystkie trasy przez mierzone linki',
        ' · todas as rotas por links medidos',
        ' · tutte le rotte su link misurati',
        ' · все маршруты через измеренные линки',
        ' · усі маршрути через виміряні лінки',
        ' · todas las rutas por links medidos'),
}

# user find R83 (remote GUI, routing window > check): the core's stored values did not come - the settings are
# greyed instead of showing (and writing) the factory values; an apply without a change writes nothing
_FULL_R83_CHECK_REMOTE = {
    'rt_check_cfg_unknown': (
        'Werte des Kerns nicht angekommen (Antwort zu groß) – Einstellungen gesperrt',
        "the core's values did not arrive (answer too big) – settings locked",
        'waarden van de kern niet aangekomen (antwoord te groot) – instellingen vergrendeld',
        'valeurs du noyau non reçues (réponse trop grande) – réglages verrouillés',
        'hodnoty jádra nedorazily (odpověď příliš velká) – nastavení zamčeno',
        'wartości rdzenia nie dotarły (odpowiedź za duża) – ustawienia zablokowane',
        'valores do núcleo não chegaram (resposta grande demais) – definições bloqueadas',
        'valori del core non arrivati (risposta troppo grande) – impostazioni bloccate',
        'значения ядра не пришли (ответ слишком большой) – настройки заблокированы',
        'значення ядра не надійшли (відповідь завелика) – налаштування заблоковано',
        'los valores del núcleo no llegaron (respuesta demasiado grande) – ajustes bloqueados'),
    'rt_parts_cut': (
        'Fernverbindung: Teile zu groß, nicht übertragen: {parts}',
        'remote connection: parts too big, not sent: {parts}',
        'verbinding op afstand: delen te groot, niet verzonden: {parts}',
        'connexion distante : parties trop grandes, non transmises : {parts}',
        'vzdálené spojení: části příliš velké, nepřeneseny: {parts}',
        'połączenie zdalne: części za duże, nie przesłane: {parts}',
        'ligação remota: partes grandes demais, não enviadas: {parts}',
        'connessione remota: parti troppo grandi, non trasmesse: {parts}',
        'удалённое соединение: части слишком большие, не переданы: {parts}',
        'віддалене з’єднання: частини завеликі, не передано: {parts}',
        'conexión remota: partes demasiado grandes, no enviadas: {parts}'),
    'rt_check_ways_of': (
        '{shown} von {total}', '{shown} of {total}', '{shown} van {total}', '{shown} sur {total}',
        '{shown} z {total}', '{shown} z {total}', '{shown} de {total}', '{shown} di {total}', '{shown} из {total}',
        '{shown} з {total}', '{shown} de {total}'),
    'rt_lists_cut': (
        'Fernverbindung: lange Listen gekürzt: {parts}', 'remote connection: long lists shortened: {parts}',
        'verbinding op afstand: lange lijsten ingekort: {parts}',
        'connexion distante : longues listes raccourcies : {parts}',
        'vzdálené spojení: dlouhé seznamy zkráceny: {parts}', 'połączenie zdalne: długie listy skrócone: {parts}',
        'ligação remota: listas longas encurtadas: {parts}', 'connessione remota: liste lunghe accorciate: {parts}',
        'удалённое соединение: длинные списки сокращены: {parts}',
        'віддалене з’єднання: довгі списки скорочено: {parts}', 'conexión remota: listas largas acortadas: {parts}'),
    'rt_cfg_masked': (
        'Vom Kern verdeckt, gesperrt: {parts}', 'hidden by the core, locked: {parts}',
        'door de kern verborgen, vergrendeld: {parts}', 'masqué par le noyau, verrouillé : {parts}',
        'skryto jádrem, zamčeno: {parts}', 'ukryte przez rdzeń, zablokowane: {parts}',
        'oculto pelo núcleo, bloqueado: {parts}', 'nascosto dal core, bloccato: {parts}',
        'скрыто ядром, заблокировано: {parts}', 'приховано ядром, заблоковано: {parts}',
        'oculto por el núcleo, bloqueado: {parts}'),
    'rt_check_nothing_changed': (
        'Nichts geändert – nichts gespeichert', 'nothing changed – nothing saved',
        'niets gewijzigd – niets opgeslagen', 'rien de modifié – rien enregistré', 'nic nezměněno – nic neuloženo',
        'nic nie zmieniono – nic nie zapisano', 'nada alterado – nada guardado', 'nulla modificato – nulla salvato',
        'ничего не изменено – ничего не сохранено', 'нічого не змінено – нічого не збережено',
        'nada cambiado – nada guardado'),
    # KOORDINATION>GUI-323 (GCV-12/9): a settings page built before the core's values of its areas came
    'cfg_page_unread_note': (
        'Diese Seite zeigt Vorgaben: der Stand des Kerns ({areas}) war beim Öffnen noch nicht geladen. Sie wird nicht '
        'gespeichert und baut sich neu auf, sobald er da ist.',
        'This page shows defaults: the core\'s values ({areas}) were not loaded when it opened. It is not saved and '
        'builds again once they came.',
        'Deze pagina toont standaardwaarden: de stand van de kern ({areas}) was bij het openen nog niet geladen. Ze '
        'wordt niet opgeslagen en wordt opnieuw opgebouwd zodra die er is.',
        'Cette page montre les valeurs par défaut : l\'état du noyau ({areas}) n\'était pas chargé à l\'ouverture. '
        'Elle n\'est pas enregistrée et se reconstruit dès qu\'il arrive.',
        'Tato stránka ukazuje výchozí hodnoty: stav jádra ({areas}) nebyl při otevření načten. Neukládá se a '
        'sestaví se znovu, jakmile dorazí.',
        'Ta strona pokazuje wartości domyślne: stan rdzenia ({areas}) nie był wczytany przy otwarciu. Nie jest '
        'zapisywana i odbuduje się, gdy dotrze.',
        'Esta página mostra predefinições: o estado do núcleo ({areas}) não estava carregado ao abrir. Não é '
        'guardada e reconstrói-se assim que chegar.',
        'Questa pagina mostra i valori predefiniti: lo stato del nucleo ({areas}) non era caricato all\'apertura. '
        'Non viene salvata e si ricostruisce appena arriva.',
        'Эта страница показывает значения по умолчанию: состояние ядра ({areas}) при открытии ещё не загружено. '
        'Она не сохраняется и перестроится, как только оно придёт.',
        'Ця сторінка показує типові значення: стан ядра ({areas}) під час відкриття ще не завантажено. Вона не '
        'зберігається й перебудується, щойно він надійде.',
        'Esta página muestra valores por defecto: el estado del núcleo ({areas}) no estaba cargado al abrirla. No '
        'se guarda y se reconstruye en cuanto llegue.'),
    # GCV-20: cfg.get refused for the role (operator / viewer): the page is covered, never factory values shown
    'cfg_page_admin_only': (
        'Nur für admin sichtbar: der Kern gibt diese Werte ({areas}) dieser Rolle nicht. Die Seite ist gesperrt.',
        'Visible to admin only: the core does not give these values ({areas}) to this role. The page is locked.',
        'Alleen zichtbaar voor admin: de kern geeft deze waarden ({areas}) niet aan deze rol. De pagina is '
        'vergrendeld.',
        'Visible pour admin seulement : le noyau ne donne pas ces valeurs ({areas}) à ce rôle. La page est '
        'verrouillée.',
        'Viditelné jen pro admin: jádro tyto hodnoty ({areas}) této roli nedává. Stránka je zamčená.',
        'Widoczne tylko dla admin: rdzeń nie podaje tych wartości ({areas}) tej roli. Strona jest zablokowana.',
        'Visível só para admin: o núcleo não dá estes valores ({areas}) a esta função. A página está bloqueada.',
        'Visibile solo per admin: il nucleo non fornisce questi valori ({areas}) a questo ruolo. La pagina è '
        'bloccata.',
        'Видно только для admin: ядро не выдаёт эти значения ({areas}) этой роли. Страница заблокирована.',
        'Видно лише для admin: ядро не видає ці значення ({areas}) цій ролі. Сторінку заблоковано.',
        'Visible solo para admin: el núcleo no da estos valores ({areas}) a este rol. La página está bloqueada.'),
    # GCV-13: cfg.patch refused - the station holds other values than the window read (expect)
    'cfg_conflict_reload': (
        'Werte wurden inzwischen geändert ({areas}) - nichts gespeichert, die Seite lädt neu.',
        'Values were changed meanwhile ({areas}) - nothing saved, the page loads again.',
        'Waarden zijn intussen gewijzigd ({areas}) - niets opgeslagen, de pagina laadt opnieuw.',
        'Les valeurs ont changé entre-temps ({areas}) - rien enregistré, la page se recharge.',
        'Hodnoty se mezitím změnily ({areas}) - nic neuloženo, stránka se načte znovu.',
        'Wartości zmieniły się w międzyczasie ({areas}) - nic nie zapisano, strona wczytuje się ponownie.',
        'Os valores foram alterados entretanto ({areas}) - nada guardado, a página recarrega.',
        'I valori sono stati cambiati nel frattempo ({areas}) - nulla salvato, la pagina si ricarica.',
        'Значения тем временем изменены ({areas}) - ничего не сохранено, страница загружается заново.',
        'Значення тим часом змінено ({areas}) - нічого не збережено, сторінка завантажується знову.',
        'Los valores se cambiaron entretanto ({areas}) - nada guardado, la página se recarga.'),
    'cfg_win_unread_note': (        # GCV-20: a window built without the core's values (not loaded yet)
        'Dieses Fenster zeigt Vorgaben: der Stand des Kerns ({areas}) war beim Öffnen nicht geladen. Es ist nur '
        'lesbar - bitte schließen und neu öffnen.',
        'This window shows defaults: the core\'s values ({areas}) were not loaded when it opened. It is read only - '
        'please close and open it again.',
        'Dit venster toont standaardwaarden: de stand van de kern ({areas}) was bij het openen niet geladen. Het is '
        'alleen-lezen - sluit en open het opnieuw.',
        'Cette fenêtre affiche des valeurs par défaut : l\'état du noyau ({areas}) n\'était pas chargé à l\'ouverture. '
        'Elle est en lecture seule - fermez-la et rouvrez-la.',
        'Toto okno ukazuje výchozí hodnoty: stav jádra ({areas}) nebyl při otevření načten. Je jen pro čtení - '
        'zavřete ho a otevřete znovu.',
        'To okno pokazuje wartości domyślne: stan rdzenia ({areas}) nie był wczytany przy otwarciu. Jest tylko do '
        'odczytu - zamknij je i otwórz ponownie.',
        'Esta janela mostra predefinições: o estado do núcleo ({areas}) não estava carregado ao abrir. É só de '
        'leitura - feche-a e abra-a de novo.',
        'Questa finestra mostra valori predefiniti: lo stato del nucleo ({areas}) non era caricato all\'apertura. '
        'È di sola lettura - chiuderla e riaprirla.',
        'Это окно показывает значения по умолчанию: состояние ядра ({areas}) не было загружено при открытии. Только '
        'чтение - закройте и откройте снова.',
        'Це вікно показує типові значення: стан ядра ({areas}) не був завантажений під час відкриття. Лише '
        'читання - закрийте й відкрийте знову.',
        'Esta ventana muestra valores por defecto: el estado del núcleo ({areas}) no estaba cargado al abrirla. Es '
        'de solo lectura - ciérrela y ábrala de nuevo.'),
    'cfg_win_values_came': (        # GCV-20: the core's values came after the window was built on its defaults
        'Der Stand des Kerns ({areas}) kam erst nach dem Öffnen. Zum Ändern das Fenster schließen und neu öffnen.',
        'The core\'s values ({areas}) came after this window opened. To change them, close and open it again.',
        'De stand van de kern ({areas}) kwam pas na het openen. Sluit en open het venster opnieuw om te wijzigen.',
        'L\'état du noyau ({areas}) est arrivé après l\'ouverture. Pour modifier, fermez et rouvrez la fenêtre.',
        'Stav jádra ({areas}) přišel až po otevření. Pro změny okno zavřete a otevřete znovu.',
        'Stan rdzenia ({areas}) dotarł dopiero po otwarciu. Aby zmienić, zamknij i otwórz okno ponownie.',
        'O estado do núcleo ({areas}) chegou depois de abrir. Para alterar, feche e abra a janela de novo.',
        'Lo stato del nucleo ({areas}) è arrivato dopo l\'apertura. Per modificare, chiudere e riaprire la finestra.',
        'Состояние ядра ({areas}) пришло после открытия. Чтобы изменить, закройте и откройте окно снова.',
        'Стан ядра ({areas}) надійшов після відкриття. Щоб змінити, закрийте й відкрийте вікно знову.',
        'El estado del núcleo ({areas}) llegó después de abrir. Para cambiarlo, cierre y abra la ventana de nuevo.'),
    'cfg_win_part_refused': (       # GCV-20: a window (not a settings window) with values refused for the role
        'Teile dieses Fensters zeigen Vorgaben: der Kern gibt diese Werte ({areas}) dieser Rolle nicht. Die '
        'Einstellungen darin sind gesperrt.',
        'Parts of this window show defaults: the core does not give these values ({areas}) to this role. Its '
        'settings are locked.',
        'Delen van dit venster tonen standaardwaarden: de kern geeft deze waarden ({areas}) niet aan deze rol. De '
        'instellingen erin zijn vergrendeld.',
        'Des parties de cette fenêtre affichent des valeurs par défaut : le noyau ne donne pas ces valeurs ({areas}) à '
        'ce rôle. Ses réglages sont verrouillés.',
        'Části tohoto okna ukazují výchozí hodnoty: jádro tyto hodnoty ({areas}) této roli nedává. Jeho nastavení '
        'jsou zamčena.',
        'Części tego okna pokazują wartości domyślne: rdzeń nie podaje tych wartości ({areas}) tej roli. Jego '
        'ustawienia są zablokowane.',
        'Partes desta janela mostram predefinições: o núcleo não dá estes valores ({areas}) a esta função. As suas '
        'definições estão bloqueadas.',
        'Parti di questa finestra mostrano valori predefiniti: il nucleo non dà questi valori ({areas}) a questo '
        'ruolo. Le sue impostazioni sono bloccate.',
        'Части этого окна показывают значения по умолчанию: ядро не даёт эти значения ({areas}) этой роли. Его '
        'настройки заблокированы.',
        'Частини цього вікна показують типові значення: ядро не дає ці значення ({areas}) цій ролі. Його '
        'налаштування заблоковані.',
        'Partes de esta ventana muestran valores por defecto: el núcleo no da estos valores ({areas}) a este rol. Sus '
        'ajustes están bloqueados.'),
    'cfg_win_part_unread': (        # GCV-20: a window (not a settings window) built before the core's values came
        'Teile dieses Fensters zeigen Vorgaben: der Stand des Kerns ({areas}) war beim Öffnen nicht geladen. Die '
        'Einstellungen darin sind gesperrt - bitte schließen und neu öffnen.',
        'Parts of this window show defaults: the core\'s values ({areas}) were not loaded when it opened. Its '
        'settings are locked - please close and open it again.',
        'Delen van dit venster tonen standaardwaarden: de stand van de kern ({areas}) was bij het openen niet geladen. '
        'De instellingen erin zijn vergrendeld - sluit en open het opnieuw.',
        'Des parties de cette fenêtre affichent des valeurs par défaut : l\'état du noyau ({areas}) n\'était pas '
        'chargé à l\'ouverture. Ses réglages sont verrouillés - fermez-la et rouvrez-la.',
        'Části tohoto okna ukazují výchozí hodnoty: stav jádra ({areas}) nebyl při otevření načten. Jeho nastavení '
        'jsou zamčena - zavřete ho a otevřete znovu.',
        'Części tego okna pokazują wartości domyślne: stan rdzenia ({areas}) nie był wczytany przy otwarciu. Jego '
        'ustawienia są zablokowane - zamknij je i otwórz ponownie.',
        'Partes desta janela mostram predefinições: o estado do núcleo ({areas}) não estava carregado ao abrir. As '
        'suas definições estão bloqueadas - feche-a e abra-a de novo.',
        'Parti di questa finestra mostrano valori predefiniti: lo stato del nucleo ({areas}) non era caricato '
        'all\'apertura. Le sue impostazioni sono bloccate - chiuderla e riaprirla.',
        'Части этого окна показывают значения по умолчанию: состояние ядра ({areas}) не было загружено при '
        'открытии. Его настройки заблокированы - закройте и откройте снова.',
        'Частини цього вікна показують типові значення: стан ядра ({areas}) не був завантажений під час відкриття. '
        'Його налаштування заблоковані - закрийте й відкрийте знову.',
        'Partes de esta ventana muestran valores por defecto: el estado del núcleo ({areas}) no estaba cargado al '
        'abrirla. Sus ajustes están bloqueados - ciérrela y ábrala de nuevo.'),
    # GCV-30/31 (DEV-GUI-2): a remote window / tab whose data the login's role may not read (queries local for it)
    'remote_role_refused': (
        'Für diese Rolle fern nicht freigegeben: {what}.', 'Not released remotely for this role: {what}.',
        'Op afstand niet vrijgegeven voor deze rol: {what}.', 'Non autorisé à distance pour ce rôle : {what}.',
        'Pro tuto roli na dálku neuvolněno: {what}.', 'Zdalnie niedostępne dla tej roli: {what}.',
        'Não liberado remotamente para esta função: {what}.', 'Non abilitato da remoto per questo ruolo: {what}.',
        'Удалённо не разрешено для этой роли: {what}.', 'Віддалено не дозволено для цієї ролі: {what}.',
        'No habilitado en remoto para este rol: {what}.'),
    'cfg_core_changed_note': (      # GCV-28: the core's config of the shown page changed while it holds input
        'Im Kern geändert ({areas}) – neu laden? Die Eingabe geht dabei verloren.',
        'Changed in the core ({areas}) – reload? Your input will be lost.',
        'Gewijzigd in de kern ({areas}) – opnieuw laden? De invoer gaat verloren.',
        'Modifié dans le noyau ({areas}) – recharger ? La saisie sera perdue.',
        'Změněno v jádře ({areas}) – načíst znovu? Zadání se ztratí.',
        'Zmieniono w rdzeniu ({areas}) – wczytać ponownie? Wprowadzone dane przepadną.',
        'Alterado no núcleo ({areas}) – recarregar? A entrada será perdida.',
        'Modificato nel nucleo ({areas}) – ricaricare? L\'input andrà perso.',
        'Изменено в ядре ({areas}) – загрузить заново? Ввод будет потерян.',
        'Змінено в ядрі ({areas}) – завантажити знову? Введене буде втрачено.',
        'Cambiado en el núcleo ({areas}) – ¿recargar? Se perderá lo introducido.'),
    'cfg_core_reload': (
        'Neu laden', 'Reload', 'Opnieuw laden', 'Recharger', 'Načíst znovu', 'Wczytaj ponownie', 'Recarregar',
        'Ricarica', 'Загрузить заново', 'Завантажити знову', 'Recargar'),
    'pset_state_unknown': (         # GCV-11: no answer from the core (remote GUI under load), asked again
        'Zustand unbekannt – keine Antwort vom Kern, wird erneut gefragt …',
        'State unknown – no answer from the core, asking again …',
        'Toestand onbekend – geen antwoord van de kern, opnieuw gevraagd …',
        'État inconnu – pas de réponse du noyau, nouvelle demande …',
        'Stav neznámý – jádro neodpovídá, ptám se znovu …',
        'Stan nieznany – brak odpowiedzi rdzenia, ponowne pytanie …',
        'Estado desconhecido – sem resposta do núcleo, a perguntar de novo …',
        'Stato sconosciuto – nessuna risposta dal nucleo, nuova richiesta …',
        'Состояние неизвестно – ядро не отвечает, повторный запрос …',
        'Стан невідомий – ядро не відповідає, повторний запит …',
        'Estado desconocido – sin respuesta del núcleo, se pregunta de nuevo …'),
    'cfg_page_unread_short': (
        '⚠ Vorgaben: Stand des Kerns fehlt - wird nicht gespeichert',
        '⚠ Defaults: the core\'s values are missing - not saved',
        '⚠ Standaard: stand van de kern ontbreekt - niet opgeslagen',
        '⚠ Défauts : état du noyau absent - non enregistré',
        '⚠ Výchozí: stav jádra chybí - neukládá se',
        '⚠ Domyślne: brak stanu rdzenia - nie zapisywane',
        '⚠ Predefinições: falta o estado do núcleo - não guardado',
        '⚠ Predefiniti: manca lo stato del nucleo - non salvato',
        '⚠ По умолчанию: нет состояния ядра - не сохраняется',
        '⚠ Типові: немає стану ядра - не зберігається',
        '⚠ Por defecto: falta el estado del núcleo - no se guarda'),
    'cfg_page_unread_skipped': (
        'Einstellungen: {pages} nicht gespeichert - Stand des Kerns beim Öffnen nicht geladen',
        'Settings: {pages} not saved - the core\'s values were not loaded when the page opened',
        'Instellingen: {pages} niet opgeslagen - stand van de kern bij openen niet geladen',
        'Paramètres : {pages} non enregistré(s) - état du noyau non chargé à l\'ouverture',
        'Nastavení: {pages} neuloženo - stav jádra při otevření nenačten',
        'Ustawienia: {pages} nie zapisano - stan rdzenia przy otwarciu nie wczytany',
        'Definições: {pages} não guardado - estado do núcleo não carregado ao abrir',
        'Impostazioni: {pages} non salvato - stato del nucleo non caricato all\'apertura',
        'Настройки: {pages} не сохранено - состояние ядра при открытии не загружено',
        'Налаштування: {pages} не збережено - стан ядра під час відкриття не завантажено',
        'Ajustes: {pages} no guardado - estado del núcleo no cargado al abrir'),
    # GCV-45: the dialog of a save with input on such a page - nothing of it was saved, no praise
    'cfg_page_unread_lost': (
        'Deine Eingaben auf {pages} wurden NICHT gespeichert: Der Stand des Kerns war beim Öffnen nicht geladen. '
        'Fenster schließen und neu öffnen, dann erneut eingeben.',
        'Your input on {pages} was NOT saved: the core\'s values were not loaded when the page opened. '
        'Close and reopen the window, then enter it again.',
        'Je invoer op {pages} is NIET opgeslagen: de stand van de kern was bij het openen niet geladen. '
        'Sluit het venster, open het opnieuw en voer het nogmaals in.',
        'Votre saisie sur {pages} n\'a PAS été enregistrée : l\'état du noyau n\'était pas chargé à l\'ouverture. '
        'Fermez et rouvrez la fenêtre, puis saisissez à nouveau.',
        'Vaše zadání na {pages} NEBYLO uloženo: stav jádra nebyl při otevření načten. '
        'Zavřete a znovu otevřete okno a zadejte znovu.',
        'Dane na {pages} NIE zostały zapisane: stan rdzenia nie był wczytany przy otwarciu. '
        'Zamknij i otwórz okno ponownie, potem wprowadź jeszcze raz.',
        'Os seus dados em {pages} NÃO foram guardados: o estado do núcleo não estava carregado ao abrir. '
        'Feche e reabra a janela e introduza de novo.',
        'I dati su {pages} NON sono stati salvati: lo stato del nucleo non era caricato all\'apertura. '
        'Chiudere e riaprire la finestra, poi inserire di nuovo.',
        'Ваш ввод на {pages} НЕ сохранён: состояние ядра при открытии не было загружено. '
        'Закройте и снова откройте окно, затем введите ещё раз.',
        'Ваше введення на {pages} НЕ збережено: стан ядра під час відкриття не було завантажено. '
        'Закрийте й знову відкрийте вікно, потім введіть ще раз.',
        'Sus datos en {pages} NO se guardaron: el estado del núcleo no estaba cargado al abrir. '
        'Cierre y vuelva a abrir la ventana, luego introdúzcalos de nuevo.'),
}


# A12 / PRIO 169 (part a): the remote GUI fetches the histories of ended connections at login (ui_streams_tk)
_FULL_A12_HISTORY = {
    'qso_hist_sep': ('— Verlauf bis {} ({}) —', '— history until {} ({}) —', '— verloop tot {} ({}) —',
                     '— historique jusqu’à {} ({}) —', '— průběh do {} ({}) —', '— przebieg do {} ({}) —',
                     '— histórico até {} ({}) —', '— cronologia fino a {} ({}) —', '— история до {} ({}) —',
                     '— історія до {} ({}) —', '— historial hasta {} ({}) —'),
    'qso_hist_dropped': ('… {} ältere Einträge nicht mehr vorhanden', '… {} older entries no longer there',
                         '… {} oudere regels niet meer aanwezig', '… {} entrées plus anciennes ne sont plus là',
                         '… {} starších záznamů již není k dispozici', '… {} starszych wpisów już nie ma',
                         '… {} entradas mais antigas já não existem', '… {} voci più vecchie non ci sono più',
                         '… {} более старых записей больше нет', '… {} старіших записів більше немає',
                         '… {} entradas más antiguas ya no están'),
    'qso_hist_load': ('Verlauf {}/{}', 'History {}/{}', 'Verloop {}/{}', 'Historique {}/{}', 'Průběh {}/{}',
                      'Przebieg {}/{}', 'Histórico {}/{}', 'Cronologia {}/{}', 'История {}/{}', 'Історія {}/{}',
                      'Historial {}/{}'),
    'qso_hist_load_tip': (
        'Die Fern-GUI holt die Verläufe beendeter Verbindungen: {} von {} Kanälen geladen.',
        'The remote GUI fetches the histories of ended connections: {} of {} channels loaded.',
        'De remote-GUI haalt de verlopen van beëindigde verbindingen op: {} van {} kanalen geladen.',
        'L’interface distante récupère l’historique des connexions terminées : {} canaux sur {} chargés.',
        'Vzdálené GUI načítá průběhy ukončených spojení: načteno {} z {} kanálů.',
        'Zdalne GUI pobiera przebiegi zakończonych połączeń: wczytano {} z {} kanałów.',
        'A GUI remota busca o histórico de ligações terminadas: {} de {} canais carregados.',
        'La GUI remota recupera la cronologia delle connessioni terminate: {} di {} canali caricati.',
        'Удалённый GUI загружает историю завершённых соединений: загружено {} из {} каналов.',
        'Віддалений GUI завантажує історію завершених з’єднань: завантажено {} з {} каналів.',
        'La GUI remota obtiene el historial de conexiones terminadas: {} de {} canales cargados.'),
    # part b: the pre-write text is shared through the core - a hint line when another GUI changed it
    'pre_hint': ('Vorschreibtext an anderer GUI geändert ({})', 'Pre-write text changed in another GUI ({})',
                 'Voorschrijftekst in andere GUI gewijzigd ({})', 'Texte préparé modifié dans une autre GUI ({})',
                 'Předepsaný text změněn v jiném GUI ({})', 'Tekst wstępny zmieniony w innym GUI ({})',
                 'Texto preparado alterado noutra GUI ({})', 'Testo preparato cambiato in un’altra GUI ({})',
                 'Текст ввода изменён в другом GUI ({})', 'Текст введення змінено в іншому GUI ({})',
                 'Texto preparado cambiado en otra GUI ({})'),
    'pre_take': ('Übernehmen', 'Take over', 'Overnemen', 'Reprendre', 'Převzít', 'Przejmij', 'Adotar', 'Adotta',
                 'Принять', 'Прийняти', 'Adoptar'),
    'pre_take_tip': (
        'Den Text der anderen GUI hierher holen. Ohne Klick gilt dein Text, sobald du weiterschreibst.',
        'Fetch the other GUI’s text here. Without a click your text counts as soon as you go on typing.',
        'De tekst van de andere GUI hierheen halen. Zonder klik telt jouw tekst zodra je verder typt.',
        'Récupérer ici le texte de l’autre GUI. Sans clic, votre texte compte dès que vous continuez à écrire.',
        'Načíst sem text z druhého GUI. Bez kliknutí platí váš text, jakmile budete psát dál.',
        'Pobierz tu tekst z drugiego GUI. Bez kliknięcia liczy się twój tekst, gdy tylko piszesz dalej.',
        'Trazer para aqui o texto da outra GUI. Sem clique vale o seu texto assim que continuar a escrever.',
        'Porta qui il testo dell’altra GUI. Senza clic vale il tuo testo appena continui a scrivere.',
        'Взять сюда текст другого GUI. Без нажатия действует ваш текст, как только вы продолжите ввод.',
        'Взяти сюди текст іншого GUI. Без натискання діє ваш текст, щойно ви продовжите введення.',
        'Traer aquí el texto de la otra GUI. Sin clic vale tu texto en cuanto sigas escribiendo.'),
    'pre_too_long': (
        'Vorschreibtext zu lang zum Teilen ({} von höchstens {} Zeichen): nur hier sichtbar, andere GUIs sehen ihn '
        'nicht. Kürzen, dann wird er wieder geteilt.',
        'Pre-write text too long to share ({} of at most {} characters): seen only here, other GUIs do not see it. '
        'Shorten it and it is shared again.',
        'Voorschrijftekst te lang om te delen ({} van hoogstens {} tekens): alleen hier zichtbaar, andere GUI’s zien '
        'hem niet. Inkorten, dan wordt hij weer gedeeld.',
        'Texte préparé trop long pour être partagé ({} sur {} caractères au plus) : visible ici seulement, les '
        'autres GUI ne le voient pas. Raccourcissez-le pour le partager à nouveau.',
        'Předepsaný text je na sdílení příliš dlouhý ({} z nejvýše {} znaků): viditelný jen zde, jiná GUI ho nevidí. '
        'Zkraťte ho a bude opět sdílen.',
        'Tekst wstępny za długi do udostępnienia ({} z najwyżej {} znaków): widoczny tylko tutaj, inne GUI go nie '
        'widzą. Skróć go, a znów będzie udostępniany.',
        'Texto preparado demasiado longo para partilhar ({} de no máximo {} caracteres): só visível aqui, as outras '
        'GUI não o veem. Encurte-o e volta a ser partilhado.',
        'Testo preparato troppo lungo da condividere ({} su al massimo {} caratteri): visibile solo qui, le altre GUI '
        'non lo vedono. Accorcialo e torna a essere condiviso.',
        'Текст ввода слишком длинный для общего доступа ({} из не более {} символов): виден только здесь, другие GUI '
        'его не видят. Сократите его, и он снова станет общим.',
        'Текст введення задовгий для спільного доступу ({} з не більше {} символів): видно лише тут, інші GUI його '
        'не бачать. Скоротіть його, і він знову стане спільним.',
        'Texto preparado demasiado largo para compartir ({} de como máximo {} caracteres): solo visible aquí, las '
        'otras GUI no lo ven. Acórtalo y vuelve a compartirse.'),
    'pre_bad_char': (
        'Vorschreibtext enthält Steuerzeichen und wird nicht geteilt: nur hier sichtbar. Ohne sie wird er wieder '
        'geteilt.',
        'Pre-write text contains control characters and is not shared: seen only here. Without them it is shared '
        'again.',
        'Voorschrijftekst bevat stuurtekens en wordt niet gedeeld: alleen hier zichtbaar. Zonder wordt hij weer '
        'gedeeld.',
        'Le texte préparé contient des caractères de contrôle et n’est pas partagé : visible ici seulement. Sans eux, '
        'il est à nouveau partagé.',
        'Předepsaný text obsahuje řídicí znaky a nesdílí se: viditelný jen zde. Bez nich bude opět sdílen.',
        'Tekst wstępny zawiera znaki sterujące i nie jest udostępniany: widoczny tylko tutaj. Bez nich znów będzie '
        'udostępniany.',
        'O texto preparado contém caracteres de controlo e não é partilhado: só visível aqui. Sem eles volta a ser '
        'partilhado.',
        'Il testo preparato contiene caratteri di controllo e non viene condiviso: visibile solo qui. Senza di essi '
        'torna a essere condiviso.',
        'Текст ввода содержит управляющие символы и не передаётся: виден только здесь. Без них он снова станет '
        'общим.',
        'Текст введення містить керівні символи й не передається: видно лише тут. Без них він знову стане '
        'спільним.',
        'El texto preparado contiene caracteres de control y no se comparte: solo visible aquí. Sin ellos vuelve a '
        'compartirse.'),
    'pre_by_local': ('lokal', 'local', 'lokaal', 'locale', 'místní', 'lokalne', 'local', 'locale', 'локальный',
                     'локальний', 'local'),
}


# GCV-6/7 (R83): a settings page with values the station sent masked ('***') stays locked
_FULL_R83_MASKED = {
    'sett_masked_locked': (
        'Die Station hat {fields} nicht gesendet - diese Seite bleibt gesperrt und speichert nichts.',
        'The station did not send {fields} - this page stays locked and saves nothing.',
        'Het station heeft {fields} niet verstuurd - deze pagina blijft vergrendeld en slaat niets op.',
        "La station n'a pas envoyé {fields} - cette page reste verrouillée et n'enregistre rien.",
        'Stanice neposlala {fields} - tato stránka zůstává zamčená a nic neukládá.',
        'Stacja nie wysłała {fields} - ta strona pozostaje zablokowana i niczego nie zapisuje.',
        'A estação não enviou {fields} - esta página fica bloqueada e não guarda nada.',
        'La stazione non ha inviato {fields} - questa pagina resta bloccata e non salva nulla.',
        'Станция не прислала {fields} - эта страница заблокирована и ничего не сохраняет.',
        'Станція не надіслала {fields} - ця сторінка заблокована й нічого не зберігає.',
        'La estación no envió {fields} - esta página queda bloqueada y no guarda nada.'),
}

# GCV-55: the charset of a station was found from its text - a short note in the lower status bar ({} call, {} charset)
_FULL_GCV55_CHARSET = {
    'gui_charset_auto': ('Zeichensatz {} → {} (automatisch)', 'Charset {} → {} (automatic)',
                         'Tekenset {} → {} (automatisch)', 'Jeu de caractères {} → {} (auto)',
                         'Znaková sada {} → {} (automaticky)', 'Zestaw znaków {} → {} (automatycznie)',
                         'Codificação {} → {} (automático)', 'Set di caratteri {} → {} (automatico)',
                         'Кодировка {} → {} (авто)', 'Кодування {} → {} (авто)',
                         'Codificación {} → {} (automático)'),
}

STR_TABLE_GUI_R83 = {}
for _part in (_FULL_P184_WRAP, _FULL_P184_DATE, _FULL_P184_CMDLOG, _FULL_P184_VARIANT, _FULL_P184_PLOT_WIN,
              _FULL_R83_MEASURED, _FULL_R83_CHECK_REMOTE, _FULL_A12_HISTORY, _FULL_R83_MASKED, _FULL_GCV55_CHARSET):
    STR_TABLE_GUI_R83.update(_part)
