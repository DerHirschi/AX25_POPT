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
        'Rufzeichen, Name und Typ stammen aus der Knoten-Antwort und sind unbestätigt',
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
        'Monitor neu gefiltert: {} von {} Rahmen des Verlaufs.',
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
        '(Ältere Rahmen sind nicht mehr im Speicher.)',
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
}
