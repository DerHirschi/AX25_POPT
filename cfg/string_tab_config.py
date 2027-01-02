"""
DEV-Config GUI texts (settings tabs Export/Import (K6), General, F-Text and RX-Echo (K7)), merged into cfg/string_tab.STR_TABLE.

Prefix: cfg_. Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
DE/EN written by hand in _DE_EN; the other nine languages in _TR_CONFIG were translated by an
AI agent and keep placeholders ({}) and technical terms (JSON, PoPT, APRS-IS, MCast, GPIO).
A key missing in _TR_CONFIG falls back to the English text.
"""

_DE_EN = {
    'cfg_transfer_tab': ('Export/Import', 'Export/Import'),
    # ------------------------------------------------------------ export
    'cfg_export_title': ('Konfiguration exportieren', 'Export configuration'),
    'cfg_export_hint': ('Gewählte Bereiche als lesbare JSON-Datei speichern. Laufzeitdaten (MH-Liste, Verlauf, '
                        'APRS-Tabellen) werden nie exportiert.',
                        'Save the chosen sections as a readable JSON file. Runtime data (MH list, history, '
                        'APRS tables) is never exported.'),
    'cfg_all': ('Alle', 'All'),
    'cfg_none': ('Keine', 'None'),
    'cfg_with_secrets': ('Mit Geheimnissen (z. B. APRS-IS-Passcode)', 'With secrets (e.g. APRS-IS passcode)'),
    'cfg_secrets_warn': ('Die Datei enthält dann Passwörter im Klartext – nicht weitergeben!',
                         'The file then contains passwords in plain text – do not pass it on!'),
    'cfg_strip_addresses': ('Adressen entfernen (Hosts/IPs von Ports, Links, MCast)',
                            'Remove addresses (hosts/IPs of ports, links, MCast)'),
    'cfg_export_btn': ('Exportieren …', 'Export …'),
    'cfg_export_done': ('Exportiert: {}', 'Exported: {}'),
    # ------------------------------------------------------------ import
    'cfg_import_title': ('Konfiguration importieren', 'Import configuration'),
    'cfg_import_hint': ('Datei öffnen, Bereiche und Art wählen, Änderungen prüfen. Vorher wird automatisch gesichert.',
                        'Open a file, choose sections and mode, check the changes. A backup is made first.'),
    'cfg_modes_hint': ('zusammenführen: vorhandene Einträge bleiben, Werte aus der Datei gewinnen. ersetzen: Bereich wie '
                       'in der Datei. Stationen und Ports werden nie gelöscht. Nicht enthaltene Geheimnisse/Adressen '
                       'bleiben wie sie sind.',
                       'merge: existing entries stay, values from the file win. replace: section as in the file. '
                       'Stations and ports are never deleted. Secrets/addresses not in the file stay as they are.'),
    'cfg_open_btn': ('Datei öffnen …', 'Open file …'),
    'cfg_file_info': ('Datei: {} – erstellt {} mit PoPT {}', 'File: {} – created {} with PoPT {}'),
    'cfg_file_no_secrets': ('ohne Geheimnisse', 'without secrets'),
    'cfg_file_no_addresses': ('ohne Adressen', 'without addresses'),
    'cfg_file_ignored': ('Unbekannte Bereiche werden übersprungen: {}', 'Unknown sections are skipped: {}'),
    'cfg_col_section': ('Bereich', 'Section'),
    'cfg_col_mode': ('Art', 'Mode'),
    'cfg_col_changes': ('Änderungen', 'Changes'),
    'cfg_col_restart': ('Neustart', 'Restart'),
    'cfg_mode_merge': ('zusammenführen', 'merge'),
    'cfg_mode_replace': ('ersetzen', 'replace'),
    'cfg_no_changes': ('keine', 'none'),
    'cfg_restart_yes': ('nötig', 'needed'),
    'cfg_details_more': ('… und {} weitere', '… and {} more'),
    'cfg_import_btn': ('Importieren …', 'Import …'),
    'cfg_import_confirm_title': ('Import bestätigen', 'Confirm import'),
    'cfg_import_confirm': ('Diese Bereiche werden übernommen:\n{}\n\nVorher werden alle Konfigurationsdateien gesichert. '
                           'Nicht gespeicherte Änderungen in den anderen Tabs gehen verloren. Fortfahren?',
                           'These sections will be applied:\n{}\n\nAll config files are backed up first. '
                           'Unsaved changes in the other tabs are lost. Continue?'),
    'cfg_import_done': ('Import abgeschlossen. Sicherung: {}', 'Import done. Backup: {}'),
    'cfg_restart_hint': ('Stationen, Ports oder Netz geändert: Bitte PoPT neu starten.',
                         'Stations, ports or network changed: please restart PoPT.'),
    # pipe finding M10: local fields (files, devices, programs, network endpoints) are never imported
    'cfg_import_kept_local': ('Nicht übernommen, die lokalen Werte bleiben (Dateien, Geräte, Programme, '
                              'Netzadressen), bitte vor Ort prüfen: {}',
                              'Not taken, the local values stay (files, devices, programs, network addresses), '
                              'please check locally: {}'),
    # security rules (decision DEV-Koordination R27): the import takes a weaker mode, but says so
    'cfg_import_weaker': ('Schwächer als bisher eingestellt (übernommen), bitte vor Ort prüfen: {}',
                          'Weaker than set so far (taken), please check locally: {}'),
    'cfg_import_refused': ('Automations-Regeln nicht übernommen: {}',
                           'Automation rules not taken: {}'),
    # R63 (SECURITY-312): the rights block list of a file only adds blocks unless the sysop chooses otherwise
    'cfg_import_block_list': ('Rechte-Sperrliste: {} hinzu, {} entfernt.',
                              'Rights block list: {} added, {} removed.'),
    'cfg_import_block_list_remove': ('Sperrliste der Datei darf Sperren aufheben',
                                     'File block list may lift blocks'),
    'cfg_import_block_list_lift': ('Der Import hebt {} Sperre(n) der Rechte-Sperrliste auf. Wirklich fortfahren?',
                                   'The import lifts {} block(s) of the rights block list. Really continue?'),
    # ------------------------------------------------------------ errors
    'cfg_err_no_section': ('Kein Bereich gewählt.', 'No section chosen.'),
    'cfg_err_no_file': ('Keine Datei gewählt.', 'No file chosen.'),
    'cfg_err_write': ('Datei konnte nicht geschrieben werden: {}', 'Could not write the file: {}'),
    'cfg_err_read': ('Datei konnte nicht gelesen werden: {}', 'Could not read the file: {}'),
    'cfg_err_invalid': ('Datei kann nicht verwendet werden: {}', 'File cannot be used: {}'),
    # ------------------------------------------------------------ sections (cfg/cfg_transfer.SECTIONS)
    'cfg_sec_stations': ('Stationen', 'Stations'),
    'cfg_sec_ports': ('Ports', 'Ports'),
    'cfg_sec_beacons': ('Baken', 'Beacons'),
    'cfg_sec_digi': ('Digipeater', 'Digipeater'),
    'cfg_sec_dualport': ('Dual-Port', 'Dual port'),
    'cfg_sec_pipes': ('Pipes', 'Pipes'),
    'cfg_sec_mcast': ('MCast', 'MCast'),
    'cfg_sec_bbs': ('BBS/PMS', 'BBS/PMS'),
    'cfg_sec_aprs': ('APRS', 'APRS'),
    'cfg_sec_routing': ('Routing', 'Routing'),
    'cfg_sec_security': ('Sicherheit', 'Security'),
    'cfg_sec_rights': ('Rechte/PRP', 'Rights/PRP'),
    'cfg_sec_gpio': ('GPIO/1-Wire', 'GPIO/1-Wire'),
    'cfg_sec_automation': ('Automationsregeln', 'Automation rules'),
    'cfg_sec_extproc': ('Externe Programme (Direwolf)', 'External programs (Direwolf)'),
    'cfg_sec_gui': ('Oberfläche', 'User interface'),
    'cfg_sec_general': ('Allgemein', 'General'),
    'cfg_sec_database': ('Datenbank', 'Database'),
    'cfg_sec_web': ('Web-Oberfläche', 'Web interface'),
    'cfg_sec_notify': ('Benachrichtigungen', 'Notifications'),
    'cfg_sec_mqtt': ('MQTT / Home Assistant', 'MQTT / Home Assistant'),
}

# NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_TR_CONFIG = {
    'cfg_sec_remote_system': ('Systeemtoegang', 'Accès système', 'Systémový přístup', 'Dostęp systemowy',
                              'Acesso ao sistema', 'Accesso al sistema', 'Системный доступ', 'Системний доступ',
                              'Acceso al sistema'),
    'cfg_remote_system': ('Via het netwerk is dit pad er een op de computer van de kern, niet op deze. Bestanden '
                          'kiezen gaat hier niet; de kern neemt het veld alleen aan met zijn schakelaar '
                          '"systeemtoegang".',
                          'Par le réseau, ce chemin est celui de l’ordinateur du cœur, pas de celui-ci. Le choix '
                          'de fichier n’est pas possible ici ; le cœur n’accepte le champ qu’avec son '
                          'interrupteur « accès système ».',
                          'Přes síť je tato cesta na počítači jádra, ne na tomto. Výběr souboru zde nejde; jádro '
                          'pole přijme jen se svým přepínačem „systémový přístup“.',
                          'Przez sieć ta ścieżka dotyczy komputera rdzenia, nie tego. Wybór pliku tu nie działa; '
                          'rdzeń przyjmie pole tylko ze swoim przełącznikiem „dostęp systemowy”.',
                          'Pela rede, este caminho é do computador do núcleo, não deste. A escolha de ficheiro '
                          'não funciona aqui; o núcleo só aceita o campo com o seu interruptor "acesso ao '
                          'sistema".',
                          'Tramite rete questo percorso è sul computer del nucleo, non su questo. La scelta del '
                          'file qui non funziona; il nucleo accetta il campo solo con il suo interruttore '
                          '"accesso al sistema".',
                          'По сети этот путь относится к компьютеру ядра, а не к этому. Выбор файла здесь '
                          'невозможен; ядро примет поле только со своим переключателем «системный доступ».',
                          'Через мережу цей шлях стосується комп’ютера ядра, а не цього. Вибір файлу тут '
                          'неможливий; ядро прийме поле лише зі своїм перемикачем «системний доступ».',
                          'Por la red, esta ruta es del ordenador del núcleo, no de este. La selección de '
                          'archivo no funciona aquí; el núcleo solo acepta el campo con su interruptor "acceso '
                          'al sistema".'),
    'cfg_remote_ports': ('Via het netwerk: de seriële poorten van de kerncomputer zijn hier niet op te vragen - '
                         'naam met de hand invullen.',
                         'Par le réseau : les ports série de l’ordinateur du cœur ne peuvent pas être listés '
                         'ici - saisir le nom à la main.',
                         'Přes síť: sériová rozhraní počítače jádra zde nelze zjistit - zadejte název ručně.',
                         'Przez sieć: portów szeregowych komputera rdzenia nie można tu odczytać - wpisz nazwę '
                         'ręcznie.',
                         'Pela rede: as portas série do computador do núcleo não podem ser listadas aqui - '
                         'escreva o nome à mão.',
                         'Tramite rete: le porte seriali del computer del nucleo non sono elencabili qui - '
                         'inserire il nome a mano.',
                         'По сети: последовательные порты компьютера ядра здесь не получить - введите имя '
                         'вручную.',
                         'Через мережу: послідовні порти комп’ютера ядра тут не отримати - введіть назву '
                         'вручну.',
                         'Por la red: los puertos serie del ordenador del núcleo no se pueden listar aquí - '
                         'escriba el nombre a mano.'),
    'cfg_result_unknown': ('Instellingen: geen antwoord voor "{}" - resultaat onbekend. De huidige stand wordt '
                           'opnieuw geladen, controleer hem.',
                           'Paramètres : pas de réponse pour « {} » - résultat inconnu. L’état actuel est '
                           'rechargé, veuillez le vérifier.',
                           'Nastavení: pro „{}“ nepřišla odpověď - výsledek neznámý. Aktuální stav se načte '
                           'znovu, zkontrolujte jej.',
                           'Ustawienia: brak odpowiedzi dla „{}” - wynik nieznany. Bieżący stan zostanie '
                           'wczytany ponownie, sprawdź go.',
                           'Definições: sem resposta para "{}" - resultado desconhecido. O estado atual é '
                           'recarregado, verifique-o.',
                           'Impostazioni: nessuna risposta per "{}" - risultato sconosciuto. Lo stato attuale '
                           'viene ricaricato, controllalo.',
                           'Настройки: нет ответа для «{}» - результат неизвестен. Текущее состояние '
                           'загружается заново, проверьте его.',
                           'Налаштування: немає відповіді для «{}» - результат невідомий. Поточний стан '
                           'завантажується знову, перевірте його.',
                           'Ajustes: sin respuesta para "{}" - resultado desconocido. El estado actual se '
                           'vuelve a cargar, compruébelo.'),
    'cfg_export_title': ('Configuratie exporteren', 'Exporter la configuration', 'Exportovat konfiguraci',
                         'Eksportuj konfigurację', 'Exportar configuração', 'Esporta configurazione',
                         'Экспорт конфигурации', 'Експорт конфігурації', 'Exportar configuración'),
    'cfg_export_hint': ('Gekozen onderdelen opslaan als leesbaar JSON-bestand. Looptijdgegevens (MH-lijst, '
                        'geschiedenis, APRS-tabellen) worden nooit geëxporteerd.',
                        'Enregistrer les sections choisies dans un fichier JSON lisible. Les données d’exécution '
                        '(liste MH, historique, tables APRS) ne sont jamais exportées.',
                        'Uložit vybrané oblasti jako čitelný soubor JSON. Provozní data (seznam MH, historie, '
                        'tabulky APRS) se nikdy neexportují.',
                        'Zapisz wybrane obszary jako czytelny plik JSON. Dane bieżące (lista MH, historia, '
                        'tabele APRS) nigdy nie są eksportowane.',
                        'Guardar as secções escolhidas num ficheiro JSON legível. Dados de execução (lista MH, '
                        'histórico, tabelas APRS) nunca são exportados.',
                        'Salva le sezioni scelte in un file JSON leggibile. I dati di esecuzione (lista MH, '
                        'cronologia, tabelle APRS) non vengono mai esportati.',
                        'Сохранить выбранные разделы в читаемый файл JSON. Рабочие данные (список MH, история, '
                        'таблицы APRS) никогда не экспортируются.',
                        'Зберегти вибрані розділи в читабельний файл JSON. Робочі дані (список MH, історія, '
                        'таблиці APRS) ніколи не експортуються.',
                        'Guardar las secciones elegidas en un archivo JSON legible. Los datos de ejecución '
                        '(lista MH, historial, tablas APRS) nunca se exportan.'),
    'cfg_all': ('Alle', 'Tout', 'Vše', 'Wszystkie', 'Todas', 'Tutte', 'Все', 'Усі', 'Todas'),
    'cfg_none': ('Geen', 'Aucune', 'Nic', 'Żadne', 'Nenhuma', 'Nessuna', 'Ни одного', 'Жодного', 'Ninguna'),
    'cfg_with_secrets': ('Met geheimen (bijv. APRS-IS-passcode)', 'Avec secrets (p. ex. passcode APRS-IS)',
                         'S tajnými údaji (např. passcode APRS-IS)', 'Z sekretami (np. passcode APRS-IS)',
                         'Com segredos (p. ex. passcode APRS-IS)', 'Con segreti (es. passcode APRS-IS)',
                         'С секретами (напр. пасскод APRS-IS)', 'Із секретами (напр. пасскод APRS-IS)',
                         'Con secretos (p. ej. passcode APRS-IS)'),
    'cfg_secrets_warn': ('Het bestand bevat dan wachtwoorden in leesbare tekst – niet doorgeven!',
                         'Le fichier contient alors des mots de passe en clair – ne pas le transmettre !',
                         'Soubor pak obsahuje hesla v čitelné podobě – nepředávat dál!',
                         'Plik zawiera wtedy hasła jawnym tekstem – nie przekazywać!',
                         'O ficheiro contém então senhas em texto simples – não partilhar!',
                         'Il file contiene allora password in chiaro – non condividerlo!',
                         'Файл тогда содержит пароли открытым текстом – не передавать!',
                         'Файл тоді містить паролі відкритим текстом – не передавати!',
                         'El archivo contiene entonces contraseñas en texto plano – ¡no compartirlo!'),
    'cfg_strip_addresses': ('Adressen verwijderen (hosts/IP’s van poorten, links, MCast)',
                            'Supprimer les adresses (hôtes/IP des ports, liens, MCast)',
                            'Odstranit adresy (hostitelé/IP portů, linků, MCast)',
                            'Usuń adresy (hosty/IP portów, łączy, MCast)',
                            'Remover endereços (hosts/IP de portas, ligações, MCast)',
                            'Rimuovi indirizzi (host/IP di porte, collegamenti, MCast)',
                            'Удалить адреса (хосты/IP портов, линков, MCast)',
                            'Видалити адреси (хости/IP портів, лінків, MCast)',
                            'Quitar direcciones (hosts/IP de puertos, enlaces, MCast)'),
    'cfg_export_btn': ('Exporteren …', 'Exporter …', 'Exportovat …', 'Eksportuj …', 'Exportar …', 'Esporta …',
                       'Экспорт …', 'Експорт …', 'Exportar …'),
    'cfg_export_done': ('Geëxporteerd: {}', 'Exporté : {}', 'Exportováno: {}', 'Wyeksportowano: {}', 'Exportado: {}',
                        'Esportato: {}', 'Экспортировано: {}', 'Експортовано: {}', 'Exportado: {}'),
    'cfg_import_title': ('Configuratie importeren', 'Importer la configuration', 'Importovat konfiguraci',
                         'Importuj konfigurację', 'Importar configuração', 'Importa configurazione',
                         'Импорт конфигурации', 'Імпорт конфігурації', 'Importar configuración'),
    'cfg_import_hint': ('Bestand openen, onderdelen en wijze kiezen, wijzigingen controleren. Eerst wordt automatisch '
                        'een back-up gemaakt.',
                        'Ouvrir un fichier, choisir sections et mode, vérifier les modifications. Une sauvegarde est '
                        'faite d’abord.',
                        'Otevřít soubor, vybrat oblasti a způsob, zkontrolovat změny. Nejprve se vytvoří záloha.',
                        'Otwórz plik, wybierz obszary i tryb, sprawdź zmiany. Najpierw tworzona jest kopia.',
                        'Abrir ficheiro, escolher secções e modo, verificar alterações. Primeiro é feita uma cópia.',
                        'Apri un file, scegli sezioni e modalità, controlla le modifiche. Prima viene fatto un backup.',
                        'Открыть файл, выбрать разделы и режим, проверить изменения. Сначала создаётся резервная копия.',
                        'Відкрити файл, вибрати розділи й режим, перевірити зміни. Спершу створюється резервна копія.',
                        'Abrir archivo, elegir secciones y modo, revisar cambios. Primero se hace una copia.'),
    'cfg_modes_hint': ('samenvoegen: bestaande items blijven, waarden uit het bestand winnen. vervangen: onderdeel zoals '
                       'in het bestand. Stations en poorten worden nooit verwijderd. Ontbrekende geheimen/adressen '
                       'blijven ongewijzigd.',
                       'fusionner : les entrées existantes restent, les valeurs du fichier l’emportent. remplacer : '
                       'section comme dans le fichier. Stations et ports ne sont jamais supprimés. Les secrets/adresses '
                       'absents restent inchangés.',
                       'sloučit: stávající položky zůstanou, platí hodnoty ze souboru. nahradit: oblast jako v souboru. '
                       'Stanice a porty se nikdy nemažou. Chybějící tajné údaje/adresy zůstanou beze změny.',
                       'scal: istniejące wpisy zostają, wygrywają wartości z pliku. zastąp: obszar jak w pliku. '
                       'Stacje i porty nigdy nie są usuwane. Brakujące sekrety/adresy pozostają bez zmian.',
                       'juntar: entradas existentes ficam, valores do ficheiro prevalecem. substituir: secção como no '
                       'ficheiro. Estações e portas nunca são apagadas. Segredos/endereços em falta ficam como estão.',
                       'unisci: le voci esistenti restano, vincono i valori del file. sostituisci: sezione come nel '
                       'file. Stazioni e porte non vengono mai cancellate. Segreti/indirizzi mancanti restano invariati.',
                       'объединить: существующие записи остаются, значения из файла важнее. заменить: раздел как в '
                       'файле. Станции и порты никогда не удаляются. Отсутствующие секреты/адреса не меняются.',
                       'об’єднати: наявні записи лишаються, значення з файлу важливіші. замінити: розділ як у файлі. '
                       'Станції та порти ніколи не видаляються. Відсутні секрети/адреси не змінюються.',
                       'combinar: las entradas existentes se mantienen, ganan los valores del archivo. reemplazar: '
                       'sección como en el archivo. Estaciones y puertos nunca se borran. Secretos/direcciones que '
                       'falten no cambian.'),
    'cfg_open_btn': ('Bestand openen …', 'Ouvrir un fichier …', 'Otevřít soubor …', 'Otwórz plik …',
                     'Abrir ficheiro …', 'Apri file …', 'Открыть файл …', 'Відкрити файл …', 'Abrir archivo …'),
    'cfg_file_info': ('Bestand: {} – gemaakt {} met PoPT {}', 'Fichier : {} – créé {} avec PoPT {}',
                      'Soubor: {} – vytvořen {} v PoPT {}', 'Plik: {} – utworzony {} w PoPT {}',
                      'Ficheiro: {} – criado {} com PoPT {}', 'File: {} – creato {} con PoPT {}',
                      'Файл: {} – создан {} в PoPT {}', 'Файл: {} – створено {} у PoPT {}',
                      'Archivo: {} – creado {} con PoPT {}'),
    'cfg_file_no_secrets': ('zonder geheimen', 'sans secrets', 'bez tajných údajů', 'bez sekretów', 'sem segredos',
                            'senza segreti', 'без секретов', 'без секретів', 'sin secretos'),
    'cfg_file_no_addresses': ('zonder adressen', 'sans adresses', 'bez adres', 'bez adresów', 'sem endereços',
                              'senza indirizzi', 'без адресов', 'без адрес', 'sin direcciones'),
    'cfg_file_ignored': ('Onbekende onderdelen worden overgeslagen: {}', 'Sections inconnues ignorées : {}',
                         'Neznámé oblasti se přeskočí: {}', 'Nieznane obszary są pomijane: {}',
                         'Secções desconhecidas são ignoradas: {}', 'Sezioni sconosciute vengono saltate: {}',
                         'Неизвестные разделы пропускаются: {}', 'Невідомі розділи пропускаються: {}',
                         'Se omiten secciones desconocidas: {}'),
    'cfg_col_section': ('Onderdeel', 'Section', 'Oblast', 'Obszar', 'Secção', 'Sezione', 'Раздел', 'Розділ', 'Sección'),
    'cfg_col_mode': ('Wijze', 'Mode', 'Způsob', 'Tryb', 'Modo', 'Modalità', 'Режим', 'Режим', 'Modo'),
    'cfg_col_changes': ('Wijzigingen', 'Modifications', 'Změny', 'Zmiany', 'Alterações', 'Modifiche', 'Изменения',
                        'Зміни', 'Cambios'),
    'cfg_col_restart': ('Herstart', 'Redémarrage', 'Restart', 'Restart', 'Reinício', 'Riavvio', 'Перезапуск',
                        'Перезапуск', 'Reinicio'),
    'cfg_mode_merge': ('samenvoegen', 'fusionner', 'sloučit', 'scal', 'juntar', 'unisci', 'объединить', 'об’єднати',
                       'combinar'),
    'cfg_mode_replace': ('vervangen', 'remplacer', 'nahradit', 'zastąp', 'substituir', 'sostituisci', 'заменить',
                         'замінити', 'reemplazar'),
    'cfg_no_changes': ('geen', 'aucune', 'žádné', 'brak', 'nenhuma', 'nessuna', 'нет', 'немає', 'ninguno'),
    'cfg_restart_yes': ('nodig', 'nécessaire', 'nutný', 'wymagany', 'necessário', 'necessario', 'нужен', 'потрібен',
                        'necesario'),
    'cfg_details_more': ('… en {} meer', '… et {} de plus', '… a dalších {}', '… i {} więcej', '… e mais {}',
                         '… e altre {}', '… и ещё {}', '… і ще {}', '… y {} más'),
    'cfg_import_btn': ('Importeren …', 'Importer …', 'Importovat …', 'Importuj …', 'Importar …', 'Importa …',
                       'Импорт …', 'Імпорт …', 'Importar …'),
    'cfg_import_confirm_title': ('Import bevestigen', 'Confirmer l’import', 'Potvrdit import', 'Potwierdź import',
                                 'Confirmar importação', 'Conferma importazione', 'Подтвердить импорт',
                                 'Підтвердити імпорт', 'Confirmar importación'),
    'cfg_import_confirm': ('Deze onderdelen worden overgenomen:\n{}\n\nEerst worden alle configuratiebestanden '
                           'opgeslagen als back-up. Niet opgeslagen wijzigingen in de andere tabbladen gaan verloren. '
                           'Doorgaan?',
                           'Ces sections seront appliquées :\n{}\n\nTous les fichiers de configuration sont d’abord '
                           'sauvegardés. Les modifications non enregistrées des autres onglets sont perdues. Continuer ?',
                           'Tyto oblasti budou převzaty:\n{}\n\nNejprve se zálohují všechny konfigurační soubory. '
                           'Neuložené změny v ostatních kartách se ztratí. Pokračovat?',
                           'Te obszary zostaną przejęte:\n{}\n\nNajpierw zapisywana jest kopia wszystkich plików '
                           'konfiguracji. Niezapisane zmiany w innych kartach przepadną. Kontynuować?',
                           'Estas secções serão aplicadas:\n{}\n\nPrimeiro é feita cópia de todos os ficheiros de '
                           'configuração. Alterações não guardadas nos outros separadores perdem-se. Continuar?',
                           'Queste sezioni verranno applicate:\n{}\n\nPrima viene fatto il backup di tutti i file di '
                           'configurazione. Le modifiche non salvate nelle altre schede vanno perse. Continuare?',
                           'Будут применены разделы:\n{}\n\nСначала сохраняются копии всех файлов конфигурации. '
                           'Несохранённые изменения в других вкладках будут потеряны. Продолжить?',
                           'Буде застосовано розділи:\n{}\n\nСпершу зберігаються копії всіх файлів конфігурації. '
                           'Незбережені зміни в інших вкладках буде втрачено. Продовжити?',
                           'Se aplicarán estas secciones:\n{}\n\nAntes se copian todos los archivos de configuración. '
                           'Los cambios sin guardar en las otras pestañas se pierden. ¿Continuar?'),
    'cfg_import_kept_local': ('Niet overgenomen, de lokale waarden blijven (bestanden, apparaten, programma’s, '
                              'netwerkadressen), controleer ter plaatse: {}',
                              'Non repris, les valeurs locales restent (fichiers, périphériques, programmes, '
                              'adresses réseau), veuillez vérifier sur place : {}',
                              'Nepřevzato, zůstávají místní hodnoty (soubory, zařízení, programy, síťové adresy), '
                              'zkontrolujte prosím na místě: {}',
                              'Nie przejęto, zostają wartości lokalne (pliki, urządzenia, programy, adresy sieciowe), '
                              'sprawdź na miejscu: {}',
                              'Não importado, ficam os valores locais (ficheiros, dispositivos, programas, '
                              'endereços de rede), verifique no local: {}',
                              'Non importato, restano i valori locali (file, dispositivi, programmi, indirizzi di rete), '
                              'verificare sul posto: {}',
                              'Не перенесено, остаются локальные значения (файлы, устройства, программы, '
                              'сетевые адреса), проверьте на месте: {}',
                              'Не перенесено, залишаються локальні значення (файли, пристрої, програми, '
                              'мережеві адреси), перевірте на місці: {}',
                              'No importado, se mantienen los valores locales (archivos, dispositivos, programas, '
                              'direcciones de red), compruébelo en el sitio: {}'),
    'cfg_import_weaker': ('Zwakker dan tot nu toe ingesteld (overgenomen), controleer ter plaatse: {}',
                          'Plus faible que le réglage actuel (repris), veuillez vérifier sur place : {}',
                          'Slabší než dosavadní nastavení (převzato), zkontrolujte prosím na místě: {}',
                          'Słabsze niż dotychczasowe ustawienie (przejęte), sprawdź na miejscu: {}',
                          'Mais fraco do que a definição atual (importado), verifique no local: {}',
                          'Più debole dell’impostazione attuale (importato), verificare sul posto: {}',
                          'Слабее, чем было настроено (перенесено), проверьте на месте: {}',
                          'Слабше, ніж було налаштовано (перенесено), перевірте на місці: {}',
                          'Más débil que el ajuste actual (importado), compruébelo en el sitio: {}'),
    'cfg_import_refused': ('Automatiseringsregels niet overgenomen: {}',
                           'Règles d’automatisation non reprises : {}',
                           'Pravidla automatizace nepřevzata: {}',
                           'Reguły automatyzacji nie przejęte: {}',
                           'Regras de automação não importadas: {}',
                           'Regole di automazione non importate: {}',
                           'Правила автоматизации не перенесены: {}',
                           'Правила автоматизації не перенесено: {}',
                           'Reglas de automatización no importadas: {}'),
    'cfg_import_done': ('Import voltooid. Back-up: {}', 'Import terminé. Sauvegarde : {}', 'Import dokončen. Záloha: {}',
                        'Import zakończony. Kopia: {}', 'Importação concluída. Cópia: {}',
                        'Importazione completata. Backup: {}', 'Импорт завершён. Копия: {}',
                        'Імпорт завершено. Копія: {}', 'Importación terminada. Copia: {}'),
    'cfg_restart_hint': ('Stations, poorten of netwerk gewijzigd: start PoPT opnieuw.',
                         'Stations, ports ou réseau modifiés : veuillez redémarrer PoPT.',
                         'Změněny stanice, porty nebo síť: restartujte prosím PoPT.',
                         'Zmieniono stacje, porty lub sieć: uruchom ponownie PoPT.',
                         'Estações, portas ou rede alteradas: reinicie o PoPT.',
                         'Stazioni, porte o rete modificate: riavviare PoPT.',
                         'Изменены станции, порты или сеть: перезапустите PoPT.',
                         'Змінено станції, порти або мережу: перезапустіть PoPT.',
                         'Estaciones, puertos o red cambiados: reinicie PoPT.'),
    'cfg_err_no_section': ('Geen onderdeel gekozen.', 'Aucune section choisie.', 'Nevybrána žádná oblast.',
                           'Nie wybrano obszaru.', 'Nenhuma secção escolhida.', 'Nessuna sezione scelta.',
                           'Раздел не выбран.', 'Розділ не вибрано.', 'Ninguna sección elegida.'),
    'cfg_err_no_file': ('Geen bestand gekozen.', 'Aucun fichier choisi.', 'Nevybrán žádný soubor.',
                        'Nie wybrano pliku.', 'Nenhum ficheiro escolhido.', 'Nessun file scelto.',
                        'Файл не выбран.', 'Файл не вибрано.', 'Ningún archivo elegido.'),
    'cfg_err_write': ('Bestand kon niet worden geschreven: {}', 'Impossible d’écrire le fichier : {}',
                      'Soubor nelze zapsat: {}', 'Nie można zapisać pliku: {}', 'Não foi possível gravar o ficheiro: {}',
                      'Impossibile scrivere il file: {}', 'Не удалось записать файл: {}', 'Не вдалося записати файл: {}',
                      'No se pudo escribir el archivo: {}'),
    'cfg_err_read': ('Bestand kon niet worden gelezen: {}', 'Impossible de lire le fichier : {}',
                     'Soubor nelze přečíst: {}', 'Nie można odczytać pliku: {}', 'Não foi possível ler o ficheiro: {}',
                     'Impossibile leggere il file: {}', 'Не удалось прочитать файл: {}', 'Не вдалося прочитати файл: {}',
                     'No se pudo leer el archivo: {}'),
    'cfg_err_invalid': ('Bestand kan niet worden gebruikt: {}', 'Fichier inutilisable : {}', 'Soubor nelze použít: {}',
                        'Pliku nie można użyć: {}', 'O ficheiro não pode ser usado: {}', 'Il file non può essere usato: {}',
                        'Файл нельзя использовать: {}', 'Файл не можна використати: {}',
                        'El archivo no se puede usar: {}'),
    'cfg_sec_stations': ('Stations', 'Stations', 'Stanice', 'Stacje', 'Estações', 'Stazioni', 'Станции', 'Станції',
                         'Estaciones'),
    'cfg_sec_ports': ('Poorten', 'Ports', 'Porty', 'Porty', 'Portas', 'Porte', 'Порты', 'Порти', 'Puertos'),
    'cfg_sec_beacons': ('Bakens', 'Balises', 'Majáky', 'Beacony', 'Balizas', 'Beacon', 'Маяки', 'Маяки', 'Balizas'),
    'cfg_sec_dualport': ('Dual-poort', 'Port double', 'Dual port', 'Port podwójny', 'Porta dupla', 'Porta doppia',
                         'Двойной порт', 'Подвійний порт', 'Puerto doble'),
    'cfg_sec_security': ('Beveiliging', 'Sécurité', 'Zabezpečení', 'Bezpieczeństwo', 'Segurança', 'Sicurezza',
                         'Безопасность', 'Безпека', 'Seguridad'),
    'cfg_sec_rights': ('Rechten/PRP', 'Droits/PRP', 'Práva/PRP', 'Uprawnienia/PRP', 'Direitos/PRP', 'Diritti/PRP',
                       'Права/PRP', 'Права/PRP', 'Derechos/PRP'),
    'cfg_sec_gui': ('Gebruikersinterface', 'Interface', 'Rozhraní', 'Interfejs', 'Interface', 'Interfaccia',
                    'Интерфейс', 'Інтерфейс', 'Interfaz'),
    'cfg_sec_general': ('Algemeen', 'Général', 'Obecné', 'Ogólne', 'Geral', 'Generale', 'Общие', 'Загальні',
                        'General'),
    'cfg_sec_extproc': ('Externe programma\'s (Direwolf)', 'Programmes externes (Direwolf)',
                        'Externí programy (Direwolf)', 'Programy zewnętrzne (Direwolf)',
                        'Programas externos (Direwolf)', 'Programmi esterni (Direwolf)',
                        'Внешние программы (Direwolf)', 'Зовнішні програми (Direwolf)',
                        'Programas externos (Direwolf)'),
    'cfg_sec_database': ('Database', 'Base de données', 'Databáze', 'Baza danych', 'Banco de dados',
                         'Database', 'База данных', 'База даних', 'Base de datos'),
    'cfg_sec_web': ('Webinterface', 'Interface web', 'Webové rozhraní', 'Interfejs WWW', 'Interface web',
                    'Interfaccia web', 'Веб-интерфейс', 'Веб-інтерфейс', 'Interfaz web'),
    'cfg_sec_notify': ('Meldingen', 'Notifications', 'Oznámení', 'Powiadomienia', 'Notificações', 'Notifiche',
                       'Уведомления', 'Сповіщення', 'Notificaciones'),
    'cfg_sec_mqtt': ('MQTT / Home Assistant',) * 9,
}


