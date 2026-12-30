"""
Texts of DEV-GUI from R82 that belong to no config area (KOORDINATION>GUI-302): the short inner text tabs of the
station settings (GUI-295), the remote window refusal (GUI-297) and the reach dialog note (GUI-300). They stood in
cfg/string_tab_config.py, whose table holds only the config area's own texts (tests/test_cfg_transfer_gui). Full
rows, 11 languages: DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES.
"""

# GUI-295 (fit of the tab row of GUI-2: the inner text tabs of the station settings up to 476 px too wide - ES, FR,
# PT, classic): short tab labels; the long keys (c_text, stx_tab, ...) stay for titles and messages. Full 11 rows:
# DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES
_FULL_GUI295 = {
    'st_tab_c': ('C-Text', 'C text', 'C-tekst', 'C-texte', 'C text', 'C tekst', 'C texto', 'C testo', 'C-текст',
                 'C-текст', 'C texto'),
    'st_tab_q': ('Quit',) * 11,
    'st_tab_i': ('Info',) * 11,
    'st_tab_li': ('L-Info',) * 11,
    'st_tab_news': ('News', 'News', 'Nieuws', 'Actu', 'Novinky', 'News', 'Notícias', 'News', 'Новости', 'Новини',
                    'Noticias'),
    'st_tab_unknown': ('Unbekannt', 'Unknown', 'Onbekend', 'Inconnu', 'Neznámý', 'Nieznane', 'Desconhecido',
                       'Sconosciuto', 'Неизвестно', 'Невідомо', 'Desconocido'),
    'st_tab_variants': ('Varianten', 'Variants', 'Varianten', 'Variantes', 'Varianty', 'Warianty', 'Variantes',
                        'Varianti', 'Варианты', 'Варіанти', 'Variantes'),
    'st_tab_colors': ('Farben', 'Colours', 'Kleuren', 'Couleurs', 'Barvy', 'Kolory', 'Cores', 'Colori', 'Цвета',
                      'Кольори', 'Colores'),
}


# GUI-297: a window the remote login may not open (its query is for admin only) - guiMain_ToplevelManager.WINDOW_NEEDS
_FULL_GUI297 = {
    'win_need_admin_title': ('Fern-GUI', 'Remote GUI', 'Externe GUI', 'GUI distante', 'Vzdálené GUI', 'Zdalne GUI',
                             'GUI remota', 'GUI remota', 'Удалённый GUI', 'Віддалений GUI', 'GUI remota'),
    'win_need_admin': (
        'Dieses Fenster geht in der Fern-GUI nur mit der Rolle admin.',
        'In the remote GUI this window needs the role admin.',
        'In de externe GUI vereist dit venster de rol admin.',
        'Dans la GUI distante, cette fenêtre exige le rôle admin.',
        'Ve vzdáleném GUI vyžaduje toto okno roli admin.',
        'W zdalnym GUI to okno wymaga roli admin.',
        'Na GUI remota, esta janela exige a função admin.',
        'Nella GUI remota questa finestra richiede il ruolo admin.',
        'В удалённом GUI это окно требует роль admin.',
        'У віддаленому GUI це вікно потребує роль admin.',
        'En la GUI remota, esta ventana requiere el rol admin.'),
}

# KOORDINATION>GUI-300 (PRIO 158): Take over in the dialog 'Reachability ...' writes the core's config
_FULL_GUI300 = {
    'bbs_reach_save_first': (
        'Erst die Eingaben dieses Fensters speichern oder verwerfen, dann übernehmen.',
        'Save or discard the input of this window first, then take over.',
        'Sla eerst de invoer van dit venster op of verwerp ze, neem daarna over.',
        'Enregistrez ou annulez d’abord les saisies de cette fenêtre, puis adoptez.',
        'Nejprve uložte nebo zahoďte zadání tohoto okna, pak převezměte.',
        'Najpierw zapisz lub odrzuć zmiany w tym oknie, potem przejmij.',
        'Primeiro grave ou descarte as entradas desta janela, depois adote.',
        'Prima salva o annulla le modifiche di questa finestra, poi adotta.',
        'Сначала сохраните или отмените ввод в этом окне, затем примите.',
        'Спочатку збережіть або скасуйте введене в цьому вікні, потім прийміть.',
        'Primero guarde o descarte lo introducido en esta ventana, luego adopte.'),
}


