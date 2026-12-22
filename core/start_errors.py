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
    'SQLite: Die Datei ist von einem anderen Programm gesperrt oder beschädigt.\n'
    'MySQL: Der Server ist nicht erreichbar oder die Zugangsdaten stimmen nicht.\n\n'
    'Einzelheiten stehen im Log ({log}).',

    'PoPT cannot start: the database cannot be opened.\n\n'
    'SQLite: the file is locked by another program or damaged.\n'
    'MySQL: the server cannot be reached or the login data is wrong.\n\n'
    'Details are in the log ({log}).',

    'PoPT kan niet starten: de database kan niet worden geopend.\n\n'
    'SQLite: het bestand is vergrendeld door een ander programma of beschadigd.\n'
    'MySQL: de server is niet bereikbaar of de inloggegevens kloppen niet.\n\n'
    'Details staan in het log ({log}).',

    'PoPT ne peut pas démarrer : la base de données ne peut pas être ouverte.\n\n'
    'SQLite : le fichier est verrouillé par un autre programme ou endommagé.\n'
    'MySQL : le serveur est injoignable ou les identifiants sont faux.\n\n'
    'Les détails sont dans le journal ({log}).',

    'PoPT nelze spustit: databázi nelze otevřít.\n\n'
    'SQLite: soubor je zamčen jiným programem nebo poškozen.\n'
    'MySQL: server je nedostupný nebo přihlašovací údaje nesouhlasí.\n\n'
    'Podrobnosti jsou v logu ({log}).',

    'PoPT nie może wystartować: nie można otworzyć bazy danych.\n\n'
    'SQLite: plik jest zablokowany przez inny program lub uszkodzony.\n'
    'MySQL: serwer jest nieosiągalny lub dane logowania są błędne.\n\n'
    'Szczegóły są w logu ({log}).',

    'O PoPT não pode arrancar: a base de dados não pode ser aberta.\n\n'
    'SQLite: o ficheiro está bloqueado por outro programa ou danificado.\n'
    'MySQL: o servidor não está acessível ou os dados de acesso estão errados.\n\n'
    'Os detalhes estão no registo ({log}).',

    'PoPT non può avviarsi: il database non può essere aperto.\n\n'
    'SQLite: il file è bloccato da un altro programma o danneggiato.\n'
    'MySQL: il server non è raggiungibile o i dati di accesso sono errati.\n\n'
    'I dettagli sono nel log ({log}).',

    'PoPT не может запуститься: базу данных невозможно открыть.\n\n'
    'SQLite: файл заблокирован другой программой или повреждён.\n'
    'MySQL: сервер недоступен или данные входа неверны.\n\n'
    'Подробности в журнале ({log}).',

    'PoPT не може запуститися: базу даних неможливо відкрити.\n\n'
    'SQLite: файл заблоковано іншою програмою або пошкоджено.\n'
    'MySQL: сервер недоступний або дані входу неправильні.\n\n'
    'Подробиці в журналі ({log}).',

    'PoPT no puede arrancar: la base de datos no se puede abrir.\n\n'
    'SQLite: el archivo está bloqueado por otro programa o dañado.\n'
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