_DE_EN_GENERAL = {
    # ------------------------------------------------------------ tab General (K7)
    'cfg_gen_location': ('Sprache und Standort', 'Language and location'),
    'cfg_gen_language': ('Sprache', 'Language'),
    'cfg_gen_qth': ('QTH', 'QTH'),
    'cfg_gen_locator': ('Locator', 'Locator'),
    'cfg_gen_locator_hint': ('Maidenhead-Locator mit 4, 6 oder 8 Zeichen, z. B. JO31 oder JO31NF.',
                             'Maidenhead locator with 4, 6 or 8 characters, e.g. JO31 or JO31NF.'),
    'cfg_gen_units': ('Einheiten', 'Units'),
    'cfg_gen_unit_system': ('Maßsystem', 'Unit system'),
    'cfg_gen_metric': ('metrisch (km, m, °C, hPa)', 'metric (km, m, °C, hPa)'),
    'cfg_gen_imperial': ('imperial (mi, ft, °F, inHg)', 'imperial (mi, ft, °F, inHg)'),
    'cfg_gen_wind_unit': ('Windgeschwindigkeit', 'Wind speed'),
    'cfg_gen_wind_auto': ('wie Maßsystem', 'like unit system'),
    'cfg_gen_units_hint': ('Gilt für Anzeigen wie Entfernung, Höhe und Wetter. Gespeichert wird immer metrisch.',
                           'Used for displays like distance, altitude and weather. Values are always stored metric.'),
    'cfg_gen_display': ('Darstellung', 'Display'),
    'cfg_gen_text_win': ('Reihenfolge der Textfenster', 'Order of the text windows'),
    'cfg_gen_theme': ('Theme', 'Theme'),
    'cfg_gen_restart_hint': ('Sprache, Theme und Reihenfolge der Textfenster gelten nach einem Neustart von PoPT.',
                             'Language, theme and order of the text windows apply after a restart of PoPT.'),
    'cfg_gen_autosave': ('Automatisch speichern', 'Autosave'),
    'cfg_gen_autosave_min': ('Abstand (Minuten)', 'Interval (minutes)'),
    'cfg_gen_autosave_hint': ('0 = aus. Die Konfiguration wird außerdem beim Beenden gespeichert.',
                              '0 = off. The configuration is also saved on exit.'),
    'cfg_gen_shutdown': ('Beenden', 'Shutdown'),
    'cfg_gen_shutdown_timeout': ('Verbindungen trennen, max. (s)', 'Disconnect links, max. (s)'),
    'cfg_gen_ask_quit': ('Beim Beenden nachfragen', 'Ask before quitting'),
    'cfg_gen_shutdown_hint': ('Beim Beenden trennt PoPT alle Verbindungen erst sauber, nach dieser Zeit hart. '
                              '0 = sofort hart. Gilt ohne Neustart.',
                              'At shutdown PoPT first disconnects all links cleanly, after this time hard. '
                              '0 = hard at once. Takes effect without a restart.'),
    'cfg_gen_guestbook': (
        'Gästebuch',
        'Guestbook',
    ),
    'cfg_gen_gb_on': (
        'Gästebuch in Node und Box (SHOUT/GUEST)',
        'Guestbook in node and box (SHOUT/GUEST)',
    ),
    'cfg_gen_gb_interval': (
        'Abstand je Rufzeichen (min)',
        'Interval per call (min)',
    ),
    'cfg_gen_gb_per_day': (
        'Einträge je Rufzeichen und Tag',
        'Entries per call and day',
    ),
    'cfg_gen_gb_keep': (
        'Gespeicherte Einträge',
        'Entries kept',
    ),
    'cfg_gen_gb_hint': (
        'Besucher können sich im Node und in der Box ins Gästebuch eintragen (ein gemeinsames Gästebuch). Abstand und Einträge je Tag: 0 = keine Grenze. Ältere Einträge werden gelöscht. Ab Werk aus.',
        'Visitors can sign the guestbook in the node and in the box (one shared guestbook). Interval and entries per day: 0 = no limit. Older entries are deleted. Off by default.',
    ),
    'cfg_gen_logs': ('Logdateien', 'Log files'),
    'cfg_gen_log_retention_days': ('Aufbewahren (Tage)', 'Keep (days)'),
    'cfg_gen_log_max_mb': ('Größe je Datei (MB)', 'Size per file (MB)'),
    'cfg_gen_log_files': ('Anzahl Dateien', 'Number of files'),
    'cfg_gen_logs_hint': ('Logdateien älter als die eingestellten Tage werden beim Start gelöscht. Größe und Anzahl '
                          'gelten je Hauptlog (eine Datei je Programmstart) und wirken sofort.',
                          'Log files older than the set days are deleted at start. Size and number apply per main '
                          'log (one per program start) and take effect at once.'),
    'cfg_gen_dump': ('Stations-Dump', 'Station dump'),
    'cfg_gen_cmd_log': ('Befehls-Log schreiben', 'Write command log'),
    'cfg_gen_cmd_log_tip': ('Schreibt jeden Befehl, den ein Benutzer an der Station eingibt, mit Rufzeichen und Zeit in '
                            'data/logs/cmd<Datum>.log. Ab Werk an.',
                            'Writes every command a user enters at the station, with call and time, to '
                            'data/logs/cmd<date>.log. On by default.'),
    'cfg_log_upgrade_archived': ('Erster Start nach dem Update: {} alte Logdateien (Logbuch, BBS, Admin …) vor dem Löschen '
                             'gesichert in data/logs/{}',
                             'First start after the update: {} old log files (log book, BBS, admin …) saved before '
                             'pruning in data/logs/{}'),
    'cfg_gen_dump_on': ('Regelmäßig in popt_dump.jsonl schreiben', 'Write popt_dump.jsonl regularly'),
    'cfg_gen_dump_min': ('Abstand (min)', 'Interval (min)'),
    # C7 (user 29.12.): the dump can be set from a remote GUI / the PRP admin too - it writes on THAT station's disk
    'cfg_gen_dump_remote_warn': ('⚠ Schreibt auf die Platte (SD-Karte) der Station, deren PoPT läuft – auch fern '
                                 'eingestellt. Wird protokolliert.',
                                 '⚠ Writes to the disk (SD card) of the station whose PoPT runs - also when set '
                                 'remotely. It is logged.'),
    'cfg_gen_dump_hint': ('Für Dauerläufe und Fehlersuche: In festem Abstand eine Zeile mit Ports, Verbindungen, '
                          'Puffern und Prozesswerten (Speicher, Threads) in data/logs/popt_dump.jsonl. Ohne Adressen '
                          'und Passwörter, nur für den Besitzer lesbar. Ab Werk aus; ein Import schaltet ihn nie ein. '
                          'Auswertung: tools/station_eval.py.',
                          'For long runs and debugging: at a fixed interval one line with ports, connections, buffers '
                          'and process values (memory, threads) in data/logs/popt_dump.jsonl. No addresses or '
                          'passwords, readable by the owner only. Off by default; an import never switches it on. '
                          'Evaluation: tools/station_eval.py.'),
    'cfg_gen_colors': ('Farben Vorschreibfenster', 'Colours of the pre-write window'),
    'cfg_gen_color_sent': ('Gesendeter Text', 'Sent text'),
    'cfg_gen_color_typed': ('Eingegebener Text', 'Typed text'),
    'cfg_gen_color_bg': ('Hintergrund', 'Background'),
    'cfg_gen_preview_sent': ('Gesendet: Hallo, wie geht es?', 'Sent: Hello, how are you?'),
    'cfg_gen_preview_typed': ('Noch nicht gesendet: Danke, gut.', 'Not sent yet: Fine, thanks.'),
    # ------------------------------------------------------------ errors and settings window
    'cfg_err_number': ('{}: bitte eine ganze Zahl von {} bis {} eingeben.',
                       '{}: please enter a whole number from {} to {}.'),
    'cfg_err_locator': ('Der Locator ist ungültig (z. B. JO31 oder JO31NF).',
                        'The locator is not valid (e.g. JO31 or JO31NF).'),
    'cfg_err_color': ('{}: die Farbe ist ungültig.', '{}: the colour is not valid.'),
    'cfg_open_failed': ('„{}“ ließ sich nicht öffnen: {}', '"{}" could not be opened: {}'),
    'cfg_settings_not_saved': ('Einstellungen: Im Bereich „{}“ sind Eingaben ungültig, er wurde nicht gespeichert.',
                               'Settings: the section "{}" has invalid input and was not saved.'),
    'cfg_settings_refused': ('Nicht gespeichert – der Kern hat abgelehnt:\n\n{}\n\nDie Felder zeigen noch die neuen Werte; '
                             'öffnen Sie die Einstellungen neu, um den gespeicherten Stand zu sehen.',
                             'Not saved - the core refused:\n\n{}\n\nThe fields still show the new values; open the '
                             'settings again to see what is stored.'),
    'cfg_discard_changes': ('Es gibt ungespeicherte Änderungen. Verwerfen und schließen?',
                            'There are unsaved changes. Discard them and close?'),
    'cfg_settings_no_core': ('Einstellungen: „{}“ nicht gespeichert – dieses Fenster hat keinen Weg zum Kern.',
                             'Settings: "{}" not saved - this window has no way to the core.'),
    'cfg_area_stale': ('Nicht gespeichert: inzwischen woanders geändert. Die aktuellen Werte stehen jetzt in den '
                       'Feldern - bitte prüfen und erneut speichern.',
                       'Not saved: changed elsewhere meanwhile. The current values are in the fields now - '
                       'please check them and save again.'),
    # PRIO 98 (R70 a): a path, device or program over the network is one of the core's computer
    'cfg_sec_remote_system': ('Systemzugriff', 'System access'),
    'cfg_remote_system': ('Über das Netz gilt dieser Pfad auf dem Rechner des Kerns, nicht auf diesem. Die '
                          'Dateiauswahl geht hier nicht; der Kern nimmt das Feld nur mit seinem Schalter '
                          '„Systemzugriff“ an.',
                          'Over the network this path is one on the core\'s computer, not on this one. The file '
                          'dialog does not work here; the core takes the field only with its switch "system '
                          'access".'),
    'cfg_remote_ports': ('Über das Netz: die seriellen Schnittstellen des Kern-Rechners sind hier nicht abfragbar '
                         '- Name von Hand eintragen.',
                         'Over the network: the serial ports of the core\'s computer cannot be listed here - '
                         'enter the name by hand.'),
    # PRIO 98 (fern_gui.md 5.2a): a command whose end got lost on the net, or no answer in time
    'cfg_result_unknown': ('Einstellungen: Für „{}“ kam keine Antwort – Ergebnis unbekannt. Der Stand wird neu '
                           'geladen, bitte prüfen.',
                           'Settings: no answer for "{}" - result unknown. The current state is loaded again, '
                           'please check it.'),
}

