"""
Texts of the pipe fields added in the gap audit U7 (DEV-GUI-2, KOORDINATION>GUI-2-30) and of the AXIP block in the
port settings (R46, KOORDINATION>GUI-2-34, prefix psb_) and the digi link limit per port (R46 S5, t2e_digi_max_links). Complete rows: DE, EN, NL,
FR, CZ, PL, PT, IT, RU, UA, ESP. The map tile cache field of the general settings (U7-7) has its texts in
cfg/string_tab_config.py (_FULL_U7) with the other texts of that tab (test_cfg_transfer_gui).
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
    # ---------------------------------------------------------------- R46 AXIP block (port settings, AXIP row)
    'psb_axip_block': ('Sperre ins Leere', 'Block into the void', 'Blokkeren in het niets', 'Blocage dans le vide',
                       'Blokovat do prázdna', 'Blokada w próżnię', 'Bloquear no vazio', 'Blocco nel vuoto',
                       'Блок в пустоту', 'Блок у порожнечу', 'Bloqueo al vacío'),
    'psb_axip_block_tip': (
        'Ab Werk aus. Ist die Gegenstelle nur kurz nach ihrer eigenen Sendung erreichbar (Firewall/NAT), unterdrückt '
        'der Port nur das Senden ins Leere (Connect-Versuche, Baken, Rundsprüche). Antworten gehen durch, '
        'Eingehendes wird nie gesperrt.',
        'Off by default. If the peer is reachable only shortly after its own transmission (firewall/NAT), the port '
        'only holds back sending into the void (connect attempts, beacons, broadcasts). Answers go through, '
        'incoming frames are never blocked.',
        'Standaard uit. Is het tegenstation alleen kort na zijn eigen uitzending bereikbaar (firewall/NAT), dan '
        'onderdrukt de poort alleen het zenden in het niets (connectpogingen, bakens, rondzendingen). Antwoorden '
        'gaan door, inkomend verkeer wordt nooit geblokkeerd.',
        'Désactivé par défaut. Si la station n\'est joignable que peu après sa propre émission (pare-feu/NAT), le '
        'port retient seulement les envois dans le vide (tentatives de connexion, balises, diffusions). Les '
        'réponses passent, l\'entrant n\'est jamais bloqué.',
        'Výchozí vypnuto. Je-li protistanice dosažitelná jen krátce po vlastním vysílání (firewall/NAT), port '
        'potlačí jen vysílání do prázdna (pokusy o spojení, majáky, oběžníky). Odpovědi projdou, příchozí se '
        'nikdy neblokuje.',
        'Domyślnie wyłączone. Gdy stacja jest osiągalna tylko krótko po własnym nadawaniu (zapora/NAT), port '
        'wstrzymuje tylko nadawanie w próżnię (próby połączeń, beacony, rozgłoszenia). Odpowiedzi przechodzą, '
        'przychodzące nigdy nie jest blokowane.',
        'Desligado por predefinição. Se a estação só é alcançável pouco após a sua própria emissão (firewall/NAT), '
        'a porta suprime apenas o envio para o vazio (tentativas de ligação, balizas, difusões). As respostas '
        'passam, o que chega nunca é bloqueado.',
        'Spento per default. Se la stazione è raggiungibile solo poco dopo la propria trasmissione (firewall/NAT), '
        'la porta trattiene solo l\'invio nel vuoto (tentativi di connessione, beacon, circolari). Le risposte '
        'passano, il traffico in arrivo non è mai bloccato.',
        'По умолчанию выкл. Если станция доступна только сразу после своей передачи (файрвол/NAT), порт '
        'подавляет только передачу в пустоту (попытки соединения, маяки, рассылки). Ответы проходят, входящее '
        'никогда не блокируется.',
        'Типово вимк. Якщо станція досяжна лише одразу після власної передачі (файрвол/NAT), порт пригнічує '
        'лише передачу в порожнечу (спроби з\'єднання, маяки, розсилки). Відповіді проходять, вхідне ніколи не '
        'блокується.',
        'Apagado por defecto. Si la estación solo es alcanzable poco después de su propia emisión '
        '(cortafuegos/NAT), el puerto retiene solo el envío al vacío (intentos de conexión, balizas, difusiones). '
        'Las respuestas pasan, lo entrante nunca se bloquea.'),
    'psb_axip_block_after': ('nach', 'after', 'na', 'après', 'po', 'po', 'após', 'dopo', 'через', 'через',
                             'tras'),
    'psb_axip_block_after_tip': (
        'So lange muss die Gegenstelle ohne Unterbrechung nur nach eigener Sendung erreichbar sein (ab Werk 30).',
        'The peer must be reachable only after its own transmission this long without a break (default 30).',
        'Zo lang moet het tegenstation zonder onderbreking alleen na eigen zenden bereikbaar zijn (standaard 30).',
        'Durée pendant laquelle la station ne doit être joignable qu\'après sa propre émission (par défaut 30).',
        'Tak dlouho musí být protistanice bez přerušení dosažitelná jen po vlastním vysílání (výchozí 30).',
        'Tak długo stacja musi bez przerwy być osiągalna tylko po własnym nadawaniu (domyślnie 30).',
        'Durante este tempo a estação tem de estar sem interrupção só alcançável após emitir (predef. 30).',
        'Per questo tempo la stazione deve essere raggiungibile solo dopo la propria trasmissione (default 30).',
        'Столько станция должна без перерыва быть доступна только после своей передачи (по умолч. 30).',
        'Стільки станція має без перерви бути досяжна лише після власної передачі (типово 30).',
        'Tanto tiempo debe la estación ser alcanzable sin pausa solo tras su propia emisión (por defecto 30).'),
    'psb_axip_block_for': ('Dauer', 'for', 'duur', 'durée', 'trvání', 'czas', 'duração', 'durata',
                           'длительность', 'тривалість', 'duración'),
    'psb_axip_block_for_tip': (
        'So lange dauert eine Sperre höchstens (ab Werk 60); sie endet früher, wenn die Gegenstelle wieder antwortet.',
        'A block lasts at most this long (default 60); it ends earlier when the peer answers again.',
        'Zo lang duurt een blokkade hoogstens (standaard 60); ze eindigt eerder als het tegenstation weer antwoordt.',
        'Durée maximale d\'un blocage (par défaut 60) ; il se termine plus tôt si la station répond à nouveau.',
        'Blokace trvá nejvýše takto dlouho (výchozí 60); skončí dříve, když protistanice opět odpoví.',
        'Blokada trwa najwyżej tak długo (domyślnie 60); kończy się wcześniej, gdy stacja znów odpowie.',
        'Um bloqueio dura no máximo isto (predef. 60); termina antes se a estação voltar a responder.',
        'Un blocco dura al massimo così (default 60); finisce prima se la stazione risponde di nuovo.',
        'Блокировка длится не дольше этого (по умолч. 60); кончается раньше, если станция снова отвечает.',
        'Блокування триває не довше цього (типово 60); закінчується раніше, якщо станція знову відповідає.',
        'Un bloqueo dura como mucho esto (por defecto 60); termina antes si la estación vuelve a responder.'),
    'psb_axip_block_answer': ('Antwortfenster', 'answer window', 'antwoordvenster', 'fenêtre de réponse',
                              'okno odpovědi', 'okno odpowiedzi', 'janela de resposta', 'finestra di risposta',
                              'окно ответа', 'вікно відповіді', 'ventana de respuesta'),
    'psb_axip_block_answer_tip': (
        'Während einer Sperre gehen Frames an die Gegenstelle so lange nach einem Frame von ihr noch raus (ab Werk 30).',
        'During a block frames to the peer still go out this long after a frame from it (default 30).',
        'Tijdens een blokkade gaan frames naar het tegenstation nog zo lang na een frame ervan uit (standaard 30).',
        'Pendant un blocage, les trames vers la station partent encore ce temps après une trame d\'elle (déf. 30).',
        'Během blokace jdou rámce protistanici ještě takto dlouho po rámci od ní (výchozí 30).',
        'Podczas blokady ramki do stacji wychodzą jeszcze tyle po ramce od niej (domyślnie 30).',
        'Durante um bloqueio, as tramas para a estação ainda saem este tempo após uma trama dela (predef. 30).',
        'Durante un blocco i frame verso la stazione escono ancora per questo tempo dopo un suo frame (default 30).',
        'Во время блокировки кадры станции ещё уходят столько после кадра от неё (по умолч. 30).',
        'Під час блокування кадри станції ще йдуть стільки після кадру від неї (типово 30).',
        'Durante un bloqueo, las tramas a la estación aún salen este tiempo tras una trama de ella (por def. 30).'),
    # ---------------------------------------------------------------- R46 S5 digi links per port (protocol, expert)
    't2e_digi_max_links': ('Digi-Verbindungen höchstens', 'Digi links at most', 'Digi-verbindingen hoogstens',
                           'Liaisons digi au plus', 'Digi spojení nejvýše', 'Połączeń digi najwyżej',
                           'Ligações digi no máximo', 'Collegamenti digi al massimo', 'Digi-соединений не более',
                           'Digi-з\'єднань не більше', 'Enlaces digi como máximo'),
    't2e_digi_max_links_tip': (
        'Höchstens so viele Verbindungen über den verwalteten Digi auf diesem Port; ein weiterer Connect bekommt ein '
        'DM. 0 = ohne Grenze (ab Werk).',
        'At most this many links through the managed digi on this port; one more connect gets a DM. 0 = no limit '
        '(default).',
        'Hoogstens zoveel verbindingen via de beheerde digi op deze poort; een volgende connect krijgt een DM. 0 = '
        'geen grens (standaard).',
        'Au plus autant de liaisons via le digi géré sur ce port ; une connexion de plus reçoit un DM. 0 = sans '
        'limite (par défaut).',
        'Nejvýše tolik spojení přes řízený digi na tomto portu; další connect dostane DM. 0 = bez omezení '
        '(výchozí).',
        'Najwyżej tyle połączeń przez zarządzany digi na tym porcie; kolejny connect dostaje DM. 0 = bez limitu '
        '(domyślnie).',
        'No máximo tantas ligações pelo digi gerido nesta porta; mais um connect recebe DM. 0 = sem limite '
        '(predef.).',
        'Al massimo tanti collegamenti tramite il digi gestito su questa porta; un connect in più riceve un DM. 0 = '
        'senza limite (default).',
        'Не более стольких соединений через управляемый дигипитер на этом порту; следующий connect получает DM. '
        '0 = без ограничения (по умолч.).',
        'Не більше стількох з\'єднань через керований дигіпітер на цьому порту; наступний connect отримує DM. '
        '0 = без обмеження (типово).',
        'Como máximo tantos enlaces por el digi gestionado en este puerto; un connect más recibe un DM. 0 = sin '
        'límite (por defecto).'),
    # ---------------------------------------------------------------- gap audit r53: RNR courtesy (protocol, expert)
    't2e_grp_rnr': (
        'RNR-Höflichkeit',
        'RNR courtesy',
        'RNR-beleefdheid',
        'Courtoisie RNR',
        'Zdvořilost RNR',
        'Uprzejmość RNR',
        'Cortesia RNR',
        'Cortesia RNR',
        'Вежливость RNR',
        'Ввічливість RNR',
        'Cortesía RNR',
    ),
    't2e_rnr': (
        'Gegenstation anhalten',
        'Hold the peer',
        'Tegenstation pauzeren',
        'Mettre le correspondant en pause',
        'Pozastavit protistanici',
        'Wstrzymać stację',
        'Pausar a estação',
        'Mettere in pausa la stazione',
        'Приостанавливать станцию',
        'Призупиняти станцію',
        'Pausar la estación',
    ),
    't2e_rnr_tip': (
        'Hört PoPT fremden Verkehr auf dem Kanal, bittet es die Gegenstation mit RNR, eine Weile nicht zu senden; danach RR. Eigenes Senden bleibt unberührt. Nicht bei DAMA, AXIP oder Vollduplex. Ab Werk aus. Mit TNN, TheNet, BPQ oder einem alten TNC als Gegenstation nicht getestet: bricht die Verbindung ab, die Obergrenze senken.',
        'When PoPT hears foreign traffic on the channel, it asks the peer with RNR not to send for a while; then RR. Our own sending is untouched. Not with DAMA, AXIP or full duplex. Off by default. Not tested with TNN, TheNet, BPQ or an old TNC as peer: if links drop, lower the upper limit.',
        'Hoort PoPT vreemd verkeer op het kanaal, dan vraagt het de tegenstation met RNR even niet te zenden; daarna RR. Eigen zenden blijft onaangeroerd. Niet bij DAMA, AXIP of full duplex. Standaard uit. Niet getest met TNN, TheNet, BPQ of een oude TNC: valt de verbinding weg, verlaag dan de bovengrens.',
        "Si PoPT entend du trafic étranger sur le canal, il demande au correspondant par RNR de ne pas émettre un moment ; puis RR. Notre émission n'est pas touchée. Pas en DAMA, AXIP ou duplex intégral. Désactivé par défaut. Non testé avec TNN, TheNet, BPQ ou un vieux TNC : si les liaisons tombent, baisser la limite haute.",
        'Slyší-li PoPT na kanálu cizí provoz, požádá protistanici pomocí RNR, aby chvíli nevysílala; pak RR. Vlastní vysílání zůstává nedotčeno. Ne u DAMA, AXIP nebo plného duplexu. Ve výchozím stavu vypnuto. Netestováno s TNN, TheNet, BPQ ani starým TNC: padá-li spojení, snižte horní mez.',
        'Gdy PoPT słyszy obcy ruch na kanale, prosi stację przez RNR, by chwilę nie nadawała; potem RR. Własne nadawanie bez zmian. Nie przy DAMA, AXIP ani pełnym dupleksie. Domyślnie wyłączone. Nie testowane z TNN, TheNet, BPQ ani starym TNC: jeśli połączenia się zrywają, obniż górną granicę.',
        'Quando o PoPT ouve tráfego alheio no canal, pede à estação com RNR que não transmita por um tempo; depois RR. O envio próprio fica intacto. Não com DAMA, AXIP ou full duplex. Desligado por omissão. Não testado com TNN, TheNet, BPQ ou um TNC antigo: se as ligações caírem, baixa o limite superior.',
        "Se PoPT sente traffico estraneo sul canale, chiede alla stazione con RNR di non trasmettere per un po'; poi RR. La propria trasmissione resta intatta. Non con DAMA, AXIP o full duplex. Spento di fabbrica. Non testato con TNN, TheNet, BPQ o un vecchio TNC: se i collegamenti cadono, abbassa il limite superiore.",
        'Слыша чужой трафик на канале, PoPT просит станцию через RNR некоторое время не передавать; затем RR. Своя передача не затрагивается. Не при DAMA, AXIP или полном дуплексе. По умолчанию выключено. Не проверено с TNN, TheNet, BPQ или старым TNC: если соединения рвутся, уменьшите верхний предел.',
        "Чуючи чужий трафік на каналі, PoPT просить станцію через RNR деякий час не передавати; потім RR. Власна передача не змінюється. Не при DAMA, AXIP чи повному дуплексі. Типово вимкнено. Не перевірено з TNN, TheNet, BPQ чи старим TNC: якщо з'єднання рвуться, зменште верхню межу.",
        'Cuando PoPT oye tráfico ajeno en el canal, pide a la estación con RNR que no transmita un rato; después RR. El envío propio no cambia. No con DAMA, AXIP ni dúplex completo. Desactivado de fábrica. No probado con TNN, TheNet, BPQ ni un TNC antiguo: si se caen los enlaces, baja el límite superior.',
    ),
    't2e_rnr_hold_s': (
        'Haltezeit (s)',
        'Hold time (s)',
        'Houdtijd (s)',
        'Durée de pause (s)',
        'Doba pozastavení (s)',
        'Czas wstrzymania (s)',
        'Tempo de pausa (s)',
        'Tempo di pausa (s)',
        'Время паузы (с)',
        'Час паузи (с)',
        'Tiempo de pausa (s)',
    ),
    't2e_rnr_hold_s_tip': (
        'So lange nach dem letzten fremden Frame bleibt die Gegenstation angehalten. 2 bis 120 s.',
        'The peer stays held this long after the last foreign frame. 2 to 120 s.',
        'Zo lang na het laatste vreemde frame blijft de tegenstation gepauzeerd. 2 tot 120 s.',
        'Le correspondant reste en pause ce temps après la dernière trame étrangère. 2 à 120 s.',
        'Tak dlouho po posledním cizím rámci zůstává protistanice pozastavena. 2 až 120 s.',
        'Tyle po ostatniej obcej ramce stacja pozostaje wstrzymana. 2 do 120 s.',
        'A estação fica em pausa este tempo após a última trama alheia. 2 a 120 s.',
        "La stazione resta in pausa per questo tempo dopo l'ultimo frame estraneo. Da 2 a 120 s.",
        'Столько станция остаётся на паузе после последнего чужого кадра. От 2 до 120 с.',
        'Стільки станція лишається на паузі після останнього чужого кадру. Від 2 до 120 с.',
        'La estación queda en pausa este tiempo tras la última trama ajena. 2 a 120 s.',
    ),
    't2e_rnr_max_s': (
        'Obergrenze (s)',
        'Upper limit (s)',
        'Bovengrens (s)',
        'Limite haute (s)',
        'Horní mez (s)',
        'Górna granica (s)',
        'Limite superior (s)',
        'Limite superiore (s)',
        'Верхний предел (с)',
        'Верхня межа (с)',
        'Límite superior (s)',
    ),
    't2e_rnr_max_s_tip': (
        'Höchstens so lange am Stück RNR, auch wenn fremder Verkehr weitergeht. 0 = Höflichkeit aus. 0 bis 600 s.',
        'At most this long RNR in a row, also while foreign traffic goes on. 0 = courtesy off. 0 to 600 s.',
        'Hoogstens zo lang RNR achter elkaar, ook als vreemd verkeer doorgaat. 0 = beleefdheid uit. 0 tot 600 s.',
        'Au plus ce temps de RNR d’affilée, même si le trafic étranger continue. 0 = courtoisie désactivée. 0 à 600 s.',
        'Nejvýše tak dlouho RNR v kuse, i když cizí provoz pokračuje. 0 = zdvořilost vypnuta. 0 až 600 s.',
        'Najwyżej tyle RNR bez przerwy, nawet gdy obcy ruch trwa. 0 = uprzejmość wyłączona. 0 do 600 s.',
        'No máximo este tempo de RNR seguido, mesmo com tráfego alheio a continuar. 0 = cortesia desligada. 0 a 600 s.',
        'Al massimo per questo tempo RNR di fila, anche se il traffico estraneo continua. 0 = cortesia spenta. Da 0 a 600 s.',
        'Не дольше этого RNR подряд, даже если чужой трафик продолжается. 0 = вежливость выкл. От 0 до 600 с.',
        'Не довше цього RNR поспіль, навіть якщо чужий трафік триває. 0 = ввічливість вимк. Від 0 до 600 с.',
        'Como máximo este tiempo de RNR seguido, aunque siga el tráfico ajeno. 0 = cortesía desactivada. 0 a 600 s.',
    ),
    't2e_rnr_rr_min_s': (
        'RR-Pause (s)',
        'RR pause (s)',
        'RR-pauze (s)',
        'Pause RR (s)',
        'Pauza RR (s)',
        'Przerwa RR (s)',
        'Pausa RR (s)',
        'Pausa RR (s)',
        'Пауза RR (с)',
        'Пауза RR (с)',
        'Pausa RR (s)',
    ),
    't2e_rnr_rr_min_s_tip': (
        'Nach der Obergrenze so lange keine Höflichkeit, damit die Gegenstation nicht auflegt. 5 bis 120 s.',
        'After the upper limit no courtesy for this long, so the peer does not drop the link. 5 to 120 s.',
        'Na de bovengrens zo lang geen beleefdheid, zodat de tegenstation niet ophangt. 5 tot 120 s.',
        'Après la limite haute, pas de courtoisie pendant ce temps, pour que le correspondant ne coupe pas. 5 à 120 s.',
        'Po horní mezi tak dlouho bez zdvořilosti, aby protistanice nezavěsila. 5 až 120 s.',
        'Po górnej granicy tyle bez uprzejmości, by stacja się nie rozłączyła. 5 do 120 s.',
        'Após o limite superior, sem cortesia este tempo, para a estação não desligar. 5 a 120 s.',
        'Dopo il limite superiore nessuna cortesia per questo tempo, così la stazione non chiude. Da 5 a 120 s.',
        'После верхнего предела столько без вежливости, чтобы станция не разорвала связь. От 5 до 120 с.',
        "Після верхньої межі стільки без ввічливості, щоб станція не розірвала зв'язок. Від 5 до 120 с.",
        'Tras el límite superior, sin cortesía este tiempo, para que la estación no corte. 5 a 120 s.',
    ),
    't2e_rnr_active_s': (
        'Gegenstation aktiv (s)',
        'Peer active (s)',
        'Tegenstation actief (s)',
        'Correspondant actif (s)',
        'Protistanice aktivní (s)',
        'Stacja aktywna (s)',
        'Estação ativa (s)',
        'Stazione attiva (s)',
        'Станция активна (с)',
        'Станція активна (с)',
        'Estación activa (s)',
    ),
    't2e_rnr_active_s_tip': (
        'Nur wenn die Gegenstation in dieser Zeit ein I-Frame gesendet hat. 5 bis 300 s.',
        'Only when the peer sent an I frame within this time. 5 to 300 s.',
        'Alleen als de tegenstation in deze tijd een I-frame heeft gezonden. 5 tot 300 s.',
        'Seulement si le correspondant a envoyé une trame I dans ce délai. 5 à 300 s.',
        'Jen když protistanice v této době vyslala I-rámec. 5 až 300 s.',
        'Tylko gdy stacja w tym czasie wysłała ramkę I. 5 do 300 s.',
        'Só se a estação enviou uma trama I neste tempo. 5 a 300 s.',
        'Solo se la stazione ha inviato un frame I in questo tempo. Da 5 a 300 s.',
        'Только если станция за это время отправила I-кадр. От 5 до 300 с.',
        'Лише якщо станція за цей час надіслала I-кадр. Від 5 до 300 с.',
        'Solo si la estación envió una trama I en este tiempo. 5 a 300 s.',
    ),
    't2e_rnr_ui': (
        'UI-Frames zählen',
        'UI frames count',
        'UI-frames tellen',
        'Les trames UI comptent',
        'UI rámce se počítají',
        'Ramki UI się liczą',
        'Tramas UI contam',
        'I frame UI contano',
        'UI-кадры учитываются',
        'UI-кадри враховуються',
        'Las tramas UI cuentan',
    ),
    't2e_rnr_ui_tip': (
        'Baken, APRS und andere UI-Frames gelten als fremder Verkehr. Ab Werk aus: Messungen zeigten, dass die Höflichkeit dann mehr Sendezeit kostet, als sie spart.',
        'Beacons, APRS and other UI frames count as foreign traffic. Off by default: measurements showed that the courtesy then costs more air time than it saves.',
        'Bakens, APRS en andere UI-frames gelden als vreemd verkeer. Standaard uit: metingen toonden dat de beleefdheid dan meer zendtijd kost dan ze bespaart.',
        "Balises, APRS et autres trames UI comptent comme trafic étranger. Désactivé par défaut : les mesures ont montré que la courtoisie coûte alors plus de temps d'antenne qu'elle n'en économise.",
        'Majáky, APRS a jiné UI rámce platí za cizí provoz. Ve výchozím stavu vypnuto: měření ukázala, že zdvořilost pak stojí víc vysílacího času, než ušetří.',
        'Beacony, APRS i inne ramki UI liczą się jako obcy ruch. Domyślnie wyłączone: pomiary pokazały, że uprzejmość kosztuje wtedy więcej czasu nadawania, niż oszczędza.',
        'Balizas, APRS e outras tramas UI contam como tráfego alheio. Desligado por omissão: medições mostraram que a cortesia custa então mais tempo de emissão do que poupa.',
        'Beacon, APRS e altri frame UI contano come traffico estraneo. Spento di fabbrica: le misure hanno mostrato che la cortesia costa allora più tempo di trasmissione di quanto ne risparmi.',
        'Маяки, APRS и другие UI-кадры считаются чужим трафиком. По умолчанию выключено: измерения показали, что вежливость тогда стоит больше эфирного времени, чем экономит.',
        'Маяки, APRS та інші UI-кадри вважаються чужим трафіком. Типово вимкнено: вимірювання показали, що ввічливість тоді коштує більше ефірного часу, ніж заощаджує.',
        'Balizas, APRS y otras tramas UI cuentan como tráfico ajeno. Desactivado de fábrica: las mediciones mostraron que la cortesía cuesta entonces más tiempo de emisión del que ahorra.',
    ),
    't2e_rnr_own': (
        'Eigene Verbindungen zählen',
        'Own links count',
        'Eigen verbindingen tellen',
        'Nos liaisons comptent',
        'Vlastní spojení se počítají',
        'Własne połączenia się liczą',
        'Ligações próprias contam',
        'I propri collegamenti contano',
        'Свои соединения учитываются',
        "Власні з'єднання враховуються",
        'Los enlaces propios cuentan',
    ),
    't2e_rnr_own_tip': (
        'Frames anderer eigener Verbindungen gelten als fremder Verkehr. Ab Werk aus: zwei höfliche Verbindungen bremsen sich sonst abwechselnd.',
        'Frames of our own other links count as foreign traffic. Off by default: two courteous links would pause each other in turn.',
        'Frames van andere eigen verbindingen gelden als vreemd verkeer. Standaard uit: twee beleefde verbindingen remmen elkaar anders om beurten af.',
        'Les trames de nos autres liaisons comptent comme trafic étranger. Désactivé par défaut : deux liaisons courtoises se mettraient en pause à tour de rôle.',
        'Rámce jiných vlastních spojení platí za cizí provoz. Ve výchozím stavu vypnuto: dvě zdvořilá spojení by se jinak střídavě brzdila.',
        'Ramki innych własnych połączeń liczą się jako obcy ruch. Domyślnie wyłączone: dwa uprzejme połączenia hamowałyby się nawzajem.',
        'Tramas de outras ligações próprias contam como tráfego alheio. Desligado por omissão: duas ligações corteses travar-se-iam alternadamente.',
        'I frame di altri propri collegamenti contano come traffico estraneo. Spento di fabbrica: due collegamenti cortesi si frenerebbero a vicenda.',
        'Кадры других своих соединений считаются чужим трафиком. По умолчанию выключено: два вежливых соединения иначе поочерёдно тормозят друг друга.',
        "Кадри інших власних з'єднань вважаються чужим трафіком. Типово вимкнено: два ввічливі з'єднання інакше по черзі гальмують одне одного.",
        'Las tramas de otros enlaces propios cuentan como tráfico ajeno. Desactivado de fábrica: dos enlaces corteses se frenarían por turnos.',
    ),
}
