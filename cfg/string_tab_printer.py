"""
Printer texts (DEV-TNC R40 stage 1: settings page 'Printer', results of core/printer), merged into
cfg/string_tab.STR_TABLE. Field labels and help texts come from cfg/schema/printer.py (DE/EN).

Prefix: prn_ (and the page name 'printer_settings'). Complete rows in the order of STR_TABLE:
DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
"""

_ROWS = {
    'printer_settings': (
        'Drucker', 'Printer', 'Printer', 'Imprimante', 'Tiskárna', 'Drukarka', 'Impressora', 'Stampante',
        'Принтер', 'Принтер', 'Impresora'),
    'prn_tab_target': (
        'Ziel', 'Target', 'Doel', 'Cible', 'Cíl', 'Cel', 'Destino', 'Destinazione', 'Цель', 'Ціль', 'Destino'),
    'prn_tab_form': (
        'Format', 'Form', 'Opmaak', 'Format', 'Formát', 'Format', 'Formato', 'Formato', 'Формат', 'Формат',
        'Formato'),
    'prn_tab_echo': (
        'Mitdrucken', 'Echo printing', 'Meeprinten', 'Impression en continu', 'Průběžný tisk', 'Drukowanie na bieżąco',
        'Impressão contínua', 'Stampa continua', 'Печать по ходу', 'Друк під час роботи', 'Impresión continua'),
    'prn_btn_test': (
        'Testseite', 'Test page', 'Testpagina', 'Page de test', 'Zkušební stránka', 'Strona testowa',
        'Página de teste', 'Pagina di prova', 'Тестовая страница', 'Тестова сторінка', 'Página de prueba'),
    'prn_state_printing': (
        'druckt …', 'printing …', 'bezig met printen …', 'impression …', 'tiskne …', 'drukuje …', 'a imprimir …',
        'stampa in corso …', 'печать …', 'друк …', 'imprimiendo …'),
    'prn_state_ok': (
        'Testseite gesendet', 'Test page sent', 'Testpagina verstuurd', 'Page de test envoyée',
        'Zkušební stránka odeslána', 'Strona testowa wysłana', 'Página de teste enviada', 'Pagina di prova inviata',
        'Тестовая страница отправлена', 'Тестову сторінку надіслано', 'Página de prueba enviada'),
    'prn_hint_rights': (
        'Linux: Der Benutzer braucht die Gruppe „lp“ (Parallel/USB) bzw. „dialout“ (seriell). '
        'Die Testseite geht auch bei ausgeschaltetem Drucker an das Ziel.',
        'Linux: the user needs the group "lp" (parallel/USB) or "dialout" (serial). '
        'The test page goes to the target even while the printer is switched off.',
        'Linux: de gebruiker heeft de groep "lp" (parallel/USB) of "dialout" (serieel) nodig. '
        'De testpagina gaat ook naar het doel als de printer is uitgeschakeld.',
        'Linux : l\'utilisateur doit être dans le groupe « lp » (parallèle/USB) ou « dialout » (série). '
        'La page de test va à la cible même si l\'imprimante est désactivée.',
        'Linux: uživatel potřebuje skupinu „lp“ (paralelní/USB) nebo „dialout“ (sériová). '
        'Zkušební stránka jde na cíl i při vypnuté tiskárně.',
        'Linux: użytkownik potrzebuje grupy „lp” (równoległy/USB) lub „dialout” (szeregowy). '
        'Strona testowa trafia do celu także przy wyłączonej drukarce.',
        'Linux: o utilizador precisa do grupo "lp" (paralela/USB) ou "dialout" (série). '
        'A página de teste vai para o destino mesmo com a impressora desligada.',
        'Linux: l\'utente deve appartenere al gruppo "lp" (parallela/USB) o "dialout" (seriale). '
        'La pagina di prova va alla destinazione anche con la stampante disattivata.',
        'Linux: пользователю нужна группа «lp» (параллельный/USB) или «dialout» (последовательный). '
        'Тестовая страница уходит на цель и при выключенном принтере.',
        'Linux: користувачу потрібна група «lp» (паралельний/USB) або «dialout» (послідовний). '
        'Тестова сторінка йде на ціль і за вимкненого принтера.',
        'Linux: el usuario necesita el grupo "lp" (paralelo/USB) o "dialout" (serie). '
        'La página de prueba va al destino aunque la impresora esté desactivada.'),
    'prn_hint_echo': (
        'Mitdrucken kommt mit einer späteren Version; die Einstellungen werden schon gespeichert.',
        'Echo printing comes with a later version; the settings are saved already.',
        'Meeprinten komt in een latere versie; de instellingen worden al opgeslagen.',
        'L\'impression en continu arrive dans une version ultérieure ; les réglages sont déjà enregistrés.',
        'Průběžný tisk přijde v pozdější verzi; nastavení se už ukládá.',
        'Drukowanie na bieżąco pojawi się w późniejszej wersji; ustawienia są już zapisywane.',
        'A impressão contínua chega numa versão posterior; as definições já são guardadas.',
        'La stampa continua arriverà in una versione successiva; le impostazioni sono già salvate.',
        'Печать по ходу появится в следующей версии; настройки уже сохраняются.',
        'Друк під час роботи з\'явиться в наступній версії; налаштування вже зберігаються.',
        'La impresión continua llega en una versión posterior; los ajustes ya se guardan.'),
    # ------------------------------------------------------------------ form errors
    'prn_err_field': (
        '{}: ungültiger Wert', '{}: invalid value', '{}: ongeldige waarde', '{} : valeur invalide',
        '{}: neplatná hodnota', '{}: nieprawidłowa wartość', '{}: valor inválido', '{}: valore non valido',
        '{}: недопустимое значение', '{}: неприпустиме значення', '{}: valor no válido'),
    'prn_err_range': (
        '{}: erlaubt {} bis {}', '{}: allowed {} to {}', '{}: toegestaan {} tot {}', '{} : autorisé de {} à {}',
        '{}: povoleno {} až {}', '{}: dozwolone od {} do {}', '{}: permitido de {} a {}', '{}: consentito da {} a {}',
        '{}: допустимо от {} до {}', '{}: допустимо від {} до {}', '{}: permitido de {} a {}'),
    'prn_err_channels': (
        '{}: ungültig: {} (Kanäle {} bis {})', '{}: invalid: {} (channels {} to {})',
        '{}: ongeldig: {} (kanalen {} tot {})', '{} : invalide : {} (canaux {} à {})',
        '{}: neplatné: {} (kanály {} až {})', '{}: nieprawidłowe: {} (kanały od {} do {})',
        '{}: inválido: {} (canais {} a {})', '{}: non valido: {} (canali da {} a {})',
        '{}: недопустимо: {} (каналы от {} до {})', '{}: неприпустимо: {} (канали від {} до {})',
        '{}: no válido: {} (canales de {} a {})'),
    'prn_err_needed': (
        '{}: bitte angeben (Drucker ist eingeschaltet)', '{}: please enter (the printer is switched on)',
        '{}: graag invullen (printer is ingeschakeld)', '{} : à renseigner (l\'imprimante est activée)',
        '{}: vyplňte prosím (tiskárna je zapnutá)', '{}: proszę podać (drukarka jest włączona)',
        '{}: indique, por favor (a impressora está ligada)', '{}: da indicare (la stampante è attivata)',
        '{}: укажите (принтер включён)', '{}: вкажіть (принтер увімкнено)',
        '{}: indíquelo (la impresora está activada)'),
    'prn_err_sequence': (
        '{}: ungültig (Beispiele: <ESC>@ oder 1B 40, höchstens 64 Byte)',
        '{}: invalid (examples: <ESC>@ or 1B 40, at most 64 bytes)',
        '{}: ongeldig (voorbeelden: <ESC>@ of 1B 40, hoogstens 64 bytes)',
        '{} : invalide (exemples : <ESC>@ ou 1B 40, 64 octets au plus)',
        '{}: neplatné (příklady: <ESC>@ nebo 1B 40, nejvýše 64 bajtů)',
        '{}: nieprawidłowe (przykłady: <ESC>@ lub 1B 40, najwyżej 64 bajty)',
        '{}: inválido (exemplos: <ESC>@ ou 1B 40, no máximo 64 bytes)',
        '{}: non valido (esempi: <ESC>@ o 1B 40, al massimo 64 byte)',
        '{}: недопустимо (примеры: <ESC>@ или 1B 40, не более 64 байт)',
        '{}: неприпустимо (приклади: <ESC>@ або 1B 40, не більше 64 байтів)',
        '{}: no válido (ejemplos: <ESC>@ o 1B 40, como máximo 64 bytes)'),
    'prn_err_margin_left': (
        '{}: höchstens {} bei diesen Spalten', '{}: at most {} with these columns',
        '{}: hoogstens {} bij deze kolommen', '{} : au plus {} avec ces colonnes',
        '{}: nejvýše {} při tomto počtu sloupců', '{}: najwyżej {} przy tej liczbie kolumn',
        '{}: no máximo {} com estas colunas', '{}: al massimo {} con queste colonne',
        '{}: не более {} при этом числе столбцов', '{}: не більше {} за цієї кількості стовпців',
        '{}: como máximo {} con estas columnas'),
    'prn_err_margin_page': (
        'Rand oben und unten zusammen höchstens {} Zeilen bei dieser Seitenlänge',
        'Top and bottom margin together at most {} lines with this page length',
        'Boven- en ondermarge samen hoogstens {} regels bij deze paginalengte',
        'Marges haut et bas ensemble au plus {} lignes avec cette longueur de page',
        'Horní a dolní okraj dohromady nejvýše {} řádků při této délce stránky',
        'Margines górny i dolny razem najwyżej {} wierszy przy tej długości strony',
        'Margens superior e inferior juntas no máximo {} linhas com este comprimento de página',
        'Margini superiore e inferiore insieme al massimo {} righe con questa lunghezza di pagina',
        'Верхнее и нижнее поля вместе не более {} строк при этой длине страницы',
        'Верхнє і нижнє поля разом не більше {} рядків за цієї довжини сторінки',
        'Márgenes superior e inferior juntos como máximo {} líneas con esta longitud de página'),
    # ------------------------------------------------------------------ print results (core/printer)
    'prn_err_off': (
        'Drucker ist ausgeschaltet', 'Printer is switched off', 'Printer is uitgeschakeld', 'Imprimante désactivée',
        'Tiskárna je vypnutá', 'Drukarka jest wyłączona', 'A impressora está desligada', 'Stampante disattivata',
        'Принтер выключен', 'Принтер вимкнено', 'Impresora desactivada'),
    'prn_err_no_target': (
        'Kein Druckziel eingestellt', 'No print target set', 'Geen printdoel ingesteld', 'Aucune cible d\'impression',
        'Není nastaven cíl tisku', 'Nie ustawiono celu wydruku', 'Nenhum destino de impressão definido',
        'Nessuna destinazione di stampa', 'Цель печати не задана', 'Ціль друку не задано',
        'No hay destino de impresión'),
    'prn_err_busy': (
        'Drucker ist mit einem anderen Auftrag beschäftigt', 'Printer is busy with another job',
        'Printer is bezig met een andere opdracht', 'L\'imprimante traite une autre tâche',
        'Tiskárna zpracovává jinou úlohu', 'Drukarka jest zajęta innym zadaniem',
        'A impressora está ocupada com outro trabalho', 'La stampante è occupata con un altro lavoro',
        'Принтер занят другим заданием', 'Принтер зайнятий іншим завданням',
        'La impresora está ocupada con otro trabajo'),
    'prn_err_missing': (
        'Gerät nicht gefunden (Name? Kabel?)', 'Device not found (name? cable?)', 'Apparaat niet gevonden (naam? kabel?)',
        'Périphérique introuvable (nom ? câble ?)', 'Zařízení nenalezeno (název? kabel?)',
        'Nie znaleziono urządzenia (nazwa? kabel?)', 'Dispositivo não encontrado (nome? cabo?)',
        'Dispositivo non trovato (nome? cavo?)', 'Устройство не найдено (имя? кабель?)',
        'Пристрій не знайдено (назва? кабель?)', 'Dispositivo no encontrado (¿nombre? ¿cable?)'),
    'prn_err_denied': (
        'Keine Berechtigung für das Gerät (Gruppe lp bzw. dialout?)', 'No permission for the device (group lp or dialout?)',
        'Geen toegang tot het apparaat (groep lp of dialout?)', 'Pas d\'accès au périphérique (groupe lp ou dialout ?)',
        'Chybí oprávnění k zařízení (skupina lp nebo dialout?)', 'Brak uprawnień do urządzenia (grupa lp lub dialout?)',
        'Sem permissão para o dispositivo (grupo lp ou dialout?)', 'Nessun permesso sul dispositivo (gruppo lp o dialout?)',
        'Нет доступа к устройству (группа lp или dialout?)', 'Немає доступу до пристрою (група lp або dialout?)',
        'Sin permiso para el dispositivo (¿grupo lp o dialout?)'),
    'prn_err_paper': (
        'Drucker meldet: Papier leer', 'Printer reports: paper out', 'Printer meldt: papier op',
        'L\'imprimante signale : plus de papier', 'Tiskárna hlásí: došel papír', 'Drukarka zgłasza: brak papieru',
        'A impressora indica: sem papel', 'La stampante segnala: carta esaurita', 'Принтер сообщает: нет бумаги',
        'Принтер повідомляє: немає паперу', 'La impresora indica: sin papel'),
    'prn_err_offline': (
        'Drucker ist offline oder nicht bereit', 'Printer is offline or not ready', 'Printer is offline of niet gereed',
        'Imprimante hors ligne ou pas prête', 'Tiskárna je offline nebo není připravena',
        'Drukarka jest offline lub nie jest gotowa', 'A impressora está offline ou não está pronta',
        'Stampante offline o non pronta', 'Принтер не в сети или не готов', 'Принтер не в мережі або не готовий',
        'La impresora está fuera de línea o no está lista'),
    'prn_err_timeout': (
        'Drucker nimmt keine Daten an (Zeit abgelaufen)', 'Printer takes no data (time out)',
        'Printer neemt geen gegevens aan (time-out)', 'L\'imprimante n\'accepte pas de données (délai dépassé)',
        'Tiskárna nepřijímá data (vypršel čas)', 'Drukarka nie przyjmuje danych (przekroczono czas)',
        'A impressora não aceita dados (tempo esgotado)', 'La stampante non accetta dati (tempo scaduto)',
        'Принтер не принимает данные (время истекло)', 'Принтер не приймає дані (час вичерпано)',
        'La impresora no acepta datos (tiempo agotado)'),
    'prn_err_lpr_missing': (
        'lpr/lp ist nicht installiert', 'lpr/lp is not installed', 'lpr/lp is niet geïnstalleerd',
        'lpr/lp n\'est pas installé', 'lpr/lp není nainstalováno', 'lpr/lp nie jest zainstalowany',
        'lpr/lp não está instalado', 'lpr/lp non è installato', 'lpr/lp не установлен', 'lpr/lp не встановлено',
        'lpr/lp no está instalado'),
    'prn_hint_lpr_unavailable': (
        'Den Druckdienst lpr/lp gibt es auf diesem System nicht. Unter Windows bitte das Ziel „Gerät“ mit LPT1 oder '
        '\\\\rechner\\drucker verwenden.',
        'The print service lpr/lp does not exist on this system. On Windows, please use the target "Device" with '
        'LPT1 or \\\\host\\printer.',
        'De afdrukdienst lpr/lp bestaat niet op dit systeem. Gebruik onder Windows het doel „Apparaat” met LPT1 of '
        '\\\\host\\printer.',
        'Le service d\'impression lpr/lp n\'existe pas sur ce système. Sous Windows, utilisez la cible « Périphérique » '
        'avec LPT1 ou \\\\hôte\\imprimante.',
        'Tisková služba lpr/lp na tomto systému neexistuje. Ve Windows použijte cíl „Zařízení“ s LPT1 nebo '
        '\\\\počítač\\tiskárna.',
        'Usługa drukowania lpr/lp nie istnieje w tym systemie. W Windows użyj celu „Urządzenie” z LPT1 lub '
        '\\\\komputer\\drukarka.',
        'O serviço de impressão lpr/lp não existe neste sistema. No Windows, use o destino «Dispositivo» com LPT1 '
        'ou \\\\computador\\impressora.',
        'Il servizio di stampa lpr/lp non esiste su questo sistema. Su Windows usare la destinazione «Dispositivo» '
        'con LPT1 o \\\\computer\\stampante.',
        'Службы печати lpr/lp в этой системе нет. В Windows используйте цель «Устройство» с LPT1 или '
        '\\\\компьютер\\принтер.',
        'Служби друку lpr/lp у цій системі немає. У Windows використовуйте ціль «Пристрій» з LPT1 або '
        '\\\\комп\'ютер\\принтер.',
        'El servicio de impresión lpr/lp no existe en este sistema. En Windows use el destino «Dispositivo» con LPT1 '
        'o \\\\equipo\\impresora.'),
    'prn_err_lpr_failed': (
        'Druckdienst meldet einen Fehler (siehe Log)', 'Print service reports an error (see the log)',
        'Printservice meldt een fout (zie log)', 'Le service d\'impression signale une erreur (voir le journal)',
        'Tiskový systém hlásí chybu (viz log)', 'Usługa drukowania zgłasza błąd (zob. log)',
        'O serviço de impressão indica um erro (ver o registo)', 'Il servizio di stampa segnala un errore (vedi log)',
        'Служба печати сообщает об ошибке (см. журнал)', 'Служба друку повідомляє про помилку (див. журнал)',
        'El servicio de impresión indica un error (ver el registro)'),
    'prn_err_error': (
        'Drucken fehlgeschlagen (siehe Log)', 'Printing failed (see the log)', 'Printen mislukt (zie log)',
        'Échec de l\'impression (voir le journal)', 'Tisk selhal (viz log)', 'Drukowanie nie powiodło się (zob. log)',
        'A impressão falhou (ver o registo)', 'Stampa non riuscita (vedi log)', 'Печать не удалась (см. журнал)',
        'Друк не вдався (див. журнал)', 'La impresión falló (ver el registro)'),
}


def _build() -> dict:
    for key, row in _ROWS.items():
        if len(row) != 11:
            raise ValueError(f'string_tab_printer: {key} has {len(row)} languages, not 11')
    return dict(_ROWS)


STR_TABLE_PRINTER = _build()