# KOORDINATION>GUI-308 (1): the send state and 'Send now' in the dialog 'NETX exchange' (bbs.netx_state,
# bbs.netx_send_now). Full 11 rows: DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES
_FULL_GUI308 = {
    'bbs_netx_kind_routes': ('Routen', 'Routes', 'Routes', 'Routes', 'Trasy', 'Trasy', 'Rotas', 'Rotte', 'Маршруты',
                             'Маршрути', 'Rutas'),
    'bbs_netx_kind_links': ('Links', 'Links', 'Links', 'Liens', 'Linky', 'Łącza', 'Ligações', 'Link', 'Линки',
                            'Лінки', 'Enlaces'),
    # R83 A6: the kind udb (bbs_netx.md 3.7)
    'bbs_netx_kind_udb': ('Nutzerdaten', 'User data', 'Gebruikersgegevens', 'Données utilisateurs',
                          'Data uživatelů', 'Dane użytkowników', 'Dados de utilizadores', 'Dati utenti',
                          'Данные пользователей', 'Дані користувачів', 'Datos de usuarios'),
    'bbs_netx_udb': ('Nutzerdaten teilen (statt WP)', 'Share user data (instead of WP)',
                     'Gebruikersgegevens delen (i.p.v. WP)', 'Partager les données utilisateurs (au lieu de WP)',
                     'Sdílet data uživatelů (místo WP)', 'Udostępniać dane użytkowników (zamiast WP)',
                     'Partilhar dados de utilizadores (em vez de WP)', 'Condividere i dati utenti (invece di WP)',
                     'Делиться данными пользователей (вместо WP)', 'Ділитися даними користувачів (замість WP)',
                     'Compartir datos de usuarios (en lugar de WP)'),
    'bbs_netx_last_sent': ('Zuletzt gesendet: {}', 'Last sent: {}', 'Laatst verzonden: {}', 'Dernier envoi : {}',
                           'Naposledy odesláno: {}', 'Ostatnio wysłano: {}', 'Último envio: {}', 'Ultimo invio: {}',
                           'Последняя отправка: {}', 'Останнє надсилання: {}', 'Último envío: {}'),
    'bbs_netx_not_yet': ('noch nie', 'not yet', 'nog niet', 'pas encore', 'zatím ne', 'jeszcze nie', 'ainda não',
                         'non ancora', 'ещё нет', 'ще ні', 'aún no'),
    'bbs_netx_change_waits': ('Änderung seit {} wartet auf das Update', 'Change since {} waits for the update',
                              'Wijziging sinds {} wacht op de update', 'Modification depuis {} en attente',
                              'Změna od {} čeká na update', 'Zmiana od {} czeka na update',
                              'Alteração desde {} aguarda o update', 'Modifica dal {} in attesa',
                              'Изменение с {} ждёт update', 'Зміна з {} чекає на update',
                              'Cambio desde {} espera el update'),
    'bbs_netx_send_now': ('Jetzt senden', 'Send now', 'Nu verzenden', 'Envoyer', 'Odeslat nyní', 'Wyślij teraz',
                          'Enviar agora', 'Invia ora', 'Отправить', 'Надіслати', 'Enviar ahora'),
    'bbs_netx_send_tip': (
        'Sendet sofort je eingeschalteter Art einen ganzen Lauf an diesen Partner, höchstens einmal am Tag (UTC).',
        'Sends one whole run of each kind switched on to this partner now, at most once a day (UTC).',
        'Verzendt nu per ingeschakelde soort één volledige run naar deze partner, hoogstens eens per dag (UTC).',
        'Envoie maintenant un envoi complet par type activé à ce partenaire, au plus une fois par jour (UTC).',
        'Odešle nyní tomuto partnerovi jeden celý běh za každý zapnutý druh, nejvýše jednou denně (UTC).',
        'Wysyła teraz do tego partnera jeden pełny przebieg każdego włączonego rodzaju, najwyżej raz dziennie (UTC).',
        'Envia agora a este parceiro uma execução completa de cada tipo ligado, no máximo uma vez por dia (UTC).',
        'Invia ora a questo partner un giro completo per ogni tipo attivo, al massimo una volta al giorno (UTC).',
        'Отправляет этому партнёру полный набор каждого включённого вида, не чаще раза в сутки (UTC).',
        'Надсилає цьому партнерові повний набір кожного ввімкненого виду, не частіше разу на добу (UTC).',
        'Envía ahora a este socio una ejecución completa de cada tipo activado, como mucho una vez al día (UTC).'),
    'bbs_netx_send_wait': ('Stand wird abgefragt …', 'Asking the state …', 'Status wordt opgevraagd …',
                           'Demande de l’état …', 'Zjišťuji stav …', 'Pobieranie stanu …', 'A consultar o estado …',
                           'Richiesta dello stato …', 'Запрос состояния …', 'Запит стану …',
                           'Consultando el estado …'),
    'bbs_netx_send_save_first': (
        'Jetzt senden nimmt die gespeicherten Einstellungen: erst OK und das Fenster speichern.',
        'Send now uses the saved settings: OK and save the window first.',
        'Nu verzenden gebruikt de opgeslagen instellingen: eerst OK en het venster opslaan.',
        'L’envoi utilise les réglages enregistrés : d’abord OK et enregistrer la fenêtre.',
        'Odeslání použije uložené nastavení: nejprve OK a uložit okno.',
        'Wysyłka używa zapisanych ustawień: najpierw OK i zapisz okno.',
        'O envio usa as definições gravadas: primeiro OK e gravar a janela.',
        'L’invio usa le impostazioni salvate: prima OK e salva la finestra.',
        'Отправка берёт сохранённые настройки: сначала OK и сохранить окно.',
        'Надсилання бере збережені налаштування: спочатку OK і зберегти вікно.',
        'El envío usa los ajustes guardados: primero OK y guardar la ventana.'),
    'bbs_netx_send_not_sendable': (
        'Nicht sendbar: NETX und eine Art ein, Partner mit PoPT-SID und Schlüssel.',
        'Not sendable: NETX and a kind on, a partner with a PoPT SID and a key.',
        'Niet verzendbaar: NETX en een soort aan, partner met PoPT-SID en sleutel.',
        'Non envoyable : NETX et un type activés, partenaire avec SID PoPT et clé.',
        'Nelze odeslat: NETX a druh zapnuty, partner s PoPT SID a klíčem.',
        'Nie do wysłania: NETX i rodzaj włączone, partner z SID PoPT i kluczem.',
        'Não enviável: NETX e um tipo ligados, parceiro com SID PoPT e chave.',
        'Non inviabile: NETX e un tipo attivi, partner con SID PoPT e chiave.',
        'Нельзя отправить: NETX и вид включены, партнёр с SID PoPT и ключом.',
        'Не можна надіслати: NETX і вид увімкнені, партнер із SID PoPT і ключем.',
        'No enviable: NETX y un tipo activados, socio con SID PoPT y clave.'),
    'bbs_netx_sent_n': ('{} Lauf/Läufe gesendet', '{} run(s) sent', '{} run(s) verzonden', '{} envoi(s) fait(s)',
                        'Odesláno běhů: {}', 'Wysłano przebiegów: {}', '{} execução(ões) enviada(s)',
                        '{} giro/i inviato/i', 'Отправлено наборов: {}', 'Надіслано наборів: {}',
                        '{} ejecución(es) enviada(s)'),
    'bbs_netx_sent_none': ('Nichts gesendet: heute schon gesendet oder keine Art ein.',
                           'Nothing sent: already sent today or no kind on.',
                           'Niets verzonden: vandaag al verzonden of geen soort aan.',
                           'Rien envoyé : déjà envoyé aujourd’hui ou aucun type activé.',
                           'Nic neodesláno: dnes už odesláno nebo žádný druh nezapnut.',
                           'Nic nie wysłano: dziś już wysłano lub żaden rodzaj nie jest włączony.',
                           'Nada enviado: já enviado hoje ou nenhum tipo ligado.',
                           'Niente inviato: già inviato oggi o nessun tipo attivo.',
                           'Ничего не отправлено: сегодня уже отправлено или ни один вид не включён.',
                           'Нічого не надіслано: сьогодні вже надіслано або жоден вид не ввімкнено.',
                           'Nada enviado: ya enviado hoy o ningún tipo activado.'),
    'bbs_netx_send_failed': ('Senden fehlgeschlagen: {}', 'Sending failed: {}', 'Verzenden mislukt: {}',
                             'Échec de l’envoi : {}', 'Odeslání selhalo: {}', 'Wysyłka nieudana: {}',
                             'Falha no envio: {}', 'Invio non riuscito: {}', 'Ошибка отправки: {}',
                             'Помилка надсилання: {}', 'Error al enviar: {}'),
}