_TR_GENERAL = {
    # NL, FR, CZ, PL, PT, IT, RU, UA, ESP
    'cfg_gen_location': ('Taal en locatie', 'Langue et emplacement', 'Jazyk a poloha', 'Język i lokalizacja',
                         'Idioma e localização', 'Lingua e posizione', 'Язык и местоположение', 'Мова та розташування',
                         'Idioma y ubicación'),
    'cfg_gen_language': ('Taal', 'Langue', 'Jazyk', 'Język', 'Idioma', 'Lingua', 'Язык', 'Мова', 'Idioma'),
    'cfg_gen_locator_hint': ('Maidenhead-locator met 4, 6 of 8 tekens, bijv. JO31 of JO31NF.',
                             'Locator Maidenhead de 4, 6 ou 8 caractères, p. ex. JO31 ou JO31NF.',
                             'Lokátor Maidenhead se 4, 6 nebo 8 znaky, např. JO31 nebo JO31NF.',
                             'Lokator Maidenhead z 4, 6 lub 8 znakami, np. JO31 lub JO31NF.',
                             'Localizador Maidenhead com 4, 6 ou 8 caracteres, p. ex. JO31 ou JO31NF.',
                             'Locator Maidenhead con 4, 6 o 8 caratteri, ad es. JO31 o JO31NF.',
                             'Локатор Maidenhead из 4, 6 или 8 символов, напр. JO31 или JO31NF.',
                             'Локатор Maidenhead з 4, 6 або 8 символів, напр. JO31 або JO31NF.',
                             'Localizador Maidenhead de 4, 6 u 8 caracteres, p. ej. JO31 o JO31NF.'),
    'cfg_gen_units': ('Eenheden', 'Unités', 'Jednotky', 'Jednostki', 'Unidades', 'Unità', 'Единицы', 'Одиниці',
                      'Unidades'),
    'cfg_gen_unit_system': ('Eenhedenstelsel', 'Système d’unités', 'Soustava jednotek', 'System jednostek',
                            'Sistema de unidades', 'Sistema di unità', 'Система единиц', 'Система одиниць',
                            'Sistema de unidades'),
    'cfg_gen_metric': ('metrisch (km, m, °C, hPa)', 'métrique (km, m, °C, hPa)', 'metrická (km, m, °C, hPa)',
                       'metryczny (km, m, °C, hPa)', 'métrico (km, m, °C, hPa)', 'metrico (km, m, °C, hPa)',
                       'метрическая (км, м, °C, гПа)', 'метрична (км, м, °C, гПа)', 'métrico (km, m, °C, hPa)'),
    'cfg_gen_imperial': ('imperiaal (mi, ft, °F, inHg)', 'impérial (mi, ft, °F, inHg)', 'imperiální (mi, ft, °F, inHg)',
                         'imperialny (mi, ft, °F, inHg)', 'imperial (mi, ft, °F, inHg)', 'imperiale (mi, ft, °F, inHg)',
                         'имперская (mi, ft, °F, inHg)', 'імперська (mi, ft, °F, inHg)', 'imperial (mi, ft, °F, inHg)'),
    'cfg_gen_wind_unit': ('Windsnelheid', 'Vitesse du vent', 'Rychlost větru', 'Prędkość wiatru',
                          'Velocidade do vento', 'Velocità del vento', 'Скорость ветра', 'Швидкість вітру',
                          'Velocidad del viento'),
    'cfg_gen_wind_auto': ('zoals eenhedenstelsel', 'selon le système', 'podle soustavy', 'jak system jednostek',
                          'como o sistema', 'come il sistema', 'как система единиц', 'як система одиниць',
                          'como el sistema'),
    'cfg_gen_units_hint': ('Geldt voor weergaven zoals afstand, hoogte en weer. Opgeslagen wordt altijd metrisch.',
                           'S’applique aux affichages comme la distance, l’altitude et la météo. L’enregistrement '
                           'reste toujours métrique.',
                           'Platí pro zobrazení jako vzdálenost, výška a počasí. Ukládá se vždy metricky.',
                           'Dotyczy wyświetlania odległości, wysokości i pogody. Zapis zawsze w jednostkach '
                           'metrycznych.',
                           'Aplica-se a apresentações como distância, altitude e tempo. Guarda-se sempre em métrico.',
                           'Vale per visualizzazioni come distanza, altitudine e meteo. Si salva sempre in metrico.',
                           'Для отображения расстояния, высоты и погоды. Сохраняется всегда в метрической системе.',
                           'Для відображення відстані, висоти та погоди. Зберігається завжди в метричній системі.',
                           'Se aplica a la visualización de distancia, altitud y tiempo. Se guarda siempre en '
                           'métrico.'),
    'cfg_gen_display': ('Weergave', 'Affichage', 'Zobrazení', 'Wygląd', 'Apresentação', 'Visualizzazione',
                        'Отображение', 'Відображення', 'Visualización'),
    'cfg_gen_text_win': ('Volgorde van de tekstvensters', 'Ordre des fenêtres de texte', 'Pořadí textových oken',
                         'Kolejność okien tekstowych', 'Ordem das janelas de texto', 'Ordine delle finestre di testo',
                         'Порядок текстовых окон', 'Порядок текстових вікон', 'Orden de las ventanas de texto'),
    'cfg_gen_theme': ('Thema', 'Thème', 'Motiv', 'Motyw', 'Tema', 'Tema', 'Тема', 'Тема', 'Tema'),
    'cfg_gen_restart_hint': ('Taal, thema en volgorde van de tekstvensters gelden na een herstart van PoPT.',
                             'La langue, le thème et l’ordre des fenêtres de texte s’appliquent après un '
                             'redémarrage de PoPT.',
                             'Jazyk, motiv a pořadí textových oken platí po restartu PoPT.',
                             'Język, motyw i kolejność okien tekstowych obowiązują po ponownym uruchomieniu PoPT.',
                             'Idioma, tema e ordem das janelas de texto aplicam-se após reiniciar o PoPT.',
                             'Lingua, tema e ordine delle finestre di testo valgono dopo il riavvio di PoPT.',
                             'Язык, тема и порядок текстовых окон применяются после перезапуска PoPT.',
                             'Мова, тема та порядок текстових вікон застосовуються після перезапуску PoPT.',
                             'Idioma, tema y orden de las ventanas de texto se aplican tras reiniciar PoPT.'),
    'cfg_gen_autosave': ('Automatisch opslaan', 'Enregistrement automatique', 'Automatické ukládání',
                         'Automatyczny zapis', 'Guardar automaticamente', 'Salvataggio automatico',
                         'Автосохранение', 'Автозбереження', 'Guardado automático'),
    'cfg_gen_autosave_min': ('Interval (minuten)', 'Intervalle (minutes)', 'Interval (minuty)', 'Odstęp (minuty)',
                             'Intervalo (minutos)', 'Intervallo (minuti)', 'Интервал (минуты)', 'Інтервал (хвилини)',
                             'Intervalo (minutos)'),
    'cfg_gen_autosave_hint': ('0 = uit. De configuratie wordt ook bij het afsluiten opgeslagen.',
                              '0 = désactivé. La configuration est aussi enregistrée à la fermeture.',
                              '0 = vypnuto. Konfigurace se ukládá také při ukončení.',
                              '0 = wyłączone. Konfiguracja jest zapisywana także przy zamykaniu.',
                              '0 = desligado. A configuração também é guardada ao sair.',
                              '0 = disattivato. La configurazione viene salvata anche all’uscita.',
                              '0 = выкл. Конфигурация также сохраняется при выходе.',
                              '0 = вимк. Конфігурація також зберігається під час виходу.',
                              '0 = desactivado. La configuración también se guarda al salir.'),
    'cfg_gen_shutdown': ('Afsluiten', 'Fermeture', 'Ukončení', 'Zamykanie', 'Sair', 'Chiusura', 'Завершение',
                         'Завершення', 'Cierre'),
    'cfg_gen_ask_quit': ('Vragen bij afsluiten', 'Demander avant de quitter', 'Ptát se při ukončení',
                         'Pytaj przy zamykaniu', 'Perguntar ao sair', "Chiedi prima di uscire",
                         'Спрашивать при выходе', 'Питати під час виходу', 'Preguntar al salir'),
    'cfg_gen_shutdown_timeout': ('Verbindingen verbreken, max. (s)', 'Couper les liaisons, max. (s)',
                                 'Odpojit spojení, max. (s)', 'Rozłącz połączenia, maks. (s)',
                                 'Desligar ligações, máx. (s)', 'Chiudi collegamenti, max. (s)',
                                 'Разорвать соединения, макс. (с)', 'Розірвати з’єднання, макс. (с)',
                                 'Desconectar enlaces, máx. (s)'),
    'cfg_gen_shutdown_hint': ('Bij het afsluiten verbreekt PoPT eerst alle verbindingen netjes, na deze tijd hard. '
                              '0 = meteen hard. Geldt zonder herstart.',
                              'À la fermeture, PoPT coupe d’abord proprement toutes les liaisons, puis brutalement '
                              'après ce délai. 0 = brutalement tout de suite. Sans redémarrage.',
                              'Při ukončení PoPT nejprve čistě odpojí všechna spojení, po této době natvrdo. '
                              '0 = hned natvrdo. Platí bez restartu.',
                              'Przy zamykaniu PoPT najpierw czysto rozłącza wszystkie połączenia, po tym czasie '
                              'twardo. 0 = od razu twardo. Działa bez restartu.',
                              'Ao sair, o PoPT primeiro desliga todas as ligações de forma limpa, após este tempo '
                              'à força. 0 = à força de imediato. Vale sem reinício.',
                              'All’uscita PoPT chiude prima tutti i collegamenti in modo pulito, dopo questo tempo '
                              'in modo forzato. 0 = subito forzato. Vale senza riavvio.',
                              'При выходе PoPT сначала корректно разрывает все соединения, после этого времени — '
                              'принудительно. 0 = сразу принудительно. Без перезапуска.',
                              'Під час виходу PoPT спершу коректно розриває всі з’єднання, після цього часу — '
                              'примусово. 0 = одразу примусово. Без перезапуску.',
                              'Al salir, PoPT primero desconecta todos los enlaces de forma limpia, tras este tiempo '
                              'de forma forzada. 0 = forzado al instante. Sin reiniciar.'),
    # only DE/EN/NL with '(CLI ...)': with the sixth inner tab of General (PRIO 193 speech output) the tab row was
    # 29-45 px too wide on vps in RU/UA/ES, PT 6 px on the Pi (classic, +10 %); BBS-275: the guestbook tab without
    # '(node CLI)' in every language, its switch and ⓘ name node and box
    'cfg_gen_guestbook': (
        'Gastenboek',
        'Livre d’or',
        'Kniha návštěv',
        'Księga gości',
        'Livro de visitas',
        'Libro degli ospiti',
        'Гостевая книга',
        'Гостьова книга',
        'Libro de visitas',
    ),
    'cfg_gen_gb_on': (
        'Gastenboek in node en box (SHOUT/GUEST)',
        'Livre d’or dans le nœud et la boîte (SHOUT/GUEST)',
        'Kniha návštěv v uzlu a schránce (SHOUT/GUEST)',
        'Księga gości w węźle i skrzynce (SHOUT/GUEST)',
        'Livro de visitas no nó e na caixa (SHOUT/GUEST)',
        'Libro degli ospiti nel nodo e nella box (SHOUT/GUEST)',
        'Гостевая книга в узле и ящике (SHOUT/GUEST)',
        'Гостьова книга у вузлі та скриньці (SHOUT/GUEST)',
        'Libro de visitas en el nodo y la caja (SHOUT/GUEST)',
    ),
    'cfg_gen_gb_interval': (
        'Interval per roepnaam (min)',
        'Intervalle par indicatif (min)',
        'Odstup na značku (min)',
        'Odstęp na znak (min)',
        'Intervalo por indicativo (min)',
        'Intervallo per nominativo (min)',
        'Интервал на позывной (мин)',
        'Інтервал на позивний (хв)',
        'Intervalo por indicativo (min)',
    ),
    'cfg_gen_gb_per_day': (
        'Berichten per roepnaam en dag',
        'Entrées par indicatif et jour',
        'Záznamy na značku a den',
        'Wpisy na znak i dzień',
        'Entradas por indicativo e dia',
        'Voci per nominativo e giorno',
        'Записей на позывной в день',
        'Записів на позивний на день',
        'Entradas por indicativo y día',
    ),
    'cfg_gen_gb_keep': (
        'Bewaarde berichten',
        'Entrées conservées',
        'Uložené záznamy',
        'Zachowane wpisy',
        'Entradas guardadas',
        'Voci conservate',
        'Хранимые записи',
        'Збережені записи',
        'Entradas guardadas',
    ),
    'cfg_gen_gb_hint': (
        'Bezoekers kunnen zich in de node en in de box in het gastenboek inschrijven (één gedeeld gastenboek). Interval en berichten per dag: 0 = geen grens. Oudere berichten worden verwijderd. Standaard uit.',
        'Les visiteurs peuvent signer le livre d’or dans le nœud et dans la boîte (un seul livre d’or commun). Intervalle et entrées par jour : 0 = sans limite. Les entrées plus anciennes sont supprimées. Désactivé par défaut.',
        'Návštěvníci se mohou zapsat do knihy návštěv v uzlu i ve schránce (jedna společná kniha). Odstup a záznamy za den: 0 = bez omezení. Starší záznamy se mažou. Ve výchozím stavu vypnuto.',
        'Odwiedzający mogą wpisać się do księgi gości w węźle i w skrzynce (jedna wspólna księga). Odstęp i wpisy na dzień: 0 = bez limitu. Starsze wpisy są usuwane. Domyślnie wyłączone.',
        'Os visitantes podem assinar o livro de visitas no nó e na caixa (um livro comum). Intervalo e entradas por dia: 0 = sem limite. Entradas mais antigas são apagadas. Desligado por defeito.',
        'I visitatori possono firmare il libro degli ospiti nel nodo e nella box (un unico libro comune). Intervallo e voci al giorno: 0 = nessun limite. Le voci più vecchie vengono cancellate. Disattivato per impostazione predefinita.',
        'Посетители могут оставить запись в гостевой книге в узле и в ящике (одна общая книга). Интервал и записи в день: 0 = без ограничений. Старые записи удаляются. По умолчанию выкл.',
        'Відвідувачі можуть залишити запис у гостьовій книзі у вузлі та у скриньці (одна спільна книга). Інтервал і записи на день: 0 = без обмежень. Старіші записи видаляються. Типово вимк.',
        'Los visitantes pueden firmar el libro de visitas en el nodo y en la caja (un libro común). Intervalo y entradas por día: 0 = sin límite. Las entradas más antiguas se borran. Desactivado por defecto.',
    ),
    'cfg_gen_logs': ('Logbestanden', 'Fichiers journaux', 'Soubory protokolu', 'Pliki dziennika',
                     'Ficheiros de registo', 'File di log', 'Файлы журнала', 'Файли журналу',
                     'Archivos de registro'),
    'cfg_gen_log_retention_days': ('Bewaren (dagen)', 'Conserver (jours)', 'Uchovat (dny)', 'Przechowuj (dni)',
                                   'Manter (dias)', 'Conserva (giorni)', 'Хранить (дни)', 'Зберігати (дні)',
                                   'Conservar (días)'),
    'cfg_gen_log_max_mb': ('Grootte per bestand (MB)', 'Taille par fichier (Mo)', 'Velikost souboru (MB)',
                           'Rozmiar pliku (MB)', 'Tamanho por ficheiro (MB)', 'Dimensione per file (MB)',
                           'Размер файла (МБ)', 'Розмір файлу (МБ)', 'Tamaño por archivo (MB)'),
    'cfg_gen_log_files': ('Aantal bestanden', 'Nombre de fichiers', 'Počet souborů', 'Liczba plików',
                          'Número de ficheiros', 'Numero di file', 'Количество файлов', 'Кількість файлів',
                          'Número de archivos'),
    'cfg_gen_logs_hint': ('Logbestanden ouder dan het ingestelde aantal dagen worden bij het starten verwijderd. '
                          'Grootte en aantal gelden per hoofdlog (één per programmastart) en werken direct.',
                          'Les journaux plus anciens que le nombre de jours réglé sont supprimés au démarrage. Taille et '
                          'nombre valent par journal principal (un par démarrage) et s’appliquent tout de suite.',
                          'Soubory protokolu starší než nastavený počet dní se mažou při spuštění. Velikost a počet '
                          'platí pro hlavní protokol (jeden na spuštění) a platí ihned.',
                          'Pliki dziennika starsze niż ustawiona liczba dni są usuwane przy starcie. Rozmiar i liczba '
                          'dotyczą głównego dziennika (jeden na uruchomienie) i działają od razu.',
                          'Ficheiros de registo mais antigos que os dias definidos são apagados ao iniciar. Tamanho e '
                          'número aplicam-se a cada registo principal (um por arranque) e valem de imediato.',
                          'I file di log più vecchi dei giorni impostati vengono eliminati all’avvio. Dimensione e '
                          'numero valgono per log principale (uno per avvio) e hanno effetto subito.',
                          'Файлы журнала старше заданного числа дней удаляются при запуске. Размер и количество '
                          'относятся к основному журналу (один на запуск) и действуют сразу.',
                          'Файли журналу, старші за задану кількість днів, видаляються під час запуску. Розмір і '
                          'кількість стосуються основного журналу (один на запуск) і діють одразу.',
                          'Los archivos de registro más antiguos que los días fijados se borran al iniciar. Tamaño y '
                          'número valen por registro principal (uno por arranque) y se aplican al momento.'),
    'cfg_log_upgrade_archived': ('Eerste start na de update: {} oude logbestanden (logboek, BBS, admin …) vóór het '
                             'opruimen bewaard in data/logs/{}',
                             'Premier démarrage après la mise à jour : {} anciens journaux (carnet, BBS, admin …) '
                             'sauvegardés avant le nettoyage dans data/logs/{}',
                             'První start po aktualizaci: {} starých souborů protokolu (deník, BBS, admin …) '
                             'uloženo před smazáním do data/logs/{}',
                             'Pierwsze uruchomienie po aktualizacji: {} starych plików dziennika (dziennik, BBS, admin …) '
                             'zapisano przed usunięciem w data/logs/{}',
                             'Primeiro arranque após a atualização: {} ficheiros de registo antigos (diário, BBS, '
                             'admin …) guardados antes da limpeza em data/logs/{}',
                             'Primo avvio dopo l’aggiornamento: {} vecchi file di log (registro, BBS, admin …) salvati '
                             'prima della pulizia in data/logs/{}',
                             'Первый запуск после обновления: {} старых файлов журнала (журнал, BBS, admin …) '
                             'сохранены перед удалением в data/logs/{}',
                             'Перший запуск після оновлення: {} старих файлів журналу (журнал, BBS, admin …) '
                             'збережено перед видаленням у data/logs/{}',
                             'Primer inicio tras la actualización: {} archivos de registro antiguos (diario, BBS, '
                             'admin …) guardados antes de borrar en data/logs/{}'),
    'cfg_gen_cmd_log': ('Commandolog schrijven', 'Écrire le journal des commandes', 'Zapisovat protokol příkazů',
                        'Zapisywać dziennik poleceń', 'Escrever registo de comandos', 'Scrivere il registro comandi',
                        'Писать журнал команд', 'Записувати журнал команд', 'Escribir registro de órdenes'),
    'cfg_gen_cmd_log_tip': ('Schrijft elk commando dat een gebruiker op het station invoert, met roepnaam en tijd, naar '
                            'data/logs/cmd<datum>.log. Standaard aan.',
                            'Écrit chaque commande saisie par un utilisateur sur la station, avec indicatif et heure, '
                            'dans data/logs/cmd<date>.log. Activé par défaut.',
                            'Zapisuje každý příkaz, který uživatel na stanici zadá, se značkou a časem do '
                            'data/logs/cmd<datum>.log. Ve výchozím stavu zapnuto.',
                            'Zapisuje każde polecenie wpisane przez użytkownika na stacji, ze znakiem i czasem, do '
                            'data/logs/cmd<data>.log. Domyślnie włączone.',
                            'Escreve cada comando que um utilizador introduz na estação, com indicativo e hora, em '
                            'data/logs/cmd<data>.log. Ligado por omissão.',
                            'Scrive ogni comando che un utente inserisce nella stazione, con nominativo e ora, in '
                            'data/logs/cmd<data>.log. Attivo di fabbrica.',
                            'Записывает каждую команду пользователя на станции с позывным и временем в '
                            'data/logs/cmd<дата>.log. По умолчанию включено.',
                            'Записує кожну команду користувача на станції з позивним і часом у '
                            'data/logs/cmd<дата>.log. Типово увімкнено.',
                            'Escribe cada orden que un usuario introduce en la estación, con indicativo y hora, en '
                            'data/logs/cmd<fecha>.log. Activado de fábrica.'),
    'cfg_gen_dump': ('Stationsdump', 'Dump de la station', 'Výpis stanice', 'Zrzut stacji', 'Dump da estação',
                     'Dump della stazione', 'Дамп станции', 'Дамп станції', 'Volcado de la estación'),
    'cfg_gen_dump_on': ('Regelmatig naar popt_dump.jsonl schrijven', 'Écrire régulièrement popt_dump.jsonl',
                        'Pravidelně zapisovat popt_dump.jsonl', 'Regularnie zapisywać popt_dump.jsonl',
                        'Escrever regularmente popt_dump.jsonl', 'Scrivere regolarmente popt_dump.jsonl',
                        'Регулярно писать popt_dump.jsonl', 'Регулярно записувати popt_dump.jsonl',
                        'Escribir popt_dump.jsonl con regularidad'),
    'cfg_gen_dump_min': ('Interval (min)', 'Intervalle (min)', 'Interval (min)', 'Odstęp (min)', 'Intervalo (min)',
                         'Intervallo (min)', 'Интервал (мин)', 'Інтервал (хв)', 'Intervalo (min)'),
    'cfg_gen_dump_remote_warn': (
        '⚠ Schrijft naar de schijf (SD-kaart) van het station waarop PoPT draait – ook op afstand ingesteld. '
        'Wordt gelogd.',
        '⚠ Écrit sur le disque (carte SD) de la station où tourne PoPT – même réglé à distance. C’est journalisé.',
        '⚠ Zapisuje na disk (SD kartu) stanice, na které běží PoPT – i při nastavení na dálku. Zaznamenává se.',
        '⚠ Zapisuje na dysk (kartę SD) stacji, na której działa PoPT – także ustawione zdalnie. Jest rejestrowane.',
        '⚠ Escreve no disco (cartão SD) da estação onde o PoPT corre – também definido à distância. Fica registado.',
        '⚠ Scrive sul disco (scheda SD) della stazione dove gira PoPT – anche se impostato da remoto. Viene '
        'registrato.',
        '⚠ Пишет на диск (SD-карту) станции, где работает PoPT, – и при удалённой настройке. Записывается в журнал.',
        '⚠ Пише на диск (SD-карту) станції, де працює PoPT, – і при віддаленому налаштуванні. Записується в журнал.',
        '⚠ Escribe en el disco (tarjeta SD) de la estación donde corre PoPT, también ajustado a distancia. Queda '
        'registrado.'),
    'cfg_gen_dump_hint': ('Voor duurtests en foutzoeken: met vaste tussenpozen een regel met poorten, verbindingen, '
                          'buffers en proceswaarden (geheugen, threads) in data/logs/popt_dump.jsonl. Zonder adressen '
                          'en wachtwoorden, alleen leesbaar voor de eigenaar. Standaard uit; een import zet hem nooit '
                          'aan. Analyse: tools/station_eval.py.',
                          'Pour les essais longs et le dépannage : à intervalle fixe, une ligne avec ports, connexions, '
                          'tampons et valeurs du processus (mémoire, threads) dans data/logs/popt_dump.jsonl. Sans '
                          'adresses ni mots de passe, lisible par le propriétaire seul. Désactivé par défaut ; un '
                          'import ne l’active jamais. Analyse : tools/station_eval.py.',
                          'Pro dlouhé běhy a hledání chyb: v pevném intervalu jeden řádek s porty, spojeními, buffery '
                          'a hodnotami procesu (paměť, vlákna) do data/logs/popt_dump.jsonl. Bez adres a hesel, '
                          'čitelné jen pro vlastníka. Výchozí stav vypnuto; import ho nikdy nezapne. Vyhodnocení: '
                          'tools/station_eval.py.',
                          'Do długich testów i szukania błędów: w stałych odstępach jeden wiersz z portami, '
                          'połączeniami, buforami i wartościami procesu (pamięć, wątki) w data/logs/popt_dump.jsonl. '
                          'Bez adresów i haseł, czytelny tylko dla właściciela. Domyślnie wyłączony; import nigdy go '
                          'nie włącza. Analiza: tools/station_eval.py.',
                          'Para testes longos e procura de erros: em intervalos fixos, uma linha com portas, ligações, '
                          'buffers e valores do processo (memória, threads) em data/logs/popt_dump.jsonl. Sem '
                          'endereços nem palavras-passe, legível só pelo dono. Desligado de fábrica; uma importação '
                          'nunca o liga. Análise: tools/station_eval.py.',
                          'Per prove lunghe e ricerca guasti: a intervallo fisso una riga con porte, connessioni, '
                          'buffer e valori del processo (memoria, thread) in data/logs/popt_dump.jsonl. Senza indirizzi '
                          'né password, leggibile solo dal proprietario. Spento di fabbrica; un’importazione non lo '
                          'accende mai. Analisi: tools/station_eval.py.',
                          'Для долгих тестов и поиска ошибок: через заданный интервал одна строка с портами, '
                          'соединениями, буферами и данными процесса (память, потоки) в data/logs/popt_dump.jsonl. '
                          'Без адресов и паролей, читает только владелец. По умолчанию выключен; импорт никогда его '
                          'не включает. Анализ: tools/station_eval.py.',
                          'Для довгих тестів і пошуку помилок: через заданий інтервал один рядок з портами, '
                          'з’єднаннями, буферами і даними процесу (пам’ять, потоки) у data/logs/popt_dump.jsonl. Без '
                          'адрес і паролів, читає лише власник. Типово вимкнено; імпорт ніколи його не вмикає. '
                          'Аналіз: tools/station_eval.py.',
                          'Para pruebas largas y búsqueda de fallos: a intervalo fijo, una línea con puertos, '
                          'conexiones, búferes y valores del proceso (memoria, hilos) en data/logs/popt_dump.jsonl. '
                          'Sin direcciones ni contraseñas, legible solo por el dueño. Apagado de fábrica; una '
                          'importación nunca lo enciende. Análisis: tools/station_eval.py.'),
    'cfg_gen_colors': ('Kleuren voorschrijfvenster', 'Couleurs de la fenêtre de pré-saisie', 'Barvy okna předpisu',
                       'Kolory okna wstępnego pisania', 'Cores da janela de pré-escrita',
                       'Colori della finestra di pre-scrittura', 'Цвета окна предварительного ввода',
                       'Кольори вікна попереднього введення', 'Colores de la ventana de pre-escritura'),
    'cfg_gen_color_sent': ('Verzonden tekst', 'Texte envoyé', 'Odeslaný text', 'Wysłany tekst', 'Texto enviado',
                           'Testo inviato', 'Отправленный текст', 'Надісланий текст', 'Texto enviado'),
    'cfg_gen_color_typed': ('Ingevoerde tekst', 'Texte saisi', 'Zadaný text', 'Wpisany tekst', 'Texto escrito',
                            'Testo digitato', 'Введённый текст', 'Введений текст', 'Texto escrito'),
    'cfg_gen_color_bg': ('Achtergrond', 'Arrière-plan', 'Pozadí', 'Tło', 'Fundo', 'Sfondo', 'Фон', 'Тло', 'Fondo'),
    'cfg_gen_preview_sent': ('Verzonden: Hallo, hoe gaat het?', 'Envoyé : Bonjour, comment ça va ?',
                             'Odesláno: Ahoj, jak se máš?', 'Wysłane: Cześć, jak się masz?',
                             'Enviado: Olá, como está?', 'Inviato: Ciao, come stai?', 'Отправлено: Привет, как дела?',
                             'Надіслано: Привіт, як справи?', 'Enviado: Hola, ¿qué tal?'),
    'cfg_gen_preview_typed': ('Nog niet verzonden: Goed, dank je.', 'Pas encore envoyé : Bien, merci.',
                              'Ještě neodesláno: Dobře, díky.', 'Jeszcze nie wysłane: Dobrze, dzięki.',
                              'Ainda não enviado: Bem, obrigado.', 'Non ancora inviato: Bene, grazie.',
                              'Ещё не отправлено: Хорошо, спасибо.', 'Ще не надіслано: Добре, дякую.',
                              'Aún no enviado: Bien, gracias.'),
    'cfg_err_number': ('{}: voer een geheel getal van {} tot {} in.', '{} : saisir un nombre entier de {} à {}.',
                       '{}: zadejte celé číslo od {} do {}.', '{}: wpisz liczbę całkowitą od {} do {}.',
                       '{}: introduza um número inteiro de {} a {}.', '{}: inserire un numero intero da {} a {}.',
                       '{}: введите целое число от {} до {}.', '{}: введіть ціле число від {} до {}.',
                       '{}: introduzca un número entero de {} a {}.'),
    'cfg_err_locator': ('De locator is ongeldig (bijv. JO31 of JO31NF).',
                        'Le locator n’est pas valide (p. ex. JO31 ou JO31NF).',
                        'Lokátor je neplatný (např. JO31 nebo JO31NF).',
                        'Lokator jest nieprawidłowy (np. JO31 lub JO31NF).',
                        'O localizador é inválido (p. ex. JO31 ou JO31NF).',
                        'Il locator non è valido (ad es. JO31 o JO31NF).',
                        'Локатор недействителен (напр. JO31 или JO31NF).',
                        'Локатор недійсний (напр. JO31 або JO31NF).',
                        'El localizador no es válido (p. ej. JO31 o JO31NF).'),
    'cfg_err_color': ('{}: de kleur is ongeldig.', '{} : la couleur n’est pas valide.', '{}: barva je neplatná.',
                      '{}: kolor jest nieprawidłowy.', '{}: a cor é inválida.', '{}: il colore non è valido.',
                      '{}: недопустимый цвет.', '{}: недійсний колір.', '{}: el color no es válido.'),
    'cfg_open_failed': ('"{}" kon niet worden geopend: {}', '« {} » n’a pas pu être ouvert : {}',
                         '„{}“ nelze otevřít: {}', 'Nie udało się otworzyć „{}”: {}', '"{}" não pôde ser aberto: {}',
                         'Impossibile aprire "{}": {}', 'Не удалось открыть «{}»: {}', 'Не вдалося відкрити «{}»: {}',
                         'No se pudo abrir "{}": {}'),
    'cfg_settings_not_saved': ('Instellingen: het onderdeel "{}" bevat ongeldige invoer en is niet opgeslagen.',
                               'Paramètres : la section « {} » contient des saisies invalides et n’a pas été '
                               'enregistrée.',
                               'Nastavení: oblast „{}“ obsahuje neplatné údaje a nebyla uložena.',
                               'Ustawienia: obszar „{}” zawiera błędne dane i nie został zapisany.',
                               'Definições: a secção "{}" tem dados inválidos e não foi guardada.',
                               'Impostazioni: la sezione "{}" contiene dati non validi e non è stata salvata.',
                               'Настройки: в разделе «{}» неверные данные, он не сохранён.',
                               'Налаштування: у розділі «{}» неправильні дані, його не збережено.',
                               'Ajustes: la sección "{}" tiene datos no válidos y no se ha guardado.'),
    'cfg_settings_no_core': ('Instellingen: "{}" niet opgeslagen - dit venster heeft geen verbinding met de kern.',
                             'Paramètres : « {} » non enregistré - cette fenêtre n’a pas de lien avec le noyau.',
                             'Nastavení: „{}“ neuloženo – toto okno nemá spojení s jádrem.',
                             'Ustawienia: „{}” nie zapisano – to okno nie ma połączenia z rdzeniem.',
                             'Definições: "{}" não guardado - esta janela não tem ligação ao núcleo.',
                             'Impostazioni: "{}" non salvato - questa finestra non ha collegamento con il nucleo.',
                             'Настройки: «{}» не сохранено – у этого окна нет связи с ядром.',
                             'Налаштування: «{}» не збережено – це вікно не має зв’язку з ядром.',
                             'Ajustes: "{}" no guardado - esta ventana no tiene conexión con el núcleo.'),
    'cfg_area_stale': ('Niet opgeslagen: intussen elders gewijzigd. De huidige waarden staan nu in de velden - '
                       'controleer ze en sla opnieuw op.',
                       'Non enregistré : modifié ailleurs entre-temps. Les valeurs actuelles sont maintenant dans '
                       'les champs - vérifiez-les et enregistrez à nouveau.',
                       'Neuloženo: mezitím změněno jinde. Aktuální hodnoty jsou nyní v polích - zkontrolujte je '
                       'a uložte znovu.',
                       'Nie zapisano: w międzyczasie zmieniono gdzie indziej. Aktualne wartości są teraz w polach - '
                       'sprawdź je i zapisz ponownie.',
                       'Não guardado: entretanto alterado noutro lado. Os valores atuais estão agora nos campos - '
                       'verifique-os e guarde de novo.',
                       'Non salvato: nel frattempo modificato altrove. I valori attuali sono ora nei campi - '
                       'controllali e salva di nuovo.',
                       'Не сохранено: тем временем изменено в другом месте. Текущие значения теперь в полях - '
                       'проверьте их и сохраните снова.',
                       'Не збережено: тим часом змінено в іншому місці. Поточні значення тепер у полях - '
                       'перевірте їх і збережіть знову.',
                       'No guardado: mientras tanto se cambió en otro lugar. Los valores actuales están ahora en '
                       'los campos - revíselos y guarde de nuevo.'),
    'cfg_settings_refused': ('Niet opgeslagen - de kern heeft geweigerd:\n\n{}\n\nDe velden tonen nog de nieuwe '
                             'waarden; open de instellingen opnieuw om de opgeslagen stand te zien.',
                             'Non enregistré – le cœur a refusé :\n\n{}\n\nLes champs montrent encore les nouvelles '
                             'valeurs ; rouvrez les paramètres pour voir ce qui est enregistré.',
                             'Neuloženo – jádro odmítlo:\n\n{}\n\nPole stále ukazují nové hodnoty; otevřete '
                             'nastavení znovu, abyste viděli uložený stav.',
                             'Nie zapisano – rdzeń odmówił:\n\n{}\n\nPola pokazują jeszcze nowe wartości; otwórz '
                             'ustawienia ponownie, aby zobaczyć zapisany stan.',
                             'Não guardado – o núcleo recusou:\n\n{}\n\nOs campos ainda mostram os novos valores; '
                             'abra as definições de novo para ver o que está guardado.',
                             'Non salvato – il core ha rifiutato:\n\n{}\n\nI campi mostrano ancora i nuovi valori; '
                             'riapri le impostazioni per vedere ciò che è salvato.',
                             'Не сохранено – ядро отказало:\n\n{}\n\nПоля ещё показывают новые значения; откройте '
                             'настройки снова, чтобы увидеть сохранённое.',
                             'Не збережено – ядро відмовило:\n\n{}\n\nПоля ще показують нові значення; відкрийте '
                             'налаштування знову, щоб побачити збережене.',
                             'No guardado: el núcleo lo rechazó:\n\n{}\n\nLos campos aún muestran los valores nuevos; '
                             'abra de nuevo los ajustes para ver lo guardado.'),
    'cfg_discard_changes': ('Er zijn niet-opgeslagen wijzigingen. Verwerpen en sluiten?',
                            'Il y a des modifications non enregistrées. Les abandonner et fermer ?',
                            'Existují neuložené změny. Zahodit a zavřít?',
                            'Są niezapisane zmiany. Odrzucić i zamknąć?',
                            'Há alterações não guardadas. Descartar e fechar?',
                            'Ci sono modifiche non salvate. Scartarle e chiudere?',
                            'Есть несохранённые изменения. Отменить их и закрыть?',
                            'Є незбережені зміни. Скасувати їх і закрити?',
                            'Hay cambios sin guardar. ¿Descartarlos y cerrar?'),
}

