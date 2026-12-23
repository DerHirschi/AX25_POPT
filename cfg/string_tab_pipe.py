"""
Texts of the pipe fields added in the gap audit U7 (DEV-GUI-2, KOORDINATION>GUI-2-30) and of the map tile cache
field in the general settings (U7-7). Complete rows: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
"""

STR_TABLE_PIPE = {
    # ---------------------------------------------------------------- sub tabs of a pipe (no scroll frame)
    'pipe_sub_ax25': ('AX.25', 'AX.25', 'AX.25', 'AX.25', 'AX.25', 'AX.25', 'AX.25', 'AX.25', 'AX.25', 'AX.25',
                      'AX.25'),
    'pipe_sub_backend': ('Gegenstelle', 'Backend', 'Tegenpartij', 'Programme relié', 'Protistrana', 'Druga strona',
                         'Destino local', 'Controparte', 'Подключение', 'Підключення', 'Destino local'),
    'pipe_sub_flow': ('Zeilen & Puffer', 'Lines & buffers', 'Regels & buffers', 'Lignes & tampons',
                      'Řádky a vyrovnávání', 'Wiersze i bufory', 'Linhas e buffers', 'Righe e buffer',
                      'Строки и буферы', 'Рядки та буфери', 'Líneas y búferes'),
    # ---------------------------------------------------------------- U7-3 line ends, buffer, receive limit
    'pipe_line_mode': ('Zeilenende', 'Line ends', 'Regeleinde', 'Fins de ligne', 'Konce řádků', 'Końce wierszy',
                       'Fim de linha', 'Fine riga', 'Концы строк', 'Кінці рядків', 'Fin de línea'),
    'pipe_line_raw': ('unverändert (Bytes)', 'unchanged (bytes)', 'ongewijzigd (bytes)', 'inchangées (octets)',
                      'beze změny (bajty)', 'bez zmian (bajty)', 'sem alteração (bytes)', 'invariati (byte)',
                      'без изменений (байты)', 'без змін (байти)', 'sin cambios (bytes)'),
    'pipe_line_text': ('Text (Zeilenende anpassen)', 'text (adapt line ends)', 'tekst (regeleinde aanpassen)',
                       'texte (adapter les fins de ligne)', 'text (upravit konce řádků)',
                       'tekst (dopasuj końce wierszy)', 'texto (ajustar fim de linha)',
                       'testo (adatta fine riga)', 'текст (менять концы строк)', 'текст (змінювати кінці рядків)',
                       'texto (ajustar fin de línea)'),
    'pipe_line_hint': (
        'Text: Zeilenende \\r auf Funk (auch \\r\\n) wird \\n an der Gegenstelle und umgekehrt. '
        'Unverändert: die Bytes gehen so durch.',
        'Text: line end \\r on air (also \\r\\n) becomes \\n at the backend and back. Unchanged: the bytes pass '
        'as they are.',
        'Tekst: regeleinde \\r op de radio (ook \\r\\n) wordt \\n bij de tegenpartij en omgekeerd. '
        'Ongewijzigd: de bytes gaan zo door.',
        'Texte : la fin de ligne \\r sur l’air (aussi \\r\\n) devient \\n côté programme et inversement. '
        'Inchangées : les octets passent tels quels.',
        'Text: konec řádku \\r na rádiu (i \\r\\n) se na protistraně změní na \\n a naopak. '
        'Beze změny: bajty projdou tak, jak jsou.',
        'Tekst: koniec wiersza \\r w eterze (także \\r\\n) staje się \\n po drugiej stronie i odwrotnie. '
        'Bez zmian: bajty przechodzą bez zmian.',
        'Texto: o fim de linha \\r no rádio (também \\r\\n) passa a \\n no destino local e vice-versa. '
        'Sem alteração: os bytes passam como estão.',
        'Testo: la fine riga \\r in aria (anche \\r\\n) diventa \\n alla controparte e viceversa. '
        'Invariati: i byte passano così come sono.',
        'Текст: конец строки \\r в эфире (и \\r\\n) становится \\n у подключения и наоборот. '
        'Без изменений: байты проходят как есть.',
        'Текст: кінець рядка \\r в ефірі (і \\r\\n) стає \\n у підключенні й навпаки. '
        'Без змін: байти проходять як є.',
        'Texto: el fin de línea \\r en el aire (también \\r\\n) pasa a \\n en el destino local y al revés. '
        'Sin cambios: los bytes pasan tal cual.'),
    'pipe_queue_kib': ('Puffer je Richtung (KiB)', 'Buffer per direction (KiB)', 'Buffer per richting (KiB)',
                       'Tampon par sens (Kio)', 'Vyrovnávací paměť na směr (KiB)', 'Bufor na kierunek (KiB)',
                       'Buffer por sentido (KiB)', 'Buffer per direzione (KiB)', 'Буфер на направление (КиБ)',
                       'Буфер на напрямок (КіБ)', 'Búfer por sentido (KiB)'),
    'pipe_queue_hint': (
        'Ist er voll, hält die Pipe an (verbunden: RNR zur Gegenstation bzw. die Gegenstelle wird nicht mehr '
        'gelesen) oder verwirft und zählt (UI). {}–{} KiB.',
        'When it is full the pipe holds back (connected: RNR to the other station or the backend is no longer '
        'read) or drops and counts (UI). {}–{} KiB.',
        'Is hij vol, dan houdt de pipe in (verbonden: RNR naar het tegenstation of de tegenpartij wordt niet meer '
        'gelezen) of gooit weg en telt (UI). {}–{} KiB.',
        'Plein, le pipe se retient (connecté : RNR vers la station distante ou le programme n’est plus lu) ou '
        'jette et compte (UI). {}–{} Kio.',
        'Je-li plná, pipe se zastaví (spojení: RNR protistanici, případně se protistrana už nečte) nebo zahazuje '
        'a počítá (UI). {}–{} KiB.',
        'Gdy jest pełny, pipe wstrzymuje się (połączenie: RNR do stacji lub druga strona nie jest już czytana) '
        'albo odrzuca i liczy (UI). {}–{} KiB.',
        'Cheio, o pipe para (ligado: RNR à estação remota ou o destino local deixa de ser lido) ou descarta e '
        'conta (UI). {}–{} KiB.',
        'Quando è pieno, la pipe si ferma (connessa: RNR alla stazione remota o la controparte non viene più '
        'letta) oppure scarta e conta (UI). {}–{} KiB.',
        'Когда он полон, pipe ждёт (соединение: RNR корреспонденту или подключение больше не читается) или '
        'отбрасывает и считает (UI). {}–{} КиБ.',
        'Коли він повний, pipe чекає (з’єднання: RNR кореспонденту або підключення більше не читається) або '
        'відкидає й рахує (UI). {}–{} КіБ.',
        'Lleno, el pipe se detiene (conectado: RNR a la estación remota o el destino local deja de leerse) o '
        'descarta y cuenta (UI). {}–{} KiB.'),
    'pipe_rx_max_kib': ('Empfangsdatei höchstens (KiB)', 'Receive file at most (KiB)', 'Ontvangstbestand max. (KiB)',
                        'Fichier de réception max. (Kio)', 'Soubor příjmu nejvýše (KiB)',
                        'Plik odbioru maks. (KiB)', 'Ficheiro de receção máx. (KiB)',
                        'File di ricezione max. (KiB)', 'Файл приёма не более (КиБ)', 'Файл прийому не більше (КіБ)',
                        'Archivo de recepción máx. (KiB)'),
    'pipe_rx_max_hint': (
        'Ist die Datei so groß, nimmt die Pipe nichts mehr an und steht auf Fehler (verbunden: Verbindung wird '
        'getrennt), bis das andere Programm sie geleert hat. {}–{} KiB.',
        'At this size the pipe takes no more and is in error (connected: the link is disconnected) until the other '
        'program has emptied the file. {}–{} KiB.',
        'Bij deze grootte neemt de pipe niets meer aan en staat op fout (verbonden: de verbinding wordt '
        'verbroken) tot het andere programma het bestand heeft geleegd. {}–{} KiB.',
        'À cette taille le pipe n’accepte plus rien et passe en erreur (connecté : la liaison est coupée) '
        'jusqu’à ce que l’autre programme ait vidé le fichier. {}–{} Kio.',
        'Při této velikosti pipe už nic nepřijme a hlásí chybu (spojení: odpojí se), dokud druhý program soubor '
        'nevyprázdní. {}–{} KiB.',
        'Przy tym rozmiarze pipe nic już nie przyjmuje i zgłasza błąd (połączenie: zostaje rozłączone), aż drugi '
        'program opróżni plik. {}–{} KiB.',
        'Com este tamanho o pipe não aceita mais nada e fica em erro (ligado: a ligação é desligada) até o outro '
        'programa esvaziar o ficheiro. {}–{} KiB.',
        'A questa dimensione la pipe non accetta più nulla ed è in errore (connessa: il collegamento viene chiuso) '
        'finché l’altro programma non ha svuotato il file. {}–{} KiB.',
        'При таком размере pipe больше ничего не принимает и стоит на ошибке (соединение: разрывается), пока '
        'другая программа не очистит файл. {}–{} КиБ.',
        'За такого розміру pipe більше нічого не приймає і стоїть на помилці (з’єднання: розривається), доки '
        'інша програма не спорожнить файл. {}–{} КіБ.',
        'Con este tamaño el pipe ya no acepta nada y queda en error (conectado: se corta el enlace) hasta que el '
        'otro programa vacíe el archivo. {}–{} KiB.'),
    # ---------------------------------------------------------------- U7-4 reconnect after a loss
    'pipe_reinit': ('Nach Verlust neu verbinden', 'Reconnect after a loss', 'Na verlies opnieuw verbinden',
                    'Reconnecter après une perte', 'Po ztrátě znovu připojit', 'Po utracie połącz ponownie',
                    'Religar após uma perda', 'Riconnetti dopo una perdita', 'Переподключать после потери',
                    'Перепідключати після втрати', 'Reconectar tras una pérdida'),
    'pipe_reinit_hint': (
        'Pipe auf einer Verbindung, TCP-Client oder seriell: Geht die Gegenstelle verloren, baut PoPT sie neu '
        'auf. Aus: die Funkverbindung wird getrennt. UI-Pipes verbinden sich immer neu.',
        'Pipe on a link, TCP client or serial: when the backend is lost, PoPT builds it again. Off: the radio '
        'link is disconnected. UI pipes always reconnect.',
        'Pipe op een verbinding, TCP-client of serieel: gaat de tegenpartij verloren, dan bouwt PoPT die opnieuw '
        'op. Uit: de radioverbinding wordt verbroken. UI-pipes verbinden altijd opnieuw.',
        'Pipe sur une liaison, client TCP ou série : si le programme relié est perdu, PoPT le rétablit. '
        'Désactivé : la liaison radio est coupée. Les pipes UI se reconnectent toujours.',
        'Pipe na spojení, TCP klient nebo sériový port: při ztrátě protistrany ji PoPT znovu naváže. Vypnuto: '
        'rádiové spojení se odpojí. UI pipe se připojují vždy znovu.',
        'Pipe na połączeniu, klient TCP lub port szeregowy: po utracie drugiej strony PoPT nawiązuje ją ponownie. '
        'Wyłączone: połączenie radiowe zostaje rozłączone. Pipe UI łączą się zawsze ponownie.',
        'Pipe numa ligação, cliente TCP ou série: se o destino local se perder, o PoPT volta a criá-lo. '
        'Desligado: a ligação rádio é desligada. Os pipes UI religam sempre.',
        'Pipe su un collegamento, client TCP o seriale: se la controparte si perde, PoPT la ricrea. Disattivato: '
        'il collegamento radio viene chiuso. Le pipe UI si riconnettono sempre.',
        'Pipe на соединении, TCP-клиент или последовательный порт: при потере подключения PoPT создаёт его '
        'заново. Выкл.: радиосоединение разрывается. UI-pipe переподключаются всегда.',
        'Pipe на з’єднанні, TCP-клієнт або послідовний порт: у разі втрати підключення PoPT створює його знову. '
        'Вимк.: радіоз’єднання розривається. UI-pipe перепідключаються завжди.',
        'Pipe en un enlace, cliente TCP o serie: si se pierde el destino local, PoPT lo vuelve a crear. '
        'Desactivado: se corta el enlace de radio. Los pipes UI se reconectan siempre.'),
    # ---------------------------------------------------------------- U7-5 the folder of the pipe files
    'pipe_folder': ('Ordner: {}', 'Folder: {}', 'Map: {}', 'Dossier : {}', 'Složka: {}', 'Folder: {}',
                    'Pasta: {}', 'Cartella: {}', 'Папка: {}', 'Тека: {}', 'Carpeta: {}'),
    'pipe_folder_none': ('Ordner: erst mit eigenem Rufzeichen', 'Folder: only with an own call',
                         'Map: pas met een eigen roepnaam', 'Dossier : seulement avec un indicatif propre',
                         'Složka: až s vlastní značkou', 'Folder: dopiero z własnym znakiem',
                         'Pasta: só com indicativo próprio', 'Cartella: solo con un nominativo proprio',
                         'Папка: только с собственным позывным', 'Тека: лише з власним позивним',
                         'Carpeta: solo con indicativo propio'),
    'pipe_folder_hint': (
        'Ein Dateiname ohne Ordner liegt in diesem Ordner. Andere Orte unter data/ lehnt PoPT ab; alte Pfade '
        'außerhalb von data/ gehen noch, mit Warnung im Log.',
        'A file name without a folder lies in this folder. PoPT refuses other places under data/; old paths '
        'outside data/ still work, with a warning in the log.',
        'Een bestandsnaam zonder map ligt in deze map. Andere plekken onder data/ weigert PoPT; oude paden buiten '
        'data/ werken nog, met een waarschuwing in het log.',
        'Un nom de fichier sans dossier se trouve dans ce dossier. PoPT refuse les autres endroits sous data/ ; '
        'les anciens chemins hors de data/ fonctionnent encore, avec un avertissement dans le journal.',
        'Název souboru bez složky leží v této složce. Jiná místa pod data/ PoPT odmítne; staré cesty mimo data/ '
        'ještě fungují, s varováním v logu.',
        'Nazwa pliku bez folderu leży w tym folderze. Inne miejsca pod data/ PoPT odrzuca; stare ścieżki poza '
        'data/ jeszcze działają, z ostrzeżeniem w logu.',
        'Um nome de ficheiro sem pasta fica nesta pasta. O PoPT recusa outros sítios em data/; caminhos antigos '
        'fora de data/ ainda funcionam, com aviso no registo.',
        'Un nome di file senza cartella sta in questa cartella. PoPT rifiuta altri posti sotto data/; i vecchi '
        'percorsi fuori da data/ funzionano ancora, con un avviso nel log.',
        'Имя файла без папки лежит в этой папке. Другие места в data/ PoPT отклоняет; старые пути вне data/ '
        'ещё работают, с предупреждением в журнале.',
        'Назва файлу без теки лежить у цій теці. Інші місця в data/ PoPT відхиляє; старі шляхи поза data/ ще '
        'працюють, з попередженням у журналі.',
        'Un nombre de archivo sin carpeta está en esta carpeta. PoPT rechaza otros sitios bajo data/; las rutas '
        'antiguas fuera de data/ aún funcionan, con aviso en el registro.'),
    # ---------------------------------------------------------------- U7-7 map tile cache (general settings)
    'cfg_gen_map_cache': ('Karte', 'Map', 'Kaart', 'Carte', 'Mapa', 'Mapa', 'Mapa', 'Mappa', 'Карта', 'Мапа',
                          'Mapa'),
    'cfg_gen_map_cache_mb': ('Zwischenspeicher (MB)', 'Tile cache (MB)', 'Tegelcache (MB)', 'Cache des tuiles (Mo)',
                             'Mezipaměť dlaždic (MB)', 'Pamięć kafelków (MB)', 'Cache de mosaicos (MB)',
                             'Cache dei riquadri (MB)', 'Кэш плиток (МБ)', 'Кеш плиток (МБ)',
                             'Caché de teselas (MB)'),
    'cfg_gen_map_cache_hint': (
        'Speicherplatz für geladene Kartenkacheln in data/map_tiles, 0 = aus. Gilt ab dem nächsten Start von PoPT.',
        'Disk space for loaded map tiles in data/map_tiles, 0 = off. Takes effect at the next start of PoPT.',
        'Schijfruimte voor geladen kaarttegels in data/map_tiles, 0 = uit. Geldt vanaf de volgende start van PoPT.',
        'Espace disque pour les tuiles de carte chargées dans data/map_tiles, 0 = désactivé. S’applique au '
        'prochain démarrage de PoPT.',
        'Místo na disku pro načtené dlaždice mapy v data/map_tiles, 0 = vypnuto. Platí od dalšího spuštění PoPT.',
        'Miejsce na dysku na pobrane kafelki mapy w data/map_tiles, 0 = wyłączone. Obowiązuje od następnego '
        'uruchomienia PoPT.',
        'Espaço em disco para os mosaicos de mapa carregados em data/map_tiles, 0 = desligado. Aplica-se no '
        'próximo arranque do PoPT.',
        'Spazio su disco per i riquadri di mappa caricati in data/map_tiles, 0 = disattivato. Vale dal prossimo '
        'avvio di PoPT.',
        'Место на диске для загруженных плиток карты в data/map_tiles, 0 = выкл. Действует со следующего запуска '
        'PoPT.',
        'Місце на диску для завантажених плиток мапи в data/map_tiles, 0 = вимк. Діє з наступного запуску PoPT.',
        'Espacio en disco para las teselas de mapa cargadas en data/map_tiles, 0 = desactivado. Se aplica en el '
        'próximo inicio de PoPT.'),
}
