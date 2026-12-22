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
}


def _build() -> dict:
    for key, row in _ROWS.items():
        if len(row) != 11:
            raise ValueError(f'string_tab_db: {key} has {len(row)} languages, not 11')
    return dict(_ROWS)


STR_TABLE_DB = _build()