_DE_EN_K7B = {
    # ------------------------------------------------------------ tab F-Text (K7)
    'cfg_ft_hint': ('Texte für die Tasten F1 bis F12 (auch im Menü Aktionen). Zeilen werden nach 79 Zeichen '
                    'umbrochen. Zeichen, die die gewählte Kodierung nicht kennt, werden nicht gespeichert.',
                    'Texts for the keys F1 to F12 (also in the Actions menu). Lines wrap after 79 characters. '
                    'Characters the chosen encoding does not know are not saved.'),
    'cfg_ft_encoding': ('Kodierung', 'Encoding'),
    'cfg_ft_bytes': ('{} Bytes', '{} bytes'),
    'cfg_ft_bad_chars': ('Nicht in {} darstellbar: {}', 'Not possible in {}: {}'),
    'cfg_ft_err_encoding': ('F{}: unbekannte Kodierung {}.', 'F{}: unknown encoding {}.'),
    'cfg_ft_err_chars': ('F{}: diese Zeichen gibt es in {} nicht: {} – Zeichen ersetzen oder eine andere '
                         'Kodierung wählen.',
                         'F{}: {} has no such characters: {} – replace them or choose another encoding.'),
    # ------------------------------------------------------------ tab RX-Echo (K7)
    'cfg_echo_hint': ('Was ein Port empfängt, sendet ein anderer Port noch einmal aus. Die Weiterleitungen werden '
                      'gespeichert und beim Start der Ports wieder eingerichtet; sie wirken nur, wenn RX-Echo im '
                      'Seitenbereich eingeschaltet ist. Änderungen wirken nach „Speichern“ oder „OK“.',
                      'What one port receives, another port sends out again. The forwardings are saved and set up '
                      'again when the ports start; they only work when RX-Echo is switched on in the side panel. '
                      'Changes apply after "Save" or "OK".'),
    'cfg_echo_no_ports': ('RX-Echo braucht mindestens zwei laufende Funk-Ports.',
                          'RX-Echo needs at least two running radio ports.'),
    'cfg_echo_rule': ('Weiterleitung', 'Forwarding'),
    'cfg_echo_src': ('Empfangen auf', 'Received on'),
    'cfg_echo_dst': ('Senden auf', 'Send on'),
    'cfg_echo_calls': ('Nur von', 'Only from'),
    'cfg_echo_calls_hint': ('Rufzeichen mit Leerzeichen getrennt; leer = alle Stationen.',
                            'Callsigns separated by spaces; empty = all stations.'),
    'cfg_echo_set': ('Übernehmen', 'Apply'),
    'cfg_echo_remove': ('Entfernen', 'Remove'),
    'cfg_echo_empty': ('Keine Weiterleitung eingerichtet.', 'No forwarding set up.'),
    'cfg_echo_all': ('alle Stationen', 'all stations'),
    'cfg_echo_err_call': ('Ungültige Rufzeichen: {}', 'Invalid callsigns: {}'),
    'cfg_echo_err_port': ('Bitte zwei Ports wählen.', 'Please choose two ports.'),
    'cfg_echo_err_same': ('Empfangs- und Sendeport müssen verschieden sein.',
                          'Receive and send port must be different.'),
}

_TR_K7B = {
    # NL, FR, CZ, PL, PT, IT, RU, UA, ESP
    'cfg_ft_hint': ('Teksten voor de toetsen F1 tot F12 (ook in het menu Acties). Regels breken na 79 tekens. '
                    'Tekens die de gekozen codering niet kent, worden niet opgeslagen.',
                    'Textes pour les touches F1 à F12 (aussi dans le menu Actions). Les lignes sont coupées après '
                    '79 caractères. Les caractères inconnus de l’encodage choisi ne sont pas enregistrés.',
                    'Texty pro klávesy F1 až F12 (také v nabídce Akce). Řádky se zalamují po 79 znacích. Znaky, '
                    'které zvolené kódování nezná, se neuloží.',
                    'Teksty dla klawiszy F1 do F12 (także w menu Akcje). Wiersze są łamane po 79 znakach. Znaki '
                    'nieznane wybranemu kodowaniu nie są zapisywane.',
                    'Textos para as teclas F1 a F12 (também no menu Ações). As linhas quebram após 79 caracteres. '
                    'Caracteres que a codificação escolhida não conhece não são guardados.',
                    'Testi per i tasti da F1 a F12 (anche nel menu Azioni). Le righe vanno a capo dopo 79 '
                    'caratteri. I caratteri sconosciuti alla codifica scelta non vengono salvati.',
                    'Тексты для клавиш F1–F12 (также в меню «Действия»). Строки переносятся после 79 символов. '
                    'Символы, которых нет в выбранной кодировке, не сохраняются.',
                    'Тексти для клавіш F1–F12 (також у меню «Дії»). Рядки переносяться після 79 символів. '
                    'Символи, яких немає у вибраному кодуванні, не зберігаються.',
                    'Textos para las teclas F1 a F12 (también en el menú Acciones). Las líneas se cortan tras 79 '
                    'caracteres. Los caracteres que la codificación elegida no conoce no se guardan.'),
    'cfg_ft_encoding': ('Codering', 'Encodage', 'Kódování', 'Kodowanie', 'Codificação', 'Codifica', 'Кодировка',
                        'Кодування', 'Codificación'),
    'cfg_ft_bytes': ('{} bytes', '{} octets', '{} bajtů', '{} bajtów', '{} bytes', '{} byte', '{} байт', '{} байт',
                     '{} bytes'),
    'cfg_ft_bad_chars': ('Niet mogelijk in {}: {}', 'Impossible en {} : {}', 'V {} nelze: {}', 'Niemożliwe w {}: {}',
                         'Não é possível em {}: {}', 'Non possibile in {}: {}', 'Невозможно в {}: {}',
                         'Неможливо в {}: {}', 'No es posible en {}: {}'),
    'cfg_ft_err_encoding': ('F{}: onbekende codering {}.', 'F{} : encodage inconnu {}.', 'F{}: neznámé kódování {}.',
                            'F{}: nieznane kodowanie {}.', 'F{}: codificação desconhecida {}.',
                            'F{}: codifica sconosciuta {}.', 'F{}: неизвестная кодировка {}.',
                            'F{}: невідоме кодування {}.', 'F{}: codificación desconocida {}.'),
    'cfg_ft_err_chars': ('F{}: {} kent deze tekens niet: {} – tekens vervangen of een andere codering kiezen.',
                         'F{} : {} ne connaît pas ces caractères : {} – les remplacer ou choisir un autre encodage.',
                         'F{}: {} tyto znaky nezná: {} – nahraďte je nebo zvolte jiné kódování.',
                         'F{}: {} nie zna tych znaków: {} – zastąp je lub wybierz inne kodowanie.',
                         'F{}: {} não tem estes caracteres: {} – substitua-os ou escolha outra codificação.',
                         'F{}: {} non conosce questi caratteri: {} – sostituirli o scegliere un’altra codifica.',
                         'F{}: в {} нет этих символов: {} – замените их или выберите другую кодировку.',
                         'F{}: у {} немає цих символів: {} – замініть їх або виберіть інше кодування.',
                         'F{}: {} no tiene estos caracteres: {} – sustitúyalos o elija otra codificación.'),
    'cfg_echo_hint': (
        'Wat een poort ontvangt, zendt een andere poort nogmaals uit. De doorschakelingen worden opgeslagen en bij het starten van de poorten opnieuw ingesteld; ze werken alleen als RX-Echo in het zijpaneel aan staat. Wijzigingen werken na "Opslaan" of "OK".',
        'Ce qu’un port reçoit, un autre port le réémet. Les renvois sont enregistrés et rétablis au démarrage des ports ; ils n’agissent que si RX-Echo est activé dans le panneau latéral. Les modifications s’appliquent après « Enregistrer » ou « OK ».',
        'Co jeden port přijme, jiný port znovu vyšle. Přesměrování se ukládají a při startu portů se znovu nastaví; platí jen když je RX-Echo zapnuto v postranním panelu. Změny platí po „Uložit“ nebo „OK“.',
        'To, co odbierze jeden port, inny port nadaje ponownie. Przekierowania są zapisywane i odtwarzane przy starcie portów; działają tylko gdy RX-Echo jest włączone w panelu bocznym. Zmiany działają po „Zapisz” lub „OK”.',
        'O que uma porta recebe, outra porta volta a transmitir. Os reencaminhamentos são guardados e repostos no arranque das portas; só funcionam com o RX-Echo ligado no painel lateral. As alterações aplicam-se após "Guardar" ou "OK".',
        'Ciò che riceve una porta, un’altra porta lo ritrasmette. Gli inoltri vengono salvati e ripristinati all’avvio delle porte; funzionano solo se RX-Echo è attivo nel pannello laterale. Le modifiche valgono dopo «Salva» o «OK».',
        'То, что принимает один порт, другой порт передаёт снова. Пересылки сохраняются и восстанавливаются при запуске портов; они действуют, только если RX-Echo включён на боковой панели. Изменения действуют после «Сохранить» или «OK».',
        'Те, що приймає один порт, інший порт передає знову. Пересилання зберігаються й відновлюються під час запуску портів; вони діють, лише якщо RX-Echo увімкнено на боковій панелі. Зміни діють після «Зберегти» або «OK».',
        'Lo que recibe un puerto, otro puerto lo vuelve a transmitir. Los reenvíos se guardan y se restablecen al arrancar los puertos; solo funcionan con RX-Echo activado en el panel lateral. Los cambios se aplican tras «Guardar» u «OK».'),
    'cfg_echo_no_ports': ('RX-Echo heeft minstens twee actieve radiopoorten nodig.',
                          'RX-Echo nécessite au moins deux ports radio actifs.',
                          'RX-Echo potřebuje alespoň dva běžící rádiové porty.',
                          'RX-Echo wymaga co najmniej dwóch działających portów radiowych.',
                          'O RX-Echo precisa de pelo menos duas portas de rádio ativas.',
                          'RX-Echo richiede almeno due porte radio attive.',
                          'Для RX-Echo нужны минимум два работающих радиопорта.',
                          'Для RX-Echo потрібні щонайменше два робочі радіопорти.',
                          'RX-Echo necesita al menos dos puertos de radio activos.'),
    'cfg_echo_rule': ('Doorsturen', 'Retransmission', 'Přeposílání', 'Przekazywanie', 'Reencaminhamento',
                      'Inoltro', 'Пересылка', 'Пересилання', 'Reenvío'),
    'cfg_echo_src': ('Ontvangen op', 'Reçu sur', 'Přijato na', 'Odebrane na', 'Recebido em', 'Ricevuto su',
                     'Принято на', 'Прийнято на', 'Recibido en'),
    'cfg_echo_dst': ('Zenden op', 'Émettre sur', 'Vysílat na', 'Nadawaj na', 'Transmitir em', 'Trasmetti su',
                     'Передавать на', 'Передавати на', 'Transmitir en'),
    'cfg_echo_calls': ('Alleen van', 'Seulement de', 'Jen od', 'Tylko od', 'Só de', 'Solo da', 'Только от',
                       'Лише від', 'Solo de'),
    'cfg_echo_calls_hint': ('Roepnamen gescheiden door spaties; leeg = alle stations.',
                            'Indicatifs séparés par des espaces ; vide = toutes les stations.',
                            'Značky oddělené mezerami; prázdné = všechny stanice.',
                            'Znaki wywoławcze oddzielone spacjami; puste = wszystkie stacje.',
                            'Indicativos separados por espaços; vazio = todas as estações.',
                            'Nominativi separati da spazi; vuoto = tutte le stazioni.',
                            'Позывные через пробел; пусто = все станции.',
                            'Позивні через пробіл; порожньо = усі станції.',
                            'Indicativos separados por espacios; vacío = todas las estaciones.'),
    'cfg_echo_set': ('Toepassen', 'Appliquer', 'Použít', 'Zastosuj', 'Aplicar', 'Applica', 'Применить',
                     'Застосувати', 'Aplicar'),
    'cfg_echo_remove': ('Verwijderen', 'Supprimer', 'Odebrat', 'Usuń', 'Remover', 'Rimuovi', 'Удалить', 'Видалити',
                        'Quitar'),
    'cfg_echo_empty': ('Geen doorsturing ingesteld.', 'Aucune retransmission configurée.',
                       'Žádné přeposílání nenastaveno.', 'Brak skonfigurowanego przekazywania.',
                       'Nenhum reencaminhamento configurado.', 'Nessun inoltro impostato.',
                       'Пересылка не настроена.', 'Пересилання не налаштовано.', 'Ningún reenvío configurado.'),
    'cfg_echo_all': ('alle stations', 'toutes les stations', 'všechny stanice', 'wszystkie stacje',
                     'todas as estações', 'tutte le stazioni', 'все станции', 'усі станції',
                     'todas las estaciones'),
    'cfg_echo_err_call': ('Ongeldige roepnamen: {}', 'Indicatifs invalides : {}', 'Neplatné značky: {}',
                          'Nieprawidłowe znaki wywoławcze: {}', 'Indicativos inválidos: {}',
                          'Nominativi non validi: {}', 'Неверные позывные: {}', 'Неправильні позивні: {}',
                          'Indicativos no válidos: {}'),
    'cfg_echo_err_port': ('Kies twee poorten.', 'Choisir deux ports.', 'Zvolte dva porty.', 'Wybierz dwa porty.',
                          'Escolha duas portas.', 'Scegliere due porte.', 'Выберите два порта.',
                          'Виберіть два порти.', 'Elija dos puertos.'),
    'cfg_echo_err_same': ('Ontvangst- en zendpoort moeten verschillend zijn.',
                          'Les ports de réception et d’émission doivent être différents.',
                          'Přijímací a vysílací port se musí lišit.',
                          'Port odbioru i nadawania muszą być różne.',
                          'As portas de receção e transmissão têm de ser diferentes.',
                          'Le porte di ricezione e trasmissione devono essere diverse.',
                          'Порт приёма и порт передачи должны различаться.',
                          'Порт прийому та порт передавання мають бути різними.',
                          'Los puertos de recepción y transmisión deben ser distintos.'),
}

