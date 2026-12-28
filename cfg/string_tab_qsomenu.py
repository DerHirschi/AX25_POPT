"""
Texts of the QSO window's right-click menu: online compression of the connection (PRIO 92a, facade conn.comp_state /
conn.comp_set) and the User-DB sync entry (PRIO 92b; R65: opens the sync window of the channel's call). DEV-GUI-2, R64. R65: the hint for a call not proven yet (call_unproven). Complete rows: DE, EN, NL,
FR, CZ, PL, PT, IT, RU, UA, ESP. Placeholder {} keeps its place in every language.
"""

STR_TABLE_QSOMENU = {
    'qcomp_on': (
        'Komprimierung aktivieren', 'Enable compression', 'Compressie inschakelen', 'Activer la compression',
        'Zapnout kompresi', 'Włącz kompresję', 'Ativar compressão', 'Attiva compressione', 'Включить сжатие',
        'Увімкнути стиснення', 'Activar compresión'),
    'qcomp_off': (
        'Komprimierung aus', 'Compression off', 'Compressie uit', 'Compression désactivée', 'Vypnout kompresi',
        'Wyłącz kompresję', 'Desligar compressão', 'Disattiva compressione', 'Выключить сжатие',
        'Вимкнути стиснення', 'Desactivar compresión'),
    'qcomp_busy': (
        'Komprimierung wird ausgehandelt …', 'Compression being negotiated …', 'Compressie wordt onderhandeld …',
        'Compression en négociation …', 'Komprese se vyjednává …', 'Negocjacja kompresji …',
        'Compressão em negociação …', 'Compressione in negoziazione …', 'Согласование сжатия …',
        'Узгодження стиснення …', 'Compresión en negociación …'),
    'qcomp_no_peer': (
        'Komprimierung aktivieren (Gegenstation bietet kein COMP an)',
        'Enable compression (the peer does not offer COMP)',
        'Compressie inschakelen (tegenstation biedt geen COMP aan)',
        'Activer la compression (la station distante ne propose pas COMP)',
        'Zapnout kompresi (protistanice nenabízí COMP)',
        'Włącz kompresję (stacja przeciwna nie oferuje COMP)',
        'Ativar compressão (a estação remota não oferece COMP)',
        'Attiva compressione (la stazione remota non offre COMP)',
        'Включить сжатие (корреспондент не предлагает COMP)',
        'Увімкнути стиснення (кореспондент не пропонує COMP)',
        'Activar compresión (la estación remota no ofrece COMP)'),
    'qcomp_no_conn': (
        'Komprimierung (keine Verbindung)', 'Compression (no connection)', 'Compressie (geen verbinding)',
        'Compression (pas de connexion)', 'Komprese (žádné spojení)', 'Kompresja (brak połączenia)',
        'Compressão (sem ligação)', 'Compressione (nessuna connessione)', 'Сжатие (нет соединения)',
        "Стиснення (немає з'єднання)", 'Compresión (sin conexión)'),
    'qcomp_refused': (
        'Komprimierung abgelehnt: {}', 'Compression refused: {}', 'Compressie geweigerd: {}',
        'Compression refusée : {}', 'Komprese odmítnuta: {}', 'Kompresja odrzucona: {}',
        'Compressão recusada: {}', 'Compressione rifiutata: {}', 'Сжатие отклонено: {}',
        'Стиснення відхилено: {}', 'Compresión rechazada: {}'),
    # R65 (DEV-UserDB): Tools menu, the UserDB sync window on its partner list (admin only)
    'mb_uds_partners': (
        'User-DB-Sync: Partner …', 'User DB sync: partners …', 'User-DB-sync: partners …',
        'Synchro base utilisateurs : partenaires …', 'Synchronizace DB: partneři …', 'Synchronizacja bazy: partnerzy …',
        'Sincronização da BD: parceiros …', 'Sincronizzazione DB: partner …', 'Синхронизация базы: партнёры …',
        'Синхронізація бази: партнери …', 'Sincronización BD: socios …'),
    'qmenu_uds_sync': (
        'User-DB synchronisieren', 'Sync User DB', 'User-DB synchroniseren', 'Synchroniser la base utilisateurs',
        'Synchronizovat User-DB', 'Synchronizuj User-DB', 'Sincronizar User-DB', 'Sincronizza User-DB',
        'Синхронизировать User-DB', 'Синхронізувати User-DB', 'Sincronizar User-DB'),
    'call_unproven_tip': (
        'Rufzeichen, Name und Typ stammen aus der Node-Antwort und sind unbestätigt',
        'Call, name and type come from the node answer and are not confirmed',
        'Roepnaam, naam en type komen uit het antwoord van de node en zijn onbevestigd',
        'Indicatif, nom et type proviennent de la réponse du nœud et ne sont pas confirmés',
        'Značka, jméno a typ pocházejí z odpovědi uzlu a nejsou potvrzené',
        'Znak, imię i typ pochodzą z odpowiedzi węzła i są niepotwierdzone',
        'Indicativo, nome e tipo vêm da resposta do nó e não estão confirmados',
        'Nominativo, nome e tipo provengono dalla risposta del nodo e non sono confermati',
        'Позывной, имя и тип взяты из ответа узла и не подтверждены',
        'Позивний, ім’я і тип узято з відповіді вузла, вони не підтверджені',
        'Indicativo, nombre y tipo vienen de la respuesta del nodo y no están confirmados'),
    # PRIO 113 (R75): the converse mark 'C' of a channel button (gui/guiMain/frames/guiMain_ChBtnFrame.py)
    'conv_mark_tip_detected': (
        'Converse: Die Gegenstelle hat dich in ihren Converse geschaltet (erkannt am Text)',
        'Converse: the remote station has put you into its converse (recognised from the text)',
        'Converse: het tegenstation heeft je in zijn converse gezet (herkend aan de tekst)',
        'Converse : la station distante vous a mis dans son converse (reconnu au texte)',
        'Converse: protistanice vás přepnula do svého converse (poznáno podle textu)',
        'Converse: stacja zdalna przełączyła cię do swojego converse (rozpoznano po tekście)',
        'Converse: a estação remota colocou-te no seu converse (reconhecido pelo texto)',
        'Converse: la stazione remota ti ha messo nel suo converse (riconosciuto dal testo)',
        'Converse: удалённая станция перевела тебя в свой converse (распознано по тексту)',
        'Converse: віддалена станція перевела тебе у свій converse (розпізнано за текстом)',
        'Converse: la estación remota te ha puesto en su converse (reconocido por el texto)'),
    # GUI-249: what saving the port settings did, per port
    'pset_eff_title': (
        'Port-Einstellungen gespeichert',
        'Port settings saved',
        'Poortinstellingen opgeslagen',
        'Réglages du port enregistrés',
        'Nastavení portu uloženo',
        'Ustawienia portu zapisane',
        'Definições da porta guardadas',
        'Impostazioni della porta salvate',
        'Настройки порта сохранены',
        'Налаштування порту збережено',
        'Ajustes del puerto guardados'),
    'pset_eff_live': (
        'Port {}: übernommen',
        'Port {}: taken over',
        'Poort {}: overgenomen',
        'Port {} : appliqué',
        'Port {}: převzato',
        'Port {}: przejęto',
        'Porta {}: aplicado',
        'Porta {}: applicato',
        'Порт {}: применено',
        'Порт {}: застосовано',
        'Puerto {}: aplicado'),
    'pset_eff_new_conn': (
        'Port {}: gilt für neue Verbindungen, laufende Links bleiben',
        'Port {}: applies to new connections, running links stay as they are',
        'Poort {}: geldt voor nieuwe verbindingen, lopende links blijven',
        'Port {} : vaut pour les nouvelles connexions, les liens en cours restent',
        'Port {}: platí pro nová spojení, běžící linky zůstávají',
        'Port {}: dotyczy nowych połączeń, trwające linki zostają',
        'Porta {}: vale para novas ligações, as ligações em curso ficam',
        'Porta {}: vale per le nuove connessioni, i link in corso restano',
        'Порт {}: действует для новых соединений, текущие линки остаются',
        'Порт {}: діє для нових з’єднань, поточні лінки лишаються',
        'Puerto {}: vale para conexiones nuevas, los enlaces en curso siguen'),
    'pset_eff_restart': (
        'Port {}: wird neu gestartet',
        'Port {}: restarts',
        'Poort {}: wordt opnieuw gestart',
        'Port {} : redémarre',
        'Port {}: restartuje se',
        'Port {}: uruchamia się ponownie',
        'Porta {}: reinicia',
        'Porta {}: si riavvia',
        'Порт {}: перезапускается',
        'Порт {}: перезапускається',
        'Puerto {}: se reinicia'),
    'pset_eff_disco': (
        '– {} Verbindung(en) getrennt',
        '– {} connection(s) disconnected',
        '– {} verbinding(en) verbroken',
        '– {} connexion(s) coupée(s)',
        '– {} spojení odpojeno',
        '– rozłączono połączenia: {}',
        '– {} ligação(ões) desligada(s)',
        '– {} connessione/i interrotta/e',
        '– отключено соединений: {}',
        '– від’єднано з’єднань: {}',
        '– {} conexión(es) cortada(s)'),
    'conv_mark_tip_here': (
        'Converse: Die Gegenstelle ist in deinem Converse',
        'Converse: the remote station is in your converse',
        'Converse: het tegenstation is in jouw converse',
        'Converse : la station distante est dans votre converse',
        'Converse: protistanice je ve vašem converse',
        'Converse: stacja zdalna jest w twoim converse',
        'Converse: a estação remota está no teu converse',
        'Converse: la stazione remota è nel tuo converse',
        'Converse: удалённая станция в твоём converse',
        'Converse: віддалена станція у твоєму converse',
        'Converse: la estación remota está en tu converse'),
    # KOORDINATION R72: the QSO state field of the status bar (guiMain_ConnStatusFrame, gui/guiMain/frames/qso_state)
    'qso_state_tip': (
        'S = Sysop-Rechte, L = Link-Halter an, R = RNR (nicht empfangsbereit),\n'
        'C = Komprimierung aktiv, P = PRP-Handshake erfolgt, - = aus oder unbekannt',
        'S = sysop rights, L = link holder on, R = RNR (not ready to receive),\n'
        'C = compression active, P = PRP handshake done, - = off or unknown',
        'S = sysop-rechten, L = linkhouder aan, R = RNR (niet ontvangstgereed),\n'
        'C = compressie actief, P = PRP-handshake gedaan, - = uit of onbekend',
        'S = droits sysop, L = maintien de lien actif, R = RNR (pas prêt à recevoir),\n'
        'C = compression active, P = handshake PRP effectué, - = désactivé ou inconnu',
        'S = práva sysopa, L = držení linku zap., R = RNR (nepřipraven k příjmu),\n'
        'C = komprese aktivní, P = PRP handshake proběhl, - = vyp. nebo neznámo',
        'S = prawa sysopa, L = podtrzymanie łącza wł., R = RNR (niegotowy do odbioru),\n'
        'C = kompresja aktywna, P = handshake PRP wykonany, - = wył. lub nieznane',
        'S = direitos de sysop, L = manutenção de ligação ativa, R = RNR (não pronto a receber),\n'
        'C = compressão ativa, P = handshake PRP feito, - = desligado ou desconhecido',
        'S = diritti sysop, L = mantenimento link attivo, R = RNR (non pronto a ricevere),\n'
        'C = compressione attiva, P = handshake PRP eseguito, - = spento o sconosciuto',
        'S = права сисопа, L = удержание линка вкл., R = RNR (не готов к приёму),\n'
        'C = сжатие активно, P = PRP-рукопожатие выполнено, - = выкл. или неизвестно',
        'S = права сисопа, L = утримання лінка увімк., R = RNR (не готовий до прийому),\n'
        'C = стиснення активне, P = PRP-рукостискання виконано, - = вимк. або невідомо',
        'S = derechos de sysop, L = mantenimiento de enlace activo, R = RNR (no listo para recibir),\n'
        'C = compresión activa, P = handshake PRP hecho, - = apagado o desconocido'),
    # KOORDINATION R73 (DEV-Core): when the link holder stays silent - tooltip of the link holder window's box
    'linkholder_when_tip': (
        'Der Linkhalter sendet nur, solange die Verbindung ein normales QSO ist; während einer '
        'Dateiübertragung, eines Forwards, einer Pipe/App-Bindung, eines Digi- oder Node-Links und vor dem '
        'C-Text schweigt er.',
        'The link holder sends only while the connection is a normal QSO; during a file transfer, a forward, '
        'a pipe/app binding, a digi or node link and before the C text it stays silent.',
        'De linkhouder zendt alleen zolang de verbinding een normaal QSO is; tijdens een bestandsoverdracht, '
        'een forward, een pipe-/app-koppeling, een digi- of node-link en vóór de C-tekst zwijgt hij.',
        'Le maintien de lien n’envoie que tant que la connexion est un QSO normal ; pendant un transfert de '
        'fichier, un forward, une liaison pipe/app, un lien digi ou nœud et avant le texte C, il se tait.',
        'Držení linku vysílá jen, dokud je spojení běžné QSO; během přenosu souboru, forwardu, vazby '
        'pipe/app, linku digi nebo uzlu a před textem C mlčí.',
        'Podtrzymanie łącza nadaje tylko, gdy połączenie jest zwykłym QSO; podczas transferu pliku, forwardu,'
        ' powiązania pipe/app, łącza digi lub węzła i przed tekstem C milczy.',
        'A manutenção de ligação só envia enquanto a ligação é um QSO normal; durante uma transferência de '
        'ficheiro, um forward, uma ligação pipe/app, um link digi ou de nó e antes do texto C, fica em '
        'silêncio.',
        'Il mantenimento link invia solo finché la connessione è un QSO normale; durante un trasferimento '
        'file, un forward, un collegamento pipe/app, un link digi o di nodo e prima del testo C tace.',
        'Удержание линка передаёт только, пока соединение — обычное QSO; во время передачи файла, форварда, '
        'привязки pipe/app, digi- или node-линка и до C-текста оно молчит.',
        'Утримання лінка передає лише, поки зʼєднання — звичайне QSO; під час передавання файлу, форварду, '
        'привʼязки pipe/app, digi- чи node-лінка і до C-тексту воно мовчить.',
        'El mantenimiento de enlace solo envía mientras la conexión es un QSO normal; durante una '
        'transferencia de archivo, un forward, un enlace pipe/app, un enlace digi o de nodo y antes del texto'
        ' C, calla.'),
    # PRIO 108 d (G3, gui/guiMain/chan_refusal.py): after the send limit refusal of the remote GUI
    'rcon_chan_send_wait': (
        '(wieder in {} s; der Text bleibt im Eingabefeld)',
        '(again in {} s; the text stays in the input field)',
        '(weer over {} s; de tekst blijft in het invoerveld)',
        '(de nouveau dans {} s ; le texte reste dans le champ de saisie)',
        '(znovu za {} s; text zůstává ve vstupním poli)',
        '(ponownie za {} s; tekst zostaje w polu wprowadzania)',
        '(de novo em {} s; o texto fica no campo de entrada)',
        '(di nuovo tra {} s; il testo resta nel campo di immissione)',
        '(снова через {} с; текст остаётся в поле ввода)',
        '(знову за {} с; текст лишається в полі введення)',
        '(de nuevo en {} s; el texto queda en el campo de entrada)'),
    'rcon_chan_send_too_long': (
        '(zu lang für ein Mal: bitte in kürzeren Teilen senden; der Text bleibt im Eingabefeld)',
        '(too long for once: please send it in shorter parts; the text stays in the input field)',
        '(te lang voor één keer: verstuur in kortere delen; de tekst blijft in het invoerveld)',
        '(trop long en une fois : envoyez par parties plus courtes ; le texte reste dans le champ)',
        '(příliš dlouhé najednou: pošlete po kratších částech; text zůstává ve vstupním poli)',
        '(za długie naraz: wyślij w krótszych częściach; tekst zostaje w polu wprowadzania)',
        '(demasiado longo de uma vez: envie em partes mais curtas; o texto fica no campo)',
        '(troppo lungo in una volta: invia in parti più brevi; il testo resta nel campo)',
        '(слишком длинно за раз: отправьте частями покороче; текст остаётся в поле ввода)',
        '(задовго за раз: надішліть коротшими частинами; текст лишається в полі введення)',
        '(demasiado largo de una vez: envíalo en partes más cortas; el texto queda en el campo)'),
    # PRIO 108 d (G6, gui/guiMain/guiMain.py disco_all): the net operator disconnects only its own connections
    'disconnect_all_own': (
        'Alle eigenen trennen', 'Disconnect all own', 'Alle eigen verbreken', 'Déconnecter toutes les miennes',
        'Odpojit všechna vlastní', 'Rozłącz wszystkie własne', 'Desligar todas as próprias',
        'Disconnetti tutte le proprie', 'Отключить все свои', 'Відʼєднати всі власні', 'Desconectar todas las propias'),
    'disconnect_all_own_ask': (
        'Alle eigenen Verbindungen dieses Kontos trennen?',
        'Disconnect all own connections of this account?',
        'Alle eigen verbindingen van dit account verbreken?',
        'Déconnecter toutes les connexions propres de ce compte ?',
        'Odpojit všechna vlastní spojení tohoto účtu?',
        'Rozłączyć wszystkie własne połączenia tego konta?',
        'Desligar todas as ligações próprias desta conta?',
        'Disconnettere tutte le connessioni proprie di questo account?',
        'Отключить все свои соединения этой учётной записи?',
        'Відʼєднати всі власні зʼєднання цього облікового запису?',
        '¿Desconectar todas las conexiones propias de esta cuenta?'),
    # PRIO 108 d (G4, gui/guiNewConnWin.py): the connect button of the remote GUI's operator, greyed
    'rcon_connect_remote_off': (
        'Die Station erlaubt der Fern-GUI keine Verbindungen (Fernsystem aus).',
        'The station allows the remote GUI no connections (remote system off).',
        'Het station staat de GUI op afstand geen verbindingen toe (remote systeem uit).',
        'La station n’autorise aucune connexion depuis la GUI distante (système distant coupé).',
        'Stanice nepovoluje dálkovému GUI žádná spojení (dálkový systém vypnut).',
        'Stacja nie pozwala zdalnemu GUI na połączenia (system zdalny wyłączony).',
        'A estação não permite ligações da GUI remota (sistema remoto desligado).',
        'La stazione non consente connessioni dalla GUI remota (sistema remoto spento).',
        'Станция не разрешает удалённому GUI соединения (удалённая система выключена).',
        'Станція не дозволяє віддаленому GUI зʼєднання (віддалена система вимкнена).',
        'La estación no permite conexiones desde la GUI remota (sistema remoto apagado).'),
    # PRIO 111 (gui/guiMain/frames/guiMain_MonFrame.py redraw_history): the first line of a redrawn monitor
    'mon_hist_redrawn': (
        'Monitor neu gefiltert: {} von {} Frames des Verlaufs.',
        'Monitor filtered anew: {} of {} frames of the history.',
        'Monitor opnieuw gefilterd: {} van {} frames van de geschiedenis.',
        'Moniteur refiltré : {} de {} trames de l’historique.',
        'Monitor znovu filtrován: {} z {} rámců historie.',
        'Monitor przefiltrowany na nowo: {} z {} ramek historii.',
        'Monitor filtrado de novo: {} de {} tramas do histórico.',
        'Monitor rifiltrato: {} di {} frame della cronologia.',
        'Монитор отфильтрован заново: {} из {} кадров истории.',
        'Монітор відфільтровано заново: {} з {} кадрів історії.',
        'Monitor filtrado de nuevo: {} de {} tramas del historial.'),
    'mon_hist_older_gone': (
        '(Ältere Frames sind nicht mehr im Speicher.)',
        '(Older frames are no longer in memory.)',
        '(Oudere frames zijn niet meer in het geheugen.)',
        '(Les trames plus anciennes ne sont plus en mémoire.)',
        '(Starší rámce už nejsou v paměti.)',
        '(Starszych ramek nie ma już w pamięci.)',
        '(As tramas mais antigas já não estão na memória.)',
        '(I frame più vecchi non sono più in memoria.)',
        '(Более старых кадров уже нет в памяти.)',
        '(Старіших кадрів уже немає в пам’яті.)',
        '(Las tramas más antiguas ya no están en memoria.)'),
    # N200 (user, KOORDINATION): start choice local / remote session, switch and way back (gui/remote_connect)
    'rcon_start_title': (
        'PoPT starten',
        'Start PoPT',
        'PoPT starten',
        'Démarrer PoPT',
        'Spustit PoPT',
        'Uruchom PoPT',
        'Iniciar o PoPT',
        'Avvia PoPT',
        'Запуск PoPT',
        'Запуск PoPT',
        'Iniciar PoPT'),
    'rcon_start_pick': (
        'Gespeicherte Fernverbindung:',
        'Stored remote connection:',
        'Opgeslagen verbinding op afstand:',
        'Connexion distante enregistrée :',
        'Uložené vzdálené spojení:',
        'Zapisane połączenie zdalne:',
        'Ligação remota guardada:',
        'Connessione remota salvata:',
        'Сохранённое удалённое подключение:',
        'Збережене віддалене підключення:',
        'Conexión remota guardada:'),
    'rcon_start_connect': (
        'Verbinden …',
        'Connect …',
        'Verbinden …',
        'Se connecter …',
        'Připojit …',
        'Połącz …',
        'Ligar …',
        'Connetti …',
        'Подключиться …',
        'Підключитися …',
        'Conectar …'),
    'rcon_start_new': (
        'Neue Verbindung …',
        'New connection …',
        'Nieuwe verbinding …',
        'Nouvelle connexion …',
        'Nové spojení …',
        'Nowe połączenie …',
        'Nova ligação …',
        'Nuova connessione …',
        'Новое подключение …',
        'Нове підключення …',
        'Nueva conexión …'),
    'rcon_start_local': (
        'Lokal starten',
        'Start locally',
        'Lokaal starten',
        'Démarrer en local',
        'Spustit místně',
        'Uruchom lokalnie',
        'Iniciar localmente',
        'Avvia in locale',
        'Запустить локально',
        'Запустити локально',
        'Iniciar en local'),
    'rcon_start_countdown': (
        'Lokal in {} s',
        'Local in {} s',
        'Lokaal over {} s',
        'Local dans {} s',
        'Místně za {} s',
        'Lokalnie za {} s',
        'Local em {} s',
        'Locale tra {} s',
        'Локально через {} с',
        'Локально через {} с',
        'Local en {} s'),
    'rcon_start_local_running': (
        'Diese Station läuft schon (PID {}).',
        'This station runs already (PID {}).',
        'Dit station draait al (PID {}).',
        'Cette station tourne déjà (PID {}).',
        'Tato stanice už běží (PID {}).',
        'Ta stacja już działa (PID {}).',
        'Esta estação já está a correr (PID {}).',
        'Questa stazione è già in esecuzione (PID {}).',
        'Эта станция уже работает (PID {}).',
        'Ця станція вже працює (PID {}).',
        'Esta estación ya está en marcha (PID {}).'),
    # PRIO 160 / GUI-247: start without GUI
    'rcon_start_nogui': (
        'Ohne GUI starten',
        'Start without GUI',
        'Starten zonder GUI',
        'Démarrer sans GUI',
        'Spustit bez GUI',
        'Uruchom bez GUI',
        'Iniciar sem GUI',
        'Avvia senza GUI',
        'Запустить без GUI',
        'Запустити без GUI',
        'Iniciar sin GUI'),
    'rcon_start_countdown_nogui': (
        'Startet ohne Fenster in {} s',
        'Starts without a window in {} s',
        'Start zonder venster over {} s',
        'Démarre sans fenêtre dans {} s',
        'Spustí se bez okna za {} s',
        'Uruchomi się bez okna za {} s',
        'Inicia sem janela em {} s',
        'Si avvia senza finestra tra {} s',
        'Запуск без окна через {} с',
        'Запуск без вікна через {} с',
        'Se inicia sin ventana en {} s'),
    'rcon_nogui_setup': (
        'Erst einrichten: Die Ersteinrichtung braucht das Fenster.',
        'Set up first: the first setup needs the window.',
        'Eerst instellen: de eerste instelling heeft het venster nodig.',
        'Configurer d’abord : la première configuration a besoin de la fenêtre.',
        'Nejdříve nastavit: první nastavení potřebuje okno.',
        'Najpierw skonfiguruj: pierwsza konfiguracja wymaga okna.',
        'Configure primeiro: a primeira configuração precisa da janela.',
        'Prima configurare: la prima configurazione richiede la finestra.',
        'Сначала настройте: первичной настройке нужно окно.',
        'Спочатку налаштуйте: першому налаштуванню потрібне вікно.',
        'Configure primero: la primera configuración necesita la ventana.'),
    'rcon_nogui_title': (
        'PoPT ohne GUI starten',
        'Start PoPT without GUI',
        'PoPT starten zonder GUI',
        'Démarrer PoPT sans GUI',
        'Spustit PoPT bez GUI',
        'Uruchom PoPT bez GUI',
        'Iniciar o PoPT sem GUI',
        'Avvia PoPT senza GUI',
        'Запустить PoPT без GUI',
        'Запустити PoPT без GUI',
        'Iniciar PoPT sin GUI'),
    'rcon_nogui_addr': (
        'PoPT läuft ohne Fenster weiter. Die Fern-GUI verbindet sich mit:',
        'PoPT runs on without a window. The remote GUI connects to:',
        'PoPT draait verder zonder venster. De remote GUI verbindt met:',
        'PoPT continue sans fenêtre. La GUI à distance se connecte à :',
        'PoPT běží dál bez okna. Vzdálené GUI se připojí k:',
        'PoPT działa dalej bez okna. Zdalne GUI łączy się z:',
        'O PoPT continua sem janela. A GUI remota liga-se a:',
        'PoPT continua senza finestra. La GUI remota si collega a:',
        'PoPT продолжает работать без окна. Удалённый GUI подключается к:',
        'PoPT працює далі без вікна. Віддалений GUI підключається до:',
        'PoPT sigue sin ventana. La GUI remota se conecta a:'),
    'rcon_nogui_reach_loopback': (
        'nur von diesem Rechner',
        'this computer only',
        'alleen vanaf deze computer',
        'cet ordinateur seulement',
        'jen z tohoto počítače',
        'tylko z tego komputera',
        'só a partir deste computador',
        'solo da questo computer',
        'только с этого компьютера',
        'лише з цього комп’ютера',
        'solo desde este ordenador'),
    'rcon_nogui_reach_tls': (
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS',
        'TLS'),
    'rcon_nogui_reach_plain': (
        'ohne TLS, nur Heimnetz',
        'without TLS, home network only',
        'zonder TLS, alleen thuisnetwerk',
        'sans TLS, réseau domestique seulement',
        'bez TLS, jen domácí síť',
        'bez TLS, tylko sieć domowa',
        'sem TLS, só rede doméstica',
        'senza TLS, solo rete domestica',
        'без TLS, только домашняя сеть',
        'без TLS, лише домашня мережа',
        'sin TLS, solo red doméstica'),
    'rcon_nogui_off': (
        'Die Fern-GUI ist aus. Ohne Fenster ist PoPT dann nur über Konsole oder CLI bedienbar. Einschalten: '
        'Einstellungen, Fern-GUI.',
        'The remote GUI is off. Without a window PoPT can then only be operated on the console or with the CLI. '
        'Switch it on: settings, remote GUI.',
        'De remote GUI staat uit. Zonder venster is PoPT dan alleen via console of CLI te bedienen. Inschakelen: '
        'instellingen, remote GUI.',
        'La GUI à distance est désactivée. Sans fenêtre, PoPT ne se pilote alors que par la console ou la CLI. '
        'Activer : paramètres, GUI à distance.',
        'Vzdálené GUI je vypnuté. Bez okna lze PoPT ovládat jen z konzole nebo CLI. Zapnout: nastavení, vzdálené GUI.',
        'Zdalne GUI jest wyłączone. Bez okna PoPT można wtedy obsługiwać tylko z konsoli lub CLI. Włączyć: '
        'ustawienia, zdalne GUI.',
        'A GUI remota está desligada. Sem janela, o PoPT só pode ser operado na consola ou com a CLI. Ligar: '
        'definições, GUI remota.',
        'La GUI remota è spenta. Senza finestra PoPT si comanda solo da console o CLI. Attivare: impostazioni, '
        'GUI remota.',
        'Удалённый GUI выключен. Без окна PoPT управляется тогда только из консоли или CLI. Включить: настройки, '
        'удалённый GUI.',
        'Віддалений GUI вимкнено. Без вікна PoPT керується тоді лише з консолі або CLI. Увімкнути: налаштування, '
        'віддалений GUI.',
        'La GUI remota está apagada. Sin ventana, PoPT solo se maneja desde la consola o la CLI. Activar: '
        'ajustes, GUI remota.'),
    'rcon_nogui_problem': (
        'Die Fern-GUI startet nicht ({}). Ohne Fenster ist PoPT dann nur über Konsole oder CLI bedienbar.',
        'The remote GUI does not start ({}). Without a window PoPT can then only be operated on the console or '
        'with the CLI.',
        'De remote GUI start niet ({}). Zonder venster is PoPT dan alleen via console of CLI te bedienen.',
        'La GUI à distance ne démarre pas ({}). Sans fenêtre, PoPT ne se pilote alors que par la console ou la CLI.',
        'Vzdálené GUI se nespustí ({}). Bez okna lze PoPT ovládat jen z konzole nebo CLI.',
        'Zdalne GUI nie uruchamia się ({}). Bez okna PoPT można wtedy obsługiwać tylko z konsoli lub CLI.',
        'A GUI remota não arranca ({}). Sem janela, o PoPT só pode ser operado na consola ou com a CLI.',
        'La GUI remota non si avvia ({}). Senza finestra PoPT si comanda solo da console o CLI.',
        'Удалённый GUI не запускается ({}). Без окна PoPT управляется тогда только из консоли или CLI.',
        'Віддалений GUI не запускається ({}). Без вікна PoPT керується тоді лише з консолі або CLI.',
        'La GUI remota no arranca ({}). Sin ventana, PoPT solo se maneja desde la consola o la CLI.'),
    'rcon_nogui_stop': (
        'Beenden: in der Fern-GUI „Station beenden“, in der Konsole Strg+C oder das Konsolenfenster schließen, '
        'sonst SIGTERM an PID {}.',
        'To stop it: “end station” in the remote GUI, Ctrl+C in the console or closing the console window, else '
        'SIGTERM to PID {}.',
        'Stoppen: in de remote GUI „station beëindigen”, in de console Ctrl+C of het consolevenster sluiten, '
        'anders SIGTERM naar PID {}.',
        'Pour arrêter : « terminer la station » dans la GUI à distance, Ctrl+C dans la console ou fermer la '
        'console, sinon SIGTERM au PID {}.',
        'Ukončení: ve vzdáleném GUI „ukončit stanici“, v konzoli Ctrl+C nebo zavřít okno konzole, jinak SIGTERM '
        'na PID {}.',
        'Zakończenie: w zdalnym GUI „zakończ stację”, w konsoli Ctrl+C lub zamknięcie okna konsoli, inaczej '
        'SIGTERM do PID {}.',
        'Para terminar: “terminar estação” na GUI remota, Ctrl+C na consola ou fechar a consola, senão SIGTERM ao'
        ' PID {}.',
        'Per terminare: “termina stazione” nella GUI remota, Ctrl+C nella console o chiudere la console, '
        'altrimenti SIGTERM al PID {}.',
        'Завершение: в удалённом GUI «завершить станцию», в консоли Ctrl+C или закрыть окно консоли, иначе '
        'SIGTERM для PID {}.',
        'Завершення: у віддаленому GUI «завершити станцію», у консолі Ctrl+C або закрити вікно консолі, інакше '
        'SIGTERM для PID {}.',
        'Para terminar: «terminar estación» en la GUI remota, Ctrl+C en la consola o cerrar la consola, si no '
        'SIGTERM al PID {}.'),
    'rcon_nogui_copy': (
        'Kopieren',
        'Copy',
        'Kopiëren',
        'Copier',
        'Kopírovat',
        'Kopiuj',
        'Copiar',
        'Copia',
        'Копировать',
        'Копіювати',
        'Copiar'),
    'rcon_nogui_anyway': (
        'Trotzdem ohne GUI',
        'Without GUI anyway',
        'Toch zonder GUI',
        'Sans GUI quand même',
        'Přesto bez GUI',
        'Mimo to bez GUI',
        'Mesmo assim sem GUI',
        'Comunque senza GUI',
        'Всё равно без GUI',
        'Все одно без GUI',
        'Sin GUI de todos modos'),
    'rcon_nogui_back': (
        'Zurück',
        'Back',
        'Terug',
        'Retour',
        'Zpět',
        'Wstecz',
        'Voltar',
        'Indietro',
        'Назад',
        'Назад',
        'Volver'),
    'rcon_nogui_no_admin': (
        'Kein Fern-GUI-Konto mit Rolle admin und Passwort: Ohne Fenster könnte niemand die Station beenden. '
        'Einrichten: Einstellungen, Fern-GUI, Konten.',
        'No remote GUI account with role admin and a password: without a window nobody could end the station.'
        ' Set one up: settings, remote GUI, accounts.',
        'Geen remote-GUI-account met rol admin en wachtwoord: zonder venster kan niemand het station '
        'beëindigen. Instellen: instellingen, remote GUI, accounts.',
        'Aucun compte GUI à distance avec le rôle admin et un mot de passe : sans fenêtre, personne ne '
        'pourrait arrêter la station. À créer : paramètres, GUI à distance, comptes.',
        'Žádný účet vzdáleného GUI s rolí admin a heslem: bez okna by nikdo nemohl stanici ukončit. Nastavit:'
        ' nastavení, vzdálené GUI, účty.',
        'Brak konta zdalnego GUI z rolą admin i hasłem: bez okna nikt nie mógłby zakończyć stacji. Ustawić: '
        'ustawienia, zdalne GUI, konta.',
        'Nenhuma conta da GUI remota com papel admin e palavra-passe: sem janela ninguém poderia terminar a '
        'estação. Configurar: definições, GUI remota, contas.',
        'Nessun account della GUI remota con ruolo admin e password: senza finestra nessuno potrebbe '
        'terminare la stazione. Impostare: impostazioni, GUI remota, account.',
        'Нет учётной записи удалённого GUI с ролью admin и паролем: без окна никто не смог бы завершить '
        'станцию. Настроить: настройки, удалённый GUI, учётные записи.',
        'Немає облікового запису віддаленого GUI з роллю admin і паролем: без вікна ніхто не зміг би '
        'завершити станцію. Налаштувати: налаштування, віддалений GUI, облікові записи.',
        'Ninguna cuenta de la GUI remota con rol admin y contraseña: sin ventana nadie podría terminar la '
        'estación. Configurar: ajustes, GUI remota, cuentas.'),
    'rcon_nogui_port_busy': (
        'Der Port der Fern-GUI ist schon belegt (ein anderes Programm).',
        'The remote GUI port is in use already (another program).',
        'De poort van de remote GUI is al bezet (een ander programma).',
        'Le port de la GUI à distance est déjà occupé (un autre programme).',
        'Port vzdáleného GUI je už obsazený (jiný program).',
        'Port zdalnego GUI jest już zajęty (inny program).',
        'A porta da GUI remota já está ocupada (outro programa).',
        'La porta della GUI remota è già occupata (un altro programma).',
        'Порт удалённого GUI уже занят (другая программа).',
        'Порт віддаленого GUI вже зайнятий (інша програма).',
        'El puerto de la GUI remota ya está ocupado (otro programa).'),
    'rcon_nogui_on_stored': (
        'Für diesen Start einschalten',
        'Switch on for this start',
        'Inschakelen voor deze start',
        'Activer pour ce démarrage',
        'Zapnout pro toto spuštění',
        'Włącz na to uruchomienie',
        'Ligar para este arranque',
        'Attiva per questo avvio',
        'Включить на этот запуск',
        'Увімкнути на цей запуск',
        'Activar para este inicio'),
    'rcon_nogui_on_loopback': (
        'Nur auf diesem Rechner (127.0.0.1) einschalten',
        'Switch on for this computer only (127.0.0.1)',
        'Alleen voor deze computer inschakelen (127.0.0.1)',
        'Activer pour cet ordinateur seulement (127.0.0.1)',
        'Zapnout jen pro tento počítač (127.0.0.1)',
        'Włącz tylko dla tego komputera (127.0.0.1)',
        'Ligar só para este computador (127.0.0.1)',
        'Attiva solo per questo computer (127.0.0.1)',
        'Включить только для этого компьютера (127.0.0.1)',
        'Увімкнути лише для цього комп’ютера (127.0.0.1)',
        'Activar solo para este ordenador (127.0.0.1)'),
    'rcon_nogui_runtime_note': (
        'Nur für diesen Start: Gespeichert bleibt die Fern-GUI aus, nach einem Neustart ist sie wieder aus.',
        'For this start only: the stored setting stays off, after a restart the remote GUI is off again.',
        'Alleen voor deze start: opgeslagen blijft de remote GUI uit, na een herstart is hij weer uit.',
        'Pour ce démarrage seulement : le réglage enregistré reste désactivé, après un redémarrage la GUI à '
        'distance est de nouveau désactivée.',
        'Jen pro toto spuštění: uložené nastavení zůstává vypnuté, po restartu je vzdálené GUI opět vypnuté.',
        'Tylko na to uruchomienie: zapisane ustawienie pozostaje wyłączone, po restarcie zdalne GUI znów jest'
        ' wyłączone.',
        'Só para este arranque: a definição guardada fica desligada, após um reinício a GUI remota volta a '
        'estar desligada.',
        'Solo per questo avvio: l’impostazione salvata resta spenta, dopo un riavvio la GUI remota è di nuovo'
        ' spenta.',
        'Только на этот запуск: сохранённая настройка остаётся выключенной, после перезапуска удалённый GUI '
        'снова выключен.',
        'Лише на цей запуск: збережене налаштування лишається вимкненим, після перезапуску віддалений GUI '
        'знову вимкнений.',
        'Solo para este inicio: el ajuste guardado sigue apagado, tras un reinicio la GUI remota vuelve a '
        'estar apagada.'),
    'rcon_start_countdown_set': (
        'Lokal starten nach (s, 0 = nie):',
        'Start locally after (s, 0 = never):',
        'Lokaal starten na (s, 0 = nooit):',
        'Démarrer en local après (s, 0 = jamais) :',
        'Spustit místně po (s, 0 = nikdy):',
        'Uruchom lokalnie po (s, 0 = nigdy):',
        'Iniciar localmente após (s, 0 = nunca):',
        'Avvia in locale dopo (s, 0 = mai):',
        'Запустить локально через (с, 0 = никогда):',
        'Запустити локально через (с, 0 = ніколи):',
        'Iniciar en local tras (s, 0 = nunca):'),
    'rcon_start_countdown_tip': (
        'Startet diese Station von selbst, wenn niemand wählt. 0 = aus: Die Auswahl wartet dann ohne '
        'Zeitlimit, und eine Station mit Autostart startet erst nach einem Klick. Für Autostart besser PoPT '
        '--start-local.',
        'Starts this station by itself when nobody chooses. 0 = off: the choice then waits without a time '
        'limit, and a station with autostart only starts after a click. For autostart better use PoPT '
        '--start-local.',
        'Start dit station vanzelf als niemand kiest. 0 = uit: de keuze wacht dan zonder tijdslimiet, en een '
        'station met autostart start pas na een klik. Voor autostart beter PoPT --start-local.',
        'Démarre cette station toute seule si personne ne choisit. 0 = désactivé : le choix attend alors '
        'sans limite, et une station en démarrage automatique ne démarre qu’après un clic. Pour le démarrage '
        'automatique, mieux : PoPT --start-local.',
        'Spustí tuto stanici sama, když nikdo nevybere. 0 = vypnuto: výběr pak čeká bez časového limitu a '
        'stanice s automatickým spuštěním se spustí až po kliknutí. Pro automatické spuštění raději PoPT '
        '--start-local.',
        'Uruchamia tę stację sama, gdy nikt nie wybierze. 0 = wył.: wybór czeka wtedy bez limitu czasu, a '
        'stacja z autostartem uruchomi się dopiero po kliknięciu. Do autostartu lepiej PoPT --start-local.',
        'Inicia esta estação sozinha quando ninguém escolhe. 0 = desligado: a escolha espera então sem '
        'limite de tempo, e uma estação com arranque automático só inicia após um clique. Para arranque '
        'automático, melhor PoPT --start-local.',
        'Avvia questa stazione da sola se nessuno sceglie. 0 = spento: la scelta attende senza limite di '
        'tempo e una stazione con avvio automatico parte solo dopo un clic. Per l’avvio automatico meglio '
        'PoPT --start-local.',
        'Запускает эту станцию сама, если никто не выбрал. 0 = выкл.: выбор ждёт без ограничения времени, и '
        'станция с автозапуском запустится только после щелчка. Для автозапуска лучше PoPT --start-local.',
        'Запускає цю станцію сама, якщо ніхто не вибрав. 0 = вимк.: вибір чекає без обмеження часу, і '
        'станція з автозапуском запуститься лише після клацання. Для автозапуску краще PoPT --start-local.',
        'Inicia esta estación sola si nadie elige. 0 = apagado: la elección espera sin límite de tiempo, y '
        'una estación con arranque automático solo arranca tras un clic. Para el arranque automático mejor '
        'PoPT --start-local.'),
    'rcon_start_show': (
        'Diese Auswahl beim Start zeigen',
        'Show this choice at start',
        'Deze keuze bij het starten tonen',
        'Afficher ce choix au démarrage',
        'Zobrazit tento výběr při spuštění',
        'Pokazuj ten wybór przy starcie',
        'Mostrar esta escolha ao iniciar',
        'Mostra questa scelta all’avvio',
        'Показывать этот выбор при запуске',
        'Показувати цей вибір під час запуску',
        'Mostrar esta elección al iniciar'),
    'rcon_start_show_menu': (
        'Startauswahl beim Start',
        'Start choice at start',
        'Startkeuze bij het starten',
        'Choix au démarrage',
        'Výběr při spuštění',
        'Wybór przy starcie',
        'Escolha ao iniciar',
        'Scelta all’avvio',
        'Выбор при запуске',
        'Вибір під час запуску',
        'Elección al iniciar'),
    'rcon_switch': (
        'Station beenden und Fernsitzung starten …',
        'End the station and start a remote session …',
        'Station beëindigen en sessie op afstand starten …',
        'Arrêter la station et démarrer une session distante …',
        'Ukončit stanici a spustit vzdálenou relaci …',
        'Zakończ stację i uruchom sesję zdalną …',
        'Terminar a estação e iniciar uma sessão remota …',
        'Termina la stazione e avvia una sessione remota …',
        'Завершить станцию и начать удалённый сеанс …',
        'Завершити станцію і почати віддалений сеанс …',
        'Terminar la estación e iniciar una sesión remota …'),
    'rcon_switch_title': (
        'Fernsitzung starten',
        'Start a remote session',
        'Sessie op afstand starten',
        'Démarrer une session distante',
        'Spustit vzdálenou relaci',
        'Uruchom sesję zdalną',
        'Iniciar sessão remota',
        'Avvia sessione remota',
        'Начать удалённый сеанс',
        'Почати віддалений сеанс',
        'Iniciar sesión remota'),
    'rcon_switch_ask': (
        'Die Station geht offline. Alle Ports und {} Verbindungen werden geschlossen; Digipeater, '
        'Box-Forward, Baken und Dienste dieser Station laufen nicht mehr, bis sie wieder lokal gestartet '
        'wird.\n\nPoPT startet danach neu und fragt nach der Fernverbindung. Wählt niemand, startet die '
        'Station nach dem Countdown wieder lokal.\n\nFortfahren?',
        'The station goes offline. All ports and {} connections are closed; digipeater, box forward, beacons '
        'and services of this station stop until it is started locally again.\n\nPoPT then starts again and '
        'asks for the remote connection. If nobody chooses, the station starts locally again after the '
        'countdown.\n\nGo on?',
        'Het station gaat offline. Alle poorten en {} verbindingen worden gesloten; digipeater, box-forward, '
        'bakens en diensten van dit station werken niet meer tot het weer lokaal gestart wordt.\n\nPoPT start '
        'daarna opnieuw en vraagt naar de verbinding op afstand. Kiest niemand, dan start het station na het '
        'aftellen weer lokaal.\n\nDoorgaan?',
        'La station passe hors ligne. Tous les ports et {} connexions sont fermés ; digipeater, forward de '
        'la boîte, balises et services de cette station s’arrêtent jusqu’à un nouveau démarrage en '
        'local.\n\nPoPT redémarre ensuite et demande la connexion distante. Si personne ne choisit, la station '
        'redémarre en local après le compte à rebours.\n\nContinuer ?',
        'Stanice přejde do režimu offline. Všechny porty a {} spojení se zavřou; digipeater, forward '
        'schránky, majáky a služby této stanice neběží, dokud ji znovu nespustíte místně.\n\nPoPT se pak znovu '
        'spustí a zeptá se na vzdálené spojení. Když nikdo nevybere, stanice se po odpočtu znovu spustí '
        'místně.\n\nPokračovat?',
        'Stacja przejdzie w tryb offline. Wszystkie porty i {} połączeń zostaną zamknięte; digipeater, '
        'forward skrzynki, beacony i usługi tej stacji nie działają, dopóki nie zostanie znowu uruchomiona '
        'lokalnie.\n\nPoPT uruchomi się potem ponownie i zapyta o połączenie zdalne. Jeśli nikt nie wybierze, '
        'stacja po odliczaniu znowu uruchomi się lokalnie.\n\nKontynuować?',
        'A estação fica offline. Todas as portas e {} ligações são fechadas; digipeater, forward da caixa, '
        'balizas e serviços desta estação param até ser iniciada de novo localmente.\n\nO PoPT reinicia depois '
        'e pede a ligação remota. Se ninguém escolher, a estação volta a iniciar localmente após a '
        'contagem.\n\nContinuar?',
        'La stazione va offline. Tutte le porte e {} connessioni vengono chiuse; digipeater, forward della '
        'casella, beacon e servizi di questa stazione si fermano finché non viene riavviata in locale.\n\nPoPT '
        'poi riparte e chiede la connessione remota. Se nessuno sceglie, la stazione riparte in locale dopo '
        'il conto alla rovescia.\n\nContinuare?',
        'Станция уходит офлайн. Все порты и {} соединений закрываются; дигипитер, форвард ящика, маяки и '
        'службы этой станции не работают, пока её снова не запустят локально.\n\nPoPT затем перезапустится и '
        'спросит удалённое подключение. Если никто не выберет, станция после отсчёта снова запустится '
        'локально.\n\nПродолжить?',
        'Станція переходить в офлайн. Усі порти та {} зʼєднань закриваються; дигіпітер, форвард скриньки, '
        'маяки й служби цієї станції не працюють, доки її знову не запустять локально.\n\nPoPT потім '
        'перезапуститься і запитає віддалене підключення. Якщо ніхто не вибере, станція після відліку знову '
        'запуститься локально.\n\nПродовжити?',
        'La estación queda fuera de línea. Se cierran todos los puertos y {} conexiones; digipeater, forward '
        'del buzón, balizas y servicios de esta estación se detienen hasta que se vuelva a iniciar en '
        'local.\n\nPoPT se reinicia luego y pide la conexión remota. Si nadie elige, la estación vuelve a '
        'iniciar en local tras la cuenta atrás.\n\n¿Continuar?'),
    'rcon_switch_service': (
        'PoPT läuft als Dienst: Der Dienst startet PoPT immer lokal neu. Eine Fernsitzung bitte mit PoPT '
        '--remote oder von einem anderen Rechner starten.',
        'PoPT runs as a service: the service always starts PoPT again locally. Please start a remote session '
        'with PoPT --remote or from another computer.',
        'PoPT draait als dienst: de dienst start PoPT altijd lokaal opnieuw. Start een sessie op afstand met '
        'PoPT --remote of vanaf een andere computer.',
        'PoPT tourne comme service : le service redémarre toujours PoPT en local. Démarrez une session '
        'distante avec PoPT --remote ou depuis un autre ordinateur.',
        'PoPT běží jako služba: služba vždy spustí PoPT znovu místně. Vzdálenou relaci spusťte pomocí PoPT '
        '--remote nebo z jiného počítače.',
        'PoPT działa jako usługa: usługa zawsze uruchamia PoPT ponownie lokalnie. Sesję zdalną uruchom przez '
        'PoPT --remote albo z innego komputera.',
        'O PoPT corre como serviço: o serviço reinicia sempre o PoPT localmente. Inicie uma sessão remota '
        'com PoPT --remote ou a partir de outro computador.',
        'PoPT gira come servizio: il servizio riavvia sempre PoPT in locale. Avvia una sessione remota con '
        'PoPT --remote o da un altro computer.',
        'PoPT работает как служба: служба всегда перезапускает PoPT локально. Удалённый сеанс запускайте '
        'через PoPT --remote или с другого компьютера.',
        'PoPT працює як служба: служба завжди перезапускає PoPT локально. Віддалений сеанс запускайте через '
        'PoPT --remote або з іншого компʼютера.',
        'PoPT se ejecuta como servicio: el servicio siempre reinicia PoPT en local. Inicie una sesión remota '
        'con PoPT --remote o desde otro ordenador.'),
    'rcon_back_local': (
        'Fernsitzung beenden und lokal starten',
        'End the remote session and start locally',
        'Sessie op afstand beëindigen en lokaal starten',
        'Terminer la session distante et démarrer en local',
        'Ukončit vzdálenou relaci a spustit místně',
        'Zakończ sesję zdalną i uruchom lokalnie',
        'Terminar a sessão remota e iniciar localmente',
        'Termina la sessione remota e avvia in locale',
        'Завершить удалённый сеанс и запустить локально',
        'Завершити віддалений сеанс і запустити локально',
        'Terminar la sesión remota e iniciar en local'),
    'rcon_back_close': (
        'Fernsitzung beenden',
        'End the remote session',
        'Sessie op afstand beëindigen',
        'Terminer la session distante',
        'Ukončit vzdálenou relaci',
        'Zakończ sesję zdalną',
        'Terminar a sessão remota',
        'Termina la sessione remota',
        'Завершить удалённый сеанс',
        'Завершити віддалений сеанс',
        'Terminar la sesión remota'),
    # N200 KANN (DEV-Core): started with --start-blocked a restart starts the station blocked again, never the
    # start choice - the switch to a remote session says so instead of ending in a blocked local start
    'rcon_switch_blocked': (
        'PoPT wurde mit --start-blocked gestartet: Ein Neustart startet die Station wieder lokal und gesperrt, '
        'ohne Startauswahl. Eine Fernsitzung bitte mit PoPT --remote oder von einem anderen Rechner starten.',
        'PoPT was started with --start-blocked: a restart starts the station again locally and blocked, '
        'without the start choice. Please start a remote session with PoPT --remote or from another computer.',
        'PoPT is gestart met --start-blocked: een herstart start het station weer lokaal en geblokkeerd, '
        'zonder startkeuze. Start een sessie op afstand met PoPT --remote of vanaf een andere computer.',
        'PoPT a été lancé avec --start-blocked : un redémarrage relance la station en local et bloquée, '
        'sans choix de démarrage. Démarrez une session distante avec PoPT --remote ou depuis un autre '
        'ordinateur.',
        'PoPT byl spuštěn s --start-blocked: restart spustí stanici znovu místně a zablokovanou, bez volby '
        'startu. Vzdálenou relaci spusťte pomocí PoPT --remote nebo z jiného počítače.',
        'PoPT uruchomiono z --start-blocked: restart uruchomi stację znowu lokalnie i zablokowaną, bez wyboru '
        'startu. Sesję zdalną uruchom przez PoPT --remote albo z innego komputera.',
        'O PoPT foi iniciado com --start-blocked: um reinício inicia a estação de novo localmente e bloqueada, '
        'sem a escolha de arranque. Inicie uma sessão remota com PoPT --remote ou a partir de outro computador.',
        'PoPT è stato avviato con --start-blocked: un riavvio avvia di nuovo la stazione in locale e bloccata, '
        'senza la scelta di avvio. Avvia una sessione remota con PoPT --remote o da un altro computer.',
        'PoPT запущен с --start-blocked: перезапуск снова запустит станцию локально и заблокированной, без '
        'выбора запуска. Удалённый сеанс запускайте через PoPT --remote или с другого компьютера.',
        'PoPT запущено з --start-blocked: перезапуск знову запустить станцію локально й заблокованою, без '
        'вибору запуску. Віддалений сеанс запускайте через PoPT --remote або з іншого компʼютера.',
        'PoPT se inició con --start-blocked: un reinicio vuelve a iniciar la estación en local y bloqueada, '
        'sin la elección de inicio. Inicie una sesión remota con PoPT --remote o desde otro ordenador.'),
}
