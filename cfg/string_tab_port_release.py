"""
R83 GCV-4 (KOORDINATION): the remote GUI's menu entry 'Release ports (start block) ...' and its warning dialog
(gui/remote_connect/port_release.py). Complete rows: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP.
"""

_FULL_PORT_RELEASE = {
    'port_release_menu': (
        'Ports freigeben (Startsperre) …', 'Release ports (start block) …', 'Poorten vrijgeven (startblokkade) …',
        'Libérer les ports (blocage au démarrage) …', 'Uvolnit porty (blokace startu) …',
        'Zwolnij porty (blokada startu) …', 'Liberar portas (bloqueio no arranque) …',
        'Sblocca porte (blocco all’avvio) …', 'Открыть порты (блокировка запуска) …',
        'Відкрити порти (блокування запуску) …', 'Liberar puertos (bloqueo de inicio) …'),
    'port_release_off_role': (
        'Ports freigeben (Startsperre) – nur admin', 'Release ports (start block) – admin only',
        'Poorten vrijgeven (startblokkade) – alleen admin', 'Libérer les ports (blocage) – admin seulement',
        'Uvolnit porty (blokace startu) – jen admin', 'Zwolnij porty (blokada startu) – tylko admin',
        'Liberar portas (bloqueio) – só admin', 'Sblocca porte (blocco) – solo admin',
        'Открыть порты (блокировка) – только admin', 'Відкрити порти (блокування) – лише admin',
        'Liberar puertos (bloqueo) – solo admin'),
    'port_release_off_system': (
        'Ports freigeben (Startsperre) – Station erlaubt kein Fern-System',
        'Release ports (start block) – station allows no remote system',
        'Poorten vrijgeven (startblokkade) – station staat geen systeem op afstand toe',
        'Libérer les ports (blocage) – la station refuse le système distant',
        'Uvolnit porty (blokace) – stanice nepovoluje vzdálený systém',
        'Zwolnij porty (blokada) – stacja nie zezwala na system zdalny',
        'Liberar portas (bloqueio) – a estação não permite sistema remoto',
        'Sblocca porte (blocco) – la stazione non consente il sistema remoto',
        'Открыть порты (блокировка) – станция не разрешает удалённую систему',
        'Відкрити порти (блокування) – станція не дозволяє віддалену систему',
        'Liberar puertos (bloqueo) – la estación no permite sistema remoto'),
    'port_release_title': (
        'Ports freigeben (Startsperre)', 'Release ports (start block)', 'Poorten vrijgeven (startblokkade)',
        'Libérer les ports (blocage au démarrage)', 'Uvolnit porty (blokace startu)', 'Zwolnij porty (blokada startu)',
        'Liberar portas (bloqueio no arranque)', 'Sblocca porte (blocco all’avvio)',
        'Открыть порты (блокировка запуска)', 'Відкрити порти (блокування запуску)',
        'Liberar puertos (bloqueo de inicio)'),
    'port_release_warn': (
        'Achtung: Danach nimmt die Station Verbindungen an.',
        'Caution: afterwards the station accepts connections.',
        'Let op: daarna neemt het station verbindingen aan.',
        'Attention : ensuite la station accepte les connexions.',
        'Pozor: poté stanice přijímá spojení.',
        'Uwaga: potem stacja przyjmuje połączenia.',
        'Atenção: depois a estação aceita ligações.',
        'Attenzione: dopo la stazione accetta connessioni.',
        'Внимание: после этого станция принимает соединения.',
        'Увага: після цього станція приймає з’єднання.',
        'Atención: después la estación acepta conexiones.'),
    'port_release_text': (
        'Die Station wurde mit --start-blocked gestartet und hält ihre Ports geschlossen. „Freigeben“ setzt auf '
        'allen Ports den gespeicherten Eingangsmodus der Sicherheitszentrale – Gegenstationen können sich dann '
        'verbinden. Die Station schreibt das ins Audit und meldet es. Ohne Startsperre wird nur der gespeicherte '
        'Modus neu gesetzt.',
        'The station was started with --start-blocked and holds its ports closed. "Release" puts the saved incoming '
        'mode of the security center on every port – other stations can then connect. The station writes this to '
        'its audit and reports it. Without the start block only the saved mode is put on again.',
        'Het station is gestart met --start-blocked en houdt zijn poorten gesloten. "Vrijgeven" zet op alle poorten '
        'de opgeslagen inkomende modus van het beveiligingscentrum – andere stations kunnen dan verbinden. Het '
        'station schrijft dit in de audit en meldt het. Zonder startblokkade wordt alleen de opgeslagen modus '
        'opnieuw gezet.',
        'La station a été démarrée avec --start-blocked et garde ses ports fermés. « Libérer » applique sur tous '
        'les ports le mode entrant enregistré du centre de sécurité – d’autres stations peuvent alors se '
        'connecter. La station l’inscrit dans l’audit et le signale. Sans blocage, seul le mode enregistré est '
        'réappliqué.',
        'Stanice byla spuštěna s --start-blocked a drží porty zavřené. „Uvolnit“ nastaví na všech portech uložený '
        'režim příchozích spojení bezpečnostního centra – ostatní stanice se pak mohou připojit. Stanice to zapíše '
        'do auditu a ohlásí. Bez blokace startu se jen znovu nastaví uložený režim.',
        'Stację uruchomiono z --start-blocked i trzyma porty zamknięte. „Zwolnij” ustawia na wszystkich portach '
        'zapisany tryb przychodzący centrum bezpieczeństwa – inne stacje mogą się wtedy łączyć. Stacja zapisuje to '
        'w audycie i zgłasza. Bez blokady startu tylko ponownie ustawia się zapisany tryb.',
        'A estação foi iniciada com --start-blocked e mantém as portas fechadas. "Liberar" aplica em todas as portas '
        'o modo de entrada guardado do centro de segurança – outras estações podem então ligar-se. A estação '
        'regista isto na auditoria e comunica-o. Sem bloqueio só o modo guardado é aplicado de novo.',
        'La stazione è stata avviata con --start-blocked e tiene chiuse le porte. "Sblocca" imposta su tutte le '
        'porte la modalità in ingresso salvata del centro sicurezza – altre stazioni possono allora connettersi. '
        'La stazione lo scrive nell’audit e lo segnala. Senza blocco viene solo reimpostata la modalità salvata.',
        'Станция запущена с --start-blocked и держит порты закрытыми. «Открыть» ставит на всех портах сохранённый '
        'режим входящих центра безопасности – другие станции смогут подключаться. Станция пишет это в аудит и '
        'сообщает. Без блокировки запуска лишь снова ставится сохранённый режим.',
        'Станцію запущено з --start-blocked, і вона тримає порти закритими. «Відкрити» ставить на всіх портах '
        'збережений режим вхідних центру безпеки – інші станції зможуть під’єднуватися. Станція записує це в аудит '
        'і повідомляє. Без блокування запуску лише знову ставиться збережений режим.',
        'La estación se inició con --start-blocked y mantiene cerrados sus puertos. «Liberar» aplica en todos los '
        'puertos el modo entrante guardado del centro de seguridad – otras estaciones podrán conectarse. La '
        'estación lo anota en la auditoría y lo notifica. Sin bloqueo de inicio solo se aplica de nuevo el modo '
        'guardado.'),
    'port_release_ok': (
        'Freigeben', 'Release', 'Vrijgeven', 'Libérer', 'Uvolnit', 'Zwolnij', 'Liberar', 'Sblocca', 'Открыть',
        'Відкрити', 'Liberar'),
    'port_release_sent': (
        'Ports freigeben: an die Station gesendet …', 'Release ports: sent to the station …',
        'Poorten vrijgeven: naar het station verzonden …', 'Libérer les ports : envoyé à la station …',
        'Uvolnit porty: odesláno stanici …', 'Zwolnij porty: wysłano do stacji …',
        'Liberar portas: enviado à estação …', 'Sblocca porte: inviato alla stazione …',
        'Открыть порты: отправлено станции …', 'Відкрити порти: надіслано станції …',
        'Liberar puertos: enviado a la estación …'),
    'port_release_done': (
        'Ports der Station freigegeben – der gespeicherte Eingangsmodus gilt.',
        'Station ports released – the saved incoming mode applies.',
        'Poorten van het station vrijgegeven – de opgeslagen inkomende modus geldt.',
        'Ports de la station libérés – le mode entrant enregistré s’applique.',
        'Porty stanice uvolněny – platí uložený režim příchozích.',
        'Porty stacji zwolnione – obowiązuje zapisany tryb przychodzący.',
        'Portas da estação liberadas – vale o modo de entrada guardado.',
        'Porte della stazione sbloccate – vale la modalità in ingresso salvata.',
        'Порты станции открыты – действует сохранённый режим входящих.',
        'Порти станції відкрито – діє збережений режим вхідних.',
        'Puertos de la estación liberados – rige el modo entrante guardado.'),
    'port_release_failed': (
        'Ports nicht freigegeben: {}', 'Ports not released: {}', 'Poorten niet vrijgegeven: {}',
        'Ports non libérés : {}', 'Porty neuvolněny: {}', 'Porty nie zwolnione: {}', 'Portas não liberadas: {}',
        'Porte non sbloccate: {}', 'Порты не открыты: {}', 'Порти не відкрито: {}', 'Puertos no liberados: {}'),
}

STR_TABLE_PORT_RELEASE = dict(_FULL_PORT_RELEASE)