_DE_EN_K7C = {
    # ------------------------------------------------------------ tab Digipeater (K7)
    'cfg_digi_hint': ('Digipeater je eigener Station (jede Station aus dem Stationsfenster hat hier einen Eintrag). '
                      'Änderungen gelten sofort für neue Frames.',
                      'Digipeater per own station (every station from the station window has an entry here). '
                      'Changes apply at once to new frames.'),
    'cfg_digi_none': ('Noch keine eigene Station eingerichtet.', 'No own station set up yet.'),
    'cfg_digi_mode': ('Betrieb', 'Operation'),
    'cfg_digi_enabled': ('Digipeater ein', 'Digipeater on'),
    'cfg_digi_managed': ('L3-Digi (eigene Verbindung je Strecke)', 'L3 digi (own connection per hop)'),
    'cfg_digi_mode_hint': ('Ohne L3-Digi werden Frames nur wiederholt; grau dargestellte Einstellungen gelten nur '
                           'für den L3-Digi.',
                           'Without L3 digi frames are only repeated; settings shown grey apply to the L3 digi '
                           'only.'),
    'cfg_digi_tx_port': ('Sende-Port', 'Send port'),
    'cfg_digi_tx_ssid': ('SSID des Digi-Rufzeichens = Portnummer', 'SSID of the digi callsign = port number'),
    'cfg_digi_tx_mh': ('Port aus der MH-Liste', 'Port from the MH list'),
    'cfg_digi_tx_rx': ('Empfangs-Port', 'Receiving port'),
    'cfg_digi_via': ('VIA-Rufzeichen', 'VIA callsigns'),
    'cfg_digi_limits': ('Flusskontrolle', 'Flow control'),
    'cfg_digi_max_buff': ('Puffer bis RNR', 'Buffer until RNR'),
    'cfg_digi_max_n2': ('Wiederholungen (N2) bis RNR', 'Retries (N2) until RNR'),
    'cfg_digi_rx_fail': ('Aufgeben ohne Antwort nach', 'Give up without answer after'),
    'cfg_digi_limits_hint': ('0 schaltet die Grenze aus. Der Puffer in Byte gilt nur bei RNR-Faktor 0.',
                             '0 turns the limit off. The buffer in bytes applies only with RNR factor 0.'),
    # R43 gap audit (KOORDINATION>AX25-60, DEV-AX25): fields for the PRIO 38 D3-D5 keys
    'cfg_digi_page_basic': ('Grundeinstellungen', 'Basic settings'),
    'cfg_digi_page_more': ('Erweitert', 'Advanced'),
    'cfg_digi_rnr_factor': ('RNR ab Frames', 'RNR from frames'),
    'cfg_digi_more': ('Digi', 'Forwarding'),
    'cfg_digi_dm_on_fail': ('DM an den Rufenden bei Fehlschlag', 'DM to the caller on failure'),
    'cfg_digi_alias': ('Alias-Rufzeichen', 'Alias callsign'),
    'cfg_digi_max_vias': ('Höchstens Digis im Weg', 'At most digis in the path'),
    'cfg_digi_more_hint': ('Der Alias gilt genau so (mit SSID), leer = keiner. Frames mit mehr Digis im Weg '
                           'werden nicht weitergegeben (AX.25: 8).',
                           'The alias applies exactly as written (with SSID), empty = none. Frames with more digis '
                           'in the path are not repeated (AX.25: 8).'),
    'cfg_digi_ui': ('UI-Frames', 'UI frames'),
    'cfg_digi_ui_dupe': ('Gleiches UI nur einmal in', 'Same UI only once within'),
    'cfg_digi_ui_mh_rx': ('MH-Regel: auf dem Empfangsport', 'MH rule: on the receiving port'),
    'cfg_digi_ui_hint': ('0 s = aus. Ohne Haken gibt der L3-Digi UI-Frames bei „Port aus der MH-Liste“ nicht '
                         'weiter.',
                         '0 s = off. Unticked, the L3 digi does not repeat UI frames with "port from the MH list".'),
    'cfg_err_digi_alias': ('Alias „{}“ ist kein gültiges Rufzeichen.', 'Alias "{}" is not a valid callsign.'),
    # ------------------------------------------------------------ tab 1-Wire (K7)
    'cfg_ow_title': ('Sensoren', 'Sensors'),
    'cfg_ow_timer': ('Leseintervall (s)', 'Read interval (s)'),
    'cfg_ow_read': ('Bus lesen', 'Read bus'),
    'cfg_ow_remove_missing': ('Fehlende entfernen', 'Remove missing'),
    'cfg_ow_reading': ('Lese den 1-Wire-Bus …', 'Reading the 1-Wire bus …'),
    'cfg_ow_no_sensor': ('Kein Sensor gefunden.', 'No sensor found.'),
    'cfg_ow_read_error': ('Bus nicht lesbar – {}', 'Bus could not be read – {}'),
    'cfg_ow_found': ('{} Sensoren gefunden (höchstens {}).', '{} sensors found (at most {}).'),
    'cfg_ow_hint': ('Die Textvariablen ($1wire-1 …) zeigen in Texten die Temperatur des Sensors. Neue Sensoren '
                    'bekommen die nächste freie Variable; nicht gefundene bleiben, bis du sie entfernst.',
                    'The text variables ($1wire-1 …) show the sensor temperature in texts. New sensors get the '
                    'next free variable; sensors not found stay until you remove them.'),
    'cfg_ow_col_var': ('Textvariable', 'Text variable'),
    'cfg_ow_col_path': ('Sensor', 'Sensor'),
    'cfg_ow_col_value': ('Temperatur', 'Temperature'),
    'cfg_ow_col_state': ('Zustand', 'State'),
    'cfg_ow_found_yes': ('gefunden', 'found'),
    'cfg_ow_missing': ('nicht gefunden', 'not found'),
    'cfg_ow_err_crc': ('Fehler: CRC', 'Error: CRC'),                       # R83 GCV-24
    'cfg_ow_err_io': ('Fehler: Lesen', 'Error: read'),
    'cfg_ow_err_bad': ('Fehler: Wert', 'Error: value'),
    'cfg_ow_power_on': ('85 °C verworfen', '85 °C dropped'),               # R83 GCV-25: power-on value
    # ------------------------------------------------------------ tab GPIO (K7)
    'cfg_gpio_update': ('Aktualisieren', 'Refresh'),
    'cfg_gpio_pin_setup': ('Pin einrichten …', 'Set up pin …'),
    'cfg_gpio_hint': ('Pins werden im Fenster „Pin einrichten“ bearbeitet (Zeile wählen) und dort '
                      'gespeichert. Speichern/OK hier initialisiert die GPIOs danach neu.',
                      'Pins are edited in the “Set up pin” window (select a row) and saved there. Save/OK here '
                      'then re-initialises the GPIOs.'),
    'cfg_gpio_col_pin': ('GPIO', 'GPIO'),
    'cfg_gpio_col_dir': ('Richtung', 'Direction'),
    'cfg_gpio_col_pol': ('Polarität', 'Polarity'),
    'cfg_gpio_col_init': ('Startwert', 'Initial value'),
    'cfg_gpio_col_val': ('Wert', 'Value'),
    'cfg_gpio_col_blink': ('Blinken (s)', 'Blink (s)'),
    'cfg_gpio_col_hold': ('Halten (s)', 'Hold (s)'),
    'cfg_gpio_col_fnc': ('Funktion', 'Function'),
    'cfg_gpio_in': ('Eingang', 'input'),
    'cfg_gpio_out': ('Ausgang', 'output'),
    'cfg_gpio_high': ('aktiv high', 'active high'),
    'cfg_gpio_low': ('aktiv low', 'active low'),
}

