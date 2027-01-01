"""
Database texts (DEV-DB, gap audit R42 U2: settings page 'Database' for db_cfg and db_maint_cfg), merged into
cfg/string_tab.STR_TABLE. Field labels and help texts come from cfg/schema/db.py (DE/EN).

Prefix: db_ (and the page name 'db_settings'). Complete rows in the order of STR_TABLE:
DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
"""

_ROWS = {
    'db_settings': (
        'Datenbank', 'Database', 'Database', 'Base de données', 'Databáze', 'Baza danych', 'Base de dados',
        'Database', 'База данных', 'База даних', 'Base de datos'),
    'db_tab_backend': (
        'Speicherort', 'Storage', 'Opslag', 'Stockage', 'Úložiště', 'Przechowywanie', 'Armazenamento',
        'Archiviazione', 'Хранилище', 'Сховище', 'Almacenamiento'),
    'db_tab_maint': (
        'Nachtjob', 'Nightly job', 'Nachttaak', 'Tâche nocturne', 'Noční úloha', 'Zadanie nocne', 'Tarefa noturna',
        'Attività notturna', 'Ночное задание', 'Нічне завдання', 'Tarea nocturna'),
    'db_tab_keep': (
        'Aufbewahren', 'Retention', 'Bewaren', 'Conservation', 'Uchování', 'Przechowywanie danych', 'Retenção',
        'Conservazione', 'Хранение данных', 'Зберігання даних', 'Conservación'),
    'db_hint_restart': (
        'Änderungen an Speicherort und Zugangsdaten wirken erst nach einem Neustart von PoPT. '
        'Die Daten werden nicht übertragen: Zum Umzug Datenbank-Export und -Import nutzen.',
        'Changes to the storage and the login data take effect after a restart of PoPT. '
        'The data is not moved: use the database export and import for that.',
        'Wijzigingen aan opslag en inloggegevens werken pas na een herstart van PoPT. '
        'De gegevens worden niet overgezet: gebruik daarvoor de database-export en -import.',
        'Les modifications du stockage et des identifiants prennent effet après un redémarrage de PoPT. '
        'Les données ne sont pas transférées : utiliser l\'export et l\'import de la base pour cela.',
        'Změny úložiště a přihlašovacích údajů platí až po restartu PoPT. '
        'Data se nepřenášejí: k přesunu použijte export a import databáze.',
        'Zmiany miejsca przechowywania i danych logowania działają dopiero po ponownym uruchomieniu PoPT. '
        'Dane nie są przenoszone: do przeniesienia użyj eksportu i importu bazy.',
        'As alterações ao armazenamento e aos dados de acesso só têm efeito após reiniciar o PoPT. '
        'Os dados não são transferidos: para isso use a exportação e importação da base de dados.',
        'Le modifiche all\'archiviazione e ai dati di accesso hanno effetto dopo un riavvio di PoPT. '
        'I dati non vengono trasferiti: per questo usare l\'esportazione e l\'importazione del database.',
        'Изменения хранилища и данных входа вступают в силу после перезапуска PoPT. '
        'Данные не переносятся: для переноса используйте экспорт и импорт базы.',
        'Зміни сховища та даних входу діють лише після перезапуску PoPT. '
        'Дані не переносяться: для перенесення використовуйте експорт та імпорт бази.',
        'Los cambios de almacenamiento y datos de acceso surten efecto tras reiniciar PoPT. '
        'Los datos no se transfieren: para ello use la exportación e importación de la base de datos.'),
    'db_hint_sqlite': (
        'SQLite speichert alles in der Datei data/popt_db.', 'SQLite keeps everything in the file data/popt_db.',
        'SQLite bewaart alles in het bestand data/popt_db.', 'SQLite conserve tout dans le fichier data/popt_db.',
        'SQLite ukládá vše do souboru data/popt_db.', 'SQLite przechowuje wszystko w pliku data/popt_db.',
        'O SQLite guarda tudo no ficheiro data/popt_db.', 'SQLite conserva tutto nel file data/popt_db.',
        'SQLite хранит всё в файле data/popt_db.', 'SQLite зберігає все у файлі data/popt_db.',
        'SQLite guarda todo en el archivo data/popt_db.'),
    'db_show_password': (
        'Passwort zeigen', 'Show password', 'Wachtwoord tonen', 'Afficher le mot de passe', 'Zobrazit heslo',
        'Pokaż hasło', 'Mostrar palavra-passe', 'Mostra password', 'Показать пароль', 'Показати пароль',
        'Mostrar contraseña'),
    'db_hint_maint': (
        'Der Nachtjob läuft einmal täglich zur eingestellten Uhrzeit. Neue Werte gelten ab der nächsten Nacht.',
        'The nightly job runs once a day at the time set. New values apply from the next night.',
        'De nachttaak draait één keer per dag op de ingestelde tijd. Nieuwe waarden gelden vanaf de volgende nacht.',
        'La tâche nocturne s\'exécute une fois par jour à l\'heure réglée. '
        'Les nouvelles valeurs s\'appliquent à partir de la nuit suivante.',
        'Noční úloha běží jednou denně v nastaveném čase. Nové hodnoty platí od příští noci.',
        'Zadanie nocne działa raz dziennie o ustawionej godzinie. Nowe wartości obowiązują od następnej nocy.',
        'A tarefa noturna corre uma vez por dia à hora definida. Os novos valores aplicam-se a partir da próxima noite.',
        'L\'attività notturna viene eseguita una volta al giorno all\'ora impostata. '
        'I nuovi valori valgono dalla notte successiva.',
        'Ночное задание выполняется раз в сутки в заданное время. Новые значения действуют со следующей ночи.',
        'Нічне завдання виконується раз на добу у заданий час. Нові значення діють з наступної ночі.',
        'La tarea nocturna se ejecuta una vez al día a la hora fijada. Los nuevos valores rigen desde la noche siguiente.'),
    'db_err_range': (
        '{}: nur {} bis {}', '{}: only {} to {}', '{}: alleen {} tot {}', '{} : seulement de {} à {}',
        '{}: jen {} až {}', '{}: tylko od {} do {}', '{}: apenas de {} a {}', '{}: solo da {} a {}',
        '{}: только от {} до {}', '{}: лише від {} до {}', '{}: solo de {} a {}'),
    'db_err_field': (
        '{}: ungültige Angabe', '{}: invalid value', '{}: ongeldige waarde', '{} : valeur invalide',
        '{}: neplatná hodnota', '{}: nieprawidłowa wartość', '{}: valor inválido', '{}: valore non valido',
        '{}: недопустимое значение', '{}: неприпустиме значення', '{}: valor no válido'),
    'db_err_needed': (
        '{}: für MySQL/MariaDB nötig', '{}: needed for MySQL/MariaDB', '{}: nodig voor MySQL/MariaDB',
        '{} : nécessaire pour MySQL/MariaDB', '{}: nutné pro MySQL/MariaDB', '{}: wymagane dla MySQL/MariaDB',
        '{}: necessário para MySQL/MariaDB', '{}: necessario per MySQL/MariaDB', '{}: нужно для MySQL/MariaDB',
        '{}: потрібно для MySQL/MariaDB', '{}: necesario para MySQL/MariaDB'),
    'db_err_time': (
        '{}: Uhrzeit als HH:MM', '{}: time as HH:MM', '{}: tijd als HH:MM', '{} : heure au format HH:MM',
        '{}: čas jako HH:MM', '{}: godzina jako HH:MM', '{}: hora como HH:MM', '{}: ora come HH:MM',
        '{}: время в виде ЧЧ:ММ', '{}: час у вигляді ГГ:ХХ', '{}: hora como HH:MM'),
    'db_err_path': (
        '{}: absoluter Pfad oder leer', '{}: absolute path or empty', '{}: absoluut pad of leeg',
        '{} : chemin absolu ou vide', '{}: absolutní cesta nebo prázdné', '{}: ścieżka bezwzględna lub puste',
        '{}: caminho absoluto ou vazio', '{}: percorso assoluto o vuoto', '{}: абсолютный путь или пусто',
        '{}: абсолютний шлях або порожньо', '{}: ruta absoluta o vacío'),
    # R83 (cfg/dir_rule): target folders of received files (Settings > File transfer) and of the DB backup
    'dir_err_inside': (
        '{}: Ein Ordner im PoPT-Ordner oder in data/ ist nicht erlaubt (auch nicht über einen Link)',
        '{}: a folder inside the PoPT folder or data/ is not allowed (not over a link either)',
        '{}: een map in de PoPT-map of in data/ is niet toegestaan (ook niet via een link)',
        '{} : un dossier dans le dossier PoPT ou dans data/ n’est pas autorisé (pas non plus par un lien)',
        '{}: složka uvnitř složky PoPT nebo v data/ není povolena (ani přes odkaz)',
        '{}: folder w folderze PoPT lub w data/ jest niedozwolony (również przez dowiązanie)',
        '{}: uma pasta dentro da pasta do PoPT ou em data/ não é permitida (nem por um link)',
        "{}: una cartella dentro la cartella di PoPT o in data/ non è consentita (nemmeno tramite un collegamento)",
        '{}: папка внутри папки PoPT или в data/ не разрешена (и через ссылку тоже)',
        '{}: тека всередині теки PoPT або в data/ не дозволена (і через посилання теж)',
        '{}: una carpeta dentro de la carpeta de PoPT o en data/ no está permitida (tampoco mediante un enlace)'),
    'dir_warn_outside': (
        '{}: Der Ordner liegt außerhalb des PoPT-Ordners, PoPT schreibt dort Dateien hinein:\n{}',
        '{}: the folder lies outside the PoPT folder, PoPT writes files into it:\n{}',
        '{}: de map ligt buiten de PoPT-map, PoPT schrijft er bestanden in:\n{}',
        '{} : le dossier est en dehors du dossier PoPT, PoPT y écrit des fichiers :\n{}',
        '{}: složka leží mimo složku PoPT, PoPT do ní zapisuje soubory:\n{}',
        '{}: folder leży poza folderem PoPT, PoPT zapisuje w nim pliki:\n{}',
        '{}: a pasta fica fora da pasta do PoPT, o PoPT escreve ficheiros nela:\n{}',
        '{}: la cartella è fuori dalla cartella di PoPT, PoPT vi scrive dei file:\n{}',
        '{}: папка находится вне папки PoPT, PoPT записывает в неё файлы:\n{}',
        '{}: тека лежить поза текою PoPT, PoPT записує в неї файли:\n{}',
        '{}: la carpeta está fuera de la carpeta de PoPT, PoPT escribe archivos en ella:\n{}'),
    # L2: the database was lost in operation; {} = reason (from the driver, may be English)
    'db_lost_msg': (
        'Datenbank ausgefallen ({}): BBS-Mails, APRS-Daten und Statistik werden nicht mehr gespeichert. '
        'Bitte die Datenbank prüfen und PoPT neu starten.',
        'Database lost ({}): BBS mails, APRS data and statistics are no longer stored. '
        'Please check the database and restart PoPT.',
        'Database uitgevallen ({}): BBS-berichten, APRS-gegevens en statistiek worden niet meer opgeslagen. '
        'Controleer de database en herstart PoPT.',
        'Base de données perdue ({}) : les messages BBS, les données APRS et les statistiques ne sont plus '
        'enregistrés. Vérifiez la base et redémarrez PoPT.',
        'Databáze vypadla ({}): zprávy BBS, data APRS a statistika se už neukládají. '
        'Zkontrolujte databázi a restartujte PoPT.',
        'Baza danych niedostępna ({}): wiadomości BBS, dane APRS i statystyka nie są już zapisywane. '
        'Sprawdź bazę i uruchom PoPT ponownie.',
        'Base de dados perdida ({}): mensagens BBS, dados APRS e estatística já não são guardados. '
        'Verifique a base de dados e reinicie o PoPT.',
        'Database non disponibile ({}): messaggi BBS, dati APRS e statistiche non vengono più salvati. '
        'Controllare il database e riavviare PoPT.',
        'База данных недоступна ({}): письма BBS, данные APRS и статистика больше не сохраняются. '
        'Проверьте базу и перезапустите PoPT.',
        'База даних недоступна ({}): листи BBS, дані APRS і статистика більше не зберігаються. '
        'Перевірте базу та перезапустіть PoPT.',
        'Base de datos perdida ({}): los mensajes BBS, los datos APRS y la estadística ya no se guardan. '
        'Compruebe la base de datos y reinicie PoPT.'),
    # L13: MySQL is set, the driver is missing, PoPT runs on the SQLite file
    'db_fallback_msg': (
        'MySQL/MariaDB ist eingestellt, aber der Python-Treiber mysql-connector-python fehlt. PoPT nutzt deshalb '
        'die lokale SQLite-Datei; diese Daten liegen getrennt von der MySQL-Datenbank.',
        'MySQL/MariaDB is set, but the Python driver mysql-connector-python is missing. PoPT therefore uses the '
        'local SQLite file; this data is kept apart from the MySQL database.',
        'MySQL/MariaDB is ingesteld, maar de Python-driver mysql-connector-python ontbreekt. PoPT gebruikt daarom '
        'het lokale SQLite-bestand; deze gegevens staan los van de MySQL-database.',
        'MySQL/MariaDB est configuré, mais le pilote Python mysql-connector-python manque. PoPT utilise donc le '
        'fichier SQLite local ; ces données sont séparées de la base MySQL.',
        'Je nastaveno MySQL/MariaDB, ale chybí ovladač Pythonu mysql-connector-python. PoPT proto používá místní '
        'soubor SQLite; tato data jsou oddělená od databáze MySQL.',
        'Ustawiono MySQL/MariaDB, ale brakuje sterownika Pythona mysql-connector-python. PoPT używa więc lokalnego '
        'pliku SQLite; te dane są oddzielone od bazy MySQL.',
        'O MySQL/MariaDB está definido, mas falta o controlador Python mysql-connector-python. Por isso o PoPT usa '
        'o ficheiro SQLite local; estes dados ficam separados da base de dados MySQL.',
        'È impostato MySQL/MariaDB, ma manca il driver Python mysql-connector-python. PoPT usa quindi il file '
        'SQLite locale; questi dati restano separati dal database MySQL.',
        'Выбран MySQL/MariaDB, но драйвер Python mysql-connector-python не установлен. Поэтому PoPT использует '
        'локальный файл SQLite; эти данные хранятся отдельно от базы MySQL.',
        'Вибрано MySQL/MariaDB, але драйвер Python mysql-connector-python не встановлено. Тому PoPT використовує '
        'локальний файл SQLite; ці дані зберігаються окремо від бази MySQL.',
        'MySQL/MariaDB está configurado, pero falta el controlador de Python mysql-connector-python. Por eso PoPT '
        'usa el archivo SQLite local; estos datos quedan separados de la base de datos MySQL.'),
    # PRIO 164 S7 (DEV-GUI-2): SD card protection mode (cfg/sd_mode.py, DEV-Core S2), gui/settings/sd_mode_model.py
    'sd_settings': (
        'SD-Karte', 'SD card', 'SD-kaart', 'Carte SD', 'SD karta', 'Karta SD', 'Cartão SD', 'Scheda SD',
        'SD-карта', 'SD-картка', 'Tarjeta SD'),
    'sd_mode': (
        'SD-Schonmodus', 'SD protection mode', 'SD-spaarmodus', 'Mode protection SD', 'Šetřicí režim SD',
        'Tryb ochrony SD', 'Modo de proteção SD', 'Modalità protezione SD', 'Режим защиты SD', 'Режим захисту SD',
        'Modo protección SD'),
    'sd_mode_tip': (
        'Schreibt seltener auf den Datenträger, damit eine SD-Karte länger hält. Automatisch: an auf einem '
        'Raspberry Pi oder wenn die Daten auf einer SD-Karte oder einem USB-Stick liegen. Preis: Bei Stromausfall '
        'fehlen höchstens die Werte der eingestellten Takte; die Datenbank bleibt heil.',
        'Writes less often to the disk so that an SD card lasts longer. Automatic: on on a Raspberry Pi or when the '
        'data is on an SD card or USB stick. Price: a power cut loses at most the values of the intervals set; the '
        'database stays intact.',
        'Schrijft minder vaak naar de schijf, zodat een SD-kaart langer meegaat. Automatisch: aan op een '
        'Raspberry Pi of als de gegevens op een SD-kaart of USB-stick staan. Prijs: bij stroomuitval ontbreken '
        'hoogstens de waarden van de ingestelde intervallen; de database blijft heel.',
        'Écrit moins souvent sur le disque pour qu\'une carte SD dure plus longtemps. Automatique : actif sur un '
        'Raspberry Pi ou si les données sont sur une carte SD ou une clé USB. Prix : une coupure de courant perd au '
        'plus les valeurs des intervalles réglés ; la base de données reste intacte.',
        'Zapisuje na disk méně často, aby SD karta vydržela déle. Automaticky: zapnuto na Raspberry Pi nebo když '
        'jsou data na SD kartě či USB disku. Cena: při výpadku proudu chybí nejvýše hodnoty nastavených intervalů; '
        'databáze zůstane v pořádku.',
        'Zapisuje na dysk rzadziej, aby karta SD wytrzymała dłużej. Automatycznie: włączony na Raspberry Pi lub gdy '
        'dane leżą na karcie SD albo pendrivie. Cena: przy zaniku zasilania brakuje najwyżej wartości z ustawionych '
        'interwałów; baza danych pozostaje cała.',
        'Escreve menos vezes no disco para que um cartão SD dure mais. Automático: ligado num Raspberry Pi ou quando '
        'os dados estão num cartão SD ou pen USB. Preço: uma falha de energia perde no máximo os valores dos '
        'intervalos definidos; a base de dados fica intacta.',
        'Scrive meno spesso sul disco perché una scheda SD duri di più. Automatico: attivo su un Raspberry Pi o se '
        'i dati sono su una scheda SD o chiavetta USB. Prezzo: un calo di corrente perde al massimo i valori degli '
        'intervalli impostati; il database resta integro.',
        'Реже пишет на диск, чтобы SD-карта прослужила дольше. Автоматически: включён на Raspberry Pi или если '
        'данные лежат на SD-карте или USB-флешке. Цена: при отключении питания теряются не более значений '
        'заданных интервалов; база данных остаётся целой.',
        'Рідше пише на диск, щоб SD-картка служила довше. Автоматично: увімкнено на Raspberry Pi або якщо дані '
        'лежать на SD-картці чи USB-флешці. Ціна: при вимкненні живлення втрачаються щонайбільше значення '
        'заданих інтервалів; база даних лишається цілою.',
        'Escribe con menos frecuencia en el disco para que una tarjeta SD dure más. Automático: activo en una '
        'Raspberry Pi o si los datos están en una tarjeta SD o memoria USB. Precio: un corte de luz pierde como '
        'mucho los valores de los intervalos ajustados; la base de datos queda intacta.'),
    'sd_mode_auto': (
        'automatisch', 'automatic', 'automatisch', 'automatique', 'automaticky', 'automatycznie', 'automático',
        'automatico', 'автоматически', 'автоматично', 'automático'),
    'sd_mode_on': ('an', 'on', 'aan', 'activé', 'zapnuto', 'włączony', 'ligado', 'attivo', 'вкл.', 'увімк.',
                   'activado'),
    'sd_mode_off': ('aus', 'off', 'uit', 'désactivé', 'vypnuto', 'wyłączony', 'desligado', 'disattivo', 'выкл.',
                    'вимк.', 'desactivado'),
    'sd_checkpoint_idle_s': (
        'Datenbank zurückschreiben nach', 'Write the database back after', 'Database terugschrijven na',
        'Réécrire la base après', 'Zapsat databázi zpět po', 'Zapis bazy po', 'Regravar a base após',
        'Riscrivere il database dopo', 'Запись базы через', 'Запис бази через', 'Reescribir la base tras'),
    'sd_checkpoint_idle_s_tip': (
        'Neue Datenbank-Seiten gehen nach so viel Ruhe in die Datenbankdatei (nur im SD-Modus).',
        'New database pages go into the database file after this much quiet (SD mode only).',
        'Nieuwe databasepagina\'s gaan na zoveel rust naar het databasebestand (alleen in SD-modus).',
        'Les nouvelles pages de la base vont dans son fichier après ce temps calme (mode SD seulement).',
        'Nové stránky databáze jdou do jejího souboru po takové době klidu (jen v režimu SD).',
        'Nowe strony bazy trafiają do jej pliku po tylu sekundach ciszy (tylko w trybie SD).',
        'As novas páginas da base vão para o seu ficheiro após este tempo calmo (só no modo SD).',
        'Le nuove pagine del database vanno nel suo file dopo questa quiete (solo in modalità SD).',
        'Новые страницы базы попадают в её файл после такой паузы (только в режиме SD).',
        'Нові сторінки бази потрапляють у її файл після такої паузи (лише в режимі SD).',
        'Las páginas nuevas de la base van a su archivo tras esta calma (solo en modo SD).'),
    'sd_stat_flush_s': (
        'Statistik schreiben alle', 'Write statistics every', 'Statistiek schrijven elke',
        'Écrire les statistiques toutes les', 'Zapisovat statistiku každých', 'Zapis statystyki co',
        'Gravar estatísticas a cada', 'Scrivere le statistiche ogni', 'Запись статистики каждые',
        'Запис статистики кожні', 'Escribir estadísticas cada'),
    'sd_stat_flush_s_tip': (
        'Statistik, Verbindungen und Wetter sammeln sich im Speicher und gehen als ein Block in die Datenbank '
        '(nur im SD-Modus).',
        'Statistics, connections and weather collect in memory and go into the database as one block (SD mode only).',
        'Statistiek, verbindingen en weer verzamelen zich in het geheugen en gaan als één blok naar de database '
        '(alleen in SD-modus).',
        'Statistiques, connexions et météo s\'accumulent en mémoire et vont en un bloc dans la base (mode SD '
        'seulement).',
        'Statistika, spojení a počasí se sbírají v paměti a jdou do databáze jako jeden blok (jen v režimu SD).',
        'Statystyka, połączenia i pogoda zbierają się w pamięci i trafiają do bazy jednym blokiem (tylko w trybie '
        'SD).',
        'Estatísticas, ligações e meteorologia juntam-se na memória e vão para a base num só bloco (só no modo SD).',
        'Statistiche, connessioni e meteo si raccolgono in memoria e vanno nel database in un blocco (solo in '
        'modalità SD).',
        'Статистика, соединения и погода копятся в памяти и пишутся в базу одним блоком (только в режиме SD).',
        'Статистика, з\'єднання і погода збираються в пам\'яті та пишуться в базу одним блоком (лише в режимі SD).',
        'Estadísticas, conexiones y meteo se reúnen en memoria y van a la base en un bloque (solo en modo SD).'),
    'sd_autosave_min': (
        'Automatisch sichern alle', 'Autosave every', 'Automatisch opslaan elke', 'Sauvegarde auto toutes les',
        'Automaticky ukládat každých', 'Autozapis co', 'Guardar automaticamente a cada',
        'Salvataggio automatico ogni', 'Автосохранение каждые', 'Автозбереження кожні', 'Autoguardado cada'),
    'sd_autosave_min_tip': (
        'MH-Liste, Benutzer-Datenbank und Einstellungen werden höchstens so oft gesichert, nur bei Änderungen '
        '(nur im SD-Modus).',
        'MH list, user database and settings are saved at most this often, only when changed (SD mode only).',
        'MH-lijst, gebruikersdatabase en instellingen worden hoogstens zo vaak opgeslagen, alleen bij wijzigingen '
        '(alleen in SD-modus).',
        'Liste MH, base des utilisateurs et réglages sont sauvés au plus aussi souvent, seulement s\'ils ont changé '
        '(mode SD seulement).',
        'Seznam MH, databáze uživatelů a nastavení se ukládají nejvýše takto často, jen při změně (jen v režimu SD).',
        'Lista MH, baza użytkowników i ustawienia zapisują się najwyżej tak często, tylko po zmianie (tylko w '
        'trybie SD).',
        'Lista MH, base de utilizadores e definições são guardadas no máximo com esta frequência, só quando mudam '
        '(só no modo SD).',
        'Lista MH, database utenti e impostazioni si salvano al massimo così spesso, solo se cambiati (solo in '
        'modalità SD).',
        'Список MH, база пользователей и настройки сохраняются не чаще, только при изменениях (только в режиме SD).',
        'Список MH, база користувачів і налаштування зберігаються не частіше, лише при змінах (лише в режимі SD).',
        'Lista MH, base de usuarios y ajustes se guardan como mucho así de seguido, solo si cambian (solo en modo '
        'SD).'),
    'sd_notify_beat_s': (
        'Laufzeit-Datei schreiben alle', 'Write the uptime file every', 'Looptijdbestand schrijven elke',
        'Écrire le fichier de durée toutes les', 'Zapisovat soubor doby běhu každých', 'Zapis pliku czasu pracy co',
        'Gravar o ficheiro de tempo a cada', 'Scrivere il file di uptime ogni', 'Запись файла времени работы каждые',
        'Запис файлу часу роботи кожні', 'Escribir el archivo de uptime cada'),
    'sd_notify_beat_s_tip': (
        'So oft schreiben die Benachrichtigungen ihre Laufzeit-Datei (nur im SD-Modus).',
        'This often the notifications write their uptime file (SD mode only).',
        'Zo vaak schrijven de meldingen hun looptijdbestand (alleen in SD-modus).',
        'Fréquence d\'écriture du fichier de durée des notifications (mode SD seulement).',
        'Tak často zapisují oznámení svůj soubor doby běhu (jen v režimu SD).',
        'Tak często powiadomienia zapisują swój plik czasu pracy (tylko w trybie SD).',
        'Com esta frequência as notificações gravam o seu ficheiro de tempo (só no modo SD).',
        'Così spesso le notifiche scrivono il loro file di uptime (solo in modalità SD).',
        'Так часто уведомления пишут свой файл времени работы (только в режиме SD).',
        'Так часто сповіщення пишуть свій файл часу роботи (лише в режимі SD).',
        'Con esta frecuencia las notificaciones escriben su archivo de uptime (solo en modo SD).'),
    'sd_fwd_paths_days': (
        'BBS-Forward-Wege aufbewahren', 'Keep BBS forward paths', 'BBS-forwardpaden bewaren',
        'Garder les chemins de forward BBS', 'Uchovat forwardové cesty BBS', 'Trzymaj ścieżki forward BBS',
        'Guardar caminhos de forward BBS', 'Conservare i percorsi forward BBS', 'Хранить пути форварда BBS',
        'Зберігати шляхи форварду BBS', 'Conservar rutas de forward BBS'),
    'sd_fwd_paths_days_tip': (
        'Gelernte Forward-Wege, die so lange nicht mehr gesehen wurden, löscht der Nachtjob (immer, auch ohne '
        'SD-Modus).',
        'Learnt forward paths not seen for this long are deleted by the night job (always, also without SD mode).',
        'Geleerde forwardpaden die zo lang niet gezien zijn, wist de nachttaak (altijd, ook zonder SD-modus).',
        'Les chemins de forward appris non vus depuis ce temps sont effacés par la tâche nocturne (toujours, même '
        'sans mode SD).',
        'Naučené forwardové cesty neviděné tak dlouho maže noční úloha (vždy, i bez režimu SD).',
        'Poznane ścieżki forward niewidziane tak długo usuwa zadanie nocne (zawsze, także bez trybu SD).',
        'Caminhos de forward aprendidos não vistos há este tempo são apagados pela tarefa noturna (sempre, também '
        'sem modo SD).',
        'I percorsi forward appresi non visti da tanto vengono cancellati dall\'attività notturna (sempre, anche '
        'senza modalità SD).',
        'Изученные пути форварда, не виденные так долго, удаляет ночное задание (всегда, и без режима SD).',
        'Вивчені шляхи форварду, не бачені так довго, видаляє нічне завдання (завжди, і без режиму SD).',
        'Las rutas de forward aprendidas no vistas en tanto tiempo las borra la tarea nocturna (siempre, también '
        'sin modo SD).'),
    'sd_state_line': (
        'Jetzt: {state} ({detail})', 'Now: {state} ({detail})', 'Nu: {state} ({detail})',
        'Maintenant : {state} ({detail})', 'Nyní: {state} ({detail})', 'Teraz: {state} ({detail})',
        'Agora: {state} ({detail})', 'Ora: {state} ({detail})', 'Сейчас: {state} ({detail})',
        'Зараз: {state} ({detail})', 'Ahora: {state} ({detail})'),
    'sd_state_unknown': (
        'Jetzt: unbekannt (keine Antwort vom Kern)', 'Now: unknown (no answer from the core)',
        'Nu: onbekend (geen antwoord van de kern)', 'Maintenant : inconnu (pas de réponse du noyau)',
        'Nyní: neznámo (jádro neodpovídá)', 'Teraz: nieznany (brak odpowiedzi rdzenia)',
        'Agora: desconhecido (sem resposta do núcleo)', 'Ora: sconosciuto (nessuna risposta dal core)',
        'Сейчас: неизвестно (ядро не отвечает)', 'Зараз: невідомо (ядро не відповідає)',
        'Ahora: desconocido (sin respuesta del núcleo)'),
    'sd_state_active': ('aktiv', 'active', 'actief', 'actif', 'aktivní', 'aktywny', 'ativo', 'attivo', 'активен',
                        'активний', 'activo'),
    'sd_state_off': ('aus', 'off', 'uit', 'désactivé', 'vypnuto', 'wyłączony', 'desligado', 'disattivo', 'выключен',
                     'вимкнений', 'desactivado'),
    'sd_state_detected': (
        'erkannt: {what}', 'detected: {what}', 'herkend: {what}', 'détecté : {what}', 'rozpoznáno: {what}',
        'wykryto: {what}', 'detetado: {what}', 'rilevato: {what}', 'обнаружено: {what}', 'виявлено: {what}',
        'detectado: {what}'),
    'sd_state_set': (
        'so eingestellt', 'as set', 'zo ingesteld', 'tel que réglé', 'takto nastaveno', 'tak ustawiono',
        'como definido', 'come impostato', 'так настроено', 'так налаштовано', 'según el ajuste'),
    'sd_reason_pi': ('Raspberry Pi',) * 11,
    'sd_reason_unknown': (
        'keine SD-Karte', 'no SD card', 'geen SD-kaart', 'pas de carte SD', 'žádná SD karta', 'brak karty SD',
        'nenhum cartão SD', 'nessuna scheda SD', 'нет SD-карты', 'немає SD-картки', 'ninguna tarjeta SD'),
    'sd_reason_removable': (
        'USB-Stick {dev}', 'USB stick {dev}', 'USB-stick {dev}', 'clé USB {dev}', 'USB disk {dev}',
        'pendrive {dev}', 'pen USB {dev}', 'chiavetta USB {dev}', 'USB-флешка {dev}', 'USB-флешка {dev}',
        'memoria USB {dev}'),
    'sd_hint_restart': (
        'Änderungen wirken nach einem Neustart von PoPT. Die Takte gelten nur, solange der SD-Modus aktiv ist; die '
        'Forward-Wege immer.',
        'Changes take effect after a restart of PoPT. The intervals apply only while the SD mode is active; the '
        'forward paths always.',
        'Wijzigingen werken na een herstart van PoPT. De intervallen gelden alleen zolang de SD-modus actief is; '
        'de forwardpaden altijd.',
        'Les modifications prennent effet après un redémarrage de PoPT. Les intervalles ne valent que si le mode '
        'SD est actif ; les chemins de forward toujours.',
        'Změny platí po restartu PoPT. Intervaly platí jen při aktivním režimu SD; forwardové cesty vždy.',
        'Zmiany działają po restarcie PoPT. Interwały obowiązują tylko przy aktywnym trybie SD; ścieżki forward '
        'zawsze.',
        'As alterações aplicam-se após reiniciar o PoPT. Os intervalos só valem com o modo SD ativo; os caminhos '
        'de forward sempre.',
        'Le modifiche valgono dopo un riavvio di PoPT. Gli intervalli valgono solo con la modalità SD attiva; i '
        'percorsi forward sempre.',
        'Изменения действуют после перезапуска PoPT. Интервалы действуют только при активном режиме SD; пути '
        'форварда всегда.',
        'Зміни діють після перезапуску PoPT. Інтервали діють лише при активному режимі SD; шляхи форварду завжди.',
        'Los cambios se aplican tras reiniciar PoPT. Los intervalos solo valen con el modo SD activo; las rutas '
        'de forward siempre.'),
}


def _build() -> dict:
    for key, row in _ROWS.items():
        if len(row) != 11:
            raise ValueError(f'string_tab_db: {key} has {len(row)} languages, not 11')
    return dict(_ROWS)


STR_TABLE_DB = _build()
