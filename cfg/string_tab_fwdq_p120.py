"""
Texts of the forward panel in the BBS window, PRIO 120 rest 1b (DEV-Plan-Automation, KOORDINATION>PLAN-AUTOMATION-57):
the column heads of the partner list (Operation > Partner) and the row menu of the queue. Full rows, 11 languages: DE, EN, NL, FR, CS, PL, PT, IT,
RU, UK, ES.
"""

_ROWS = (
    ('pl120_c_q', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL', 'Q PN/BL',
     'Q PN/BL', 'Q PN/BL'),
    ('pl120_c_err', 'Fehler', 'Errors', 'Fouten', 'Erreurs', 'Chyby', 'Błędy', 'Erros', 'Errori', 'Ошибки', 'Помилки',
     'Errores'),
    # PRIO 120 rest, the row menu of the queue (KOORDINATION>PLAN-AUTOMATION-61)
    ('pl120_route', 'Feste Route für diese Box …', 'Fixed route for this box …', 'Vaste route voor deze box …',
     'Route fixe pour cette BBS …', 'Pevná trasa pro tuto BBS …', 'Stała trasa dla tej BBS …',
     'Rota fixa para esta BBS …', 'Rotta fissa per questa BBS …', 'Постоянный маршрут для этой BBS …',
     'Постійний маршрут для цієї BBS …', 'Ruta fija para esta BBS …'),
    ('pl120_hold_ok', 'Mail {bid} gehalten (Hold, Grund „von Hand“).', 'Mail {bid} held (Hold, reason "by hand").',
     'Mail {bid} vastgehouden (Hold, reden "handmatig").', 'Mail {bid} retenu (Hold, raison « à la main »).',
     'Zpráva {bid} zadržena (Hold, důvod „ručně“).', 'Wiadomość {bid} wstrzymana (Hold, powód „ręcznie”).',
     'Mensagem {bid} retida (Hold, motivo "à mão").', 'Messaggio {bid} trattenuto (Hold, motivo "a mano").',
     'Письмо {bid} задержано (Hold, причина «вручную»).', 'Лист {bid} затримано (Hold, причина «вручну»).',
     'Mensaje {bid} retenido (Hold, motivo "a mano").'),
    ('pl120_hold_fail', 'Halten nicht möglich.', 'Hold not possible.', 'Vasthouden niet mogelijk.',
     'Retenue impossible.', 'Zadržení není možné.', 'Wstrzymanie niemożliwe.', 'Não é possível reter.',
     'Impossibile trattenere.', 'Задержать невозможно.', 'Затримати неможливо.', 'No se puede retener.'),
)

STR_TABLE_FWDQ_P120 = {row[0]: tuple(row[1:]) for row in _ROWS}
