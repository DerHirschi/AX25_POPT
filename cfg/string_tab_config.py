"""
DEV-Config GUI texts (settings tab Export/Import, K6), merged into cfg/string_tab.STR_TABLE.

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


def _build() -> dict:
    table = {}
    for key, (de, en) in _DE_EN.items():
        table[key] = (de, en) + tuple(_TR_CONFIG.get(key, (en,) * 9))
    return table


STR_TABLE_CONFIG = _build()
