"""
Messages for a start that stops before the GUI exists (no string table window, no monitor yet).

L1 (Lücken-Audit R42 Teil 2): a locked or broken SQLite file or an unreachable MySQL server stopped
PoPT with only a CRITICAL line in the log; started from a desktop icon or the exe, nothing was seen.

Order like cfg/string_tab.STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
DE/EN written by hand, the other languages translated by an AI agent; placeholders {} stay.
"""
from cfg.constant import CFG_logging_path

DB_START_ERROR = (
    'PoPT kann nicht starten: Die Datenbank lässt sich nicht öffnen.\n\n'
    'SQLite: Die Datei ist von einem anderen Programm gesperrt, schreibgeschützt oder beschädigt.\n'
    'MySQL: Der Server ist nicht erreichbar oder die Zugangsdaten stimmen nicht.\n\n'
    'Einzelheiten stehen im Log ({log}).',

    'PoPT cannot start: the database cannot be opened.\n\n'
    'SQLite: the file is locked by another program, read-only or damaged.\n'
    'MySQL: the server cannot be reached or the login data is wrong.\n\n'
    'Details are in the log ({log}).',

    'PoPT kan niet starten: de database kan niet worden geopend.\n\n'
    'SQLite: het bestand is vergrendeld door een ander programma, alleen-lezen of beschadigd.\n'
    'MySQL: de server is niet bereikbaar of de inloggegevens kloppen niet.\n\n'
    'Details staan in het log ({log}).',

    'PoPT ne peut pas démarrer : la base de données ne peut pas être ouverte.\n\n'
    'SQLite : le fichier est verrouillé par un autre programme, en lecture seule ou endommagé.\n'
    'MySQL : le serveur est injoignable ou les identifiants sont faux.\n\n'
    'Les détails sont dans le journal ({log}).',

    'PoPT nelze spustit: databázi nelze otevřít.\n\n'
    'SQLite: soubor je zamčen jiným programem, jen pro čtení nebo poškozen.\n'
    'MySQL: server je nedostupný nebo přihlašovací údaje nesouhlasí.\n\n'
    'Podrobnosti jsou v logu ({log}).',

    'PoPT nie może wystartować: nie można otworzyć bazy danych.\n\n'
    'SQLite: plik jest zablokowany przez inny program, tylko do odczytu lub uszkodzony.\n'
    'MySQL: serwer jest nieosiągalny lub dane logowania są błędne.\n\n'
    'Szczegóły są w logu ({log}).',

    'O PoPT não pode arrancar: a base de dados não pode ser aberta.\n\n'
    'SQLite: o ficheiro está bloqueado por outro programa, só de leitura ou danificado.\n'
    'MySQL: o servidor não está acessível ou os dados de acesso estão errados.\n\n'
    'Os detalhes estão no registo ({log}).',

    'PoPT non può avviarsi: il database non può essere aperto.\n\n'
    'SQLite: il file è bloccato da un altro programma, di sola lettura o danneggiato.\n'
    'MySQL: il server non è raggiungibile o i dati di accesso sono errati.\n\n'
    'I dettagli sono nel log ({log}).',

    'PoPT не может запуститься: базу данных невозможно открыть.\n\n'
    'SQLite: файл заблокирован другой программой, только для чтения или повреждён.\n'
    'MySQL: сервер недоступен или данные входа неверны.\n\n'
    'Подробности в журнале ({log}).',

    'PoPT не може запуститися: базу даних неможливо відкрити.\n\n'
    'SQLite: файл заблоковано іншою програмою, лише для читання або пошкоджено.\n'
    'MySQL: сервер недоступний або дані входу неправильні.\n\n'
    'Подробиці в журналі ({log}).',

    'PoPT no puede arrancar: la base de datos no se puede abrir.\n\n'
    'SQLite: el archivo está bloqueado por otro programa, de solo lectura o dañado.\n'
    'MySQL: el servidor no está accesible o los datos de acceso son erróneos.\n\n'
    'Los detalles están en el log ({log}).',
)


def db_start_error_text(lang_index=None) -> str:
    """ Text in the configured language (English if that cannot be read) """
    if lang_index is None:
        try:
            from cfg.popt_config import POPT_CFG
            lang_index = POPT_CFG.get_guiCFG_language()
        except Exception:       # noqa: a broken config must not hide the message
            lang_index = 1
    try:
        text = DB_START_ERROR[int(lang_index)]
    except (IndexError, TypeError, ValueError):
        text = DB_START_ERROR[1]
    return text.format(log=CFG_logging_path)

# Any other error of the core init (diag E2 of the storage bug hunt: before, the exception left the start and
# the threads of the parts started so far kept the process alive). {err}: type and first line, English.
START_ERROR = (
    'PoPT kann nicht starten: Fehler beim Start ({err}).\n\nEinzelheiten stehen im Log ({log}).',
    'PoPT cannot start: error during the start ({err}).\n\nDetails are in the log ({log}).',
    'PoPT kan niet starten: fout tijdens het starten ({err}).\n\nDetails staan in het log ({log}).',
    'PoPT ne peut pas démarrer : erreur au démarrage ({err}).\n\nLes détails sont dans le journal ({log}).',
    'PoPT nelze spustit: chyba při startu ({err}).\n\nPodrobnosti jsou v logu ({log}).',
    'PoPT nie może wystartować: błąd podczas startu ({err}).\n\nSzczegóły są w logu ({log}).',
    'O PoPT não pode arrancar: erro durante o arranque ({err}).\n\nOs detalhes estão no registo ({log}).',
    "PoPT non può avviarsi: errore durante l'avvio ({err}).\n\nI dettagli sono nel log ({log}).",
    'PoPT не может запуститься: ошибка при запуске ({err}).\n\nПодробности в журнале ({log}).',
    'PoPT не може запуститися: помилка під час запуску ({err}).\n\nПодробиці в журналі ({log}).',
    'PoPT no puede arrancar: error durante el arranque ({err}).\n\nLos detalles están en el log ({log}).',
)


def _lang_index(lang_index):
    if lang_index is None:
        try:
            from cfg.popt_config import POPT_CFG
            lang_index = POPT_CFG.get_guiCFG_language()
        except Exception:       # noqa: a broken config must not hide the message
            lang_index = 1
    try:
        return int(lang_index) if 0 <= int(lang_index) < len(START_ERROR) else 1
    except (TypeError, ValueError):
        return 1


def start_error_text(ex: BaseException, lang_index=None) -> str:
    """ any other init error: its type and first line (at most 160 characters) in the text """
    first = (str(ex).strip().splitlines() or [''])[0][:160]
    err = f'{type(ex).__name__}: {first}' if first else type(ex).__name__
    return START_ERROR[_lang_index(lang_index)].format(err=err, log=CFG_logging_path)
