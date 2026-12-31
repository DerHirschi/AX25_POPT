"""
P149 (R83, user finding): the User-DB window opened for a call without entry - an empty form and this hint
(gui/UserDB/guiUserDB._show_unknown_call), never the entry shown before. Complete rows: DE, EN, NL, FR, CZ, PL, PT,
IT, RU, UA, ESP.
"""

_FULL_USERDB_KNOWN = {
    'userdb_unknown_call': (
        '{} steht nicht in der User-DB.', '{} is not in the user DB.', '{} staat niet in de gebruikers-DB.',
        '{} n’est pas dans la base utilisateurs.', '{} není v databázi uživatelů.', '{} nie ma w bazie użytkowników.',
        '{} não está na base de utilizadores.', '{} non è nel database utenti.', '{} нет в базе пользователей.',
        '{} немає в базі користувачів.', '{} no está en la base de usuarios.'),
}

STR_TABLE_USERDB_KNOWN = dict(_FULL_USERDB_KNOWN)
