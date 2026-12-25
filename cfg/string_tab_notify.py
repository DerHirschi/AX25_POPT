"""
Texts of the settings tab "Notifications" (DEV-Plan-Headless, E5 B-0304), merged into
cfg/string_tab.STR_TABLE. Field labels and help texts come from cfg/schema/notify.py (DE/EN).

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, plus ESP (index 10).
DE/EN written by hand, the other languages translated by an AI agent; placeholders {} stay.
"""

STR_TABLE_NOTIFY = {
    'notify_settings': (
        'Benachrichtigungen', 'Notifications', 'Meldingen', 'Notifications', 'Oznámení', 'Powiadomienia',
        'Notificações', 'Notifiche', 'Уведомления', 'Сповіщення', 'Notificaciones'),
    'notify_note': (
        'Nur hier lokal einstellbar, nie per Fernwartung. Änderungen gelten beim Speichern sofort.',
        'Can only be set here locally, never by remote admin. Changes take effect at once when saved.',
        'Alleen hier lokaal in te stellen, nooit via beheer op afstand. Wijzigingen gelden direct bij het opslaan.',
        'Réglable uniquement ici en local, jamais à distance. Les changements s’appliquent dès l’enregistrement.',
        'Lze nastavit jen zde lokálně, nikdy vzdáleně. Změny platí ihned po uložení.',
        'Ustawiane tylko tutaj lokalnie, nigdy zdalnie. Zmiany obowiązują od razu po zapisaniu.',
        'Só pode ser definido aqui localmente, nunca à distância. As alterações valem logo ao guardar.',
        'Impostabile solo qui in locale, mai da remoto. Le modifiche valgono subito al salvataggio.',
        'Настраивается только здесь локально, никогда удалённо. Изменения действуют сразу после сохранения.',
        'Налаштовується лише тут локально, ніколи віддалено. Зміни діють одразу після збереження.',
        'Solo se puede ajustar aquí en local, nunca a distancia. Los cambios valen al guardar.'),
    'notify_col_event': (
        'Ereignis', 'Event', 'Gebeurtenis', 'Événement', 'Událost', 'Zdarzenie', 'Evento', 'Evento', 'Событие',
        'Подія', 'Evento'),
    'notify_row_enabled': (
        'Ziel eingeschaltet', 'Target enabled', 'Doel ingeschakeld', 'Cible activée', 'Cíl zapnut',
        'Cel włączony', 'Destino ligado', 'Destinazione attiva', 'Цель включена', 'Ціль увімкнено',
        'Destino activado'),
    'notify_row_details': (
        'Details senden', 'Send details', 'Details verzenden', 'Envoyer les détails', 'Posílat podrobnosti',
        'Wysyłaj szczegóły', 'Enviar detalhes', 'Invia dettagli', 'Отправлять подробности',
        'Надсилати подробиці', 'Enviar detalles'),
    'notify_token': (
        'Bot-Token', 'Bot token', 'Bot-token', 'Jeton du bot', 'Token bota', 'Token bota', 'Token do bot',
        'Token del bot', 'Токен бота', 'Токен бота', 'Token del bot'),
    'notify_token_set': (
        'gesetzt', 'set', 'ingesteld', 'défini', 'nastaven', 'ustawiony', 'definido', 'impostato', 'задан',
        'задано', 'definido'),
    'notify_token_unset': (
        'nicht gesetzt', 'not set', 'niet ingesteld', 'non défini', 'nenastaven', 'nieustawiony',
        'não definido', 'non impostato', 'не задан', 'не задано', 'no definido'),
    'notify_token_new': (
        'neu, wird beim Speichern übernommen', 'new, taken over when saved', 'nieuw, wordt bij opslaan overgenomen',
        'nouveau, repris à l’enregistrement', 'nový, převezme se při uložení', 'nowy, zostanie przyjęty przy zapisie',
        'novo, assumido ao guardar', 'nuovo, adottato al salvataggio', 'новый, будет принят при сохранении',
        'новий, буде прийнято під час збереження', 'nuevo, se adopta al guardar'),
    'notify_token_gone': (
        'wird beim Speichern gelöscht', 'deleted when saved', 'wordt bij opslaan gewist',
        'supprimé à l’enregistrement', 'smaže se při uložení', 'zostanie usunięty przy zapisie',
        'apagado ao guardar', 'eliminato al salvataggio', 'будет удалён при сохранении',
        'буде видалено під час збереження', 'se borra al guardar'),
    'notify_token_change': (
        'Ändern…', 'Change…', 'Wijzigen…', 'Modifier…', 'Změnit…', 'Zmień…', 'Alterar…', 'Modifica…',
        'Изменить…', 'Змінити…', 'Cambiar…'),
    'notify_token_delete': (
        'Löschen', 'Delete', 'Wissen', 'Supprimer', 'Smazat', 'Usuń', 'Apagar', 'Elimina', 'Удалить',
        'Видалити', 'Borrar'),
    'notify_token_prompt': (
        'Neuer Bot-Token (von @BotFather). Leer lassen = unverändert.',
        'New bot token (from @BotFather). Leave empty = unchanged.',
        'Nieuwe bot-token (van @BotFather). Leeg laten = ongewijzigd.',
        'Nouveau jeton du bot (de @BotFather). Laisser vide = inchangé.',
        'Nový token bota (od @BotFather). Prázdné = beze změny.',
        'Nowy token bota (od @BotFather). Puste = bez zmian.',
        'Novo token do bot (do @BotFather). Vazio = sem alteração.',
        'Nuovo token del bot (da @BotFather). Vuoto = invariato.',
        'Новый токен бота (от @BotFather). Пусто = без изменений.',
        'Новий токен бота (від @BotFather). Порожньо = без змін.',
        'Nuevo token del bot (de @BotFather). Vacío = sin cambios.'),
    'notify_token_delete_confirm': (
        'Bot-Token beim Speichern löschen? Telegram sendet danach nichts mehr.',
        'Delete the bot token when saving? Telegram then sends nothing any more.',
        'Bot-token bij opslaan wissen? Telegram verstuurt daarna niets meer.',
        'Supprimer le jeton du bot à l’enregistrement ? Telegram n’envoie alors plus rien.',
        'Smazat token bota při uložení? Telegram pak už nic neodešle.',
        'Usunąć token bota przy zapisie? Telegram nie będzie już nic wysyłać.',
        'Apagar o token do bot ao guardar? O Telegram deixa de enviar.',
        'Eliminare il token del bot al salvataggio? Telegram poi non invia più nulla.',
        'Удалить токен бота при сохранении? Telegram больше ничего не будет отправлять.',
        'Видалити токен бота під час збереження? Telegram більше нічого не надсилатиме.',
        '¿Borrar el token del bot al guardar? Telegram ya no enviará nada.'),
    'notify_details_confirm_title': (
        'Details senden?', 'Send details?', 'Details verzenden?', 'Envoyer les détails ?', 'Posílat podrobnosti?',
        'Wysyłać szczegóły?', 'Enviar detalhes?', 'Inviare i dettagli?', 'Отправлять подробности?',
        'Надсилати подробиці?', '¿Enviar detalles?'),
    'notify_details_confirm': (
        'Telegram sieht alle Bot-Nachrichten (keine Ende-zu-Ende-Verschlüsselung). Mit Details gehen fremde '
        'Rufzeichen und Texte (z. B. die Nachricht der Sysop-Glocke) an Telegram. IP-Adressen bleiben maskiert.'
        '\n\nWirklich einschalten?',
        'Telegram sees every bot message (no end-to-end encryption). With details, other calls and texts (e.g. '
        'the message of the sysop bell) go to Telegram. IP addresses stay masked.\n\nSwitch on anyway?',
        'Telegram ziet alle botberichten (geen end-to-end-versleuteling). Met details gaan roepnamen van anderen en '
        'teksten (bijv. het bericht van de sysop-bel) naar Telegram. IP-adressen blijven gemaskeerd.'
        '\n\nToch inschakelen?',
        'Telegram voit tous les messages du bot (pas de chiffrement de bout en bout). Avec les détails, les '
        'indicatifs d’autres stations et les textes (p. ex. le message de la cloche sysop) vont à Telegram. Les '
        'adresses IP restent masquées.\n\nActiver quand même ?',
        'Telegram vidí všechny zprávy bota (bez koncového šifrování). S podrobnostmi jdou do Telegramu cizí značky '
        'a texty (např. zpráva sysop zvonku). IP adresy zůstávají maskované.\n\nPřesto zapnout?',
        'Telegram widzi wszystkie wiadomości bota (bez szyfrowania end-to-end). Ze szczegółami do Telegrama trafiają '
        'cudze znaki i teksty (np. wiadomość dzwonka sysopa). Adresy IP pozostają zamaskowane.\n\nMimo to włączyć?',
        'O Telegram vê todas as mensagens do bot (sem cifra ponta a ponta). Com detalhes, indicativos de outros e '
        'textos (p. ex. a mensagem da campainha do sysop) vão para o Telegram. Os endereços IP ficam mascarados.'
        '\n\nLigar mesmo assim?',
        'Telegram vede tutti i messaggi del bot (nessuna cifratura end-to-end). Con i dettagli, nominativi altrui e '
        'testi (p. es. il messaggio della campana sysop) vanno a Telegram. Gli indirizzi IP restano mascherati.'
        '\n\nAttivare comunque?',
        'Telegram видит все сообщения бота (нет сквозного шифрования). С подробностями в Telegram уходят чужие '
        'позывные и тексты (например, сообщение звонка сисопа). IP-адреса остаются замаскированными.'
        '\n\nВсё равно включить?',
        'Telegram бачить усі повідомлення бота (немає наскрізного шифрування). З подробицями до Telegram ідуть '
        'чужі позивні й тексти (наприклад, повідомлення дзвоника сисопа). IP-адреси лишаються замаскованими.'
        '\n\nВсе одно увімкнути?',
        'Telegram ve todos los mensajes del bot (sin cifrado de extremo a extremo). Con detalles, indicativos ajenos '
        'y textos (p. ej. el mensaje de la campana del sysop) van a Telegram. Las direcciones IP siguen ocultas.'
        '\n\n¿Activar de todos modos?'),
    'notify_test': (
        'Testmeldung senden', 'Send test message', 'Testbericht verzenden', 'Envoyer un message de test',
        'Odeslat testovací zprávu', 'Wyślij wiadomość testową', 'Enviar mensagem de teste',
        'Invia messaggio di prova', 'Отправить тестовое сообщение', 'Надіслати тестове повідомлення',
        'Enviar mensaje de prueba'),
    'notify_test_save_first': (
        'Erst speichern: die Testmeldung nutzt die gespeicherten Einstellungen.',
        'Save first: the test message uses the saved settings.',
        'Eerst opslaan: het testbericht gebruikt de opgeslagen instellingen.',
        'Enregistrer d’abord : le message de test utilise les réglages enregistrés.',
        'Nejprve uložte: testovací zpráva používá uložená nastavení.',
        'Najpierw zapisz: wiadomość testowa używa zapisanych ustawień.',
        'Guarde primeiro: a mensagem de teste usa as definições guardadas.',
        'Prima salva: il messaggio di prova usa le impostazioni salvate.',
        'Сначала сохраните: тестовое сообщение использует сохранённые настройки.',
        'Спершу збережіть: тестове повідомлення використовує збережені налаштування.',
        'Guarde primero: el mensaje de prueba usa los ajustes guardados.'),
    'notify_test_no_hub': (
        'Benachrichtigungen laufen nicht (Start fehlgeschlagen, siehe Log).',
        'Notifications are not running (start failed, see the log).',
        'Meldingen draaien niet (start mislukt, zie log).',
        'Les notifications ne tournent pas (échec du démarrage, voir le journal).',
        'Oznámení neběží (start selhal, viz log).',
        'Powiadomienia nie działają (start nieudany, zobacz log).',
        'As notificações não estão a correr (arranque falhou, ver registo).',
        'Le notifiche non sono attive (avvio fallito, vedi log).',
        'Уведомления не работают (запуск не удался, см. журнал).',
        'Сповіщення не працюють (запуск не вдався, див. журнал).',
        'Las notificaciones no funcionan (fallo al iniciar, ver registro).'),
    'notify_test_wait': (
        'Eine Testmeldung ging eben erst raus: bitte noch {} s warten.',
        'A test message just went out: please wait {} s.',
        'Er is net een testbericht verzonden: wacht nog {} s.',
        'Un message de test vient de partir : attendez encore {} s.',
        'Testovací zpráva právě odešla: počkejte ještě {} s.',
        'Wiadomość testowa właśnie wyszła: poczekaj jeszcze {} s.',
        'Acabou de sair uma mensagem de teste: aguarde mais {} s.',
        'Un messaggio di prova è appena partito: attendi ancora {} s.',
        'Тестовое сообщение только что отправлено: подождите ещё {} с.',
        'Тестове повідомлення щойно надіслано: зачекайте ще {} с.',
        'Acaba de salir un mensaje de prueba: espere {} s más.'),
    'notify_test_failed': (
        'Testmeldung nicht eingereiht (Grund im Log).',
        'Test message not queued (the reason is in the log).',
        'Testbericht niet in de wachtrij gezet (reden in het log).',
        'Message de test non mis en file (raison dans le journal).',
        'Testovací zpráva nebyla zařazena (důvod v logu).',
        'Wiadomość testowa nie trafiła do kolejki (powód w logu).',
        'Mensagem de teste não posta em fila (motivo no registo).',
        'Messaggio di prova non messo in coda (motivo nel log).',
        'Тестовое сообщение не поставлено в очередь (причина в журнале).',
        'Тестове повідомлення не поставлено в чергу (причина в журналі).',
        'Mensaje de prueba no puesto en cola (motivo en el registro).'),
    'notify_test_sent': (
        'Testmeldung an alle eingeschalteten Ziele eingereiht.',
        'Test message queued for every enabled target.',
        'Testbericht in de wachtrij voor alle ingeschakelde doelen.',
        'Message de test mis en file pour toutes les cibles activées.',
        'Testovací zpráva zařazena pro všechny zapnuté cíle.',
        'Wiadomość testowa w kolejce do wszystkich włączonych celów.',
        'Mensagem de teste em fila para todos os destinos ligados.',
        'Messaggio di prova in coda per tutte le destinazioni attive.',
        'Тестовое сообщение поставлено в очередь для всех включённых целей.',
        'Тестове повідомлення поставлено в чергу для всіх увімкнених цілей.',
        'Mensaje de prueba en cola para todos los destinos activados.'),
    'notify_state_off': (
        'aus', 'off', 'uit', 'désactivé', 'vypnuto', 'wyłączony', 'desligado', 'spento', 'выключено',
        'вимкнено', 'apagado'),
    'notify_state_unknown': (
        'Zustand unbekannt', 'state unknown', 'toestand onbekend', 'état inconnu', 'stav neznámý',
        'stan nieznany', 'estado desconhecido', 'stato sconosciuto', 'состояние неизвестно', 'стан невідомий',
        'estado desconocido'),
    'notify_state_master_off': (
        'bereit, aber Hauptschalter aus', 'ready, but the master switch is off', 'gereed, maar hoofdschakelaar uit',
        'prêt, mais l’interrupteur principal est coupé', 'připraven, ale hlavní vypínač je vypnutý',
        'gotowy, ale główny przełącznik wyłączony', 'pronto, mas o interruptor principal está desligado',
        'pronto, ma l’interruttore principale è spento', 'готово, но главный выключатель выключен',
        'готово, але головний вимикач вимкнено', 'listo, pero el interruptor principal está apagado'),
    'notify_state_ready': (
        'bereit', 'ready', 'gereed', 'prêt', 'připraven', 'gotowy', 'pronto', 'pronto', 'готово', 'готово',
        'listo'),
    'notify_state_counts': (
        'Gesendet {} · Fehler {} · in Warteschlange {} (alle Ziele)',
        'Sent {} · failed {} · queued {} (all targets)',
        'Verzonden {} · mislukt {} · in wachtrij {} (alle doelen)',
        'Envoyés {} · échecs {} · en file {} (toutes cibles)',
        'Odesláno {} · chyby {} · ve frontě {} (všechny cíle)',
        'Wysłano {} · błędy {} · w kolejce {} (wszystkie cele)',
        'Enviadas {} · falhas {} · em fila {} (todos os destinos)',
        'Inviati {} · falliti {} · in coda {} (tutte le destinazioni)',
        'Отправлено {} · ошибок {} · в очереди {} (все цели)',
        'Надіслано {} · помилок {} · у черзі {} (усі цілі)',
        'Enviados {} · fallos {} · en cola {} (todos los destinos)'),
    'notify_prob_token': (
        'kein gültiger Bot-Token', 'no valid bot token', 'geen geldige bot-token', 'pas de jeton de bot valide',
        'žádný platný token bota', 'brak ważnego tokenu bota', 'sem token de bot válido',
        'nessun token del bot valido', 'нет действительного токена бота', 'немає дійсного токена бота',
        'sin token de bot válido'),
    'notify_prob_chat': (
        'keine Chat-ID', 'no chat id', 'geen chat-ID', 'pas d’ID de chat', 'žádné ID chatu', 'brak ID czatu',
        'sem ID de chat', 'nessun ID chat', 'нет ID чата', 'немає ID чату', 'sin ID de chat'),
    'notify_prob_url': (
        'API-Adresse nicht erlaubt', 'API address not allowed', 'API-adres niet toegestaan',
        'adresse API non autorisée', 'adresa API není povolena', 'adres API niedozwolony',
        'endereço API não permitido', 'indirizzo API non consentito', 'адрес API не разрешён',
        'адреса API не дозволена', 'dirección API no permitida'),
    'notify_prob_type': (
        'unbekannter Zieltyp', 'unknown target type', 'onbekend doeltype', 'type de cible inconnu',
        'neznámý typ cíle', 'nieznany typ celu', 'tipo de destino desconhecido', 'tipo di destinazione sconosciuto',
        'неизвестный тип цели', 'невідомий тип цілі', 'tipo de destino desconocido'),
    'notify_prob_other': (
        'Fehler: {}', 'error: {}', 'fout: {}', 'erreur : {}', 'chyba: {}', 'błąd: {}', 'erro: {}', 'errore: {}',
        'ошибка: {}', 'помилка: {}', 'error: {}'),
    'notify_err_range': (
        '{}: bitte eine Zahl von {} bis {}.', '{}: please a number from {} to {}.',
        '{}: graag een getal van {} tot {}.', '{} : un nombre de {} à {}, s’il vous plaît.',
        '{}: zadejte číslo od {} do {}.', '{}: podaj liczbę od {} do {}.', '{}: indique um número de {} a {}.',
        '{}: inserire un numero da {} a {}.', '{}: введите число от {} до {}.', '{}: введіть число від {} до {}.',
        '{}: indique un número de {} a {}.'),
    'notify_err_chats': (
        '{}: ungültig: {}', '{}: invalid: {}', '{}: ongeldig: {}', '{} : invalide : {}', '{}: neplatné: {}',
        '{}: nieprawidłowe: {}', '{}: inválido: {}', '{}: non valido: {}', '{}: недопустимо: {}',
        '{}: недійсне: {}', '{}: no válido: {}'),
    'notify_err_chats_many': (
        '{}: höchstens {} Einträge.', '{}: at most {} entries.', '{}: hoogstens {} items.',
        '{} : au plus {} entrées.', '{}: nejvýše {} položek.', '{}: najwyżej {} wpisów.',
        '{}: no máximo {} entradas.', '{}: al massimo {} voci.', '{}: не более {} записей.',
        '{}: не більше {} записів.', '{}: como máximo {} entradas.'),
    'notify_err_token': (
        'Bot-Token: Format 123456789:ABC… erwartet (von @BotFather).',
        'Bot token: format 123456789:ABC… expected (from @BotFather).',
        'Bot-token: formaat 123456789:ABC… verwacht (van @BotFather).',
        'Jeton du bot : format 123456789:ABC… attendu (de @BotFather).',
        'Token bota: očekává se formát 123456789:ABC… (od @BotFather).',
        'Token bota: oczekiwany format 123456789:ABC… (od @BotFather).',
        'Token do bot: formato 123456789:ABC… esperado (do @BotFather).',
        'Token del bot: formato atteso 123456789:ABC… (da @BotFather).',
        'Токен бота: ожидается формат 123456789:ABC… (от @BotFather).',
        'Токен бота: очікується формат 123456789:ABC… (від @BotFather).',
        'Token del bot: se espera el formato 123456789:ABC… (de @BotFather).'),
    'notify_err_token_missing': (
        'Telegram ist eingeschaltet, aber es ist kein Bot-Token gesetzt.',
        'Telegram is enabled, but no bot token is set.',
        'Telegram is ingeschakeld, maar er is geen bot-token ingesteld.',
        'Telegram est activé, mais aucun jeton de bot n’est défini.',
        'Telegram je zapnutý, ale není nastaven token bota.',
        'Telegram jest włączony, ale nie ustawiono tokenu bota.',
        'O Telegram está ligado, mas não há token do bot.',
        'Telegram è attivo, ma non è impostato alcun token del bot.',
        'Telegram включён, но токен бота не задан.',
        'Telegram увімкнено, але токен бота не задано.',
        'Telegram está activado, pero no hay token del bot.'),
    'notify_err_chats_missing': (
        'Telegram ist eingeschaltet, aber es gibt keine Chat-ID.',
        'Telegram is enabled, but there is no chat id.',
        'Telegram is ingeschakeld, maar er is geen chat-ID.',
        'Telegram est activé, mais il n’y a pas d’ID de chat.',
        'Telegram je zapnutý, ale chybí ID chatu.',
        'Telegram jest włączony, ale brak ID czatu.',
        'O Telegram está ligado, mas não há ID de chat.',
        'Telegram è attivo, ma manca l’ID chat.',
        'Telegram включён, но нет ID чата.',
        'Telegram увімкнено, але немає ID чату.',
        'Telegram está activado, pero no hay ID de chat.'),
    # targets 'pr_mail' and 'popup' (user order R31/R32)
    'notify_target_pr_mail': (
        'PR-Mail', 'PR mail', 'PR-mail', 'Mail PR', 'PR pošta', 'Poczta PR', 'Correio PR', 'Posta PR',
        'PR-почта', 'PR-пошта', 'Correo PR'),
    'notify_target_popup': (
        'Popup', 'Popup', 'Pop-up', 'Fenêtre', 'Okno', 'Okno', 'Janela', 'Finestra', 'Окно', 'Вікно', 'Ventana'),
    'notify_pr_mail': (
        'PR-Mail an den Sysop', 'PR mail to the sysop', 'PR-mail aan de sysop', 'Mail PR au sysop',
        'PR pošta sysopovi', 'Poczta PR do sysopa', 'Correio PR ao sysop', 'Posta PR al sysop',
        'PR-почта сисопу', 'PR-пошта сисопу', 'Correo PR al sysop'),
    'notify_pr_mail_call': (
        'Empfänger', 'Receiver', 'Ontvanger', 'Destinataire', 'Příjemce', 'Odbiorca', 'Destinatário',
        'Destinatario', 'Получатель', 'Одержувач', 'Destinatario'),
    'notify_pr_mail_sysop': (
        'leer = Sysop-Call aus den BBS-Einstellungen ({})', 'empty = sysop call of the BBS settings ({})',
        'leeg = sysop-call uit de BBS-instellingen ({})', 'vide = indicatif du sysop des réglages BBS ({})',
        'prázdné = značka sysopa z nastavení BBS ({})', 'puste = znak sysopa z ustawień BBS ({})',
        'vazio = indicativo do sysop das definições BBS ({})', 'vuoto = nominativo del sysop dalle impostazioni BBS ({})',
        'пусто = позывной сисопа из настроек BBS ({})', 'порожньо = позивний сисопа з налаштувань BBS ({})',
        'vacío = indicativo del sysop de los ajustes BBS ({})'),
    'notify_pr_mail_none': (
        'nicht eingetragen', 'not set', 'niet ingesteld', 'non défini', 'nezadáno', 'nie ustawiono',
        'não definido', 'non impostato', 'не задан', 'не задано', 'no definido'),
    'notify_err_call': (
        '{}: kein gültiges Rufzeichen.', '{}: not a valid call.', '{}: geen geldige roepnaam.',
        '{} : indicatif non valide.', '{}: neplatná značka.', '{}: nieprawidłowy znak.',
        '{}: indicativo inválido.', '{}: nominativo non valido.', '{}: неверный позывной.',
        '{}: неправильний позивний.', '{}: indicativo no válido.'),
    'notify_err_call_missing': (
        'PR-Mail ist eingeschaltet, aber es gibt keinen Empfänger (auch keinen Sysop-Call in den BBS-Einstellungen).',
        'PR mail is enabled, but there is no receiver (and no sysop call in the BBS settings).',
        'PR-mail is ingeschakeld, maar er is geen ontvanger (en geen sysop-call in de BBS-instellingen).',
        'Le mail PR est activé, mais il n’y a pas de destinataire (ni d’indicatif sysop dans les réglages BBS).',
        'PR pošta je zapnutá, ale chybí příjemce (ani značka sysopa v nastavení BBS).',
        'Poczta PR jest włączona, ale brak odbiorcy (ani znaku sysopa w ustawieniach BBS).',
        'O correio PR está ligado, mas não há destinatário (nem indicativo do sysop nas definições BBS).',
        'La posta PR è attiva, ma manca il destinatario (e il nominativo del sysop nelle impostazioni BBS).',
        'PR-почта включена, но нет получателя (и нет позывного сисопа в настройках BBS).',
        'PR-пошту увімкнено, але немає одержувача (і немає позивного сисопа в налаштуваннях BBS).',
        'El correo PR está activado, pero no hay destinatario (ni indicativo del sysop en los ajustes BBS).'),
    'notify_prob_call': (
        'kein Empfänger', 'no receiver', 'geen ontvanger', 'pas de destinataire', 'chybí příjemce', 'brak odbiorcy',
        'sem destinatário', 'nessun destinatario', 'нет получателя', 'немає одержувача', 'sin destinatario'),
    'notify_prob_call_bad': (
        'Empfänger ungültig', 'receiver not valid', 'ontvanger ongeldig', 'destinataire non valide',
        'neplatný příjemce', 'nieprawidłowy odbiorca', 'destinatário inválido', 'destinatario non valido',
        'неверный получатель', 'неправильний одержувач', 'destinatario no válido'),
    'notify_prob_bbs': (
        'BBS läuft nicht', 'BBS not running', 'BBS draait niet', 'la BBS ne tourne pas', 'BBS neběží',
        'BBS nie działa', 'a BBS não está a correr', 'la BBS non è attiva', 'BBS не работает', 'BBS не працює',
        'la BBS no está en marcha'),
    'notify_prob_bbs_old': (
        'BBS nimmt keine System-Mail an', 'BBS takes no system mail', 'BBS neemt geen systeemmail aan',
        'la BBS n’accepte pas de mail système', 'BBS nepřijímá systémovou poštu', 'BBS nie przyjmuje poczty systemowej',
        'a BBS não aceita correio do sistema', 'la BBS non accetta posta di sistema', 'BBS не принимает системную почту',
        'BBS не приймає системну пошту', 'la BBS no acepta correo del sistema'),
    'notify_popup_title': (
        'PoPT – Benachrichtigungen', 'PoPT – notifications', 'PoPT – meldingen', 'PoPT – notifications',
        'PoPT – oznámení', 'PoPT – powiadomienia', 'PoPT – notificações', 'PoPT – notifiche', 'PoPT – уведомления',
        'PoPT – сповіщення', 'PoPT – notificaciones'),
    'notify_popup_ok': ('OK', 'OK', 'OK', 'OK', 'OK', 'OK', 'OK', 'OK', 'OK', 'OK', 'OK'),
    'notify_popup_all_ok': (
        'Alle OK', 'All OK', 'Alles OK', 'Tout OK', 'Vše OK', 'Wszystkie OK', 'Todas OK', 'Tutte OK', 'Все OK',
        'Усі OK', 'Todas OK'),
    'notify_popup_count': (
        '{} Meldung(en) warten auf OK.', '{} message(s) waiting for OK.', '{} melding(en) wachten op OK.',
        '{} message(s) en attente d’OK.', '{} zpráv(a) čeká na OK.', '{} komunikat(ów) czeka na OK.',
        '{} mensagem(ns) à espera de OK.', '{} messaggio/i in attesa di OK.', '{} сообщ. ждут OK.',
        '{} повідомл. чекають на OK.', '{} mensaje(s) esperando OK.'),
    'notify_popup_lost': (
        '({} ältere ohne OK entfernt, Liste voll)', '({} older ones removed without OK, list full)',
        '({} oudere zonder OK verwijderd, lijst vol)', '({} anciens retirés sans OK, liste pleine)',
        '({} starších odstraněno bez OK, seznam plný)', '({} starszych usunięto bez OK, lista pełna)',
        '({} antigas removidas sem OK, lista cheia)', '({} più vecchi rimossi senza OK, lista piena)',
        '({} старых удалено без OK, список полон)', '({} старих видалено без OK, список повний)',
        '({} antiguos quitados sin OK, lista llena)'),
    # monthly report (PRIO 54)
    'notify_report_hint': (
        'Ohne Verteiler bleibt das Bulletin in der eigenen BBS. Am 1. des Monats ab 03:00, für den Vormonat.',
        'Without a distributor the bulletin stays in the own BBS. On the 1st of a month from 03:00, for the month before.',
        'Zonder verdeler blijft het bulletin in de eigen BBS. Op de 1e van de maand vanaf 03:00, voor de vorige maand.',
        'Sans distributeur, le bulletin reste dans la propre BBS. Le 1er du mois dès 03:00, pour le mois précédent.',
        'Bez distributora zůstane bulletin ve vlastní BBS. 1. den v měsíci od 03:00, za předchozí měsíc.',
        'Bez dystrybutora biuletyn zostaje we własnej BBS. 1. dnia miesiąca od 03:00, za poprzedni miesiąc.',
        'Sem distribuidor, o boletim fica na própria BBS. No dia 1 do mês a partir das 03:00, para o mês anterior.',
        'Senza distributore il bollettino resta nella propria BBS. Il 1° del mese dalle 03:00, per il mese precedente.',
        'Без рассылки бюллетень остаётся в собственной BBS. 1-го числа с 03:00, за прошлый месяц.',
        'Без розсилки бюлетень лишається у власній BBS. 1-го числа з 03:00, за попередній місяць.',
        'Sin distribuidor, el boletín queda en la propia BBS. El día 1 del mes desde las 03:00, para el mes anterior.'),
    'notify_report_dist_confirm': (
        'Der Monatsbericht geht dann über den Bulletin-Forward an den Verteiler {} und ist im Netz für alle lesbar. '
        'Inhalt siehe Vorschau (keine IP-Adressen, Passwörter oder Nutzerdaten). Verteiler setzen?',
        'The monthly report will then go over the bulletin forward to the distributor {} and can be read by '
        'everyone in the network. Content: see the preview (no IP addresses, passwords or user data). Set it?',
        'Het maandrapport gaat dan via de bulletin-forward naar de verdeler {} en is in het net voor iedereen te '
        'lezen. Inhoud: zie het voorbeeld (geen IP-adressen, wachtwoorden of gebruikersgegevens). Instellen?',
        'Le rapport mensuel partira alors par le transfert de bulletins vers le distributeur {} et sera lisible par '
        'tous sur le réseau. Contenu : voir l’aperçu (ni adresses IP, ni mots de passe, ni données d’usagers). Valider ?',
        'Měsíční zpráva pak půjde přes přeposílání bulletinů na distributora {} a v síti si ji přečte každý. Obsah '
        'viz náhled (žádné IP adresy, hesla ani data uživatelů). Nastavit?',
        'Raport miesięczny pójdzie wtedy przez forward biuletynów do dystrybutora {} i każdy w sieci go przeczyta. '
        'Treść: zob. podgląd (bez adresów IP, haseł i danych użytkowników). Ustawić?',
        'O relatório mensal irá então pelo reencaminhamento de boletins para o distribuidor {} e todos na rede o '
        'podem ler. Conteúdo: ver a pré-visualização (sem endereços IP, palavras-passe ou dados de utilizadores). Definir?',
        'Il rapporto mensile andrà allora tramite l’inoltro dei bollettini al distributore {} e sarà leggibile da '
        'tutti nella rete. Contenuto: vedi anteprima (niente indirizzi IP, password o dati utenti). Impostare?',
        'Ежемесячный отчёт пойдёт через пересылку бюллетеней в рассылку {} и будет виден всем в сети. Содержание '
        'см. в предпросмотре (без IP-адресов, паролей и данных пользователей). Установить?',
        'Щомісячний звіт піде через пересилання бюлетенів до розсилки {} і буде видимий усім у мережі. Зміст '
        'див. у перегляді (без IP-адрес, паролів і даних користувачів). Встановити?',
        'El informe mensual irá por el reenvío de boletines al distribuidor {} y todos en la red podrán leerlo. '
        'Contenido: ver la vista previa (sin direcciones IP, contraseñas ni datos de usuarios). ¿Establecer?'),
    'notify_err_dist': (
        '{}: nur A–Z, 0–9 und #, höchstens 6 Zeichen.', '{}: only A-Z, 0-9 and #, at most 6 characters.',
        '{}: alleen A-Z, 0-9 en #, hoogstens 6 tekens.', '{} : seulement A-Z, 0-9 et #, 6 caractères au plus.',
        '{}: jen A-Z, 0-9 a #, nejvýše 6 znaků.', '{}: tylko A-Z, 0-9 i #, najwyżej 6 znaków.',
        '{}: só A-Z, 0-9 e #, no máximo 6 caracteres.', '{}: solo A-Z, 0-9 e #, al massimo 6 caratteri.',
        '{}: только A-Z, 0-9 и #, не более 6 знаков.', '{}: лише A-Z, 0-9 і #, не більше 6 знаків.',
        '{}: solo A-Z, 0-9 y #, como máximo 6 caracteres.'),
    'notify_report_preview': (
        'Vorschau', 'Preview', 'Voorbeeld', 'Aperçu', 'Náhled', 'Podgląd', 'Pré-visualização', 'Anteprima',
        'Предпросмотр', 'Попередній перегляд', 'Vista previa'),
    'notify_report_no_core': (
        'Keine Vorschau: Der Bericht wird nur im laufenden PoPT erzeugt.',
        'No preview: the report is only built in the running PoPT.',
        'Geen voorbeeld: het rapport wordt alleen in de draaiende PoPT gemaakt.',
        'Pas d’aperçu : le rapport n’est créé que dans PoPT en marche.',
        'Žádný náhled: zpráva se vytváří jen v běžícím PoPT.',
        'Brak podglądu: raport powstaje tylko w działającym PoPT.',
        'Sem pré-visualização: o relatório só é criado no PoPT em execução.',
        'Nessuna anteprima: il rapporto viene creato solo in PoPT in esecuzione.',
        'Нет предпросмотра: отчёт создаётся только в запущенном PoPT.',
        'Немає перегляду: звіт створюється лише в запущеному PoPT.',
        'Sin vista previa: el informe solo se crea en PoPT en marcha.'),
    'notify_report_failed': (
        'Die Vorschau konnte nicht erzeugt werden.', 'The preview could not be built.',
        'Het voorbeeld kon niet worden gemaakt.', 'L’aperçu n’a pas pu être créé.',
        'Náhled se nepodařilo vytvořit.', 'Nie udało się utworzyć podglądu.',
        'Não foi possível criar a pré-visualização.', 'Impossibile creare l’anteprima.',
        'Не удалось создать предпросмотр.', 'Не вдалося створити перегляд.',
        'No se pudo crear la vista previa.'),
    'notify_err_topic': (
        '{}: nur A–Z und 0–9, höchstens 6 Zeichen.', '{}: only A-Z and 0-9, at most 6 characters.',
        '{}: alleen A-Z en 0-9, hoogstens 6 tekens.', '{} : seulement A-Z et 0-9, 6 caractères au plus.',
        '{}: jen A-Z a 0-9, nejvýše 6 znaků.', '{}: tylko A-Z i 0-9, najwyżej 6 znaków.',
        '{}: só A-Z e 0-9, no máximo 6 caracteres.', '{}: solo A-Z e 0-9, al massimo 6 caratteri.',
        '{}: только A-Z и 0-9, не более 6 знаков.', '{}: лише A-Z і 0-9, не більше 6 знаків.',
        '{}: solo A-Z y 0-9, como máximo 6 caracteres.'),
    'notify_err_note': (
        '{}: höchstens {} Zeichen.', '{}: at most {} characters.', '{}: hoogstens {} tekens.',
        '{} : {} caractères au plus.', '{}: nejvýše {} znaků.', '{}: najwyżej {} znaków.',
        '{}: no máximo {} caracteres.', '{}: al massimo {} caratteri.', '{}: не более {} знаков.',
        '{}: не більше {} знаків.', '{}: como máximo {} caracteres.'),
    'notify_err_calls_many': (
        '{}: höchstens {} Rufzeichen.', '{}: at most {} calls.', '{}: hoogstens {} roepnamen.',
        '{} : {} indicatifs au plus.', '{}: nejvýše {} značek.', '{}: najwyżej {} znaków wywoławczych.',
        '{}: no máximo {} indicativos.', '{}: al massimo {} nominativi.', '{}: не более {} позывных.',
        '{}: не більше {} позивних.', '{}: como máximo {} indicativos.'),
}