_TR_K7C = {
    # NL, FR, CZ, PL, PT, IT, RU, UA, ESP
    'cfg_digi_hint': (
        'Digipeater per eigen station (elk station uit het stationsvenster heeft hier een regel). Wijzigingen gelden direct voor nieuwe frames.',
        'Digipeater par station propre (chaque station de la fenêtre station a ici une entrée). Les modifications s’appliquent aussitôt aux nouvelles trames.',
        'Digipeater pro vlastní stanici (každá stanice z okna stanic zde má záznam). Změny platí ihned pro nové rámce.',
        'Digipeater dla każdej własnej stacji (każda stacja z okna stacji ma tu wpis). Zmiany obowiązują od razu dla nowych ramek.',
        'Digipeater por estação própria (cada estação da janela de estações tem aqui uma entrada). As alterações aplicam-se logo a novas tramas.',
        'Digipeater per stazione propria (ogni stazione della finestra stazioni ha qui una voce). Le modifiche valgono subito per i nuovi frame.',
        'Дигипитер для каждой своей станции (у каждой станции из окна станций здесь есть запись). Изменения сразу действуют для новых кадров.',
        'Дигіпітер для кожної своєї станції (кожна станція з вікна станцій має тут запис). Зміни одразу діють для нових кадрів.',
        'Digipeater por estación propia (cada estación de la ventana de estaciones tiene aquí una entrada). Los cambios se aplican al momento a tramas nuevas.'),
    'cfg_digi_none': ('Nog geen eigen station ingesteld.', 'Aucune station propre configurée.',
                      'Zatím není nastavena žádná vlastní stanice.', 'Brak jeszcze własnej stacji.',
                      'Ainda nenhuma estação própria configurada.', 'Nessuna stazione propria ancora impostata.',
                      'Своя станция ещё не настроена.', 'Власну станцію ще не налаштовано.',
                      'Aún no hay ninguna estación propia configurada.'),
    'cfg_digi_mode': ('Werking', 'Fonctionnement', 'Provoz', 'Praca', 'Funcionamento', 'Funzionamento', 'Работа',
                      'Робота', 'Funcionamiento'),
    'cfg_digi_enabled': ('Digipeater aan', 'Digipeater activé', 'Digipeater zapnut', 'Digipeater włączony',
                         'Digipeater ligado', 'Digipeater attivo', 'Дигипитер вкл.', 'Дигіпітер увімк.',
                         'Digipeater activado'),
    'cfg_digi_managed': ('L3-digi (eigen verbinding per traject)', 'Digi L3 (connexion propre par tronçon)',
                         'L3 digi (vlastní spojení na úsek)', 'L3 digi (własne połączenie na odcinek)',
                         'Digi L3 (ligação própria por troço)', 'Digi L3 (connessione propria per tratta)',
                         'L3-диги (своё соединение на участок)', 'L3-дігі (власне з’єднання на ділянку)',
                         'Digi L3 (conexión propia por tramo)'),
    'cfg_digi_mode_hint': (
        'Zonder L3-digi worden frames alleen herhaald; grijze instellingen gelden alleen voor de L3-digi.',
        'Sans digi L3 les trames sont seulement répétées ; les réglages grisés ne valent que pour le digi L3.',
        'Bez L3 digi se rámce jen opakují; šedá nastavení platí jen pro L3 digi.',
        'Bez L3 digi ramki są tylko powtarzane; szare ustawienia dotyczą tylko L3 digi.',
        'Sem digi L3 as tramas são só repetidas; as definições a cinzento valem só para o digi L3.',
        'Senza digi L3 i frame vengono solo ripetuti; le impostazioni in grigio valgono solo per il digi L3.',
        'Без L3-диги кадры только повторяются; серые настройки действуют только для L3-диги.',
        'Без L3-дігі кадри лише повторюються; сірі налаштування діють лише для L3-дігі.',
        'Sin digi L3 las tramas solo se repiten; los ajustes en gris valen solo para el digi L3.'),
    'cfg_digi_tx_port': ('Zendpoort', 'Port d’émission', 'Vysílací port', 'Port nadawczy', 'Porta de envio',
                         'Porta di invio', 'Порт передачи', 'Порт передачі', 'Puerto de envío'),
    'cfg_digi_tx_ssid': ('SSID van de digiroepnaam = poortnummer', 'SSID de l’indicatif digi = numéro de port',
                         'SSID znaku digi = číslo portu', 'SSID znaku digi = numer portu',
                         'SSID do indicativo digi = número da porta', 'SSID del nominativo digi = numero porta',
                         'SSID позывного диги = номер порта', 'SSID позивного дігі = номер порту',
                         'SSID del indicativo digi = número de puerto'),
    'cfg_digi_tx_mh': ('Poort uit de MH-lijst', 'Port d’après la liste MH', 'Port ze seznamu MH',
                       'Port z listy MH', 'Porta da lista MH', 'Porta dalla lista MH', 'Порт из списка MH',
                       'Порт зі списку MH', 'Puerto de la lista MH'),
    'cfg_digi_tx_rx': ('Ontvangstpoort', 'Port de réception', 'Přijímací port', 'Port odbiorczy',
                       'Porta de receção', 'Porta di ricezione', 'Порт приёма', 'Порт приймання',
                       'Puerto de recepción'),
    'cfg_digi_via': ('VIA-roepnamen', 'Indicatifs VIA', 'Znaky VIA', 'Znaki VIA', 'Indicativos VIA',
                     'Nominativi VIA', 'Позывные VIA', 'Позивні VIA', 'Indicativos VIA'),
    'cfg_digi_limits': ('Stroomregeling', 'Contrôle de flux', 'Řízení toku', 'Sterowanie przepływem',
                        'Controlo de fluxo', 'Controllo di flusso', 'Управление потоком', 'Керування потоком',
                        'Control de flujo'),
    'cfg_digi_max_buff': ('Buffer tot RNR', 'Tampon jusqu’à RNR', 'Vyrovnávací paměť do RNR', 'Bufor do RNR',
                          'Buffer até RNR', 'Buffer fino a RNR', 'Буфер до RNR', 'Буфер до RNR',
                          'Búfer hasta RNR'),
    'cfg_digi_max_n2': ('Herhalingen (N2) tot RNR', 'Répétitions (N2) jusqu’à RNR', 'Opakování (N2) do RNR',
                        'Powtórzenia (N2) do RNR', 'Repetições (N2) até RNR', 'Ripetizioni (N2) fino a RNR',
                        'Повторы (N2) до RNR', 'Повтори (N2) до RNR', 'Reintentos (N2) hasta RNR'),
    'cfg_digi_rx_fail': ('Opgeven zonder antwoord na', 'Abandon sans réponse après', 'Vzdát bez odpovědi po',
                         'Zrezygnuj bez odpowiedzi po', 'Desistir sem resposta após', 'Rinunciare senza risposta dopo',
                         'Сдаться без ответа через', 'Здатися без відповіді через', 'Abandonar sin respuesta tras'),
    'cfg_digi_limits_hint': (
        '0 schakelt de grens uit. De buffer in bytes geldt alleen bij RNR-factor 0.',
        '0 désactive la limite. Le tampon en octets ne vaut qu’avec le facteur RNR 0.',
        '0 vypne limit. Vyrovnávací paměť v bajtech platí jen při faktoru RNR 0.',
        '0 wyłącza limit. Bufor w bajtach obowiązuje tylko przy współczynniku RNR 0.',
        '0 desliga o limite. O buffer em bytes só vale com fator RNR 0.',
        '0 disattiva il limite. Il buffer in byte vale solo con fattore RNR 0.',
        '0 отключает ограничение. Буфер в байтах действует только при коэффициенте RNR 0.',
        '0 вимикає обмеження. Буфер у байтах діє лише за коефіцієнта RNR 0.',
        '0 desactiva el límite. El búfer en bytes solo vale con factor RNR 0.'),
    'cfg_digi_page_basic': ('Basisinstellingen', 'Réglages de base', 'Základní nastavení', 'Ustawienia podstawowe',
                            'Definições básicas', 'Impostazioni di base', 'Основные настройки',
                            'Основні налаштування', 'Ajustes básicos'),
    'cfg_digi_page_more': ('Uitgebreid', 'Avancé', 'Rozšířené', 'Zaawansowane', 'Avançado', 'Avanzate',
                           'Дополнительно', 'Додатково', 'Avanzado'),
    'cfg_digi_rnr_factor': ('RNR vanaf frames', 'RNR à partir de trames', 'RNR od rámců', 'RNR od ramek',
                            'RNR a partir de tramas', 'RNR da frame', 'RNR от кадров', 'RNR від кадрів',
                            'RNR desde tramas'),
    'cfg_digi_more': ('Doorsturen', 'Retransmission', 'Předávání', 'Przekazywanie', 'Encaminhamento', 'Inoltro',
                      'Пересылка', 'Пересилання', 'Reenvío'),
    'cfg_digi_dm_on_fail': ('DM aan de beller bij mislukken', 'DM à l’appelant en cas d’échec',
                            'DM volajícímu při selhání', 'DM do wywołującego przy błędzie', 'DM ao chamador em falha',
                            'DM al chiamante se fallisce', 'DM вызывающему при сбое', 'DM тому, хто викликає, при збої',
                            'DM al llamante si falla'),
    'cfg_digi_alias': ('Alias-roepnaam', 'Indicatif alias', 'Alias značky', 'Znak alias', 'Indicativo alias',
                       'Nominativo alias', 'Позывной-псевдоним', 'Позивний-псевдонім', 'Indicativo alias'),
    'cfg_digi_max_vias': ('Hoogstens digi’s in de route', 'Digis au plus dans le chemin', 'Nejvýše digi v cestě',
                          'Najwyżej digi w ścieżce', 'No máximo digis no caminho', 'Al massimo digi nel percorso',
                          'Не более диги в пути', 'Не більше дігі в шляху', 'Como máximo digis en la ruta'),
    'cfg_digi_more_hint': (
        'De alias geldt precies zo (met SSID), leeg = geen. Frames met meer digi’s in de route worden niet '
        'doorgegeven (AX.25: 8).',
        'L’alias s’applique tel quel (avec SSID), vide = aucun. Les trames avec plus de digis dans le chemin ne '
        'sont pas répétées (AX.25 : 8).',
        'Alias platí přesně tak (se SSID), prázdné = žádný. Rámce s více digi v cestě se nepředávají (AX.25: 8).',
        'Alias obowiązuje dokładnie tak (z SSID), puste = brak. Ramki z większą liczbą digi w ścieżce nie są '
        'przekazywane (AX.25: 8).',
        'O alias vale exatamente assim (com SSID), vazio = nenhum. Tramas com mais digis no caminho não são '
        'repetidas (AX.25: 8).',
        'L’alias vale esattamente così (con SSID), vuoto = nessuno. I frame con più digi nel percorso non vengono '
        'ripetuti (AX.25: 8).',
        'Псевдоним действует точно так (с SSID), пусто = нет. Кадры с большим числом диги в пути не '
        'передаются (AX.25: 8).',
        'Псевдонім діє саме так (з SSID), порожньо = немає. Кадри з більшою кількістю дігі в шляху не '
        'передаються (AX.25: 8).',
        'El alias vale exactamente así (con SSID), vacío = ninguno. Las tramas con más digis en la ruta no se '
        'repiten (AX.25: 8).'),
    'cfg_digi_ui': ('UI-frames', 'Trames UI', 'Rámce UI', 'Ramki UI', 'Tramas UI', 'Frame UI', 'UI-кадры',
                    'UI-кадри', 'Tramas UI'),
    'cfg_digi_ui_dupe': ('Zelfde UI maar eenmaal binnen', 'Même UI une seule fois en', 'Stejné UI jen jednou za',
                         'To samo UI tylko raz w ciągu', 'Mesmo UI só uma vez em', 'Stesso UI solo una volta in',
                         'Одинаковый UI только раз за', 'Однаковий UI лише раз за', 'Mismo UI solo una vez en'),
    'cfg_digi_ui_mh_rx': ('MH-regel: op de ontvangstpoort', 'Règle MH : sur le port de réception',
                          'Pravidlo MH: na přijímacím portu', 'Reguła MH: na porcie odbioru',
                          'Regra MH: na porta de receção', 'Regola MH: sulla porta di ricezione',
                          'Правило MH: на порту приёма', 'Правило MH: на порту прийому',
                          'Regla MH: por el puerto de recepción'),
    'cfg_digi_ui_hint': (
        '0 s = uit. Zonder vinkje geeft de L3-digi UI-frames bij „poort uit de MH-lijst” niet door.',
        '0 s = désactivé. Sans coche, le digi L3 ne répète pas les trames UI avec « port de la liste MH ».',
        '0 s = vypnuto. Bez zaškrtnutí digi L3 nepředává rámce UI při „port ze seznamu MH“.',
        '0 s = wył. Bez zaznaczenia digi L3 nie przekazuje ramek UI przy „port z listy MH”.',
        '0 s = desligado. Sem visto, o digi L3 não repete tramas UI com «porta da lista MH».',
        '0 s = spento. Senza spunta il digi L3 non ripete i frame UI con «porta dalla lista MH».',
        '0 с = выкл. Без отметки L3-диги не передаёт UI-кадры при «порт из списка MH».',
        '0 с = вимк. Без позначки L3-дігі не передає UI-кадри при «порт зі списку MH».',
        '0 s = desactivado. Sin marca, el digi L3 no repite tramas UI con «puerto de la lista MH».'),
    'cfg_err_digi_alias': (
        'Alias „{}” is geen geldige roepnaam.', 'L’alias « {} » n’est pas un indicatif valide.',
        'Alias „{}“ není platná značka.', 'Alias „{}” nie jest prawidłowym znakiem.',
        'O alias «{}» não é um indicativo válido.', 'L’alias «{}» non è un nominativo valido.',
        'Псевдоним «{}» не является допустимым позывным.', 'Псевдонім «{}» не є допустимим позивним.',
        'El alias «{}» no es un indicativo válido.'),
    'cfg_ow_title': ('Sensoren', 'Capteurs', 'Čidla', 'Czujniki', 'Sensores', 'Sensori', 'Датчики', 'Датчики',
                     'Sensores'),
    'cfg_ow_timer': ('Leesinterval (s)', 'Intervalle de lecture (s)', 'Interval čtení (s)', 'Odstęp odczytu (s)',
                     'Intervalo de leitura (s)', 'Intervallo di lettura (s)', 'Интервал чтения (с)',
                     'Інтервал читання (с)', 'Intervalo de lectura (s)'),
    'cfg_ow_read': ('Bus lezen', 'Lire le bus', 'Číst sběrnici', 'Odczytaj magistralę', 'Ler o barramento',
                    'Leggi il bus', 'Прочитать шину', 'Прочитати шину', 'Leer el bus'),
    'cfg_ow_remove_missing': ('Ontbrekende verwijderen', 'Retirer les absents', 'Odebrat chybějící',
                              'Usuń brakujące', 'Remover em falta', 'Rimuovi mancanti', 'Удалить отсутствующие',
                              'Видалити відсутні', 'Quitar ausentes'),
    'cfg_ow_reading': ('1-Wire-bus wordt gelezen …', 'Lecture du bus 1-Wire …', 'Čtu sběrnici 1-Wire …',
                       'Odczyt magistrali 1-Wire …', 'A ler o barramento 1-Wire …', 'Lettura del bus 1-Wire …',
                       'Чтение шины 1-Wire …', 'Читання шини 1-Wire …', 'Leyendo el bus 1-Wire …'),
    'cfg_ow_no_sensor': ('Geen sensor gevonden.', 'Aucun capteur trouvé.', 'Nenalezeno žádné čidlo.',
                         'Nie znaleziono czujnika.', 'Nenhum sensor encontrado.', 'Nessun sensore trovato.',
                         'Датчик не найден.', 'Датчик не знайдено.', 'Ningún sensor encontrado.'),
    'cfg_ow_read_error': ('Bus niet leesbaar – {}', 'Bus illisible – {}', 'Sběrnici nelze číst – {}',
                          'Nie można odczytać magistrali – {}', 'Barramento ilegível – {}',
                          'Bus non leggibile – {}', 'Шина не читается – {}', 'Шина не читається – {}',
                          'Bus no legible – {}'),
    'cfg_ow_found': ('{} sensoren gevonden (hoogstens {}).', '{} capteurs trouvés (au plus {}).',
                     'Nalezeno čidel: {} (nejvýše {}).', 'Znaleziono czujników: {} (najwyżej {}).',
                     '{} sensores encontrados (no máximo {}).', '{} sensori trovati (al massimo {}).',
                     'Найдено датчиков: {} (не более {}).', 'Знайдено датчиків: {} (не більше {}).',
                     '{} sensores encontrados (como máximo {}).'),
    'cfg_ow_hint': (
        'De tekstvariabelen ($1wire-1 …) tonen in teksten de temperatuur van de sensor. Nieuwe sensoren krijgen de volgende vrije variabele; niet gevonden sensoren blijven tot je ze verwijdert.',
        'Les variables de texte ($1wire-1 …) affichent dans les textes la température du capteur. Les nouveaux capteurs reçoivent la variable libre suivante ; les absents restent jusqu’à ce que vous les retiriez.',
        'Textové proměnné ($1wire-1 …) ukazují v textech teplotu čidla. Nová čidla dostanou další volnou proměnnou; nenalezená zůstanou, dokud je neodeberete.',
        'Zmienne tekstowe ($1wire-1 …) pokazują w tekstach temperaturę czujnika. Nowe czujniki dostają następną wolną zmienną; nieznalezione zostają, aż je usuniesz.',
        'As variáveis de texto ($1wire-1 …) mostram nos textos a temperatura do sensor. Sensores novos recebem a próxima variável livre; os não encontrados ficam até os remover.',
        'Le variabili di testo ($1wire-1 …) mostrano nei testi la temperatura del sensore. I nuovi sensori ricevono la variabile libera successiva; quelli non trovati restano finché non li rimuovi.',
        'Текстовые переменные ($1wire-1 …) показывают в текстах температуру датчика. Новые датчики получают следующую свободную переменную; ненайденные остаются, пока вы их не удалите.',
        'Текстові змінні ($1wire-1 …) показують у текстах температуру датчика. Нові датчики отримують наступну вільну змінну; незнайдені лишаються, доки ви їх не видалите.',
        'Las variables de texto ($1wire-1 …) muestran en los textos la temperatura del sensor. Los sensores nuevos reciben la siguiente variable libre; los no encontrados quedan hasta que los quites.'),
    'cfg_ow_col_var': ('Tekstvariabele', 'Variable de texte', 'Textová proměnná', 'Zmienna tekstowa',
                       'Variável de texto', 'Variabile di testo', 'Переменная', 'Змінна', 'Variable de texto'),
    'cfg_ow_col_path': ('Sensor', 'Capteur', 'Čidlo', 'Czujnik', 'Sensor', 'Sensore', 'Датчик', 'Датчик',
                        'Sensor'),
    'cfg_ow_col_value': ('Temperatuur', 'Température', 'Teplota', 'Temperatura', 'Temperatura', 'Temperatura',
                         'Температура', 'Температура', 'Temperatura'),
    'cfg_ow_col_state': ('Toestand', 'État', 'Stav', 'Stan', 'Estado', 'Stato', 'Состояние', 'Стан', 'Estado'),
    'cfg_ow_found_yes': ('gevonden', 'trouvé', 'nalezeno', 'znaleziony', 'encontrado', 'trovato', 'найден',
                         'знайдено', 'encontrado'),
    'cfg_ow_missing': ('niet gevonden', 'introuvable', 'nenalezeno', 'nie znaleziono', 'não encontrado',
                       'non trovato', 'не найден', 'не знайдено', 'no encontrado'),
    'cfg_ow_err_crc': ('Fout: CRC', 'Erreur : CRC', 'Chyba: CRC', 'Błąd: CRC', 'Erro: CRC', 'Errore: CRC',
                       'Ошибка: CRC', 'Помилка: CRC', 'Error: CRC'),
    'cfg_ow_err_io': ('Fout: lezen', 'Erreur : lecture', 'Chyba: čtení', 'Błąd: odczyt', 'Erro: leitura',
                      'Errore: lettura', 'Ошибка: чтение', 'Помилка: читання', 'Error: lectura'),
    'cfg_ow_err_bad': ('Fout: waarde', 'Erreur : valeur', 'Chyba: hodnota', 'Błąd: wartość', 'Erro: valor',
                       'Errore: valore', 'Ошибка: число', 'Помилка: число', 'Error: valor'),
    'cfg_ow_power_on': ('85 °C verworpen', '85 °C rejeté', '85 °C zahozeno', '85 °C odrzucono',
                        '85 °C descartado', '85 °C scartato', '85 °C отброшено', '85 °C відкинуто',
                        '85 °C descartado'),
    'cfg_gpio_update': ('Vernieuwen', 'Actualiser', 'Obnovit', 'Odśwież', 'Atualizar', 'Aggiorna', 'Обновить',
                        'Оновити', 'Actualizar'),
    'cfg_gpio_pin_setup': ('Pin instellen …', 'Configurer la broche …', 'Nastavit pin …', 'Ustaw pin …',
                           'Configurar pino …', 'Imposta pin …', 'Настроить пин …', 'Налаштувати пін …',
                           'Configurar pin …'),
    'cfg_gpio_hint': (
        'Pins worden in het venster “Pin instellen” bewerkt (regel kiezen) en daar opgeslagen. Opslaan/OK hier initialiseert de GPIO’s daarna opnieuw.',
        'Les broches se modifient dans la fenêtre « Configurer la broche » (choisir une ligne) et y sont enregistrées. Enregistrer/OK ici réinitialise ensuite les GPIO.',
        'Piny se upravují v okně „Nastavit pin“ (vyberte řádek) a tam se ukládají. Uložit/OK zde pak GPIO znovu inicializuje.',
        'Piny edytuje się w oknie „Ustaw pin” (wybierz wiersz) i tam zapisuje. Zapisz/OK tutaj potem ponownie inicjuje GPIO.',
        'Os pinos editam-se na janela «Configurar pino» (escolher uma linha) e são guardados lá. Guardar/OK aqui reinicializa depois os GPIO.',
        'I pin si modificano nella finestra «Imposta pin» (scegli una riga) e lì si salvano. Salva/OK qui poi reinizializza i GPIO.',
        'Пины редактируются в окне «Настроить пин» (выберите строку) и сохраняются там. Сохранить/OK здесь затем заново инициализирует GPIO.',
        'Піни редагуються у вікні «Налаштувати пін» (виберіть рядок) і зберігаються там. Зберегти/OK тут потім заново ініціалізує GPIO.',
        'Los pines se editan en la ventana «Configurar pin» (elegir una fila) y se guardan allí. Guardar/OK aquí reinicializa después los GPIO.'),
    'cfg_gpio_col_pin': ('GPIO',) * 9,
    'cfg_gpio_col_dir': ('Richting', 'Direction', 'Směr', 'Kierunek', 'Direção', 'Direzione', 'Направление',
                         'Напрямок', 'Dirección'),
    'cfg_gpio_col_pol': ('Polariteit', 'Polarité', 'Polarita', 'Polaryzacja', 'Polaridade', 'Polarità',
                         'Полярность', 'Полярність', 'Polaridad'),
    'cfg_gpio_col_init': ('Startwaarde', 'Valeur initiale', 'Počáteční hodnota', 'Wartość początkowa',
                          'Valor inicial', 'Valore iniziale', 'Начальное', 'Початкове', 'Valor inicial'),
    'cfg_gpio_col_val': ('Waarde', 'Valeur', 'Hodnota', 'Wartość', 'Valor', 'Valore', 'Значение', 'Значення',
                         'Valor'),
    'cfg_gpio_col_blink': ('Knipperen (s)', 'Clignoter (s)', 'Blikání (s)', 'Miganie (s)', 'Piscar (s)',
                           'Lampeggio (s)', 'Мигание (с)', 'Блимання (с)', 'Parpadeo (s)'),
    'cfg_gpio_col_hold': ('Vasthouden (s)', 'Maintien (s)', 'Držení (s)', 'Podtrzymanie (s)', 'Manter (s)',
                          'Mantieni (s)', 'Удержание (с)', 'Утримання (с)', 'Mantener (s)'),
    'cfg_gpio_col_fnc': ('Functie', 'Fonction', 'Funkce', 'Funkcja', 'Função', 'Funzione', 'Функция', 'Функція',
                         'Función'),
    'cfg_gpio_in': ('ingang', 'entrée', 'vstup', 'wejście', 'entrada', 'ingresso', 'вход', 'вхід', 'entrada'),
    'cfg_gpio_out': ('uitgang', 'sortie', 'výstup', 'wyjście', 'saída', 'uscita', 'выход', 'вихід', 'salida'),
    'cfg_gpio_high': ('actief hoog', 'actif haut', 'aktivní high', 'aktywny wysoki', 'ativo alto', 'attivo alto',
                      'активный высокий', 'активний високий', 'activo alto'),
    'cfg_gpio_low': ('actief laag', 'actif bas', 'aktivní low', 'aktywny niski', 'ativo baixo', 'attivo basso',
                     'активный низкий', 'активний низький', 'activo bajo'),
}


# DEV-GUI G6b: settings tab "Monitor colours" (gui/settings/guiMonColorSettings.py). Appended by DEV-GUI,
# agreed with DEV-Config (CONFIG>GUI-7). The nine other languages were translated by an AI agent.
_DE_EN_G6 = {
    'cfg_monc_tab': ('Monitor-Farben', 'Monitor colours'),
    'cfg_monc_hint': ('Frames dieser Arten bekommen im Monitor eine eigene Schriftfarbe, zusätzlich zu den '
                  'Portfarben. Passen mehrere, gilt die oberste Zeile.',
                  'Frames of these kinds get their own text colour in the monitor, on top of the port '
                  'colours. If several match, the top row wins.'),
    'cfg_monc_cat_pms': ('Eigene PMS/BBS', 'Own PMS/BBS'),
    'cfg_monc_cat_prp': ('PRP', 'PRP'),
    'cfg_monc_cat_netrom': ('NET/ROM', 'NET/ROM'),
    'cfg_monc_cat_aprs': ('APRS', 'APRS'),
    'cfg_monc_choose': ('Farbe …', 'Colour …'),
    'cfg_monc_pms_call': ('Rufzeichen der eigenen PMS/BBS: {}', 'Call of the own PMS/BBS: {}'),
    'cfg_monc_bad_color': ('{}: keine gültige Farbe „{}“ (Form #rrggbb)', '{}: not a valid colour "{}" (form #rrggbb)'),
}

_TR_G6 = {
    'cfg_monc_tab': ('Monitorkleuren', 'Couleurs moniteur', 'Barvy monitoru', 'Kolory monitora', 'Cores do monitor',
                 'Colori monitor', 'Цвета монитора', 'Кольори монітора', 'Colores del monitor'),
    'cfg_monc_hint': ('Frames van deze soorten krijgen in de monitor een eigen tekstkleur, bovenop de poortkleuren. '
                  'Passen er meerdere, dan geldt de bovenste regel.',
                  'Les trames de ces types reçoivent leur propre couleur de texte dans le moniteur, en plus des '
                  'couleurs de port. Si plusieurs correspondent, la ligne du haut l’emporte.',
                  'Rámce těchto druhů dostanou v monitoru vlastní barvu textu navíc k barvám portů. '
                  'Pokud jich platí více, rozhoduje horní řádek.',
                  'Ramki tych rodzajów otrzymują w monitorze własny kolor tekstu, oprócz kolorów portów. '
                  'Jeśli pasuje kilka, decyduje górny wiersz.',
                  'Frames destes tipos recebem uma cor de texto própria no monitor, além das cores das portas. '
                  'Se vários coincidirem, vale a linha de cima.',
                  'I frame di questi tipi ricevono un colore di testo proprio nel monitor, oltre ai colori delle '
                  'porte. Se ne corrispondono più, vale la riga in alto.',
                  'Кадры этих видов получают в мониторе собственный цвет текста поверх цветов портов. '
                  'Если подходят несколько, действует верхняя строка.',
                  'Кадри цих видів отримують у моніторі власний колір тексту поверх кольорів портів. '
                  'Якщо підходять кілька, діє верхній рядок.',
                  'Las tramas de estos tipos reciben un color de texto propio en el monitor, además de los '
                  'colores de los puertos. Si coinciden varios, vale la fila superior.'),
    'cfg_monc_cat_pms': ('Eigen PMS/BBS', 'PMS/BBS propre', 'Vlastní PMS/BBS', 'Własny PMS/BBS', 'PMS/BBS própria',
                     'PMS/BBS propria', 'Своя PMS/BBS', 'Власна PMS/BBS', 'PMS/BBS propia'),
    'cfg_monc_choose': ('Kleur …', 'Couleur …', 'Barva …', 'Kolor …', 'Cor …', 'Colore …', 'Цвет …', 'Колір …',
                    'Color …'),
    'cfg_monc_pms_call': ('Roepnaam van eigen PMS/BBS: {}', 'Indicatif de la PMS/BBS propre : {}',
                      'Značka vlastní PMS/BBS: {}', 'Znak własnego PMS/BBS: {}', 'Indicativo da PMS/BBS própria: {}',
                      'Nominativo della PMS/BBS propria: {}', 'Позывной своей PMS/BBS: {}',
                      'Позивний власної PMS/BBS: {}', 'Indicativo de la PMS/BBS propia: {}'),
    'cfg_monc_bad_color': ('{}: geen geldige kleur "{}" (vorm #rrggbb)', '{} : couleur non valide « {} » (forme #rrggbb)',
                       '{}: neplatná barva „{}“ (tvar #rrggbb)', '{}: nieprawidłowy kolor „{}” (postać #rrggbb)',
                       '{}: cor inválida "{}" (forma #rrggbb)', '{}: colore non valido "{}" (forma #rrggbb)',
                       '{}: недопустимый цвет «{}» (формат #rrggbb)', '{}: неприпустимий колір «{}» (формат #rrggbb)',
                       '{}: color no válido "{}" (forma #rrggbb)'),
}


# Errors of cfg/cfg_schema.validate (central config schema SC1); the field label comes first.
# Not translated yet: the other languages fall back to English.
_DE_EN_SCHEMA = {
    'cfg_sch_err_unknown': ('{}: diese Einstellung ist unbekannt.', '{}: this setting is unknown.'),
    'cfg_sch_err_bool': ('{}: bitte ein oder aus wählen.', '{}: please choose on or off.'),
    'cfg_sch_err_float': ('{}: bitte eine Zahl von {} bis {} eingeben.', '{}: please enter a number from {} to {}.'),
    'cfg_sch_err_choice': ('{}: erlaubt sind nur: {}.', '{}: allowed are only: {}.'),
    'cfg_sch_err_text': ('{}: der Text enthält unerlaubte Zeichen.', '{}: the text contains characters that are not allowed.'),
    'cfg_sch_err_len': ('{}: höchstens {} Zeichen.', '{}: at most {} characters.'),
    'cfg_sch_err_call': ('{}: das Rufzeichen ist ungültig (z. B. MD1ABC-7).', '{}: the call is not valid (e.g. MD1ABC-7).'),
    'cfg_sch_err_call_pattern': ('{}: das Muster ist ungültig (A-Z, 0-9, * und ?, höchstens ein -, z. B. DL* oder *-15).',
                                 '{}: the pattern is not valid (A-Z, 0-9, * and ?, at most one -, e.g. DL* or *-15).'),
    'cfg_sch_err_time': ('{}: bitte eine Uhrzeit als HH:MM eingeben.', '{}: please enter a time as HH:MM.'),
    'cfg_sch_err_host': ('{}: die Adresse ist ungültig.', '{}: the address is not valid.'),
    'cfg_sch_err_ip': ('{}: bitte eine IPv4-Adresse eingeben (z. B. 192.0.2.1).',
                       '{}: please enter an IPv4 address (e.g. 192.0.2.1).'),
    'cfg_sch_err_list': ('{}: eine Liste wird erwartet.', '{}: a list is expected.'),
    'cfg_sch_err_list_len': ('{}: höchstens {} Einträge.', '{}: at most {} entries.'),
}


