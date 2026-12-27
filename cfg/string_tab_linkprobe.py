"""
Texts of the quiet link probe in the GUI (PRIO 112, doc/protokolle/linkprobe_lmin.md; DEV-GUI-2): link type L-,
the probe state in the link list, the window "Quiet link probe" (requests, known measurers, blocked calls).
Merged into cfg/string_tab.STR_TABLE.

Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, plus ESP (index 10). DE/EN written by hand, the
other languages translated by an AI agent; placeholders in braces stay as they are.
"""

STR_TABLE_LINKPROBE = {
    # ---- link type L- (link dialog, filters, local stations)
    'rt_type_Lminus': (
        'L- – lokal, leise Messung mit Datenprobe',
        'L- – local, quiet measurement with data probe',
        'L- – lokaal, stille meting met dataprobe',
        'L- – local, mesure discrète avec sonde de données',
        'L- – lokální, tiché měření s datovou sondou',
        'L- – lokalny, cichy pomiar z sondą danych',
        'L- – local, medição silenciosa com sonda de dados',
        'L- – locale, misura silenziosa con sonda dati',
        'L- – локальный, тихое измерение с пробой данных',
        'L- – локальний, тихе вимірювання з пробою даних',
        'L- – local, medición silenciosa con sonda de datos',
    ),
    'lp_tip_types': (
        'Linktyp: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = lokal, L+ = lokal mit Messung, '
        'L- = leise Messung mit Datenprobe',
        'Link type: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = local, L+ = local with '
        'measurement, L- = quiet measurement with data probe',
        'Linktype: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = lokaal, L+ = lokaal met meting, '
        'L- = stille meting met dataprobe',
        'Type de lien : I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = local, L+ = local avec '
        'mesure, L- = mesure discrète avec sonde de données',
        'Typ linky: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = lokální, L+ = lokální s měřením, '
        'L- = tiché měření s datovou sondou',
        'Typ łącza: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = lokalny, L+ = lokalny z '
        'pomiarem, L- = cichy pomiar z sondą danych',
        'Tipo de ligação: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = local, L+ = local com '
        'medição, L- = medição silenciosa com sonda de dados',
        'Tipo di collegamento: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = locale, L+ = locale '
        'con misura, L- = misura silenziosa con sonda dati',
        'Тип линка: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = локальный, L+ = локальный с '
        'измерением, L- = тихое измерение с пробой данных',
        'Тип лінка: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = локальний, L+ = локальний з '
        'вимірюванням, L- = тихе вимірювання з пробою даних',
        'Tipo de enlace: I = INP, N+ = TNN, N = NET/ROM, N- = THENET, F = FlexNet, L = local, L+ = local con '
        'medición, L- = medición silenciosa con sonda de datos',
    ),
    # ---- link list (tab Links): probe state of an L- link
    'lp_detail': (
        'Leise Messung: {state}  RTT L2 {rtt} ms, Daten {data} ms  Gegenseite: {info}  Anfrage gesendet: {req}',
        'Quiet probe: {state}  RTT L2 {rtt} ms, data {data} ms  Other side: {info}  Request sent: {req}',
        'Stille meting: {state}  RTT L2 {rtt} ms, data {data} ms  Andere kant: {info}  Verzoek verstuurd: {req}',
        'Mesure discrète : {state}  RTT L2 {rtt} ms, données {data} ms  Autre côté : {info}  Demande envoyée : '
        '{req}',
        'Tiché měření: {state}  RTT L2 {rtt} ms, data {data} ms  Protistrana: {info}  Žádost odeslána: {req}',
        'Cichy pomiar: {state}  RTT L2 {rtt} ms, dane {data} ms  Druga strona: {info}  Prośba wysłana: {req}',
        'Medição silenciosa: {state}  RTT L2 {rtt} ms, dados {data} ms  Outro lado: {info}  Pedido enviado: {req}',
        'Misura silenziosa: {state}  RTT L2 {rtt} ms, dati {data} ms  Altro lato: {info}  Richiesta inviata: {req}',
        'Тихое измерение: {state}  RTT L2 {rtt} мс, данные {data} мс  Другая сторона: {info}  Запрос отправлен: '
        '{req}',
        'Тихе вимірювання: {state}  RTT L2 {rtt} мс, дані {data} мс  Інша сторона: {info}  Запит надіслано: '
        '{req}',
        'Medición silenciosa: {state}  RTT L2 {rtt} ms, datos {data} ms  Otro lado: {info}  Solicitud enviada: '
        '{req}',
    ),
    'lp_state_': (
        'noch nicht gemessen', 'not measured yet', 'nog niet gemeten', 'pas encore mesuré', 'zatím neměřeno',
        'jeszcze nie zmierzono', 'ainda não medido', 'non ancora misurato', 'ещё не измерено', 'ще не виміряно',
        'aún no medido',
    ),
    'lp_state_ok': (
        'Datenprobe bestätigt', 'data probe confirmed', 'dataprobe bevestigd', 'sonde de données confirmée',
        'datová sonda potvrzena', 'sonda danych potwierdzona', 'sonda de dados confirmada', 'sonda dati confermata',
        'проба данных подтверждена', 'пробу даних підтверджено', 'sonda de datos confirmada',
    ),
    'lp_state_text': (
        'C-Text statt Probe (wie L+)', 'C text instead of the probe (like L+)', 'C-tekst in plaats van probe (zoals L+)',
        'texte C au lieu de la sonde (comme L+)', 'C-text místo sondy (jako L+)', 'tekst C zamiast sondy (jak L+)',
        'texto C em vez da sonda (como L+)', 'testo C invece della sonda (come L+)', 'C-текст вместо пробы (как L+)',
        'C-текст замість проби (як L+)', 'texto C en lugar de la sonda (como L+)',
    ),
    'lp_state_requested': (
        'Anfrage gesendet, die Gegenseite kennt uns noch nicht',
        'request sent, the other side does not know us yet',
        'verzoek verstuurd, de andere kant kent ons nog niet',
        "demande envoyée, l'autre côté ne nous connaît pas encore",
        'žádost odeslána, protistrana nás ještě nezná',
        'prośba wysłana, druga strona jeszcze nas nie zna',
        'pedido enviado, o outro lado ainda não nos conhece',
        "richiesta inviata, l'altro lato non ci conosce ancora",
        'запрос отправлен, другая сторона нас ещё не знает',
        'запит надіслано, інша сторона нас ще не знає',
        'solicitud enviada, el otro lado aún no nos conoce',
    ),
    'lp_state_noack': (
        'Daten nicht bestätigt', 'data not acknowledged', 'data niet bevestigd', 'données non confirmées',
        'data nepotvrzena', 'dane niepotwierdzone', 'dados não confirmados', 'dati non confermati',
        'данные не подтверждены', 'дані не підтверджено', 'datos no confirmados',
    ),
    'lp_state_foreign': (
        'fremde Gegenstelle, misst wie L+', 'foreign station, measured like L+', 'vreemd station, gemeten zoals L+',
        'station étrangère, mesurée comme L+', 'cizí stanice, měří se jako L+', 'obca stacja, mierzona jak L+',
        'estação estranha, medida como L+', 'stazione estranea, misurata come L+', 'чужая станция, измеряется как L+',
        'чужа станція, вимірюється як L+', 'estación ajena, medida como L+',
    ),
    'lp_info_age': (
        'vor {age}', '{age} ago', '{age} geleden', 'il y a {age}', 'před {age}', '{age} temu', 'há {age}', '{age} fa',
        '{age} назад', '{age} тому', 'hace {age}',
    ),
    # ---- 3.5 measure only after reception (L+ and L-): link dialog and link list
    'lp_rx_gate': (
        'Messung erst nach Empfang', 'Measure only after reception', 'Pas meten na ontvangst',
        'Mesurer seulement après réception', 'Měřit až po příjmu', 'Mierz dopiero po odbiorze',
        'Medir só após receção', 'Misura solo dopo la ricezione', 'Измерять только после приёма',
        'Вимірювати лише після прийому', 'Medir solo tras recepción',
    ),
    'lp_rx_ui': (
        'nur Baken (UI)', 'beacons only (UI)', 'alleen bakens (UI)', 'balises seulement (UI)', 'jen majáky (UI)',
        'tylko latarnie (UI)', 'só balizas (UI)', 'solo beacon (UI)', 'только маяки (UI)', 'лише маяки (UI)',
        'solo balizas (UI)',
    ),
    'lp_rx_any': (
        'jeder Rahmen', 'every frame', 'elk frame', 'toute trame', 'každý rámec', 'każda ramka', 'qualquer trama',
        'ogni frame', 'любой кадр', 'будь-який кадр', 'cualquier trama',
    ),
    'lp_rx_timeout': (
        'Timeout (min):', 'Time-out (min):', 'Time-out (min):', 'Délai (min) :', 'Časový limit (min):',
        'Limit czasu (min):', 'Tempo limite (min):', 'Timeout (min):', 'Тайм-аут (мин):', 'Тайм-аут (хв):',
        'Tiempo límite (min):',
    ),
    'lp_rx_err_timeout': (
        'Timeout: {low} bis {high} Minuten.', 'Time-out: {low} to {high} minutes.', 'Time-out: {low} tot {high} minuten.',
        'Délai : {low} à {high} minutes.', 'Časový limit: {low} až {high} minut.', 'Limit czasu: od {low} do {high} minut.',
        'Tempo limite: {low} a {high} minutos.', 'Timeout: da {low} a {high} minuti.', 'Тайм-аут: от {low} до {high} минут.',
        'Тайм-аут: від {low} до {high} хвилин.', 'Tiempo límite: {low} a {high} minutos.',
    ),
    'lp_rx_line': (
        'Messung erst nach Empfang ({mode}, Timeout {min} min): zuletzt gehört {heard}{waiting}',
        'Measure only after reception ({mode}, time-out {min} min): last heard {heard}{waiting}',
        'Pas meten na ontvangst ({mode}, time-out {min} min): laatst gehoord {heard}{waiting}',
        'Mesure après réception ({mode}, délai {min} min) : dernière écoute {heard}{waiting}',
        'Měření až po příjmu ({mode}, limit {min} min): naposledy slyšen {heard}{waiting}',
        'Pomiar po odbiorze ({mode}, limit {min} min): ostatnio słyszany {heard}{waiting}',
        'Medição após receção ({mode}, limite {min} min): ouvido por último {heard}{waiting}',
        'Misura dopo ricezione ({mode}, timeout {min} min): ultimo ascolto {heard}{waiting}',
        'Измерение после приёма ({mode}, тайм-аут {min} мин): последний раз слышен {heard}{waiting}',
        'Вимірювання після прийому ({mode}, тайм-аут {min} хв): востаннє чутно {heard}{waiting}',
        'Medición tras recepción ({mode}, límite {min} min): oído por última vez {heard}{waiting}',
    ),
    'lp_rx_waiting': (
        'wartet auf Empfang', 'waiting for reception', 'wacht op ontvangst', 'attend une réception', 'čeká na příjem',
        'czeka na odbiór', 'à espera de receção', 'in attesa di ricezione', 'ждёт приёма', 'чекає на прийом',
        'esperando recepción',
    ),
    'lp_rx_never': (
        'noch nie', 'never yet', 'nog nooit', 'jamais encore', 'zatím nikdy', 'jeszcze nigdy', 'ainda nunca',
        'non ancora', 'ещё ни разу', 'ще жодного разу', 'aún nunca',
    ),
    'lp_err_nothing_heard': (
        'nichts gehört', 'nothing heard', 'niets gehoord', 'rien entendu', 'nic neslyšeno', 'nic nie słychać',
        'nada ouvido', 'niente ascoltato', 'ничего не слышно', 'нічого не чутно', 'nada oído',
    ),
    # ---- the button in the link list and on the configuration page
    'lp_btn_requests': (
        'Anfragen ({n})', 'Requests ({n})', 'Verzoeken ({n})', 'Demandes ({n})', 'Žádosti ({n})', 'Prośby ({n})',
        'Pedidos ({n})', 'Richieste ({n})', 'Запросы ({n})', 'Запити ({n})', 'Solicitudes ({n})',
    ),
    'lp_btn_requests_tip': (
        'Gegenstationen bitten um eine leise Messung (L-). Annehmen, Ablehnen oder Sperren im eigenen Fenster.',
        'Other stations ask for a quiet measurement (L-). Accept, reject or block in a window of its own.',
        'Andere stations vragen om een stille meting (L-). Accepteren, weigeren of blokkeren in een eigen venster.',
        "D'autres stations demandent une mesure discrète (L-). Accepter, refuser ou bloquer dans une fenêtre à part.",
        'Jiné stanice žádají o tiché měření (L-). Přijmout, odmítnout nebo zablokovat ve vlastním okně.',
        'Inne stacje proszą o cichy pomiar (L-). Przyjmij, odrzuć lub zablokuj we własnym oknie.',
        'Outras estações pedem uma medição silenciosa (L-). Aceitar, recusar ou bloquear numa janela própria.',
        'Altre stazioni chiedono una misura silenziosa (L-). Accetta, rifiuta o blocca in una finestra a parte.',
        'Другие станции просят тихое измерение (L-). Принять, отклонить или заблокировать в отдельном окне.',
        'Інші станції просять тихе вимірювання (L-). Прийняти, відхилити або заблокувати в окремому вікні.',
        'Otras estaciones piden una medición silenciosa (L-). Aceptar, rechazar o bloquear en una ventana propia.',
    ),
    'lp_btn_open': (
        'Leise Messung …', 'Quiet probe …', 'Stille meting …', 'Mesure discrète …', 'Tiché měření …',
        'Cichy pomiar …', 'Medição silenciosa …', 'Misura silenziosa …', 'Тихое измерение …', 'Тихе вимірювання …',
        'Medición silenciosa …',
    ),
    # ---- the window
    'lp_title': (
        'Leise Linkmessung (L-)', 'Quiet link probe (L-)', 'Stille linkmeting (L-)', 'Mesure discrète des liens (L-)',
        'Tiché měření linek (L-)', 'Cichy pomiar łączy (L-)', 'Medição silenciosa de ligações (L-)',
        'Misura silenziosa dei collegamenti (L-)', 'Тихое измерение линков (L-)', 'Тихе вимірювання лінків (L-)',
        'Medición silenciosa de enlaces (L-)',
    ),
    'lp_tab_requests': (
        'Anfragen ({n})', 'Requests ({n})', 'Verzoeken ({n})', 'Demandes ({n})', 'Žádosti ({n})', 'Prośby ({n})',
        'Pedidos ({n})', 'Richieste ({n})', 'Запросы ({n})', 'Запити ({n})', 'Solicitudes ({n})',
    ),
    'lp_tab_known': (
        'Bekannte Messende ({n}/{max})', 'Known measurers ({n}/{max})', 'Bekende meters ({n}/{max})',
        'Mesureurs connus ({n}/{max})', 'Známí měřiči ({n}/{max})', 'Znani mierzący ({n}/{max})',
        'Medidores conhecidos ({n}/{max})', 'Misuratori noti ({n}/{max})', 'Известные измеряющие ({n}/{max})',
        'Відомі вимірювачі ({n}/{max})', 'Medidores conocidos ({n}/{max})',
    ),
    'lp_tab_blocked': (
        'Gesperrt ({n})', 'Blocked ({n})', 'Geblokkeerd ({n})', 'Bloqués ({n})', 'Zablokované ({n})',
        'Zablokowane ({n})', 'Bloqueados ({n})', 'Bloccati ({n})', 'Заблокированы ({n})', 'Заблоковані ({n})',
        'Bloqueados ({n})',
    ),
    'lp_col_call': (
        'Rufzeichen', 'Callsign', 'Roepnaam', 'Indicatif', 'Značka', 'Znak', 'Indicativo', 'Nominativo', 'Позывной',
        'Позивний', 'Indicativo',
    ),
    'lp_col_port': ('Port', 'Port', 'Poort', 'Port', 'Port', 'Port', 'Porta', 'Porta', 'Порт', 'Порт', 'Puerto'),
    'lp_col_digis': ('Digis', 'Digis', 'Digis', 'Digis', 'Digi', 'Digi', 'Digis', 'Digi', 'Диги', 'Дігі', 'Digis'),
    'lp_col_t': ('Zeit', 'Time', 'Tijd', 'Heure', 'Čas', 'Czas', 'Hora', 'Ora', 'Время', 'Час', 'Hora'),
    'lp_col_mess': (
        'Messabstand', 'Interval', 'Interval', 'Intervalle', 'Interval', 'Odstęp', 'Intervalo', 'Intervallo',
        'Интервал', 'Інтервал', 'Intervalo',
    ),
    'lp_col_since': ('seit', 'since', 'sinds', 'depuis', 'od', 'od', 'desde', 'da', 'с', 'з', 'desde'),
    'lp_col_by': ('von', 'by', 'door', 'par', 'kým', 'przez', 'por', 'da', 'кем', 'ким', 'por'),
    'lp_col_until': ('bis', 'until', 'tot', "jusqu'au", 'do', 'do', 'até', 'fino al', 'до', 'до', 'hasta'),
    'lp_accept': (
        'Annehmen', 'Accept', 'Accepteren', 'Accepter', 'Přijmout', 'Przyjmij', 'Aceitar', 'Accetta', 'Принять',
        'Прийняти', 'Aceptar',
    ),
    'lp_reject': (
        'Ablehnen', 'Reject', 'Weigeren', 'Refuser', 'Odmítnout', 'Odrzuć', 'Recusar', 'Rifiuta', 'Отклонить',
        'Відхилити', 'Rechazar',
    ),
    'lp_block': (
        'Sperren', 'Block', 'Blokkeren', 'Bloquer', 'Zablokovat', 'Zablokuj', 'Bloquear', 'Blocca', 'Заблокировать',
        'Заблокувати', 'Bloquear',
    ),
    'lp_block_ask': (
        '{call} sperren? Von diesem Rufzeichen kommen {days} Tage lang keine Anfragen mehr an.',
        'Block {call}? No requests of this callsign get through for {days} days.',
        '{call} blokkeren? Van deze roepnaam komen {days} dagen lang geen verzoeken meer door.',
        "Bloquer {call} ? Aucune demande de cet indicatif ne passera pendant {days} jours.",
        'Zablokovat {call}? Od této značky nepřijdou {days} dní žádné žádosti.',
        'Zablokować {call}? Przez {days} dni nie dotrą żadne prośby od tego znaku.',
        'Bloquear {call}? Durante {days} dias não chegam pedidos deste indicativo.',
        'Bloccare {call}? Per {days} giorni non arriveranno richieste da questo nominativo.',
        'Заблокировать {call}? {days} дней от этого позывного не будет запросов.',
        'Заблокувати {call}? {days} днів від цього позивного не буде запитів.',
        '¿Bloquear {call}? Durante {days} días no llegarán solicitudes de este indicativo.',
    ),
    'lp_add': (
        'Hinzufügen', 'Add', 'Toevoegen', 'Ajouter', 'Přidat', 'Dodaj', 'Adicionar', 'Aggiungi', 'Добавить', 'Додати',
        'Añadir',
    ),
    'lp_add_tip': (
        'Einen Messenden von Hand eintragen, z. B. einen TNN, der uns mit L+ misst: genaues Rufzeichen mit SSID '
        'und Port. Seine Mess-Connects bekommen dann keinen C-Text mehr.',
        'Add a measurer by hand, e.g. a TNN that measures us with L+: the exact callsign with SSID and the port. '
        'Its measurement connects then get no C text.',
        'Een meter met de hand toevoegen, bijv. een TNN die ons met L+ meet: exacte roepnaam met SSID en poort. '
        'Zijn meetconnects krijgen dan geen C-tekst meer.',
        "Ajouter un mesureur à la main, p. ex. un TNN qui nous mesure en L+ : indicatif exact avec SSID et port. "
        "Ses connexions de mesure ne reçoivent alors plus le texte C.",
        'Přidat měřiče ručně, např. TNN, který nás měří s L+: přesná značka se SSID a port. Jeho měřicí spojení '
        'pak nedostanou C-text.',
        'Dodaj mierzącego ręcznie, np. TNN, który mierzy nas przez L+: dokładny znak z SSID i port. Jego '
        'połączenia pomiarowe nie dostaną wtedy tekstu C.',
        'Adicionar um medidor à mão, p. ex. um TNN que nos mede com L+: indicativo exato com SSID e porta. As '
        'suas ligações de medição deixam de receber o texto C.',
        'Aggiungere un misuratore a mano, ad es. un TNN che ci misura con L+: nominativo esatto con SSID e porta. '
        'Le sue connessioni di misura non ricevono più il testo C.',
        'Добавить измеряющего вручную, напр. TNN, который измеряет нас через L+: точный позывной с SSID и порт. '
        'Его измерительные соединения больше не получают C-текст.',
        'Додати вимірювача вручну, напр. TNN, що вимірює нас через L+: точний позивний з SSID і порт. Його '
        'вимірювальні з’єднання більше не отримують C-текст.',
        'Añadir un medidor a mano, p. ej. un TNN que nos mide con L+: indicativo exacto con SSID y puerto. Sus '
        'conexiones de medición ya no reciben el texto C.',
    ),
    'lp_del': (
        'Entfernen', 'Remove', 'Verwijderen', 'Retirer', 'Odebrat', 'Usuń', 'Remover', 'Rimuovi', 'Удалить',
        'Видалити', 'Quitar',
    ),
    'lp_del_ask': (
        '{call} (Port {port}) entfernen? Seine Mess-Connects bekommen wieder den C-Text.',
        'Remove {call} (port {port})? Its measurement connects get the C text again.',
        '{call} (poort {port}) verwijderen? Zijn meetconnects krijgen weer de C-tekst.',
        'Retirer {call} (port {port}) ? Ses connexions de mesure reçoivent de nouveau le texte C.',
        'Odebrat {call} (port {port})? Jeho měřicí spojení opět dostanou C-text.',
        'Usunąć {call} (port {port})? Jego połączenia pomiarowe znów dostaną tekst C.',
        'Remover {call} (porta {port})? As suas ligações de medição voltam a receber o texto C.',
        'Rimuovere {call} (porta {port})? Le sue connessioni di misura ricevono di nuovo il testo C.',
        'Удалить {call} (порт {port})? Его измерительные соединения снова получат C-текст.',
        'Видалити {call} (порт {port})? Його вимірювальні з’єднання знову отримають C-текст.',
        '¿Quitar {call} (puerto {port})? Sus conexiones de medición vuelven a recibir el texto C.',
    ),
    'lp_unblock': (
        'Entsperren', 'Unblock', 'Deblokkeren', 'Débloquer', 'Odblokovat', 'Odblokuj', 'Desbloquear', 'Sblocca',
        'Разблокировать', 'Розблокувати', 'Desbloquear',
    ),
    'lp_status_on': (
        'Status an bekannte Messende senden', 'Send status to known measurers', 'Status naar bekende meters sturen',
        'Envoyer le statut aux mesureurs connus', 'Posílat stav známým měřičům', 'Wysyłaj stan znanym mierzącym',
        'Enviar estado aos medidores conhecidos', 'Invia lo stato ai misuratori noti',
        'Отправлять статус известным измеряющим', 'Надсилати стан відомим вимірювачам',
        'Enviar estado a los medidores conocidos',
    ),
    'lp_status_tip': (
        'Die Antwort auf die Datenprobe trägt Version, Laufzeit in Stunden, Ports, NET/ROM-Qualität und die '
        'Frame-Zähler des Messenden (nie Rufzeichen Dritter, Nutzer oder Adressen).',
        "The answer to the data probe carries version, uptime in hours, ports, NET/ROM quality and the measurer's "
        "frame counters (never third-party callsigns, users or addresses).",
        'Het antwoord op de dataprobe bevat versie, looptijd in uren, poorten, NET/ROM-kwaliteit en de '
        'frametellers van de meter (nooit roepnamen van derden, gebruikers of adressen).',
        "La réponse à la sonde porte la version, la durée de marche en heures, les ports, la qualité NET/ROM et "
        "les compteurs de trames du mesureur (jamais d'indicatifs tiers, d'utilisateurs ni d'adresses).",
        'Odpověď na datovou sondu nese verzi, dobu běhu v hodinách, porty, kvalitu NET/ROM a čítače rámců '
        'měřiče (nikdy značky třetích stran, uživatele ani adresy).',
        'Odpowiedź na sondę niesie wersję, czas pracy w godzinach, porty, jakość NET/ROM i liczniki ramek '
        'mierzącego (nigdy znaków osób trzecich, użytkowników ani adresów).',
        'A resposta à sonda leva versão, tempo de funcionamento em horas, portas, qualidade NET/ROM e os '
        'contadores de tramas do medidor (nunca indicativos de terceiros, utilizadores ou endereços).',
        'La risposta alla sonda porta versione, tempo di attività in ore, porte, qualità NET/ROM e i contatori di '
        'frame del misuratore (mai nominativi di terzi, utenti o indirizzi).',
        'Ответ на пробу содержит версию, время работы в часах, порты, качество NET/ROM и счётчики кадров '
        'измеряющего (никогда позывные третьих лиц, пользователей или адреса).',
        'Відповідь на пробу містить версію, час роботи в годинах, порти, якість NET/ROM і лічильники кадрів '
        'вимірювача (ніколи позивні третіх осіб, користувачів чи адреси).',
        'La respuesta a la sonda lleva versión, tiempo en marcha en horas, puertos, calidad NET/ROM y los '
        'contadores de tramas del medidor (nunca indicativos de terceros, usuarios ni direcciones).',
    ),
    'lp_limits': (
        'Höchstens {req} offene Anfragen, {hour} je Stunde, {days} Tage gültig; Sperre {block} Tage.',
        'At most {req} open requests, {hour} per hour, valid {days} days; block {block} days.',
        'Hoogstens {req} open verzoeken, {hour} per uur, {days} dagen geldig; blokkade {block} dagen.',
        'Au plus {req} demandes ouvertes, {hour} par heure, valables {days} jours ; blocage {block} jours.',
        'Nejvýše {req} otevřených žádostí, {hour} za hodinu, platnost {days} dní; blokace {block} dní.',
        'Najwyżej {req} otwartych próśb, {hour} na godzinę, ważne {days} dni; blokada {block} dni.',
        'No máximo {req} pedidos abertos, {hour} por hora, válidos {days} dias; bloqueio {block} dias.',
        'Al massimo {req} richieste aperte, {hour} all’ora, valide {days} giorni; blocco {block} giorni.',
        'Не более {req} открытых запросов, {hour} в час, действуют {days} дней; блокировка {block} дней.',
        'Не більше {req} відкритих запитів, {hour} на годину, діють {days} днів; блокування {block} днів.',
        'Como máximo {req} solicitudes abiertas, {hour} por hora, válidas {days} días; bloqueo {block} días.',
    ),
    # ---- second step after accept: the counter link
    'lp_counter_text': (
        'Angenommen: {call} auf Port {port}. Gegenmessung: Link L- zu {node}, Port {port}{digis}, MESSTIME {mess} s '
        '(Gegenseite {his} s).',
        'Accepted: {call} on port {port}. Counter measurement: link L- to {node}, port {port}{digis}, MESSTIME '
        '{mess} s (other side {his} s).',
        'Geaccepteerd: {call} op poort {port}. Tegenmeting: link L- naar {node}, poort {port}{digis}, MESSTIME '
        '{mess} s (andere kant {his} s).',
        'Accepté : {call} sur le port {port}. Contre-mesure : lien L- vers {node}, port {port}{digis}, MESSTIME '
        '{mess} s (autre côté {his} s).',
        'Přijato: {call} na portu {port}. Protiměření: linka L- k {node}, port {port}{digis}, MESSTIME {mess} s '
        '(protistrana {his} s).',
        'Przyjęto: {call} na porcie {port}. Pomiar zwrotny: łącze L- do {node}, port {port}{digis}, MESSTIME '
        '{mess} s (druga strona {his} s).',
        'Aceite: {call} na porta {port}. Contramedição: ligação L- para {node}, porta {port}{digis}, MESSTIME '
        '{mess} s (outro lado {his} s).',
        'Accettato: {call} sulla porta {port}. Contromisura: collegamento L- verso {node}, porta {port}{digis}, '
        'MESSTIME {mess} s (altro lato {his} s).',
        'Принято: {call} на порту {port}. Встречное измерение: линк L- к {node}, порт {port}{digis}, MESSTIME '
        '{mess} с (другая сторона {his} с).',
        'Прийнято: {call} на порту {port}. Зустрічне вимірювання: лінк L- до {node}, порт {port}{digis}, MESSTIME '
        '{mess} с (інша сторона {his} с).',
        'Aceptado: {call} en el puerto {port}. Contramedición: enlace L- a {node}, puerto {port}{digis}, MESSTIME '
        '{mess} s (otro lado {his} s).',
    ),
    'lp_counter_tick': (
        'Gegenmessung eintragen', 'Add counter measurement', 'Tegenmeting toevoegen', 'Ajouter la contre-mesure',
        'Přidat protiměření', 'Dodaj pomiar zwrotny', 'Adicionar contramedição', 'Aggiungi contromisura',
        'Добавить встречное измерение', 'Додати зустрічне вимірювання', 'Añadir contramedición',
    ),
    'lp_counter_do': (
        'Übernehmen', 'Apply', 'Toepassen', 'Appliquer', 'Použít', 'Zastosuj', 'Aplicar', 'Applica', 'Применить',
        'Застосувати', 'Aplicar',
    ),
    'lp_counter_exists': (
        'Ein Link zu {node} auf Port {port} besteht schon (Typ {typ}).',
        'A link to {node} on port {port} exists already (type {typ}).',
        'Een link naar {node} op poort {port} bestaat al (type {typ}).',
        'Un lien vers {node} sur le port {port} existe déjà (type {typ}).',
        'Linka k {node} na portu {port} už existuje (typ {typ}).',
        'Łącze do {node} na porcie {port} już istnieje (typ {typ}).',
        'Já existe uma ligação para {node} na porta {port} (tipo {typ}).',
        'Esiste già un collegamento verso {node} sulla porta {port} (tipo {typ}).',
        'Линк к {node} на порту {port} уже есть (тип {typ}).',
        'Лінк до {node} на порту {port} уже є (тип {typ}).',
        'Ya existe un enlace a {node} en el puerto {port} (tipo {typ}).',
    ),
    'lp_counter_remote': (
        'Nur an der lokalen Oberfläche: Links trägt routing.link_put nur lokal ein.',
        'Only at the local user interface: routing.link_put adds links locally only.',
        'Alleen in de lokale interface: routing.link_put voegt links alleen lokaal toe.',
        "Seulement depuis l'interface locale : routing.link_put n'ajoute des liens qu'en local.",
        'Jen v místním rozhraní: routing.link_put přidává linky jen lokálně.',
        'Tylko w lokalnym interfejsie: routing.link_put dodaje łącza tylko lokalnie.',
        'Só na interface local: routing.link_put só adiciona ligações localmente.',
        "Solo dall'interfaccia locale: routing.link_put aggiunge collegamenti solo in locale.",
        'Только в локальном интерфейсе: routing.link_put добавляет линки только локально.',
        'Лише в локальному інтерфейсі: routing.link_put додає лінки лише локально.',
        'Solo en la interfaz local: routing.link_put añade enlaces solo en local.',
    ),
    'lp_counter_saved': (
        'Gegenmessung zu {node} eingetragen.', 'Counter measurement to {node} added.',
        'Tegenmeting naar {node} toegevoegd.', 'Contre-mesure vers {node} ajoutée.', 'Protiměření k {node} přidáno.',
        'Pomiar zwrotny do {node} dodany.', 'Contramedição para {node} adicionada.',
        'Contromisura verso {node} aggiunta.', 'Встречное измерение к {node} добавлено.',
        'Зустрічне вимірювання до {node} додано.', 'Contramedición a {node} añadida.',
    ),
    'lp_counter_skipped': (
        'Ohne Gegenmessung.', 'No counter measurement.', 'Zonder tegenmeting.', 'Sans contre-mesure.',
        'Bez protiměření.', 'Bez pomiaru zwrotnego.', 'Sem contramedição.', 'Senza contromisura.',
        'Без встречного измерения.', 'Без зустрічного вимірювання.', 'Sin contramedición.',
    ),
    # ---- status line of the window
    'lp_done_accept': (
        '{call}: angenommen.', '{call}: accepted.', '{call}: geaccepteerd.', '{call} : accepté.', '{call}: přijato.',
        '{call}: przyjęto.', '{call}: aceite.', '{call}: accettato.', '{call}: принято.', '{call}: прийнято.',
        '{call}: aceptado.',
    ),
    'lp_done_reject': (
        '{call}: abgelehnt, eine neue Anfrage frühestens nach 24 h.',
        '{call}: rejected, a new request after 24 h at the earliest.',
        '{call}: geweigerd, een nieuw verzoek op zijn vroegst na 24 u.',
        '{call} : refusé, nouvelle demande au plus tôt après 24 h.',
        '{call}: odmítnuto, nová žádost nejdříve za 24 h.',
        '{call}: odrzucono, nowa prośba najwcześniej po 24 h.',
        '{call}: recusado, novo pedido no mínimo após 24 h.',
        '{call}: rifiutato, nuova richiesta non prima di 24 h.',
        '{call}: отклонено, новый запрос не раньше чем через 24 ч.',
        '{call}: відхилено, новий запит не раніше ніж за 24 год.',
        '{call}: rechazado, nueva solicitud como pronto tras 24 h.',
    ),
    'lp_done_block': (
        '{call}: gesperrt.', '{call}: blocked.', '{call}: geblokkeerd.', '{call} : bloqué.', '{call}: zablokováno.',
        '{call}: zablokowano.', '{call}: bloqueado.', '{call}: bloccato.', '{call}: заблокирован.',
        '{call}: заблоковано.', '{call}: bloqueado.',
    ),
    'lp_done_unblock': (
        '{call}: entsperrt.', '{call}: unblocked.', '{call}: gedeblokkeerd.', '{call} : débloqué.',
        '{call}: odblokováno.', '{call}: odblokowano.', '{call}: desbloqueado.', '{call}: sbloccato.',
        '{call}: разблокирован.', '{call}: розблоковано.', '{call}: desbloqueado.',
    ),
    'lp_done_add': (
        '{call}: als Messender eingetragen.', '{call}: added as measurer.', '{call}: als meter toegevoegd.',
        '{call} : ajouté comme mesureur.', '{call}: přidán jako měřič.', '{call}: dodany jako mierzący.',
        '{call}: adicionado como medidor.', '{call}: aggiunto come misuratore.', '{call}: добавлен как измеряющий.',
        '{call}: додано як вимірювача.', '{call}: añadido como medidor.',
    ),
    'lp_done_add_known': (
        '{call}: war schon eingetragen.', '{call}: was known already.', '{call}: stond er al.',
        '{call} : était déjà connu.', '{call}: už byl zapsán.', '{call}: był już wpisany.', '{call}: já existia.',
        '{call}: era già presente.', '{call}: уже был внесён.', '{call}: уже був внесений.', '{call}: ya existía.',
    ),
    'lp_done_del': (
        '{call}: entfernt.', '{call}: removed.', '{call}: verwijderd.', '{call} : retiré.', '{call}: odebrán.',
        '{call}: usunięty.', '{call}: removido.', '{call}: rimosso.', '{call}: удалён.', '{call}: видалено.',
        '{call}: quitado.',
    ),
    'lp_done_status': (
        'Status an bekannte Messende: {state}.', 'Status to known measurers: {state}.',
        'Status naar bekende meters: {state}.', 'Statut aux mesureurs connus : {state}.',
        'Stav známým měřičům: {state}.', 'Stan dla znanych mierzących: {state}.',
        'Estado aos medidores conhecidos: {state}.', 'Stato ai misuratori noti: {state}.',
        'Статус известным измеряющим: {state}.', 'Стан відомим вимірювачам: {state}.',
        'Estado a los medidores conocidos: {state}.',
    ),
    'lp_on': ('an', 'on', 'aan', 'activé', 'zapnuto', 'wł.', 'ligado', 'attivo', 'вкл.', 'увімк.', 'activado'),
    'lp_off': ('aus', 'off', 'uit', 'désactivé', 'vypnuto', 'wył.', 'desligado', 'spento', 'выкл.', 'вимк.',
               'desactivado'),
    'lp_failed': (
        'Nicht ausgeführt: {}', 'Not done: {}', 'Niet uitgevoerd: {}', 'Non effectué : {}', 'Neprovedeno: {}',
        'Nie wykonano: {}', 'Não executado: {}', 'Non eseguito: {}', 'Не выполнено: {}', 'Не виконано: {}',
        'No realizado: {}',
    ),
    'lp_asking': (
        'Keine Antwort vom Kern, frage erneut … ({})', 'No answer from the core, asking again … ({})',
        'Geen antwoord van de kern, opnieuw vragen … ({})', 'Pas de réponse du noyau, nouvelle demande … ({})',
        'Jádro neodpovídá, ptám se znovu … ({})', 'Brak odpowiedzi rdzenia, pytam ponownie … ({})',
        'Sem resposta do núcleo, a perguntar de novo … ({})', 'Nessuna risposta dal core, richiedo … ({})',
        'Ядро не отвечает, спрашиваю снова … ({})', 'Ядро не відповідає, питаю знову … ({})',
        'Sin respuesta del núcleo, preguntando de nuevo … ({})',
    ),
    'lp_pick': (
        'Erst eine Zeile wählen.', 'Choose a row first.', 'Kies eerst een regel.', "Choisir d'abord une ligne.",
        'Nejprve vyberte řádek.', 'Najpierw wybierz wiersz.', 'Escolha primeiro uma linha.',
        'Scegliere prima una riga.', 'Сначала выберите строку.', 'Спершу виберіть рядок.',
        'Elija primero una fila.',
    ),
    'lp_bad_call': (
        'Rufzeichen: CALL oder CALL-n (n 1..15).', 'Callsign: CALL or CALL-n (n 1..15).',
        'Roepnaam: CALL of CALL-n (n 1..15).', 'Indicatif : CALL ou CALL-n (n 1..15).',
        'Značka: CALL nebo CALL-n (n 1..15).', 'Znak: CALL lub CALL-n (n 1..15).',
        'Indicativo: CALL ou CALL-n (n 1..15).', 'Nominativo: CALL o CALL-n (n 1..15).',
        'Позывной: CALL или CALL-n (n 1..15).', 'Позивний: CALL або CALL-n (n 1..15).',
        'Indicativo: CALL o CALL-n (n 1..15).',
    ),
    'lp_bad_port': (
        'Port wählen.', 'Choose a port.', 'Kies een poort.', 'Choisir un port.', 'Vyberte port.', 'Wybierz port.',
        'Escolha uma porta.', 'Scegliere una porta.', 'Выберите порт.', 'Виберіть порт.', 'Elija un puerto.',
    ),
}
