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
    'cfg_sec_gui': ('Oberfläche', 'User interface'),
    'cfg_sec_general': ('Allgemein', 'General'),
}

# NL, FR, CZ, PL, PT, IT, RU, UA, ESP
_TR_CONFIG = {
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
    'cfg_gen_logs': ('Logdateien', 'Log files'),
    'cfg_gen_log_retention_days': ('Aufbewahren (Tage)', 'Keep (days)'),
    'cfg_gen_log_max_mb': ('Größe je Datei (MB)', 'Size per file (MB)'),
    'cfg_gen_log_files': ('Anzahl Dateien', 'Number of files'),
    'cfg_gen_logs_hint': ('Logdateien älter als die eingestellten Tage werden beim Start gelöscht. Größe und Anzahl '
                          'gelten je Hauptlog (eine Datei je Programmstart) und wirken sofort.',
                          'Log files older than the set days are deleted at start. Size and number apply per main '
                          'log (one per program start) and take effect at once.'),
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
    'cfg_settings_not_saved': ('Einstellungen: Im Bereich „{}“ sind Eingaben ungültig, er wurde nicht gespeichert.',
                               'Settings: the section "{}" has invalid input and was not saved.'),
    'cfg_discard_changes': ('Es gibt ungespeicherte Änderungen. Verwerfen und schließen?',
                            'There are unsaved changes. Discard them and close?'),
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
    'cfg_echo_hint': ('Was ein Port empfängt, sendet ein anderer Port noch einmal aus. Gilt bis zum Neustart von PoPT '
                      '(wird nicht in der Konfiguration gespeichert) und nur, wenn RX-Echo im Seitenbereich '
                      'eingeschaltet ist. Änderungen wirken nach „Speichern“ oder „OK“.',
                      'What one port receives, another port sends out again. Valid until PoPT restarts (not saved '
                      'in the configuration) and only when RX-Echo is switched on in the side panel. Changes apply '
                      'after "Save" or "OK".'),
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
    'cfg_echo_hint': ('Wat een poort ontvangt, zendt een andere poort nogmaals uit. Geldt tot een herstart van PoPT '
                      '(niet opgeslagen in de configuratie) en alleen als RX-Echo in het zijpaneel aan staat. '
                      'Wijzigingen werken na "Opslaan" of "OK".',
                      'Ce qu’un port reçoit, un autre port le réémet. Valable jusqu’au redémarrage de PoPT (non '
                      'enregistré dans la configuration) et seulement si RX-Echo est activé dans le panneau latéral. '
                      'Les modifications s’appliquent après « Enregistrer » ou « OK ».',
                      'Co jeden port přijme, jiný port znovu vyšle. Platí do restartu PoPT (neukládá se do '
                      'konfigurace) a jen když je RX-Echo zapnuto v postranním panelu. Změny platí po „Uložit“ '
                      'nebo „OK“.',
                      'To, co odbierze jeden port, inny port nadaje ponownie. Obowiązuje do ponownego uruchomienia '
                      'PoPT (nie jest zapisywane w konfiguracji) i tylko gdy RX-Echo jest włączone w panelu bocznym. '
                      'Zmiany działają po „Zapisz” lub „OK”.',
                      'O que uma porta recebe, outra porta volta a transmitir. Vale até reiniciar o PoPT (não é '
                      'guardado na configuração) e só com o RX-Echo ligado no painel lateral. As alterações aplicam-se '
                      'após "Guardar" ou "OK".',
                      'Ciò che una porta riceve, un’altra porta lo ritrasmette. Vale fino al riavvio di PoPT (non '
                      'salvato nella configurazione) e solo se RX-Echo è attivo nel pannello laterale. Le modifiche '
                      'valgono dopo "Salva" o "OK".',
                      'То, что принимает один порт, другой порт передаёт снова. Действует до перезапуска PoPT (не '
                      'сохраняется в конфигурации) и только при включённом RX-Echo на боковой панели. Изменения '
                      'применяются после «Сохранить» или «OK».',
                      'Те, що приймає один порт, інший порт передає знову. Діє до перезапуску PoPT (не зберігається '
                      'в конфігурації) і лише коли RX-Echo увімкнено на бічній панелі. Зміни діють після «Зберегти» '
                      'або «OK».',
                      'Lo que recibe un puerto, otro puerto lo vuelve a transmitir. Vale hasta reiniciar PoPT (no se '
                      'guarda en la configuración) y solo con RX-Echo activado en el panel lateral. Los cambios se '
                      'aplican tras "Guardar" u "OK".'),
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

def _build() -> dict:
    table = {}
    translations = dict(_TR_CONFIG, **_TR_GENERAL, **_TR_K7B)
    for key, (de, en) in list(_DE_EN.items()) + list(_DE_EN_GENERAL.items()) + list(_DE_EN_K7B.items()):
        table[key] = (de, en) + tuple(translations.get(key, (en,) * 9))
    return table


STR_TABLE_CONFIG = _build()