# L3/L4 (Lücken-Audit R42 Teil 2, KOORDINATION>CONFIG-42): config notices in the monitor (cfg/cfg_notices.py)
_DE_EN_NOTE = {
    'cfg_note_unreadable': (
        'Konfiguration: {} ist nicht lesbar. PoPT läuft ohne sie bzw. mit Werkseinstellungen weiter; das nächste '
        'Speichern überschreibt die alten Werte. Kopie: {}',
        'Config: {} cannot be read. PoPT goes on without it or with the factory settings; the next save overwrites '
        'the old values. Copy: {}'),
    'cfg_note_empty': (
        'Konfiguration: {} ist leer, PoPT läuft ohne sie weiter.',
        'Config: {} is empty, PoPT goes on without it.'),
    'cfg_note_left_out': (
        'Konfiguration: {} ist beschädigt und fehlt (Einzelheiten im Log).',
        'Config: {} is damaged and missing (details in the log).'),
    'cfg_note_auto_conn_off': (
        'BBS: „Ausgehende Forward-Verbindungen“ ist aus. Es ist jetzt der Hauptschalter für den Forward: Kein '
        'Forward-Partner wird angerufen. Bei Bedarf in den BBS-Einstellungen einschalten.',
        'BBS: "Outgoing forward connections" is off. It is the master switch for the forward now: no forward partner '
        'is called. Switch it on in the BBS settings if wanted.'),
    'cfg_note_not_written': (
        'Einstellungen NICHT gespeichert: {} ({}). Platte voll oder keine Schreibrechte? Ohne Abhilfe sind die '
        'Änderungen nach einem Neustart weg.',
        'Settings NOT saved: {} ({}). Disk full or no write permission? Unless fixed, the changes are gone after '
        'a restart.'),
    'cfg_note_rights_added': (      # R83-2 D2: level, rights
        'Rechte: Die Stufe „{}“ hatte eine eigene Liste ohne die später hinzugekommenen Rechte {} – ergänzt. '
        'Prüfen im Rechte-Level-Editor.',
        'Rights: the level "{}" had a list of its own without the rights made later {} – added. Check them in '
        'the rights level editor.'),
}
# NL, FR, CZ, PL, PT, IT, RU, UA, ESP - translated by an AI agent, placeholders kept
_TR_NOTE = {
    'cfg_note_unreadable': (
        'Configuratie: {} is niet leesbaar. PoPT gaat verder zonder of met de fabrieksinstellingen; de volgende '
        'keer opslaan overschrijft de oude waarden. Kopie: {}',
        'Configuration : {} est illisible. PoPT continue sans elle ou avec les réglages d\'usine ; la prochaine '
        'sauvegarde écrase les anciennes valeurs. Copie : {}',
        'Konfigurace: {} nelze přečíst. PoPT pokračuje bez ní nebo s továrním nastavením; příští uložení přepíše '
        'staré hodnoty. Kopie: {}',
        'Konfiguracja: {} jest nieczytelna. PoPT działa dalej bez niej lub z ustawieniami fabrycznymi; następny '
        'zapis nadpisze stare wartości. Kopia: {}',
        'Configuração: {} não pode ser lida. O PoPT continua sem ela ou com as definições de fábrica; a próxima '
        'gravação substitui os valores antigos. Cópia: {}',
        'Configurazione: {} non è leggibile. PoPT continua senza o con le impostazioni di fabbrica; il prossimo '
        'salvataggio sovrascrive i vecchi valori. Copia: {}',
        'Конфигурация: {} не читается. PoPT работает без неё или с заводскими настройками; следующее сохранение '
        'перезапишет старые значения. Копия: {}',
        'Конфігурація: {} не читається. PoPT працює без неї або із заводськими налаштуваннями; наступне '
        'збереження перезапише старі значення. Копія: {}',
        'Configuración: {} no se puede leer. PoPT sigue sin ella o con los ajustes de fábrica; el próximo '
        'guardado sobrescribe los valores antiguos. Copia: {}'),
    'cfg_note_empty': (
        'Configuratie: {} is leeg, PoPT gaat zonder verder.',
        'Configuration : {} est vide, PoPT continue sans elle.',
        'Konfigurace: {} je prázdná, PoPT pokračuje bez ní.',
        'Konfiguracja: {} jest pusta, PoPT działa dalej bez niej.',
        'Configuração: {} está vazia, o PoPT continua sem ela.',
        'Configurazione: {} è vuota, PoPT continua senza.',
        'Конфигурация: {} пуста, PoPT работает без неё.',
        'Конфігурація: {} порожня, PoPT працює без неї.',
        'Configuración: {} está vacía, PoPT sigue sin ella.'),
    'cfg_note_left_out': (
        'Configuratie: {} is beschadigd en ontbreekt (details in het log).',
        'Configuration : {} est endommagé et manque (détails dans le journal).',
        'Konfigurace: {} je poškozen a chybí (podrobnosti v logu).',
        'Konfiguracja: {} jest uszkodzony i brakuje go (szczegóły w logu).',
        'Configuração: {} está danificado e falta (detalhes no registo).',
        'Configurazione: {} è danneggiato e manca (dettagli nel log).',
        'Конфигурация: {} повреждён и отсутствует (подробности в логе).',
        'Конфігурація: {} пошкоджений і відсутній (подробиці в журналі).',
        'Configuración: {} está dañado y falta (detalles en el registro).'),
    'cfg_note_auto_conn_off': (
        'BBS: "Uitgaande forwardverbindingen" staat uit. Het is nu de hoofdschakelaar voor de forward: geen '
        'forward-partner wordt gebeld. Zet het zo nodig aan in de BBS-instellingen.',
        'BBS : « Connexions de forward sortantes » est désactivé. C\'est maintenant l\'interrupteur principal du '
        'forward : aucun partenaire n\'est appelé. Activez-le au besoin dans les réglages BBS.',
        'BBS: „Odchozí forward spojení“ je vypnuto. Je to teď hlavní vypínač forwardu: žádný partner není '
        'volán. V případě potřeby zapněte v nastavení BBS.',
        'BBS: „Wychodzące połączenia forwardu” jest wyłączone. To teraz główny przełącznik forwardu: żaden '
        'partner nie jest wywoływany. W razie potrzeby włącz w ustawieniach BBS.',
        'BBS: "Ligações de forward de saída" está desligado. Agora é o interruptor principal do forward: nenhum '
        'parceiro é chamado. Se necessário, ligue-o nas definições da BBS.',
        'BBS: "Connessioni di forward in uscita" è spento. Ora è l\'interruttore principale del forward: nessun '
        'partner viene chiamato. Se serve, accenderlo nelle impostazioni BBS.',
        'BBS: «Исходящие forward-соединения» выключено. Теперь это главный выключатель форварда: ни один '
        'партнёр не вызывается. При необходимости включите в настройках BBS.',
        'BBS: «Вихідні forward-з\'єднання» вимкнено. Тепер це головний вимикач форварду: жоден партнер не '
        'викликається. За потреби увімкніть у налаштуваннях BBS.',
        'BBS: "Conexiones de forward salientes" está apagado. Ahora es el interruptor principal del forward: no se '
        'llama a ningún socio. Actívelo si hace falta en los ajustes de la BBS.'),
    'cfg_note_not_written': (
        'Instellingen NIET opgeslagen: {} ({}). Schijf vol of geen schrijfrechten? Zonder oplossing zijn de '
        'wijzigingen na een herstart weg.',
        'Réglages NON enregistrés : {} ({}). Disque plein ou pas de droit d\'écriture ? Sans correction, les '
        'modifications sont perdues après un redémarrage.',
        'Nastavení NEULOŽENO: {} ({}). Plný disk nebo chybí práva k zápisu? Bez nápravy budou změny po '
        'restartu ztraceny.',
        'Ustawienia NIE zapisane: {} ({}). Pełny dysk lub brak praw zapisu? Bez naprawy zmiany znikną po '
        'restarcie.',
        'Definições NÃO gravadas: {} ({}). Disco cheio ou sem permissão de escrita? Sem correção, as '
        'alterações perdem-se após reiniciar.',
        'Impostazioni NON salvate: {} ({}). Disco pieno o nessun permesso di scrittura? Senza rimedio le '
        'modifiche vanno perse dopo un riavvio.',
        'Настройки НЕ сохранены: {} ({}). Диск полон или нет прав на запись? Без исправления изменения '
        'пропадут после перезапуска.',
        'Налаштування НЕ збережено: {} ({}). Диск повний або немає прав на запис? Без виправлення зміни '
        'зникнуть після перезапуску.',
        'Ajustes NO guardados: {} ({}). ¿Disco lleno o sin permiso de escritura? Sin solución, los cambios se '
        'pierden tras reiniciar.'),
    'cfg_note_rights_added': (
        'Rechten: het niveau "{}" had een eigen lijst zonder de later toegevoegde rechten {} – aangevuld. '
        'Controleer ze in de Rechtenniveau Editor.',
        'Droits : le niveau « {} » avait sa propre liste sans les droits ajoutés plus tard {} – complétée. '
        'À vérifier dans l\'Éditeur de niveau de droits.',
        'Práva: úroveň „{}“ měla vlastní seznam bez později přidaných práv {} – doplněno. '
        'Zkontrolujte v Editoru úrovně práv.',
        'Prawa: poziom „{}” miał własną listę bez później dodanych praw {} – uzupełniono. '
        'Sprawdź w Edytorze poziomu praw.',
        'Direitos: o nível "{}" tinha uma lista própria sem os direitos criados depois {} – completada. '
        'Verifique no Editor de nível de direitos.',
        'Diritti: il livello "{}" aveva una lista propria senza i diritti aggiunti dopo {} – completata. '
        'Controllare nell\'Editor Livello Diritti.',
        'Права: у уровня «{}» был свой список без добавленных позже прав {} – дополнен. '
        'Проверьте в Редакторе уровней прав.',
        'Права: рівень «{}» мав власний список без доданих пізніше прав {} – доповнено. '
        'Перевірте в Редакторі рівнів прав.',
        'Derechos: el nivel "{}" tenía una lista propia sin los derechos creados después {} – completada. '
        'Revíselo en el Editor de niveles de derechos.'),
}


