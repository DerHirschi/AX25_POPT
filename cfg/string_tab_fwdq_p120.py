"""
Texts of the forward panel in the BBS window, PRIO 120 rest 1b (DEV-Plan-Automation, KOORDINATION>PLAN-AUTOMATION-57):
the column heads of the partner list (Operation > Partner). Full rows, 11 languages: DE, EN, NL, FR, CS, PL, PT, IT,
RU, UK, ES.
"""

_ROWS = (
    ('pl120_c_q', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL',
     'Q PN/BL', 'Q PN/BL'),
    ('pl120_c_err', 'Fehler', 'Errors', 'Fouten', 'Erreurs', 'Chyby', 'Błędy', 'Erros', 'Errori', 'Ошибки', 'Помилки',
     'Errores'),
)

STR_TABLE_FWDQ_P120 = {row[0]: tuple(row[1:]) for row in _ROWS}
