"""
Texts of the NETX automatic mode, stage 2 (bbs_netx.md 3.6.2, R83 A6, DEV-BBS): the third value of the box key
route_auto with its question, the button and the window 'Automatic changes ...'; R83 P120 F5: the box key wp_ask. Full rows, 11 languages: DE, EN,
NL, FR, CS, PL, PT, IT, RU, UK, ES.
"""

_ROWS = (
    # R83 P120 F5 (KOORDINATION>BBS-591): the box key wp_ask in the dialog 'Exchange / reroute ...'
    ('bbs_bk_wp_ask', 'WP-Abfragen bei Partnern senden', 'Send WP queries to partners',
     'WP-vragen naar partners sturen', 'Envoyer des requêtes WP aux partenaires', 'Posílat dotazy WP partnerům',
     'Wysyłać zapytania WP do partnerów', 'Enviar consultas WP aos parceiros', 'Inviare richieste WP ai partner',
     'Отправлять запросы WP партнёрам', 'Надсилати запити WP партнерам', 'Enviar consultas WP a los socios'),
    ('bbs_bk_tip_wp_ask',
     'Erlaubt WP-Abfragen bei Forward-Partnern: den Knopf „Start“ (BBS-Fenster, Koordinierung > WP) und die '
     'automatische Abfrage je Partner. Jede Abfrage ist eine PN an WP@<Partner> über den normalen Forward. Aus: '
     'keine Abfrage geht raus, laufende warten. Ab Werk aus, auch nach einem Update.',
     'Allows WP queries at forward partners: the button "Start" (BBS window, Coordination > WP) and the automatic '
     'query per partner. Each query is a PN to WP@<partner> over the normal forward. Off: no query goes out, '
     'running ones wait. Off by default, also after an update.',
     'Staat WP-vragen bij forward-partners toe: de knop "Start" (BBS-venster, Coördinatie > WP) en de automatische '
     'vraag per partner. Elke vraag is een PN aan WP@<partner> via de normale forward. Uit: er gaat geen vraag '
     'weg, lopende wachten. Standaard uit, ook na een update.',
     'Autorise les requêtes WP chez les partenaires de forward : le bouton « Démarrer » (fenêtre BBS, '
     'Coordination > WP) et la requête automatique par partenaire. Chaque requête est un PN à WP@<partenaire> par '
     'le forward normal. Désactivé : aucune requête ne part, celles en cours attendent. Désactivé par défaut, '
     'aussi après une mise à jour.',
     'Povoluje dotazy WP u forward partnerů: tlačítko „Start“ (okno BBS, Koordinace > WP) a automatický dotaz pro '
     'každého partnera. Každý dotaz je PN na WP@<partner> přes běžný forward. Vypnuto: žádný dotaz neodejde, '
     'běžící čekají. Výchozí vypnuto, i po aktualizaci.',
     'Zezwala na zapytania WP u partnerów forward: przycisk „Start” (okno BBS, Koordynacja > WP) i automatyczne '
     'zapytanie dla każdego partnera. Każde zapytanie to PN do WP@<partner> zwykłym forwardem. Wył.: żadne '
     'zapytanie nie wychodzi, trwające czekają. Domyślnie wył., także po aktualizacji.',
     'Permite consultas WP nos parceiros de forward: o botão «Iniciar» (janela BBS, Coordenação > WP) e a consulta '
     'automática por parceiro. Cada consulta é uma PN para WP@<parceiro> pelo forward normal. Desligado: nenhuma '
     'consulta sai, as em curso esperam. Desligado de origem, também após uma atualização.',
     'Consente richieste WP ai partner di forward: il pulsante «Avvia» (finestra BBS, Coordinamento > WP) e la '
     'richiesta automatica per partner. Ogni richiesta è una PN a WP@<partner> tramite il forward normale. Spento: '
     'nessuna richiesta parte, quelle in corso attendono. Spento di fabbrica, anche dopo un aggiornamento.',
     'Разрешает запросы WP у forward-партнёров: кнопку «Старт» (окно BBS, Координация > WP) и автоматический '
     'запрос для каждого партнёра. Каждый запрос — это PN на WP@<партнёр> обычным forward. Выкл.: ни один запрос '
     'не уходит, текущие ждут. По умолчанию выкл., и после обновления тоже.',
     'Дозволяє запити WP у forward-партнерів: кнопку «Старт» (вікно BBS, Координація > WP) і автоматичний запит '
     'для кожного партнера. Кожен запит — це PN на WP@<партнер> звичайним forward. Вимк.: жоден запит не йде, '
     'поточні чекають. Типово вимк., і після оновлення теж.',
     'Permite consultas WP a los socios de forward: el botón «Iniciar» (ventana BBS, Coordinación > WP) y la '
     'consulta automática por socio. Cada consulta es una PN a WP@<socio> por el forward normal. Apagado: no sale '
     'ninguna consulta, las en curso esperan. Apagado de fábrica, también tras una actualización.'),
    ('bbs_bk_route_auto_2', 'anwenden (Grenzen)', 'apply (limits)', 'toepassen (grenzen)', 'appliquer (limites)',
     'použít (limity)', 'stosować (limity)', 'aplicar (limites)', 'applicare (limiti)', 'применять (лимиты)',
     'застосовувати (ліміти)', 'aplicar (límites)'),
    ('bbs_bk_tip_route_auto',
     'Vorschlagen: das Routen-Audit zeigt kürzere gemeldete Wege (B11) und tote Wege (B12) aus dem, was NETX-Partner '
     'melden, und eine Sysop-PN fasst sie einmal die Woche zusammen. Geändert wird nichts. Anwenden (Grenzen): '
     'dazu trägt die Box B11 selbst ein (das Ziel in die BBS-Regel des Partners, nur neu, nie eine Regel des '
     'Sysops), höchstens 1 am Tag, 3 in 7 Tagen, 3 je Partner, 10 insgesamt; jede Änderung kommt als Sysop-PN und '
     'steht im Audit, die Box nimmt sie selbst zurück, wenn es schlechter wird. Ab Werk aus.',
     'Suggest: the route audit shows shorter reported ways (B11) and dead ways (B12) from what NETX partners report, '
     'and a sysop PN sums them up once a week. Nothing is changed. Apply (limits): the box also enters B11 itself '
     '(the target into the partner\'s BBS rule, only new, never a rule of the sysop), at most 1 a day, 3 in 7 days, '
     '3 per partner, 10 in all; each change comes as a sysop PN and is in the audit, the box takes it back itself '
     'when it gets worse. Off by default.',
     'Voorstellen: de route-audit toont kortere gemelde routes (B11) en dode routes (B12) uit wat NETX-partners '
     'melden, en een sysop-PN vat ze eens per week samen. Er wordt niets gewijzigd. Toepassen (grenzen): de box '
     'voert B11 ook zelf in (het doel in de BBS-regel van de partner, alleen nieuw, nooit een regel van de sysop), '
     'hoogstens 1 per dag, 3 in 7 dagen, 3 per partner, 10 in totaal; elke wijziging komt als sysop-PN en staat in '
     'de audit, de box draait ze zelf terug als het slechter wordt. Standaard uit.',
     'Suggérer : l’audit des routes montre les chemins signalés plus courts (B11) et les chemins morts (B12) d’après '
     'ce que signalent les partenaires NETX, et une PN sysop les résume une fois par semaine. Rien n’est modifié. '
     'Appliquer (limites) : la box inscrit aussi B11 elle-même (la cible dans la règle BBS du partenaire, seulement '
     'nouvelle, jamais une règle du sysop), au plus 1 par jour, 3 en 7 jours, 3 par partenaire, 10 en tout ; chaque '
     'changement arrive en PN sysop et figure dans l’audit, la box l’annule elle-même si cela empire. Arrêt par '
     'défaut.',
     'Navrhovat: audit tras ukazuje kratší hlášené cesty (B11) a mrtvé cesty (B12) podle hlášení partnerů NETX a PN '
     'sysopovi je jednou týdně shrne. Nic se nemění. Použít (limity): box navíc zapíše B11 sám (cíl do pravidla BBS '
     'partnera, jen nové, nikdy pravidlo sysopa), nejvýš 1 denně, 3 za 7 dní, 3 na partnera, 10 celkem; každá změna '
     'přijde jako PN sysopovi a je v auditu, box ji sám vrátí, když se to zhorší. Výchozí vypnuto.',
     'Proponować: audyt tras pokazuje krótsze zgłoszone drogi (B11) i martwe drogi (B12) z tego, co zgłaszają '
     'partnerzy NETX, a PN do sysopa podsumowuje je raz w tygodniu. Nic nie jest zmieniane. Stosować (limity): box '
     'wpisuje też B11 sam (cel do reguły BBS partnera, tylko nowy, nigdy reguła sysopa), najwyżej 1 dziennie, 3 w 7 '
     'dni, 3 na partnera, 10 razem; każda zmiana przychodzi jako PN do sysopa i jest w audycie, box sam ją cofa, '
     'gdy jest gorzej. Domyślnie wył.',
     'Sugerir: a auditoria de rotas mostra caminhos reportados mais curtos (B11) e caminhos mortos (B12) a partir '
     'do que os parceiros NETX reportam, e uma PN ao sysop resume-os uma vez por semana. Nada é alterado. Aplicar '
     '(limites): a box também regista B11 ela própria (o destino na regra BBS do parceiro, só novo, nunca uma regra '
     'do sysop), no máximo 1 por dia, 3 em 7 dias, 3 por parceiro, 10 no total; cada alteração chega como PN ao '
     'sysop e fica na auditoria, a box desfá-la sozinha se piorar. Desligado por omissão.',
     'Suggerire: l’audit delle rotte mostra percorsi segnalati più corti (B11) e percorsi morti (B12) da quanto '
     'segnalano i partner NETX, e una PN al sysop li riassume una volta a settimana. Nulla viene cambiato. Applicare '
     '(limiti): la box inserisce anche B11 da sé (la destinazione nella regola BBS del partner, solo nuova, mai una '
     'regola del sysop), al massimo 1 al giorno, 3 in 7 giorni, 3 per partner, 10 in tutto; ogni modifica arriva '
     'come PN al sysop ed è nell’audit, la box la annulla da sé se peggiora. Spento di fabbrica.',
     'Предлагать: аудит маршрутов показывает более короткие сообщённые пути (B11) и мёртвые пути (B12) по '
     'сообщениям партнёров NETX, а PN сисопу раз в неделю их сводит. Ничего не меняется. Применять (лимиты): box '
     'ещё и сам вносит B11 (цель в BBS-правило партнёра, только новое, никогда правило сисопа), не больше 1 в день, '
     '3 за 7 дней, 3 на партнёра, 10 всего; каждое изменение приходит PN сисопу и есть в аудите, box сам его '
     'отменяет, если стало хуже. По умолчанию выкл.',
     'Пропонувати: аудит маршрутів показує коротші повідомлені шляхи (B11) і мертві шляхи (B12) з повідомлень '
     'партнерів NETX, а PN сисопу раз на тиждень їх підсумовує. Нічого не змінюється. Застосовувати (ліміти): box '
     'ще й сам вносить B11 (ціль у BBS-правило партнера, лише нове, ніколи правило сисопа), не більше 1 на день, 3 '
     'за 7 днів, 3 на партнера, 10 загалом; кожна зміна приходить PN сисопу і є в аудиті, box сам її скасовує, '
     'якщо стало гірше. Типово вимк.',
     'Sugerir: la auditoría de rutas muestra caminos informados más cortos (B11) y caminos muertos (B12) a partir '
     'de lo que informan los socios NETX, y una PN al sysop los resume una vez por semana. No se cambia nada. '
     'Aplicar (límites): la box además inscribe B11 ella misma (el destino en la regla BBS del socio, solo nuevo, '
     'nunca una regla del sysop), como mucho 1 al día, 3 en 7 días, 3 por socio, 10 en total; cada cambio llega '
     'como PN al sysop y está en la auditoría, la box lo deshace sola si empeora. Apagado por defecto.'),
    ('bbs_bk_route_auto_warn',
     'Stufe 2 ändert Routen selbst: ein NETX-Partner mit gültiger Signatur kann so Mail an ein Ziel über sich '
     'ziehen, das noch keine Regel hat. Die Grenzen, die Sysop-PN und der Selbsttest begrenzen das. Einschalten?',
     'Stage 2 changes routes by itself: a NETX partner with a valid signature can draw mail to a target that has '
     'no rule yet over itself. The limits, the sysop PN and the self-check bound it. Switch it on?',
     'Stap 2 wijzigt routes zelf: een NETX-partner met een geldige handtekening kan zo post naar een doel zonder '
     'regel via zichzelf trekken. De grenzen, de sysop-PN en de zelftest beperken dat. Inschakelen?',
     'L’étape 2 modifie les routes elle-même : un partenaire NETX à signature valide peut ainsi attirer vers lui le '
     'courrier d’une cible encore sans règle. Les limites, la PN sysop et l’autocontrôle le bornent. Activer ?',
     'Stupeň 2 mění trasy sám: partner NETX s platným podpisem tak může přes sebe stáhnout poštu pro cíl, který '
     'ještě nemá pravidlo. Omezují to limity, PN sysopovi a samokontrola. Zapnout?',
     'Etap 2 sam zmienia trasy: partner NETX z ważnym podpisem może tak ściągnąć przez siebie pocztę do celu bez '
     'reguły. Ograniczają to limity, PN do sysopa i autotest. Włączyć?',
     'O nível 2 altera rotas sozinho: um parceiro NETX com assinatura válida pode assim atrair para si o correio '
     'de um destino ainda sem regra. Os limites, a PN ao sysop e o autoteste limitam isso. Ligar?',
     'Il livello 2 cambia le rotte da sé: un partner NETX con firma valida può così attirare su di sé la posta per '
     'una destinazione ancora senza regola. I limiti, la PN al sysop e l’autoverifica lo limitano. Attivare?',
     'Ступень 2 сама меняет маршруты: партнёр NETX с верной подписью может так стянуть через себя почту для цели '
     'без правила. Это ограничивают лимиты, PN сисопу и самопроверка. Включить?',
     'Ступінь 2 сам змінює маршрути: партнер NETX з дійсним підписом може так стягнути через себе пошту для цілі '
     'без правила. Це обмежують ліміти, PN сисопу і самоперевірка. Увімкнути?',
     'La etapa 2 cambia rutas sola: un socio NETX con firma válida puede así atraer hacia sí el correo de un '
     'destino aún sin regla. Los límites, la PN al sysop y la autoprueba lo acotan. ¿Activar?'),
    ('bbs_bk_auto_btn', 'Automatische Änderungen …', 'Automatic changes …', 'Automatische wijzigingen …',
     'Changements automatiques …', 'Automatické změny …', 'Zmiany automatyczne …', 'Alterações automáticas …',
     'Modifiche automatiche …', 'Автоизменения …', 'Автозміни …', 'Cambios automáticos …'),
    ('bbs_bk_tip_auto_btn',
     'Die Routen, die Stufe 2 selbst eingetragen hat, mit ihrem Stand; eine aktive lässt sich zurücknehmen.',
     'The routes stage 2 entered by itself, with their state; an active one can be undone.',
     'De routes die stap 2 zelf invoerde, met hun stand; een actieve kan worden teruggedraaid.',
     'Les routes que l’étape 2 a inscrites elle-même, avec leur état ; une active peut être annulée.',
     'Trasy, které stupeň 2 zapsal sám, s jejich stavem; aktivní lze vrátit.',
     'Trasy wpisane przez etap 2 samodzielnie, z ich stanem; aktywną można cofnąć.',
     'As rotas que o nível 2 registou sozinho, com o seu estado; uma ativa pode ser desfeita.',
     'Le rotte che il livello 2 ha inserito da sé, con il loro stato; una attiva si può annullare.',
     'Маршруты, внесённые ступенью 2 самой, с их состоянием; активный можно отменить.',
     'Маршрути, внесені ступенем 2 самим, з їхнім станом; активний можна скасувати.',
     'Las rutas que la etapa 2 inscribió sola, con su estado; una activa se puede deshacer.'),
    ('bbs_ac_title', 'Automatische Änderungen', 'Automatic changes', 'Automatische wijzigingen',
     'Changements automatiques', 'Automatické změny', 'Zmiany automatyczne', 'Alterações automáticas',
     'Modifiche automatiche', 'Автоматические изменения', 'Автоматичні зміни', 'Cambios automáticos'),
    ('bbs_ac_c_time', 'Zeit', 'Time', 'Tijd', 'Heure', 'Čas', 'Czas', 'Hora', 'Ora', 'Время', 'Час', 'Hora'),
    ('bbs_ac_c_target', 'Ziel', 'Target', 'Doel', 'Cible', 'Cíl', 'Cel', 'Destino', 'Destinazione', 'Цель', 'Ціль',
     'Destino'),
    ('bbs_ac_c_partner', 'Partner', 'Partner', 'Partner', 'Partenaire', 'Partner', 'Partner', 'Parceiro', 'Partner',
     'Партнёр', 'Партнер', 'Socio'),
    ('bbs_ac_c_state', 'Stand', 'State', 'Stand', 'État', 'Stav', 'Stan', 'Estado', 'Stato', 'Состояние', 'Стан',
     'Estado'),
    ('bbs_ac_st_active', 'aktiv (Selbsttest)', 'active (self-check)', 'actief (zelftest)', 'active (autocontrôle)',
     'aktivní (samokontrola)', 'aktywna (autotest)', 'ativa (autoteste)', 'attiva (autoverifica)',
     'активно (самопроверка)', 'активна (самоперевірка)', 'activa (autoprueba)'),
    ('bbs_ac_st_kept', 'behalten', 'kept', 'behouden', 'gardée', 'ponechána', 'zachowana', 'mantida', 'mantenuta',
     'оставлено', 'залишена', 'mantenida'),
    ('bbs_ac_st_undone', 'zurückgenommen', 'undone', 'teruggedraaid', 'annulée', 'vrácena', 'cofnięta', 'desfeita',
     'annullata', 'отменено', 'скасована', 'deshecha'),
    ('bbs_ac_st_by_hand', 'von Hand geändert', 'changed by hand', 'met de hand gewijzigd', 'modifiée à la main',
     'změněna ručně', 'zmieniona ręcznie', 'alterada à mão', 'modificata a mano', 'изменено вручную',
     'змінена вручну', 'cambiada a mano'),
    ('bbs_ac_why_stuck', 'Mail hing', 'mail stuck', 'post bleef hangen', 'courrier bloqué', 'pošta visela',
     'poczta utknęła', 'correio parado', 'posta ferma', 'почта застряла', 'пошта застрягла', 'correo atascado'),
    ('bbs_ac_why_worse', 'schlechter', 'worse', 'slechter', 'pire', 'horší', 'gorzej', 'pior', 'peggio', 'хуже',
     'гірше', 'peor'),
    ('bbs_ac_why_switch_off', 'ausgeschaltet', 'switched off', 'uitgeschakeld', 'désactivé', 'vypnuto', 'wyłączono',
     'desligado', 'spento', 'выключено', 'вимкнено', 'apagado'),
    ('bbs_ac_undo', 'Zurücknehmen', 'Undo', 'Terugdraaien', 'Annuler', 'Vrátit', 'Cofnij', 'Desfazer', 'Annulla',
     'Отменить', 'Скасувати', 'Deshacer'),
    ('bbs_ac_tip_undo',
     'Nimmt das Ziel wieder aus der BBS-Regel des Partners (nur wenn die Regel noch so ist), das Ziel ruht 30 Tage. '
     'Mail schon in der Queue bleibt dort.',
     'Takes the target out of the partner\'s BBS rule again (only if the rule is still so); the target pauses 30 '
     'days. Mail already in the queue stays there.',
     'Haalt het doel weer uit de BBS-regel van de partner (alleen als de regel nog zo is); het doel rust 30 dagen. '
     'Post al in de wachtrij blijft daar.',
     'Retire la cible de la règle BBS du partenaire (seulement si la règle est encore ainsi) ; la cible est en pause '
     '30 jours. Le courrier déjà en file y reste.',
     'Vyjme cíl znovu z pravidla BBS partnera (jen pokud je pravidlo stále takové); cíl 30 dní odpočívá. Pošta už '
     've frontě tam zůstane.',
     'Usuwa cel z reguły BBS partnera (tylko gdy reguła jest nadal taka); cel czeka 30 dni. Poczta już w kolejce '
     'zostaje.',
     'Retira o destino da regra BBS do parceiro (só se a regra ainda estiver assim); o destino pausa 30 dias. O '
     'correio já na fila fica lá.',
     'Toglie la destinazione dalla regola BBS del partner (solo se la regola è ancora così); la destinazione resta '
     'in pausa 30 giorni. La posta già in coda resta lì.',
     'Убирает цель из BBS-правила партнёра (только если правило ещё такое); цель отдыхает 30 дней. Почта уже в '
     'очереди остаётся там.',
     'Прибирає ціль з BBS-правила партнера (лише якщо правило ще таке); ціль відпочиває 30 днів. Пошта вже в черзі '
     'лишається там.',
     'Quita el destino de la regla BBS del socio (solo si la regla sigue así); el destino descansa 30 días. El '
     'correo ya en la cola se queda allí.'),
    ('bbs_ac_undo_ask', 'Route {target} über {partner} zurücknehmen?', 'Undo the route {target} over {partner}?',
     'Route {target} via {partner} terugdraaien?', 'Annuler la route {target} par {partner} ?',
     'Vrátit trasu {target} přes {partner}?', 'Cofnąć trasę {target} przez {partner}?',
     'Desfazer a rota {target} por {partner}?', 'Annullare la rotta {target} via {partner}?',
     'Отменить маршрут {target} через {partner}?', 'Скасувати маршрут {target} через {partner}?',
     '¿Deshacer la ruta {target} por {partner}?'),
    ('bbs_ac_none', 'Noch keine automatische Änderung.', 'No automatic change yet.', 'Nog geen automatische wijziging.',
     'Pas encore de changement automatique.', 'Zatím žádná automatická změna.', 'Brak jeszcze zmian automatycznych.',
     'Ainda nenhuma alteração automática.', 'Ancora nessuna modifica automatica.', 'Пока нет автоизменений.',
     'Ще немає автозмін.', 'Aún ningún cambio automático.'),
    ('bbs_ac_no_answer', 'Keine Antwort der BBS.', 'No answer from the BBS.', 'Geen antwoord van de BBS.',
     'Pas de réponse de la BBS.', 'Žádná odpověď BBS.', 'Brak odpowiedzi BBS.', 'Sem resposta da BBS.',
     'Nessuna risposta dalla BBS.', 'Нет ответа BBS.', 'Немає відповіді BBS.', 'Sin respuesta de la BBS.'),
    ('bbs_ac_undone', 'Zurückgenommen.', 'Undone.', 'Teruggedraaid.', 'Annulée.', 'Vráceno.', 'Cofnięto.',
     'Desfeita.', 'Annullata.', 'Отменено.', 'Скасовано.', 'Deshecho.'),
    ('bbs_ac_err_unknown', 'Diese Änderung gibt es nicht mehr.', 'This change no longer exists.',
     'Deze wijziging bestaat niet meer.', 'Ce changement n’existe plus.', 'Tato změna už neexistuje.',
     'Tej zmiany już nie ma.', 'Esta alteração já não existe.', 'Questa modifica non esiste più.',
     'Этого изменения больше нет.', 'Цієї зміни більше немає.', 'Este cambio ya no existe.'),
    ('bbs_ac_err_not_open', 'Schon erledigt.', 'Already done.', 'Al afgehandeld.', 'Déjà fait.', 'Už vyřízeno.',
     'Już zrobione.', 'Já feito.', 'Già fatto.', 'Уже сделано.', 'Вже зроблено.', 'Ya hecho.'),
    ('bbs_ac_err_by_hand', 'Die Regel wurde von Hand geändert, nichts geschrieben.',
     'The rule was changed by hand, nothing written.', 'De regel is met de hand gewijzigd, niets geschreven.',
     'La règle a été modifiée à la main, rien écrit.', 'Pravidlo bylo změněno ručně, nic nezapsáno.',
     'Reguła zmieniona ręcznie, nic nie zapisano.', 'A regra foi alterada à mão, nada escrito.',
     'La regola è stata cambiata a mano, nulla scritto.', 'Правило изменено вручную, ничего не записано.',
     'Правило змінено вручну, нічого не записано.', 'La regla se cambió a mano, nada escrito.'),
    ('bbs_ac_err_failed', 'Nicht gespeichert, siehe BBS-Log.', 'Not saved, see the BBS log.',
     'Niet opgeslagen, zie het BBS-log.', 'Non enregistré, voir le journal BBS.', 'Neuloženo, viz log BBS.',
     'Nie zapisano, zob. log BBS.', 'Não guardado, ver o log BBS.', 'Non salvato, vedi il log BBS.',
     'Не сохранено, см. журнал BBS.', 'Не збережено, див. журнал BBS.', 'No guardado, ver el log BBS.'),
)

STR_TABLE_NETX_AUTO = {row[0]: tuple(row[1:]) for row in _ROWS}