# PRIO 184 (a), user 29.12.: Connections > 'Message to all ...' (gui/guiMain/sysop_msg). Full 11 rows:
# DE, EN, NL, FR, CS, PL, PT, IT, RU, UK, ES
_FULL_P184A = {
    'sysop_msg_all': ('Nachricht an alle …', 'Message to all …', 'Bericht aan allen …', 'Message à tous …',
                      'Zpráva všem …', 'Wiadomość do wszystkich …', 'Mensagem a todos …', 'Messaggio a tutti …',
                      'Сообщение всем …', 'Повідомлення всім …', 'Mensaje a todos …'),
    'sysop_msg_title': ('Sysop-Nachricht an alle Kanäle', 'Sysop message to all channels',
                        'Sysop-bericht aan alle kanalen', 'Message sysop à tous les canaux',
                        'Zpráva sysopa všem kanálům', 'Wiadomość sysopa do wszystkich kanałów',
                        'Mensagem do sysop a todos os canais', 'Messaggio del sysop a tutti i canali',
                        'Сообщение сисопа во все каналы', 'Повідомлення сисопа в усі канали',
                        'Mensaje del sysop a todos los canales'),
    'sysop_msg_head': ('Geht an {} verbundene Kanäle (ohne Pipes):', 'Goes to {} connected channels (no pipes):',
                       'Gaat naar {} verbonden kanalen (geen pipes):', 'Envoyé à {} canaux connectés (sans pipes) :',
                       'Půjde do {} připojených kanálů (bez pipe):', 'Trafi do {} połączonych kanałów (bez pipe):',
                       'Vai para {} canais ligados (sem pipes):', 'Va a {} canali connessi (senza pipe):',
                       'Уйдёт в {} подключённых каналов (без pipe):', 'Піде в {} підключених каналів (без pipe):',
                       'Va a {} canales conectados (sin pipes):'),
    'sysop_msg_none': ('Kein Kanal verbunden.', 'No channel connected.', 'Geen kanaal verbonden.',
                       'Aucun canal connecté.', 'Žádný kanál není připojen.', 'Brak połączonego kanału.',
                       'Nenhum canal ligado.', 'Nessun canale connesso.', 'Нет подключённых каналов.',
                       'Немає підключених каналів.', 'Ningún canal conectado.'),
    'sysop_msg_send': ('An alle senden', 'Send to all', 'Aan allen verzenden', 'Envoyer à tous', 'Odeslat všem',
                       'Wyślij do wszystkich', 'Enviar a todos', 'Invia a tutti', 'Отправить всем', 'Надіслати всім',
                       'Enviar a todos'),
    'sysop_msg_empty': ('Kein Text – nichts gesendet.', 'No text - nothing sent.', 'Geen tekst – niets verzonden.',
                        'Pas de texte – rien envoyé.', 'Žádný text – nic neodesláno.', 'Brak tekstu – nic nie wysłano.',
                        'Sem texto – nada enviado.', 'Nessun testo – niente inviato.',
                        'Нет текста – ничего не отправлено.',
                        'Немає тексту – нічого не надіслано.', 'Sin texto – nada enviado.'),
    'sysop_msg_done': ('Sysop-Nachricht an {} Kanäle gesendet.', 'Sysop message sent to {} channels.',
                       'Sysop-bericht naar {} kanalen verzonden.', 'Message sysop envoyé à {} canaux.',
                       'Zpráva sysopa odeslána do {} kanálů.', 'Wiadomość sysopa wysłana do {} kanałów.',
                       'Mensagem do sysop enviada a {} canais.', 'Messaggio del sysop inviato a {} canali.',
                       'Сообщение сисопа отправлено в {} каналов.', 'Повідомлення сисопа надіслано в {} каналів.',
                       'Mensaje del sysop enviado a {} canales.'),
    'sysop_msg_refused': ('{} sofort abgelehnt.', '{} refused at once.', '{} direct geweigerd.',
                          '{} refusé(s) aussitôt.', '{} hned odmítnuto.', '{} od razu odrzucono.',
                          '{} recusado(s) de imediato.', '{} rifiutato/i subito.', '{} сразу отклонено.',
                          '{} одразу відхилено.', '{} rechazado(s) al instante.'),
}


STR_TABLE_GUI_R82 = {}
for _part in (_FULL_GUI295, _FULL_GUI297, _FULL_GUI300, _FULL_GUI308, _FULL_P184A):
    STR_TABLE_GUI_R82.update(_part)