# all 11 languages in one row (U7-7, moved from string_tab_pipe: the general tab's texts belong here, test_cfg_transfer_gui)
_FULL_U7 = {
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

# R46 S1 digi SSIDs (DEV-GUI-2, KOORDINATION>GUI-2-35), all 11 languages
_FULL_R46 = {
    'cfg_digi_ssids': ('Digi-SSIDs', 'Digi SSIDs', 'Digi-SSID\'s', 'SSID du digi', 'SSID digi', 'SSID digi',
                       'SSIDs do digi', 'SSID del digi', 'SSID дигипитера', 'SSID дигіпітера', 'SSID del digi'),
    'cfg_digi_ssids_tip': (
        'Nur bei Rufzeichen ohne SSID: z. B. 1, 7. Leer = jede SSID mit gleichnamigem Port. Andere SSIDs gehören '
        'anderen Geräten.',
        'Only for a callsign without SSID: e.g. 1, 7. Empty = every SSID with a port of that number. Other SSIDs '
        'belong to other devices.',
        'Alleen bij een roepnaam zonder SSID: bijv. 1, 7. Leeg = elke SSID met een poort van dat nummer. Andere '
        'SSID\'s horen bij andere apparaten.',
        'Seulement pour un indicatif sans SSID : p. ex. 1, 7. Vide = chaque SSID ayant un port de ce numéro. Les '
        'autres SSID appartiennent à d\'autres appareils.',
        'Jen pro značku bez SSID: např. 1, 7. Prázdné = každé SSID s portem téhož čísla. Ostatní SSID patří jiným '
        'zařízením.',
        'Tylko dla znaku bez SSID: np. 1, 7. Puste = każdy SSID z portem o tym numerze. Inne SSID należą do innych '
        'urządzeń.',
        'Só para um indicativo sem SSID: p. ex. 1, 7. Vazio = cada SSID com uma porta desse número. Outros SSID '
        'pertencem a outros aparelhos.',
        'Solo per un nominativo senza SSID: p. es. 1, 7. Vuoto = ogni SSID con una porta di quel numero. Gli altri '
        'SSID appartengono ad altri apparati.',
        'Только для позывного без SSID: напр. 1, 7. Пусто = каждый SSID с портом того же номера. Другие SSID '
        'принадлежат другим устройствам.',
        'Лише для позивного без SSID: напр. 1, 7. Порожньо = кожен SSID з портом того ж номера. Інші SSID '
        'належать іншим пристроям.',
        'Solo para un indicativo sin SSID: p. ej. 1, 7. Vacío = cada SSID con un puerto de ese número. Otros SSID '
        'pertenecen a otros equipos.'),
    # R46 S2/S3 digi (station ports only; UI keeps its path by default, the link switch is gone: no "too")
    'cfg_digi_station_ports': (
        'Nur auf Ports der Station', 'Only on ports of the station', 'Alleen op poorten van het station',
        'Seulement sur les ports de la station', 'Jen na portech stanice', 'Tylko na portach stacji',
        'Só nas portas da estação', 'Solo sulle porte della stazione', 'Только на портах станции',
        'Лише на портах станції', 'Solo en los puertos de la estación'),
    'cfg_digi_station_ports_tip': (
        'Ab Werk aus. An: Der Digi arbeitet nur auf Ports, auf denen seine Station eingetragen ist.',
        'Off by default. On: the digi works only on ports where its station is entered.',
        'Standaard uit. Aan: de digi werkt alleen op poorten waar zijn station is ingevuld.',
        'Désactivé par défaut. Activé : le digi ne travaille que sur les ports où sa station est inscrite.',
        'Výchozí vypnuto. Zapnuto: digi pracuje jen na portech, kde je zapsána jeho stanice.',
        'Domyślnie wyłączone. Włączone: digi działa tylko na portach, na których wpisana jest jego stacja.',
        'Desligado por predefinição. Ligado: o digi só trabalha nas portas onde a sua estação está registada.',
        'Spento per default. Acceso: il digi lavora solo sulle porte dove è inserita la sua stazione.',
        'По умолчанию выкл. Вкл: дигипитер работает только на портах, где указана его станция.',
        'Типово вимк. Увімк: дигіпітер працює лише на портах, де вказана його станція.',
        'Apagado por defecto. Encendido: el digi solo trabaja en los puertos donde está su estación.'),
    'cfg_digi_ui_short_via': (
        'UI-Frames: Weg kürzen', 'UI frames: shorten path', 'UI-frames: pad inkorten',
        'Trames UI : raccourcir le chemin', 'Rámce UI: zkrátit cestu', 'Ramki UI: skracać ścieżkę',
        'Tramas UI: encurtar caminho', 'Frame UI: accorciare il percorso', 'UI-кадры: сокращать путь',
        'UI-кадри: скорочувати шлях', 'Tramas UI: acortar ruta'),
    'cfg_digi_via_hint': (
        'Kürzen entfernt schon wiederholte Digis aus dem Weg eines UI-Frames. Ab Werk aus, wie AX.25 und TNN.',
        'Shortening drops digis already repeated from the path of a UI frame. Off by default, like AX.25 and TNN.',
        'Inkorten verwijdert al herhaalde digi\'s uit het pad van een UI-frame. Standaard uit, zoals AX.25 en TNN.',
        'Raccourcir retire du chemin d\'une trame UI les digis déjà répétés. Désactivé par défaut, comme AX.25 et '
        'TNN.',
        'Zkrácení odstraní z cesty rámce UI již opakované digi. Výchozí vypnuto, jako AX.25 a TNN.',
        'Skracanie usuwa ze ścieżki ramki UI już powtórzone digi. Domyślnie wyłączone, jak AX.25 i TNN.',
        'Encurtar retira do caminho de uma trama UI os digis já repetidos. Desligado por predefinição, como AX.25 '
        'e TNN.',
        'Accorciare toglie dal percorso di un frame UI i digi già ripetuti. Spento per default, come AX.25 e TNN.',
        'Сокращение убирает из пути UI-кадра уже повторившие дигипитеры. По умолчанию выкл., как AX.25 и TNN.',
        'Скорочення прибирає зі шляху UI-кадру вже повторені дигіпітери. Типово вимк., як AX.25 і TNN.',
        'Acortar quita de la ruta de una trama UI los digis ya repetidos. Apagado por defecto, como AX.25 y TNN.'),
    'cfg_err_digi_ssids': (
        'Digi-SSIDs: nur Zahlen {}–{}, getrennt durch Komma oder Leerzeichen.',
        'Digi SSIDs: numbers {}–{} only, separated by comma or space.',
        'Digi-SSID\'s: alleen getallen {}–{}, gescheiden door komma of spatie.',
        'SSID du digi : uniquement des nombres {}–{}, séparés par virgule ou espace.',
        'SSID digi: jen čísla {}–{}, oddělená čárkou nebo mezerou.',
        'SSID digi: tylko liczby {}–{}, oddzielone przecinkiem lub spacją.',
        'SSIDs do digi: só números {}–{}, separados por vírgula ou espaço.',
        'SSID del digi: solo numeri {}–{}, separati da virgola o spazio.',
        'SSID дигипитера: только числа {}–{} через запятую или пробел.',
        'SSID дигіпітера: лише числа {}–{} через кому або пробіл.',
        'SSID del digi: solo números {}–{}, separados por coma o espacio.'),
}

# R47 digi options like TNN (DEV-NetRom, BEFUND_DIGI_L2_R46 6.4), all 11 languages
_FULL_R47_DIGI = {
    'cfg_digi_page_tnn': ('Wie TNN', 'Like TNN', 'Zoals TNN', 'Comme TNN', 'Jako TNN', 'Jak TNN', 'Como TNN',
                          'Come TNN', 'Как TNN', 'Як TNN', 'Como TNN'),
    'cfg_digi_tnn': ('Verhalten wie TNN', 'Behaviour like TNN', 'Gedrag zoals TNN', 'Comportement comme TNN',
                     'Chování jako TNN', 'Zachowanie jak TNN', 'Comportamento como TNN',
                     'Comportamento come TNN', 'Поведение как TNN', 'Поведінка як TNN',
                     'Comportamiento como TNN'),
    'cfg_digi_downlink': ('Weg der Weiterverbindung', 'Path of the onward link', 'Pad van de doorverbinding',
                          'Chemin de la liaison suivante', 'Cesta navazujícího spojení',
                          'Ścieżka dalszego połączenia', 'Caminho da ligação seguinte',
                          'Percorso del collegamento successivo', 'Путь дальнейшего соединения',
                          'Шлях подальшого з’єднання', 'Ruta del enlace siguiente'),
    'cfg_digi_downlink_full': ('Voller Weg (ab Werk)', 'Full path (default)', 'Volledig pad (standaard)',
                               'Chemin complet (par défaut)', 'Celá cesta (výchozí)', 'Pełna ścieżka (domyślnie)',
                               'Caminho completo (predefinição)', 'Percorso completo (default)',
                               'Полный путь (по умолчанию)', 'Повний шлях (типово)',
                               'Ruta completa (por defecto)'),
    'cfg_digi_downlink_entry': ('Erster Digi + eigener Eintrag', 'First digi + own entry',
                                'Eerste digi + eigen invoer', 'Premier digi + propre entrée',
                                'První digi + vlastní záznam', 'Pierwszy digi + własny wpis',
                                'Primeiro digi + entrada própria', 'Primo digi + voce propria',
                                'Первый дигипитер + своя запись', 'Перший дигіпітер + власний запис',
                                'Primer digi + entrada propia'),
    'cfg_digi_downlink_tip': (
        'Verwalteter Digi. Ab Werk geht die Weiterverbindung mit dem vollen Weg des Anrufers hinaus. Wie TNN: nur '
        'sein erster Digi, der eigene Eintrag und der Rest.',
        'Managed digi. By default the onward link goes out with the caller\'s full path. Like TNN: only his first '
        'digi, our entry and the rest.',
        'Beheerde digi. Standaard gaat de doorverbinding uit met het volledige pad van de beller. Zoals TNN: alleen '
        'zijn eerste digi, de eigen invoer en de rest.',
        'Digi géré. Par défaut la liaison suivante part avec le chemin complet de l\'appelant. Comme TNN : seulement '
        'son premier digi, notre entrée et le reste.',
        'Spravovaný digi. Výchozí: navazující spojení jde s celou cestou volajícího. Jako TNN: jen jeho první digi, '
        'vlastní záznam a zbytek.',
        'Zarządzany digi. Domyślnie dalsze połączenie wychodzi z pełną ścieżką wywołującego. Jak TNN: tylko jego '
        'pierwszy digi, własny wpis i reszta.',
        'Digi gerido. Por predefinição a ligação seguinte sai com o caminho completo de quem chama. Como TNN: só o '
        'seu primeiro digi, a entrada própria e o resto.',
        'Digi gestito. Per default il collegamento successivo esce con il percorso completo di chi chiama. Come TNN: '
        'solo il suo primo digi, la voce propria e il resto.',
        'Управляемый дигипитер. По умолчанию дальнейшее соединение идёт с полным путём вызывающего. Как TNN: только '
        'его первый дигипитер, своя запись и остаток.',
        'Керований дигіпітер. Типово подальше з’єднання йде з повним шляхом того, хто викликає. Як TNN: лише його '
        'перший дигіпітер, власний запис і решта.',
        'Digi gestionado. Por defecto el enlace siguiente sale con la ruta completa de quien llama. Como TNN: solo su '
        'primer digi, la entrada propia y el resto.'),
    'cfg_digi_collision_ssid': ('Andere SSID bei belegter Adresse', 'Other SSID if the address is in use',
                                'Andere SSID bij bezet adres', 'Autre SSID si l\'adresse est occupée',
                                'Jiné SSID při obsazené adrese', 'Inny SSID przy zajętym adresie',
                                'Outro SSID se o endereço estiver ocupado', 'Altro SSID se l\'indirizzo è occupato',
                                'Другой SSID при занятом адресе', 'Інший SSID при зайнятій адресі',
                                'Otro SSID si la dirección está ocupada'),
    'cfg_digi_collision_ssid_tip': (
        'Ab Werk aus: DM an den Anrufer, wie TNN. An: eigener Eintrag mit der nächsten freien SSID.',
        'Off by default: DM to the caller, like TNN. On: own entry with the next free SSID.',
        'Standaard uit: DM aan de beller, zoals TNN. Aan: eigen invoer met de volgende vrije SSID.',
        'Désactivé par défaut : DM à l\'appelant, comme TNN. Activé : propre entrée avec le SSID libre suivant.',
        'Výchozí vypnuto: DM volajícímu, jako TNN. Zapnuto: vlastní záznam s dalším volným SSID.',
        'Domyślnie wyłączone: DM do wywołującego, jak TNN. Włączone: własny wpis z następnym wolnym SSID.',
        'Desligado por predefinição: DM a quem chama, como TNN. Ligado: entrada própria com o SSID livre seguinte.',
        'Spento per default: DM a chi chiama, come TNN. Acceso: voce propria con il prossimo SSID libero.',
        'По умолчанию выкл.: DM вызывающему, как TNN. Вкл: своя запись со следующим свободным SSID.',
        'Типово вимк.: DM тому, хто викликає, як TNN. Увімк: власний запис із наступним вільним SSID.',
        'Apagado por defecto: DM a quien llama, como TNN. Encendido: entrada propia con el siguiente SSID libre.'),
    'cfg_digi_ssid_ui_only': ('SSID = Port nur für UI', 'SSID = port for UI only', 'SSID = poort alleen voor UI',
                              'SSID = port seulement pour UI', 'SSID = port jen pro UI', 'SSID = port tylko dla UI',
                              'SSID = porta só para UI', 'SSID = porta solo per UI', 'SSID = порт только для UI',
                              'SSID = порт лише для UI', 'SSID = puerto solo para UI'),
    'cfg_digi_ssid_ui_only_tip': (
        'Connects nur über das Stationsrufzeichen und den Alias, Sendeport aus der MH-Liste (wie TNN).',
        'Connects only via the station callsign and the alias, TX port from the MH list (like TNN).',
        'Connects alleen via de stationsroepnaam en de alias, zendpoort uit de MH-lijst (zoals TNN).',
        'Connexions seulement via l\'indicatif de la station et l\'alias, port d\'émission de la liste MH '
        '(comme TNN).',
        'Spojení jen přes značku stanice a alias, vysílací port ze seznamu MH (jako TNN).',
        'Połączenia tylko przez znak stacji i alias, port nadawczy z listy MH (jak TNN).',
        'Ligações só pelo indicativo da estação e pelo alias, porta de envio da lista MH (como TNN).',
        'Connessioni solo tramite il nominativo della stazione e l\'alias, porta di invio dalla lista MH '
        '(come TNN).',
        'Соединения только через позывной станции и алиас, порт передачи из списка MH (как TNN).',
        'З’єднання лише через позивний станції та аліас, порт передачі зі списку MH (як TNN).',
        'Conexiones solo por el indicativo de la estación y el alias, puerto de envío de la lista MH (como TNN).'),
    'cfg_digi_ui_port_ssid': ('UI: Empfangsport als SSID', 'UI: receiving port as SSID', 'UI: ontvangstpoort als SSID',
                              'UI : port de réception comme SSID', 'UI: přijímací port jako SSID',
                              'UI: port odbiorczy jako SSID', 'UI: porta de receção como SSID',
                              'UI: porta di ricezione come SSID', 'UI: порт приёма как SSID',
                              'UI: порт прийому як SSID', 'UI: puerto de recepción como SSID'),
    'cfg_digi_ui_port_ssid_tip': (
        'UI über die SSID-Portweiche: der eigene Eintrag trägt die Nummer des Empfangsports, Antworten finden '
        'zurück (wie TNN).',
        'UI through the SSID port switch: our entry carries the number of the receiving port, answers find their '
        'way back (like TNN).',
        'UI via de SSID-poortwissel: de eigen invoer draagt het nummer van de ontvangstpoort, antwoorden vinden de '
        'weg terug (zoals TNN).',
        'UI via l\'aiguillage SSID : notre entrée porte le numéro du port de réception, les réponses retrouvent le '
        'chemin (comme TNN).',
        'UI přes výhybku SSID: vlastní záznam nese číslo přijímacího portu, odpovědi najdou cestu zpět '
        '(jako TNN).',
        'UI przez zwrotnicę SSID: własny wpis niesie numer portu odbiorczego, odpowiedzi znajdą drogę powrotną '
        '(jak TNN).',
        'UI pelo comutador SSID: a entrada própria leva o número da porta de receção, as respostas encontram o '
        'caminho (como TNN).',
        'UI tramite lo scambio SSID: la voce propria porta il numero della porta di ricezione, le risposte trovano '
        'la via (come TNN).',
        'UI через переключатель SSID: своя запись несёт номер порта приёма, ответы находят путь назад (как TNN).',
        'UI через перемикач SSID: власний запис несе номер порту прийому, відповіді знаходять шлях назад '
        '(як TNN).',
        'UI por el conmutador SSID: la entrada propia lleva el número del puerto de recepción, las respuestas '
        'encuentran el camino (como TNN).'),
    'cfg_digi_alias_any_ssid': ('Alias mit jeder SSID', 'Alias with any SSID', 'Alias met elke SSID',
                                'Alias avec tout SSID', 'Alias s libovolným SSID', 'Alias z dowolnym SSID',
                                'Alias com qualquer SSID', 'Alias con qualsiasi SSID', 'Алиас с любым SSID',
                                'Аліас з будь-яким SSID', 'Alias con cualquier SSID'),
    'cfg_digi_alias_any_ssid_tip': (
        'Ab Werk aus: der Alias gilt nur genau wie eingetragen. An: mit jeder SSID (wie TNN).',
        'Off by default: the alias matches only exactly as entered. On: with any SSID (like TNN).',
        'Standaard uit: de alias geldt alleen precies zoals ingevuld. Aan: met elke SSID (zoals TNN).',
        'Désactivé par défaut : l\'alias ne vaut que tel qu\'inscrit. Activé : avec tout SSID (comme TNN).',
        'Výchozí vypnuto: alias platí jen přesně, jak je zapsán. Zapnuto: s libovolným SSID (jako TNN).',
        'Domyślnie wyłączone: alias działa tylko dokładnie jak wpisany. Włączone: z dowolnym SSID (jak TNN).',
        'Desligado por predefinição: o alias só vale tal como registado. Ligado: com qualquer SSID (como TNN).',
        'Spento per default: l\'alias vale solo esattamente come inserito. Acceso: con qualsiasi SSID (come TNN).',
        'По умолчанию выкл.: алиас действует только точно как указан. Вкл: с любым SSID (как TNN).',
        'Типово вимк.: аліас діє лише точно як вказано. Увімк: з будь-яким SSID (як TNN).',
        'Apagado por defecto: el alias vale solo tal como está. Encendido: con cualquier SSID (como TNN).'),
    'cfg_digi_tnn_hint': (
        'Ab Werk ist alles wie bisher. Die Weiterverbindung betrifft nur den verwalteten Digi.',
        'By default everything is as before. The onward link concerns the managed digi only.',
        'Standaard is alles zoals voorheen. De doorverbinding geldt alleen voor de beheerde digi.',
        'Par défaut tout reste comme avant. La liaison suivante ne concerne que le digi géré.',
        'Ve výchozím stavu je vše jako dosud. Navazující spojení se týká jen spravovaného digi.',
        'Domyślnie wszystko jak dotąd. Dalsze połączenie dotyczy tylko zarządzanego digi.',
        'Por predefinição tudo fica como antes. A ligação seguinte só diz respeito ao digi gerido.',
        'Per default tutto resta come prima. Il collegamento successivo riguarda solo il digi gestito.',
        'По умолчанию всё как раньше. Дальнейшее соединение касается только управляемого дигипитера.',
        'Типово все як раніше. Подальше з’єднання стосується лише керованого дигіпітера.',
        'Por defecto todo sigue como antes. El enlace siguiente solo afecta al digi gestionado.'),
}


# Fern-GUI S2 R55: the Export/Import tab over the core's commands cfg.export / cfg.import (all 11 languages;
# NL..ESP translated by an AI agent, placeholders kept)
_FULL_R55_TRANSFER = {
    'cfg_busy': ('Bitte warten …', 'Please wait …', 'Even geduld …', 'Veuillez patienter …', 'Čekejte prosím …',
                 'Proszę czekać …', 'Aguarde …', 'Attendere …', 'Подождите …', 'Зачекайте …', 'Espere …'),
    'cfg_err_no_core': ('Keine Verbindung zum PoPT-Kern – bitte später erneut versuchen.',
                        'No connection to the PoPT core – please try again later.',
                        'Geen verbinding met de PoPT-kern – probeer het later opnieuw.',
                        'Pas de connexion au noyau PoPT – réessayez plus tard.',
                        'Žádné spojení s jádrem PoPT – zkuste to později znovu.',
                        'Brak połączenia z rdzeniem PoPT – spróbuj ponownie później.',
                        'Sem ligação ao núcleo PoPT – tente novamente mais tarde.',
                        'Nessuna connessione al nucleo PoPT – riprovare più tardi.',
                        'Нет соединения с ядром PoPT – повторите попытку позже.',
                        'Немає з’єднання з ядром PoPT – спробуйте пізніше.',
                        'Sin conexión con el núcleo de PoPT – inténtelo más tarde.'),
    'cfg_err_path': ('Kein gültiger Dateipfad (der Ordner muss vorhanden sein).',
                     'Not a valid file path (the folder must exist).',
                     'Geen geldig bestandspad (de map moet bestaan).',
                     'Chemin de fichier non valide (le dossier doit exister).',
                     'Neplatná cesta k souboru (složka musí existovat).',
                     'Nieprawidłowa ścieżka pliku (folder musi istnieć).',
                     'Caminho de ficheiro inválido (a pasta tem de existir).',
                     'Percorso file non valido (la cartella deve esistere).',
                     'Недопустимый путь к файлу (папка должна существовать).',
                     'Недійсний шлях до файлу (тека має існувати).',
                     'Ruta de archivo no válida (la carpeta debe existir).'),
    'cfg_err_data_dir': ('Nie in den PoPT-Datenordner – bitte einen anderen Ordner wählen.',
                         'Never into the PoPT data folder – please choose another folder.',
                         'Nooit in de PoPT-gegevensmap – kies een andere map.',
                         'Jamais dans le dossier de données PoPT – choisissez un autre dossier.',
                         'Nikdy do datové složky PoPT – zvolte jinou složku.',
                         'Nigdy do folderu danych PoPT – wybierz inny folder.',
                         'Nunca na pasta de dados do PoPT – escolha outra pasta.',
                         'Mai nella cartella dati di PoPT – scegliere un’altra cartella.',
                         'Никогда в папку данных PoPT – выберите другую папку.',
                         'Ніколи в теку даних PoPT – виберіть іншу теку.',
                         'Nunca en la carpeta de datos de PoPT – elija otra carpeta.'),
    'cfg_err_exists_foreign': ('Die Datei ist kein PoPT-Export und wird nicht ersetzt.',
                               'The file is not a PoPT export and is not replaced.',
                               'Het bestand is geen PoPT-export en wordt niet vervangen.',
                               'Le fichier n’est pas un export PoPT et n’est pas remplacé.',
                               'Soubor není export PoPT a nebude nahrazen.',
                               'Plik nie jest eksportem PoPT i nie zostanie zastąpiony.',
                               'O ficheiro não é uma exportação do PoPT e não é substituído.',
                               'Il file non è un’esportazione PoPT e non viene sostituito.',
                               'Файл не является экспортом PoPT и не заменяется.',
                               'Файл не є експортом PoPT і не замінюється.',
                               'El archivo no es una exportación de PoPT y no se reemplaza.'),
    'cfg_err_refused': ('Vom PoPT-Kern abgelehnt: {}', 'Refused by the PoPT core: {}', 'Geweigerd door de PoPT-kern: {}',
                        'Refusé par le noyau PoPT : {}', 'Odmítnuto jádrem PoPT: {}', 'Odrzucone przez rdzeń PoPT: {}',
                        'Recusado pelo núcleo PoPT: {}', 'Rifiutato dal nucleo PoPT: {}', 'Отклонено ядром PoPT: {}',
                        'Відхилено ядром PoPT: {}', 'Rechazado por el núcleo de PoPT: {}'),
    'cfg_export_overwrite': ('Die Datei {} gibt es schon. Ersetzen?', 'The file {} exists already. Replace it?',
                             'Het bestand {} bestaat al. Vervangen?', 'Le fichier {} existe déjà. Le remplacer ?',
                             'Soubor {} již existuje. Nahradit?', 'Plik {} już istnieje. Zastąpić?',
                             'O ficheiro {} já existe. Substituir?', 'Il file {} esiste già. Sostituirlo?',
                             'Файл {} уже существует. Заменить?', 'Файл {} уже існує. Замінити?',
                             'El archivo {} ya existe. ¿Reemplazarlo?'),
    'cfg_ui_sections': ('Bleibt auf diesem Rechner, nicht übernommen: {}', 'Stays on this computer, not taken: {}',
                        'Blijft op deze computer, niet overgenomen: {}', 'Reste sur cet ordinateur, non repris : {}',
                        'Zůstává na tomto počítači, nepřevzato: {}', 'Zostaje na tym komputerze, nie przejęte: {}',
                        'Fica neste computador, não importado: {}', 'Resta su questo computer, non ripreso: {}',
                        'Остаётся на этом компьютере, не перенесено: {}', 'Лишається на цьому комп’ютері, не перенесено: {}',
                        'Se queda en este ordenador, no se toma: {}'),
}


# P159 (KOORDINATION>WEB-49 F3, DEV-Web): dialog 'Station map (MAP): accesses' behind a button of the page General.
# Order: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_FULL_P159 = {
    'cfg_si_btn': ('Stationskarte (MAP): Zugänge …', 'Station map (MAP): accesses …',
               'Stationskaart (MAP): toegangen …', 'Carte de station (MAP) : accès …',
               'Mapa stanice (MAP): přístupy …', 'Mapa stacji (MAP): dostępy …',
               'Mapa da estação (MAP): acessos …', 'Mappa stazione (MAP): accessi …',
               'Карта станции (MAP): доступы …', 'Карта станції (MAP): доступи …',
               'Mapa de la estación (MAP): accesos …'),
    'cfg_si_dlg_title': ('Stationskarte (MAP): Zugänge', 'Station map (MAP): accesses',
                     'Stationskaart (MAP): toegangen', 'Carte de station (MAP) : accès',
                     'Mapa stanice (MAP): přístupy', 'Mapa stacji (MAP): dostępy',
                     'Mapa da estação (MAP): acessos', 'Mappa stazione (MAP): accessi',
                     'Карта станции (MAP): доступы', 'Карта станції (MAP): доступи',
                     'Mapa de la estación (MAP): accesos'),
    'cfg_si_dlg_note': (
        'Welche Zugänge der CLI-Befehl MAP fremden Nutzern zeigt. Ohne Häkchen: nur Heimnetz, MAP zeigt den Zugang '
        'nur dem Sysop. Adressen aus der Konfiguration erscheinen nie, nur die hier eingetragene öffentliche Adresse '
        '(Hostname mit TLD oder öffentliche IP, wahlweise mit Port; wird nicht aufgelöst).',
        'Which accesses the CLI command MAP shows to other users. Without a tick: home network only, MAP shows the '
        'access to the sysop only. Addresses from the configuration never appear, only the public address entered '
        'here (host name with TLD or public IP, optional port; never resolved).',
        'Welke toegangen het CLI-commando MAP aan andere gebruikers toont. Zonder vinkje: alleen thuisnetwerk, MAP '
        'toont de toegang alleen aan de sysop. Adressen uit de configuratie verschijnen nooit, alleen het hier '
        'ingevoerde openbare adres (hostnaam met TLD of openbaar IP, optioneel poort; wordt niet opgezocht).',
        "Les accès que la commande CLI MAP montre aux autres utilisateurs. Sans coche : réseau domestique "
        "seulement, MAP ne montre l'accès qu'au sysop. Les adresses de la configuration n'apparaissent jamais, "
        "seulement l'adresse publique saisie ici (nom d'hôte avec TLD ou IP publique, port facultatif ; jamais "
        "résolu).",
        'Které přístupy příkaz CLI MAP ukazuje cizím uživatelům. Bez zaškrtnutí: jen domácí síť, MAP ukazuje '
        'přístup jen sysopovi. Adresy z konfigurace se nikdy neobjeví, jen zde zadaná veřejná adresa (název '
        'hostitele s TLD nebo veřejná IP, volitelně port; nikdy se nepřekládá).',
        'Które dostępy polecenie CLI MAP pokazuje obcym użytkownikom. Bez zaznaczenia: tylko sieć domowa, MAP '
        'pokazuje dostęp tylko sysopowi. Adresy z konfiguracji nigdy się nie pojawiają, tylko wpisany tu adres '
        'publiczny (nazwa hosta z TLD lub publiczne IP, opcjonalnie port; nigdy nie jest rozwiązywany).',
        'Os acessos que o comando CLI MAP mostra a outros utilizadores. Sem visto: só rede doméstica, o MAP mostra '
        'o acesso só ao sysop. Endereços da configuração nunca aparecem, só o endereço público introduzido aqui '
        '(nome de anfitrião com TLD ou IP público, porta opcional; nunca resolvido).',
        "Quali accessi il comando CLI MAP mostra agli altri utenti. Senza spunta: solo rete domestica, MAP mostra "
        "l'accesso solo al sysop. Gli indirizzi della configurazione non compaiono mai, solo l'indirizzo pubblico "
        "inserito qui (nome host con TLD o IP pubblico, porta facoltativa; mai risolto).",
        'Какие доступы команда CLI MAP показывает чужим пользователям. Без отметки: только домашняя сеть, MAP '
        'показывает доступ только сисопу. Адреса из конфигурации не появляются никогда, только введённый здесь '
        'публичный адрес (имя хоста с TLD или публичный IP, порт по желанию; не разрешается).',
        'Які доступи команда CLI MAP показує чужим користувачам. Без позначки: лише домашня мережа, MAP показує '
        'доступ лише сисопу. Адреси з конфігурації не з’являються ніколи, лише введена тут публічна адреса (ім’я '
        'хоста з TLD або публічна IP, порт за бажанням; не розв’язується).',
        'Qué accesos muestra el comando CLI MAP a otros usuarios. Sin marca: solo red doméstica, MAP muestra el '
        'acceso solo al sysop. Las direcciones de la configuración nunca aparecen, solo la dirección pública '
        'introducida aquí (nombre de host con TLD o IP pública, puerto opcional; nunca se resuelve).'),
    'cfg_si_col_access': ('Zugang', 'Access', 'Toegang', 'Accès', 'Přístup', 'Dostęp', 'Acesso', 'Accesso', 'Доступ',
                      'Доступ', 'Acceso'),
    'cfg_si_col_state': ('Zustand', 'State', 'Status', 'État', 'Stav', 'Stan', 'Estado', 'Stato', 'Состояние', 'Стан',
                     'Estado'),
    'cfg_si_col_public': ('öffentlich', 'public', 'openbaar', 'public', 'veřejný', 'publiczny', 'público', 'pubblico',
                      'публичный', 'публічний', 'público'),
    'cfg_si_col_addr': ('Öffentliche Adresse (optional)', 'Public address (optional)', 'Openbaar adres (optioneel)',
                    'Adresse publique (facultatif)', 'Veřejná adresa (volitelně)', 'Adres publiczny (opcjonalnie)',
                    'Endereço público (opcional)', 'Indirizzo pubblico (facoltativo)', 'Публичный адрес (по желанию)',
                    'Публічна адреса (за бажанням)', 'Dirección pública (opcional)'),
    'cfg_si_on': ('an', 'on', 'aan', 'actif', 'zap.', 'wł.', 'lig.', 'acceso', 'вкл.', 'увім.', 'enc.'),
    'cfg_si_off': ('aus', 'off', 'uit', 'inactif', 'vyp.', 'wył.', 'desl.', 'spento', 'выкл.', 'вимк.', 'apag.'),
    'cfg_si_none': ('Keine Zugänge konfiguriert.', 'No accesses configured.', 'Geen toegangen geconfigureerd.',
                'Aucun accès configuré.', 'Žádné přístupy nejsou nastaveny.', 'Brak skonfigurowanych dostępów.',
                'Nenhum acesso configurado.', 'Nessun accesso configurato.', 'Доступы не настроены.',
                'Доступи не налаштовані.', 'No hay accesos configurados.'),
    'cfg_si_err_addr': ('Adresse abgewiesen: {} (Hostname mit TLD oder öffentliche IP, wahlweise :Port).',
                    'Address refused: {} (host name with TLD or public IP, optional :port).',
                    'Adres geweigerd: {} (hostnaam met TLD of openbaar IP, optioneel :poort).',
                    "Adresse refusée : {} (nom d'hôte avec TLD ou IP publique, :port facultatif).",
                    'Adresa odmítnuta: {} (název hostitele s TLD nebo veřejná IP, volitelně :port).',
                    'Adres odrzucony: {} (nazwa hosta z TLD lub publiczne IP, opcjonalnie :port).',
                    'Endereço recusado: {} (nome de anfitrião com TLD ou IP público, :porta opcional).',
                    'Indirizzo rifiutato: {} (nome host con TLD o IP pubblico, :porta facoltativa).',
                    'Адрес отклонён: {} (имя хоста с TLD или публичный IP, :порт по желанию).',
                    'Адресу відхилено: {} (ім’я хоста з TLD або публічна IP, :порт за бажанням).',
                    'Dirección rechazada: {} (nombre de host con TLD o IP pública, :puerto opcional).'),
}


# DEV-GUI, settings window (gui/settings/guiSettingsMain.py), all 11 languages
_FULL_P172 = {
    # PRIO 172 (GUI-264): until the settings read the core's config, a remote GUI says what they show
    'cfg_remote_local_note': (
        'Fern-GUI: zeigt die LOKALE Config dieses Rechners, nicht die der Station',
        'Remote GUI: shows the LOCAL config of this computer, not the station\'s',
        'Remote GUI: toont de LOKALE config van deze computer, niet die van het station',
        'GUI distante : affiche la config LOCALE de cet ordinateur, pas celle de la station',
        'Vzdálené GUI: ukazuje MÍSTNÍ konfiguraci tohoto počítače, ne stanice',
        'Zdalne GUI: pokazuje LOKALNĄ konfigurację tego komputera, nie stacji',
        'GUI remota: mostra a config LOCAL deste computador, não a da estação',
        'GUI remota: mostra la config LOCALE di questo computer, non quella della stazione',
        'Удалённый GUI: показывает ЛОКАЛЬНУЮ конфигурацию этого компьютера, а не станции',
        'Віддалений GUI: показує ЛОКАЛЬНУ конфігурацію цього комп’ютера, а не станції',
        'GUI remota: muestra la config LOCAL de este ordenador, no la de la estación'),
    'cfg_remote_local_ask': (
        'Diese Seiten zeigen die lokale Config dieses Rechners. Speichern schreibt sie zur Station. Trotzdem '
        'speichern?',
        'These pages show the local config of this computer. Saving writes it to the station. Save anyway?',
        'Deze pagina\'s tonen de lokale config van deze computer. Opslaan schrijft die naar het station. Toch '
        'opslaan?',
        'Ces pages affichent la config locale de cet ordinateur. Enregistrer l\'écrit vers la station. '
        'Enregistrer quand même ?',
        'Tyto stránky ukazují místní konfiguraci tohoto počítače. Uložení ji zapíše do stanice. Přesto uložit?',
        'Te strony pokazują lokalną konfigurację tego komputera. Zapis wyśle ją do stacji. Mimo to zapisać?',
        'Estas páginas mostram a config local deste computador. Guardar escreve-a na estação. Guardar mesmo '
        'assim?',
        'Queste pagine mostrano la config locale di questo computer. Salvare la scrive nella stazione. Salvare '
        'comunque?',
        'Эти страницы показывают локальную конфигурацию этого компьютера. Сохранение запишет её на станцию. '
        'Всё равно сохранить?',
        'Ці сторінки показують локальну конфігурацію цього комп’ютера. Збереження запише її на станцію. Все '
        'одно зберегти?',
        'Estas páginas muestran la config local de este ordenador. Guardar la escribe en la estación. ¿Guardar '
        'de todos modos?'),
}


def _build() -> dict:
    table = {}
    translations = dict(_TR_CONFIG, **_TR_GENERAL, **_TR_K7B, **_TR_K7C, **_TR_G6, **_TR_NOTE)
    for part in (_DE_EN, _DE_EN_GENERAL, _DE_EN_K7B, _DE_EN_K7C, _DE_EN_G6, _DE_EN_SCHEMA, _DE_EN_NOTE):
        for key, (de, en) in part.items():
            table[key] = (de, en) + tuple(translations.get(key, (en,) * 9))
    table.update(_FULL_U7)
    table.update(_FULL_R46)
    table.update(_FULL_R47_DIGI)
    table.update(_FULL_R55_TRANSFER)
    table.update(_FULL_P159)
    table.update(_FULL_P172)
    return table


STR_TABLE_CONFIG = _build()
