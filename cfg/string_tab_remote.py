"""
Texts of the remote GUI over the network (R71): connect dialog, certificate question, login errors, reasons of a
lost login and the status line entry (gui/remote_connect). Each key: (DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP),
the order of the language index. Merged into STR_TABLE by cfg/string_tab.py.
"""

_REMOTE = {
    # ---- dialog
    'rcon_title': ('Mit Station verbinden', 'Connect to station', 'Verbinden met station', 'Connexion à la station',
                   'Připojit ke stanici', 'Połącz ze stacją', 'Ligar à estação', 'Connetti alla stazione',
                   'Подключиться к станции', 'Підключитися до станції', 'Conectar a la estación'),
    'rcon_title_again': ('Erneut verbinden', 'Connect again', 'Opnieuw verbinden', 'Se reconnecter',
                         'Znovu připojit', 'Połącz ponownie', 'Ligar de novo', 'Riconnetti',
                         'Подключиться снова', 'Підключитися знову', 'Volver a conectar'),
    'rcon_host': ('Rechner:', 'Host:', 'Host:', 'Hôte :', 'Počítač:', 'Host:', 'Anfitrião:', 'Host:', 'Хост:',
                  'Хост:', 'Equipo:'),
    'rcon_port': ('Port:', 'Port:', 'Poort:', 'Port :', 'Port:', 'Port:', 'Porta:', 'Porta:', 'Порт:', 'Порт:',
                  'Puerto:'),
    'rcon_tls': ('TLS (verschlüsselt)', 'TLS (encrypted)', 'TLS (versleuteld)', 'TLS (chiffré)', 'TLS (šifrováno)',
                 'TLS (szyfrowane)', 'TLS (cifrado)', 'TLS (cifrato)', 'TLS (шифрование)', 'TLS (шифрування)',
                 'TLS (cifrado)'),
    'rcon_call': ('Rufzeichen:', 'Call:', 'Roepnaam:', 'Indicatif :', 'Značka:', 'Znak:', 'Indicativo:',
                  'Nominativo:', 'Позывной:', 'Позивний:', 'Indicativo:'),
    'rcon_password': ('GUI-Passwort:', 'GUI password:', 'GUI-wachtwoord:', 'Mot de passe GUI :', 'Heslo GUI:',
                      'Hasło GUI:', 'Palavra-passe GUI:', 'Password GUI:', 'Пароль GUI:', 'Пароль GUI:',
                      'Contraseña GUI:'),
    'rcon_connect': ('Verbinden', 'Connect', 'Verbinden', 'Connecter', 'Připojit', 'Połącz', 'Ligar', 'Connetti',
                     'Подключить', 'Підключити', 'Conectar'),
    'rcon_cancel': ('Abbrechen', 'Cancel', 'Annuleren', 'Annuler', 'Zrušit', 'Anuluj', 'Cancelar', 'Annulla',
                    'Отмена', 'Скасувати', 'Cancelar'),
    # KOORDINATION D8: forget a stored connection (profile and TLS pin)
    'rcon_delete': ('Löschen …', 'Delete …', 'Verwijderen …', 'Supprimer …', 'Smazat …', 'Usuń …', 'Apagar …',
                    'Elimina …', 'Удалить …', 'Видалити …', 'Borrar …'),
    'rcon_delete_title': ('Gespeicherte Verbindung löschen', 'Delete stored connection',
                          'Opgeslagen verbinding verwijderen', 'Supprimer la connexion enregistrée',
                          'Smazat uložené spojení', 'Usuń zapisane połączenie', 'Apagar ligação guardada',
                          'Elimina connessione salvata', 'Удалить сохранённое подключение',
                          'Видалити збережене підключення', 'Borrar conexión guardada'),
    'rcon_delete_ask': ('Gespeicherte Verbindung {} löschen (Rechner, Port, TLS, Rufzeichen)?',
                        'Delete the stored connection {} (host, port, TLS, call)?',
                        'Opgeslagen verbinding {} verwijderen (host, poort, TLS, roepnaam)?',
                        'Supprimer la connexion enregistrée {} (hôte, port, TLS, indicatif) ?',
                        'Smazat uložené spojení {} (počítač, port, TLS, značka)?',
                        'Usunąć zapisane połączenie {} (host, port, TLS, znak)?',
                        'Apagar a ligação guardada {} (anfitrião, porta, TLS, indicativo)?',
                        'Eliminare la connessione salvata {} (host, porta, TLS, nominativo)?',
                        'Удалить сохранённое подключение {} (хост, порт, TLS, позывной)?',
                        'Видалити збережене підключення {} (хост, порт, TLS, позивний)?',
                        '¿Borrar la conexión guardada {} (equipo, puerto, TLS, indicativo)?'),
    'rcon_delete_pin': ('Auch der gespeicherte TLS-Fingerabdruck wird gelöscht: Bei der nächsten Verbindung '
                        'muss er neu verglichen und bestätigt werden.',
                        'The stored TLS fingerprint is deleted too: at the next connect it must be compared and '
                        'confirmed again.',
                        'Ook de opgeslagen TLS-vingerafdruk wordt verwijderd: bij de volgende verbinding moet hij '
                        'opnieuw vergeleken en bevestigd worden.',
                        'L\'empreinte TLS enregistrée est aussi supprimée : à la prochaine connexion, il faudra la '
                        'comparer et la confirmer à nouveau.',
                        'Smaže se i uložený otisk TLS: při příštím připojení je nutné ho znovu porovnat a potvrdit.',
                        'Zapisany odcisk TLS też zostanie usunięty: przy następnym połączeniu trzeba go ponownie '
                        'porównać i potwierdzić.',
                        'A impressão digital TLS guardada também é apagada: na próxima ligação tem de ser de novo '
                        'comparada e confirmada.',
                        'Viene eliminata anche l\'impronta TLS salvata: alla prossima connessione va di nuovo '
                        'confrontata e confermata.',
                        'Сохранённый отпечаток TLS тоже удаляется: при следующем подключении его нужно снова '
                        'сравнить и подтвердить.',
                        'Збережений відбиток TLS теж видаляється: під час наступного підключення його треба знову '
                        'порівняти й підтвердити.',
                        'También se borra la huella TLS guardada: en la próxima conexión habrá que compararla y '
                        'confirmarla de nuevo.'),
    'rcon_deleted': ('{} gelöscht.', '{} deleted.', '{} verwijderd.', '{} supprimée.', '{} smazáno.', '{} usunięto.',
                     '{} apagada.', '{} eliminata.', '{} удалено.', '{} видалено.', '{} borrada.'),
    'rcon_connecting': ('Verbinde …', 'Connecting …', 'Verbinden …', 'Connexion …', 'Připojuji …', 'Łączenie …',
                        'A ligar …', 'Connessione …', 'Подключение …', 'Підключення …', 'Conectando …'),
    'rcon_again_hint': ('Die Verbindung ist getrennt: {} Bitte das GUI-Passwort erneut eingeben.',
                        'The connection is lost: {} Please enter the GUI password again.',
                        'De verbinding is verbroken: {} Voer het GUI-wachtwoord opnieuw in.',
                        'La connexion est perdue : {} Veuillez saisir à nouveau le mot de passe GUI.',
                        'Spojení je přerušeno: {} Zadejte prosím znovu heslo GUI.',
                        'Połączenie zostało przerwane: {} Podaj ponownie hasło GUI.',
                        'A ligação caiu: {} Introduza de novo a palavra-passe GUI.',
                        'La connessione è interrotta: {} Reinserisci la password GUI.',
                        'Соединение потеряно: {} Введите пароль GUI ещё раз.',
                        'Зʼєднання втрачено: {} Введіть пароль GUI ще раз.',
                        'La conexión se ha perdido: {} Introduzca de nuevo la contraseña GUI.'),
    'rcon_warn_version': ('Andere PoPT-Version an der Station: {}', 'Other PoPT version at the station: {}',
                          'Andere PoPT-versie op het station: {}', 'Autre version de PoPT à la station : {}',
                          'Jiná verze PoPT na stanici: {}', 'Inna wersja PoPT na stacji: {}',
                          'Outra versão do PoPT na estação: {}', 'Altra versione di PoPT sulla stazione: {}',
                          'Другая версия PoPT на станции: {}', 'Інша версія PoPT на станції: {}',
                          'Otra versión de PoPT en la estación: {}'),
    'rcon_menu': ('Mit entferntem PoPT verbinden …', 'Connect to a remote PoPT …',
                  'Verbinden met een PoPT op afstand …',
                  'Se connecter à un PoPT distant …', 'Připojit ke vzdálenému PoPT …', 'Połącz ze zdalnym PoPT …',
                  'Ligar a um PoPT remoto …', 'Connetti a un PoPT remoto …', 'Подключиться к удалённому PoPT …',
                  'Підключитися до віддаленого PoPT …', 'Conectar a un PoPT remoto …'),
    'rcon_launch_failed': ('Das Fenster für das entfernte PoPT ließ sich nicht starten. Dieses PoPT läuft weiter.',
                           'The window for the remote PoPT could not be started. This PoPT runs on.',
                           'Het venster voor de PoPT op afstand kon niet starten. Deze PoPT draait door.',
                           'La fenêtre du PoPT distant n\'a pas pu démarrer. Ce PoPT continue de fonctionner.',
                           'Okno pro vzdálené PoPT se nepodařilo spustit. Toto PoPT běží dál.',
                           'Nie udało się uruchomić okna zdalnego PoPT. Ten PoPT działa dalej.',
                           'Não foi possível abrir a janela do PoPT remoto. Este PoPT continua a funcionar.',
                           'Non è stato possibile avviare la finestra del PoPT remoto. Questo PoPT continua.',
                           'Не удалось запустить окно удалённого PoPT. Этот PoPT продолжает работать.',
                           'Не вдалося запустити вікно віддаленого PoPT. Цей PoPT працює далі.',
                           'No se pudo iniciar la ventana del PoPT remoto. Este PoPT sigue funcionando.'),
    'rcon_no_client': ('Diese PoPT-Version hat noch keinen Netz-Client für die Fern-GUI. Nichts gestartet.',
                       'This PoPT version has no network client for the remote GUI yet. Nothing started.',
                       'Deze PoPT-versie heeft nog geen netwerkclient voor de GUI op afstand. Niets gestart.',
                       'Cette version de PoPT n\'a pas encore de client réseau pour la GUI distante. Rien n\'est '
                       'lancé.',
                       'Tato verze PoPT ještě nemá síťového klienta pro vzdálené GUI. Nic nespuštěno.',
                       'Ta wersja PoPT nie ma jeszcze klienta sieciowego dla zdalnego GUI. Nic nie uruchomiono.',
                       'Esta versão do PoPT ainda não tem cliente de rede para a GUI remota. Nada foi iniciado.',
                       'Questa versione di PoPT non ha ancora un client di rete per la GUI remota. Nulla avviato.',
                       'В этой версии PoPT ещё нет сетевого клиента для удалённого GUI. Ничего не запущено.',
                       'У цій версії PoPT ще немає мережевого клієнта для віддаленого GUI. Нічого не запущено.',
                       'Esta versión de PoPT aún no tiene cliente de red para la GUI remota. No se inició nada.'),
    # ---- certificate (fern_gui 11: pinned per core address after the user confirmed it)
    'rcon_cert_title': ('Zertifikat der Station', 'Certificate of the station', 'Certificaat van het station',
                        'Certificat de la station', 'Certifikát stanice', 'Certyfikat stacji',
                        'Certificado da estação', 'Certificato della stazione', 'Сертификат станции',
                        'Сертифікат станції', 'Certificado de la estación'),
    'rcon_cert_new': ('Die Station {} zeigt ein Zertifikat, das dieser Rechner noch nicht kennt.\n'
                      'Fingerabdruck (SHA-256):\n{}\n'
                      'Übernehmen Sie es nur, wenn er mit dem am Rechner der Station übereinstimmt.',
                      'The station {} shows a certificate this computer does not know yet.\n'
                      'Fingerprint (SHA-256):\n{}\n'
                      'Take it only if it matches the one on the station\'s computer.',
                      'Het station {} toont een certificaat dat deze computer nog niet kent.\n'
                      'Vingerafdruk (SHA-256):\n{}\n'
                      'Neem het alleen over als het overeenkomt met dat op de computer van het station.',
                      'La station {} présente un certificat que cet ordinateur ne connaît pas encore.\n'
                      'Empreinte (SHA-256) :\n{}\n'
                      'Ne l\'acceptez que si elle correspond à celle de l\'ordinateur de la station.',
                      'Stanice {} ukazuje certifikát, který tento počítač ještě nezná.\n'
                      'Otisk (SHA-256):\n{}\n'
                      'Převezměte jej, jen pokud odpovídá otisku na počítači stanice.',
                      'Stacja {} pokazuje certyfikat, którego ten komputer jeszcze nie zna.\n'
                      'Odcisk (SHA-256):\n{}\n'
                      'Przyjmij go tylko, jeśli zgadza się z tym na komputerze stacji.',
                      'A estação {} mostra um certificado que este computador ainda não conhece.\n'
                      'Impressão digital (SHA-256):\n{}\n'
                      'Aceite-o só se coincidir com a do computador da estação.',
                      'La stazione {} mostra un certificato che questo computer non conosce ancora.\n'
                      'Impronta (SHA-256):\n{}\n'
                      'Accettalo solo se coincide con quella sul computer della stazione.',
                      'Станция {} показывает сертификат, который этот компьютер ещё не знает.\n'
                      'Отпечаток (SHA-256):\n{}\n'
                      'Принимайте его, только если он совпадает с отпечатком на компьютере станции.',
                      'Станція {} показує сертифікат, якого цей компʼютер ще не знає.\n'
                      'Відбиток (SHA-256):\n{}\n'
                      'Приймайте його, лише якщо він збігається з відбитком на компʼютері станції.',
                      'La estación {} muestra un certificado que este equipo aún no conoce.\n'
                      'Huella (SHA-256):\n{}\n'
                      'Acéptelo solo si coincide con la del equipo de la estación.'),
    'rcon_cert_changed': ('ACHTUNG: Das Zertifikat der Station {} hat sich geändert.\n'
                          'Bisher:\n{}\nJetzt:\n{}\n'
                          'Übernehmen Sie es nur, wenn der Sysop das Zertifikat erneuert hat. Sonst könnte jemand '
                          'die Verbindung abhören.',
                          'WARNING: the certificate of the station {} has changed.\n'
                          'Before:\n{}\nNow:\n{}\n'
                          'Take it only if the sysop renewed the certificate. Otherwise someone could be listening '
                          'in.',
                          'LET OP: het certificaat van het station {} is veranderd.\n'
                          'Eerder:\n{}\nNu:\n{}\n'
                          'Neem het alleen over als de sysop het certificaat vernieuwd heeft. Anders kan iemand '
                          'meeluisteren.',
                          'ATTENTION : le certificat de la station {} a changé.\n'
                          'Avant :\n{}\nMaintenant :\n{}\n'
                          'Ne l\'acceptez que si le sysop a renouvelé le certificat. Sinon quelqu\'un pourrait '
                          'écouter.',
                          'POZOR: certifikát stanice {} se změnil.\n'
                          'Dříve:\n{}\nNyní:\n{}\n'
                          'Převezměte jej, jen pokud sysop certifikát obnovil. Jinak by někdo mohl odposlouchávat.',
                          'UWAGA: certyfikat stacji {} się zmienił.\n'
                          'Wcześniej:\n{}\nTeraz:\n{}\n'
                          'Przyjmij go tylko, jeśli sysop odnowił certyfikat. W przeciwnym razie ktoś może '
                          'podsłuchiwać.',
                          'ATENÇÃO: o certificado da estação {} mudou.\n'
                          'Antes:\n{}\nAgora:\n{}\n'
                          'Aceite-o só se o sysop renovou o certificado. Caso contrário alguém pode estar a ouvir.',
                          'ATTENZIONE: il certificato della stazione {} è cambiato.\n'
                          'Prima:\n{}\nOra:\n{}\n'
                          'Accettalo solo se il sysop ha rinnovato il certificato. Altrimenti qualcuno potrebbe '
                          'ascoltare.',
                          'ВНИМАНИЕ: сертификат станции {} изменился.\n'
                          'Раньше:\n{}\nСейчас:\n{}\n'
                          'Принимайте его, только если сисоп обновил сертификат. Иначе кто-то может подслушивать.',
                          'УВАГА: сертифікат станції {} змінився.\n'
                          'Раніше:\n{}\nЗараз:\n{}\n'
                          'Приймайте його, лише якщо сисоп оновив сертифікат. Інакше хтось може підслуховувати.',
                          'ATENCIÓN: el certificado de la estación {} ha cambiado.\n'
                          'Antes:\n{}\nAhora:\n{}\n'
                          'Acéptelo solo si el sysop renovó el certificado. Si no, alguien podría estar '
                          'escuchando.'),
    'rcon_cert_taken': ('Fingerabdruck übernommen. Bitte das Passwort erneut eingeben und verbinden.',
                        'Fingerprint taken. Please enter the password again and connect.',
                        'Vingerafdruk overgenomen. Voer het wachtwoord opnieuw in en verbind.',
                        'Empreinte acceptée. Saisissez à nouveau le mot de passe et connectez-vous.',
                        'Otisk převzat. Zadejte znovu heslo a připojte se.',
                        'Odcisk przyjęty. Podaj ponownie hasło i połącz.',
                        'Impressão digital aceite. Introduza de novo a palavra-passe e ligue.',
                        'Impronta accettata. Reinserisci la password e connetti.',
                        'Отпечаток принят. Введите пароль ещё раз и подключитесь.',
                        'Відбиток прийнято. Введіть пароль ще раз і підключіться.',
                        'Huella aceptada. Introduzca de nuevo la contraseña y conecte.'),
    # ---- errors of the profile and of the login
    'rcon_err_host': ('Rechnername oder Adresse fehlt oder ist ungültig.', 'Host name or address missing or invalid.',
                      'Hostnaam of adres ontbreekt of is ongeldig.', 'Nom d\'hôte ou adresse absent ou invalide.',
                      'Název počítače nebo adresa chybí nebo je neplatná.',
                      'Brak nazwy hosta lub adresu albo są nieprawidłowe.',
                      'Nome do anfitrião ou endereço em falta ou inválido.',
                      'Nome host o indirizzo mancante o non valido.', 'Имя хоста или адрес отсутствует или неверен.',
                      'Імʼя хоста або адреса відсутні чи неправильні.',
                      'Falta el nombre del equipo o la dirección, o no es válido.'),
    'rcon_err_port': ('Port 1 bis 65535.', 'Port 1 to 65535.', 'Poort 1 tot 65535.', 'Port de 1 à 65535.',
                      'Port 1 až 65535.', 'Port od 1 do 65535.', 'Porta de 1 a 65535.', 'Porta da 1 a 65535.',
                      'Порт от 1 до 65535.', 'Порт від 1 до 65535.', 'Puerto de 1 a 65535.'),
    'rcon_err_call': ('Rufzeichen fehlt oder ist ungültig.', 'Call missing or invalid.',
                      'Roepnaam ontbreekt of is ongeldig.', 'Indicatif absent ou invalide.',
                      'Značka chybí nebo je neplatná.', 'Brak znaku lub jest nieprawidłowy.',
                      'Indicativo em falta ou inválido.', 'Nominativo mancante o non valido.',
                      'Позывной отсутствует или неверен.', 'Позивний відсутній або неправильний.',
                      'Falta el indicativo o no es válido.'),
    # N199 / KOORDINATION>GUI-2-129 (user 29.12. 03:45): without TLS to a public address only after this warning
    'rcon_plain_title': ('Ohne TLS ins Internet', 'Without TLS into the internet', 'Zonder TLS het internet op',
                         'Sans TLS vers Internet', 'Bez TLS do internetu', 'Bez TLS do internetu',
                         'Sem TLS para a internet', 'Senza TLS verso Internet', 'Без TLS в интернет',
                         'Без TLS в інтернет', 'Sin TLS hacia Internet'),
    'rcon_plain_warn': (
        '{} liegt nicht im Heimnetz. Ohne TLS gehen Passwort und alle Inhalte im Klartext durchs Internet; wer '
        'mithört, kann sie lesen und ändern. Besser: TLS an der Station einschalten.\n\nTrotzdem verbinden?',
        '{} is not in the home network. Without TLS the password and all contents go through the internet in clear '
        'text; anyone listening can read and change them. Better: switch on TLS at the station.\n\nConnect anyway?',
        '{} ligt niet in het thuisnet. Zonder TLS gaan wachtwoord en alle inhoud leesbaar over het internet; wie '
        'meeluistert, kan ze lezen en wijzigen. Beter: TLS op het station inschakelen.\n\nToch verbinden?',
        '{} n’est pas dans le réseau domestique. Sans TLS, le mot de passe et tout le contenu passent en clair par '
        'Internet ; qui écoute peut les lire et les modifier. Mieux : activer TLS sur la station.\n\nSe connecter '
        'quand même ?',
        '{} není v domácí síti. Bez TLS jdou heslo i veškerý obsah internetem nešifrovaně; kdo odposlouchává, může '
        'je číst i měnit. Lépe: zapnout TLS na stanici.\n\nPřesto připojit?',
        '{} nie jest w sieci domowej. Bez TLS hasło i cała treść idą przez internet jawnym tekstem; kto podsłuchuje, '
        'może je czytać i zmieniać. Lepiej: włączyć TLS na stacji.\n\nMimo to połączyć?',
        '{} não está na rede doméstica. Sem TLS a senha e todo o conteúdo passam pela internet em texto claro; quem '
        'escuta pode lê-los e alterá-los. Melhor: ativar TLS na estação.\n\nLigar mesmo assim?',
        '{} non è nella rete di casa. Senza TLS la password e tutti i contenuti passano in chiaro su Internet; chi '
        'ascolta può leggerli e modificarli. Meglio: attivare TLS sulla stazione.\n\nConnettere comunque?',
        '{} не в домашней сети. Без TLS пароль и всё содержимое идут через интернет открытым текстом; кто '
        'подслушивает, может их читать и менять. Лучше: включить TLS на станции.\n\nВсё равно подключиться?',
        '{} не в домашній мережі. Без TLS пароль і весь вміст ідуть інтернетом відкритим текстом; хто підслуховує, '
        'може їх читати й змінювати. Краще: увімкнути TLS на станції.\n\nВсе одно підключитися?',
        '{} no está en la red de casa. Sin TLS la contraseña y todo el contenido van por Internet en texto claro; '
        'quien escuche puede leerlos y cambiarlos. Mejor: activar TLS en la estación.\n\n¿Conectar de todos modos?'),
    'rcon_plain_remember': ('Für dieses Ziel merken (nicht mehr fragen)', 'Remember for this target (do not ask again)',
                            'Voor dit doel onthouden (niet meer vragen)', 'Mémoriser pour cette cible (ne plus demander)',
                            'Zapamatovat pro tento cíl (už se neptat)', 'Zapamiętaj dla tego celu (nie pytaj więcej)',
                            'Lembrar para este destino (não perguntar mais)',
                            'Ricorda per questa destinazione (non chiedere più)',
                            'Запомнить для этой цели (больше не спрашивать)',
                            'Запамʼятати для цієї цілі (більше не питати)',
                            'Recordar para este destino (no preguntar más)'),
    'rcon_plain_go': ('Trotzdem verbinden', 'Connect anyway', 'Toch verbinden', 'Se connecter quand même',
                      'Přesto připojit', 'Mimo to połącz', 'Ligar mesmo assim', 'Connetti comunque',
                      'Всё равно подключить', 'Все одно підключити', 'Conectar de todos modos'),
    'rcon_plain_known': ('Ohne TLS ins Internet bestätigt.', 'Confirmed without TLS into the internet.',
                         'Zonder TLS het internet op bevestigd.', 'Confirmé sans TLS vers Internet.',
                         'Potvrzeno bez TLS do internetu.', 'Potwierdzono bez TLS do internetu.',
                         'Confirmado sem TLS para a internet.', 'Confermato senza TLS verso Internet.',
                         'Подтверждено без TLS в интернет.', 'Підтверджено без TLS в інтернет.',
                         'Confirmado sin TLS hacia Internet.'),
    'rcon_plain_forget': ('Vergessen', 'Forget', 'Vergeten', 'Oublier', 'Zapomenout', 'Zapomnij', 'Esquecer',
                          'Dimentica', 'Забыть', 'Забути', 'Olvidar'),
    'rcon_plain_forgotten': ('Vergessen: Beim nächsten Verbinden ohne TLS kommt die Warnung wieder.',
                             'Forgotten: the next connect without TLS warns again.',
                             'Vergeten: bij de volgende verbinding zonder TLS komt de waarschuwing terug.',
                             'Oublié : la prochaine connexion sans TLS avertit à nouveau.',
                             'Zapomenuto: příští připojení bez TLS znovu varuje.',
                             'Zapomniano: następne połączenie bez TLS znów ostrzeże.',
                             'Esquecido: a próxima ligação sem TLS volta a avisar.',
                             'Dimenticato: la prossima connessione senza TLS avvisa di nuovo.',
                             'Забыто: следующее подключение без TLS снова предупредит.',
                             'Забуто: наступне підключення без TLS знову попередить.',
                             'Olvidado: la próxima conexión sin TLS volverá a avisar.'),
    'rcon_plain_checking': ('Prüfe das Ziel …', 'Checking the target …', 'Doel controleren …', 'Vérification de la cible …',
                            'Kontroluji cíl …', 'Sprawdzam cel …', 'A verificar o destino …', 'Verifico la destinazione …',
                            'Проверка цели …', 'Перевірка цілі …', 'Comprobando el destino …'),
    'rcon_plain_cancelled': ('Nicht verbunden: ohne TLS ins Internet abgebrochen.',
                             'Not connected: without TLS into the internet cancelled.',
                             'Niet verbonden: zonder TLS het internet op geannuleerd.',
                             'Non connecté : sans TLS vers Internet annulé.',
                             'Nepřipojeno: bez TLS do internetu zrušeno.',
                             'Nie połączono: bez TLS do internetu anulowano.',
                             'Não ligado: sem TLS para a internet cancelado.',
                             'Non connesso: senza TLS verso Internet annullato.',
                             'Не подключено: без TLS в интернет отменено.',
                             'Не підключено: без TLS в інтернет скасовано.',
                             'No conectado: sin TLS hacia Internet cancelado.'),
    # PRIO 135: wrong password and brake are one answer of the station on purpose (no hint which accounts exist)
    'rcon_err_auth': ('Anmeldung abgelehnt: Rufzeichen oder GUI-Passwort falsch, Konto gesperrt oder ohne '
                      'Fern-GUI-Recht - oder nach Fehlversuchen kurz gebremst (einige Minuten warten).',
                      'Login refused: call or GUI password wrong, account blocked or without remote GUI right - '
                      'or briefly braked after failed tries (wait a few minutes).',
                      'Aanmelding geweigerd: roepnaam of GUI-wachtwoord fout, account geblokkeerd of zonder '
                      'recht op GUI op afstand - of na mislukte pogingen even geremd (enkele minuten wachten).',
                      'Connexion refusée : indicatif ou mot de passe GUI faux, compte bloqué ou sans droit GUI '
                      'distante - ou freinée un moment après des échecs (attendez quelques minutes).',
                      'Přihlášení odmítnuto: značka nebo heslo GUI chybné, účet zablokovaný nebo bez práva na '
                      'vzdálené GUI - nebo po neúspěšných pokusech krátce bržděno (počkejte pár minut).',
                      'Logowanie odrzucone: znak lub hasło GUI błędne, konto zablokowane lub bez prawa do '
                      'zdalnego GUI - albo po nieudanych próbach chwilowo hamowane (poczekaj kilka minut).',
                      'Início de sessão recusado: indicativo ou palavra-passe GUI errados, conta bloqueada ou sem '
                      'direito a GUI remota - ou travado um pouco após falhas (espere alguns minutos).',
                      'Accesso rifiutato: nominativo o password GUI errati, account bloccato o senza diritto alla '
                      'GUI remota - oppure frenato per un po\' dopo tentativi falliti (attendi qualche minuto).',
                      'Вход отклонён: позывной или пароль GUI неверны, учётная запись заблокирована или без '
                      'права на удалённый GUI - или после неудачных попыток временно приторможен (подождите '
                      'несколько минут).',
                      'Вхід відхилено: позивний або пароль GUI хибні, обліковий запис заблоковано або без права '
                      'на віддалений GUI - або після невдалих спроб тимчасово пригальмовано (зачекайте кілька '
                      'хвилин).',
                      'Inicio de sesión rechazado: indicativo o contraseña GUI incorrectos, cuenta bloqueada o sin '
                      'derecho a GUI remota - o frenado un rato tras intentos fallidos (espere unos minutos).'),
    'rcon_err_proto': ('Die Station spricht eine andere Protokollversion.',
                       'The station speaks another protocol version.',
                       'Het station spreekt een andere protocolversie.',
                       'La station parle une autre version du protocole.',
                       'Stanice používá jinou verzi protokolu.', 'Stacja używa innej wersji protokołu.',
                       'A estação usa outra versão do protocolo.', 'La stazione usa un\'altra versione del protocollo.',
                       'Станция использует другую версию протокола.', 'Станція використовує іншу версію протоколу.',
                       'La estación usa otra versión del protocolo.'),
    'rcon_err_unavailable': ('Die Station nimmt gerade keine Fern-GUI an. Später erneut versuchen.',
                             'The station takes no remote GUI right now. Try again later.',
                             'Het station neemt nu geen GUI op afstand aan. Probeer het later opnieuw.',
                             'La station n\'accepte pas de GUI distante pour l\'instant. Réessayez plus tard.',
                             'Stanice teď nepřijímá vzdálené GUI. Zkuste to později.',
                             'Stacja nie przyjmuje teraz zdalnego GUI. Spróbuj później.',
                             'A estação não aceita GUI remota agora. Tente mais tarde.',
                             'La stazione ora non accetta GUI remote. Riprova più tardi.',
                             'Станция сейчас не принимает удалённый GUI. Попробуйте позже.',
                             'Станція зараз не приймає віддалений GUI. Спробуйте пізніше.',
                             'La estación no acepta ahora GUI remota. Inténtelo más tarde.'),
    # PRIO 135: the kinds of 'Refused' (connect_model.REFUSED_KINDS); refused_host gets the field name ({})
    'rcon_err_refused': ('Die Station hat die Anmeldung abgelehnt.', 'The station refused the login.',
                         'Het station heeft de aanmelding geweigerd.', 'La station a refusé la connexion.',
                         'Stanice přihlášení odmítla.', 'Stacja odrzuciła logowanie.',
                         'A estação recusou o início de sessão.', 'La stazione ha rifiutato l\'accesso.',
                         'Станция отклонила вход.', 'Станція відхилила вхід.',
                         'La estación rechazó el inicio de sesión.'),
    'rcon_err_refused_host': ('Die Station lässt den Namen oder die Adresse nicht zu, mit der du verbindest. Am '
                              'Rechner der Station unter „{}“ (Fern-GUI) genau diesen Namen eintragen.',
                              'The station does not allow the name or address you connect with. On the station\'s '
                              'computer enter exactly this name under "{}" (remote GUI).',
                              'Het station staat de naam of het adres waarmee je verbindt niet toe. Voer op de '
                              'computer van het station precies deze naam in onder "{}" (GUI op afstand).',
                              'La station n\'admet pas le nom ou l\'adresse avec lesquels vous vous connectez. Sur '
                              'l\'ordinateur de la station, saisissez exactement ce nom sous « {} » (GUI distante).',
                              'Stanice nepovoluje název nebo adresu, se kterou se připojujete. Na počítači stanice '
                              'zadejte přesně tento název do „{}“ (vzdálené GUI).',
                              'Stacja nie dopuszcza nazwy ani adresu, z którym się łączysz. Na komputerze stacji '
                              'wpisz dokładnie tę nazwę w „{}” (zdalne GUI).',
                              'A estação não permite o nome ou endereço com que liga. No computador da estação '
                              'introduza exatamente este nome em «{}» (GUI remota).',
                              'La stazione non ammette il nome o l\'indirizzo con cui ti colleghi. Sul computer '
                              'della stazione inserisci esattamente questo nome in «{}» (GUI remota).',
                              'Станция не допускает имя или адрес, по которому вы подключаетесь. На компьютере '
                              'станции впишите именно это имя в «{}» (удалённый GUI).',
                              'Станція не допускає імʼя чи адресу, за якою ви підключаєтесь. На компʼютері станції '
                              'впишіть саме це імʼя в «{}» (віддалений GUI).',
                              'La estación no admite el nombre o la dirección con que conecta. En el equipo de la '
                              'estación escriba exactamente este nombre en «{}» (GUI remota).'),
    # GUI-2-139 / WEB-68 (user 29.12.): without TLS a public address after the warning (was 'home network only')
    'rcon_err_refused_plain': ('Ohne TLS zu einer öffentlichen Adresse nur nach der Warnung: die Station ist '
                               'unter diesem Namen eine öffentliche Adresse. Erneut verbinden und die Warnung '
                               'bestätigen oder TLS einschalten.',
                               'Without TLS to a public address only after the warning: under this name the '
                               'station is a public address. Connect again and confirm the warning, or switch TLS '
                               'on.',
                               'Zonder TLS naar een openbaar adres alleen na de waarschuwing: onder deze naam is '
                               'het station een openbaar adres. Opnieuw verbinden en de waarschuwing bevestigen, '
                               'of TLS aanzetten.',
                               'Sans TLS vers une adresse publique seulement après l’avertissement : sous ce nom '
                               'la station est une adresse publique. Reconnectez-vous et confirmez '
                               'l’avertissement, ou activez TLS.',
                               'Bez TLS k veřejné adrese jen po varování: pod tímto názvem je stanice veřejnou '
                               'adresou. Připojte se znovu a potvrďte varování, nebo zapněte TLS.',
                               'Bez TLS do adresu publicznego tylko po ostrzeżeniu: pod tą nazwą stacja ma adres '
                               'publiczny. Połącz ponownie i potwierdź ostrzeżenie albo włącz TLS.',
                               'Sem TLS para um endereço público só depois do aviso: com este nome a estação é um '
                               'endereço público. Volte a ligar e confirme o aviso, ou ligue o TLS.',
                               'Senza TLS verso un indirizzo pubblico solo dopo l’avviso: con questo nome la '
                               'stazione è un indirizzo pubblico. Ricollegati e conferma l’avviso, oppure attiva '
                               'TLS.',
                               'Без TLS к публичному адресу только после предупреждения: под этим именем станция '
                               '— публичный адрес. Подключитесь снова и подтвердите предупреждение или включите '
                               'TLS.',
                               'Без TLS до публічної адреси лише після попередження: під цим імʼям станція — '
                               'публічна адреса. Підʼєднайтеся знову й підтвердьте попередження або увімкніть '
                               'TLS.',
                               'Sin TLS a una dirección pública solo después del aviso: con este nombre la '
                               'estación es una dirección pública. Vuelva a conectar y confirme el aviso, o '
                               'active TLS.'),
    'rcon_err_refused_full': ('Bei der Station sind schon so viele Fern-GUIs angemeldet, wie sie zulässt.',
                              'As many remote GUIs as the station allows are logged in already.',
                              'Er zijn al zoveel GUI\'s op afstand aangemeld als het station toelaat.',
                              'Autant de GUI distantes que la station en admet sont déjà connectées.',
                              'U stanice je už přihlášeno tolik vzdálených GUI, kolik dovoluje.',
                              'W stacji zalogowano już tyle zdalnych GUI, ile dopuszcza.',
                              'Já estão ligadas tantas GUI remotas quantas a estação permite.',
                              'Sono già collegate tante GUI remote quante la stazione ne ammette.',
                              'На станции уже вошло столько удалённых GUI, сколько она допускает.',
                              'На станції вже увійшло стільки віддалених GUI, скільки вона допускає.',
                              'Ya hay tantas GUI remotas conectadas como admite la estación.'),
    'rcon_err_no_conn': ('Keine Verbindung zur Station.', 'No connection to the station.',
                         'Geen verbinding met het station.', 'Pas de connexion à la station.',
                         'Žádné spojení se stanicí.', 'Brak połączenia ze stacją.', 'Sem ligação à estação.',
                         'Nessuna connessione alla stazione.', 'Нет соединения со станцией.',
                         'Немає зʼєднання зі станцією.', 'Sin conexión con la estación.'),
    'rcon_err_cert_unknown': ('Zertifikat noch nicht bestätigt.', 'Certificate not confirmed yet.',
                              'Certificaat nog niet bevestigd.', 'Certificat pas encore confirmé.',
                              'Certifikát ještě nepotvrzen.', 'Certyfikat jeszcze nie potwierdzony.',
                              'Certificado ainda não confirmado.', 'Certificato non ancora confermato.',
                              'Сертификат ещё не подтверждён.', 'Сертифікат ще не підтверджено.',
                              'Certificado aún no confirmado.'),
    'rcon_err_cert_changed': ('Zertifikat geändert – nicht verbunden.', 'Certificate changed - not connected.',
                              'Certificaat veranderd – niet verbonden.', 'Certificat modifié – non connecté.',
                              'Certifikát se změnil – nepřipojeno.', 'Certyfikat zmieniony – nie połączono.',
                              'Certificado alterado – não ligado.', 'Certificato cambiato – non connesso.',
                              'Сертификат изменён – не подключено.', 'Сертифікат змінено – не підключено.',
                              'Certificado cambiado – no conectado.'),
    'rcon_err_cert_again': ('Das Zertifikat der Station ist ein anderes als beim Verbinden – nicht angemeldet. '
                            'Wenn der Sysop es erneuert hat: Fenster schließen und neu verbinden.',
                            'The certificate of the station differs from the one at connecting - not logged in. '
                            'If the sysop renewed it: close the window and connect anew.',
                            'Het certificaat van het station is anders dan bij het verbinden – niet aangemeld. '
                            'Als de sysop het vernieuwd heeft: venster sluiten en opnieuw verbinden.',
                            'Le certificat de la station diffère de celui de la connexion – non connecté. '
                            'Si le sysop l\'a renouvelé : fermez la fenêtre et reconnectez-vous.',
                            'Certifikát stanice je jiný než při připojení – nepřihlášeno. '
                            'Pokud jej sysop obnovil: zavřete okno a připojte se znovu.',
                            'Certyfikat stacji jest inny niż przy łączeniu – nie zalogowano. '
                            'Jeśli sysop go odnowił: zamknij okno i połącz ponownie.',
                            'O certificado da estação é diferente do da ligação – sessão não iniciada. '
                            'Se o sysop o renovou: feche a janela e ligue de novo.',
                            'Il certificato della stazione è diverso da quello alla connessione – accesso non '
                            'eseguito. Se il sysop lo ha rinnovato: chiudi la finestra e riconnetti.',
                            'Сертификат станции отличается от того, что был при подключении – вход не выполнен. '
                            'Если сисоп его обновил: закройте окно и подключитесь заново.',
                            'Сертифікат станції інший, ніж під час підключення – вхід не виконано. '
                            'Якщо сисоп його оновив: закрийте вікно й підключіться знову.',
                            'El certificado de la estación es distinto del de la conexión – sin sesión. '
                            'Si el sysop lo renovó: cierre la ventana y vuelva a conectar.'),
    'rcon_err_other': ('Verbindung fehlgeschlagen.', 'Connection failed.', 'Verbinding mislukt.',
                       'Échec de la connexion.', 'Připojení selhalo.', 'Połączenie nie powiodło się.',
                       'A ligação falhou.', 'Connessione non riuscita.', 'Не удалось подключиться.',
                       'Не вдалося підключитися.', 'La conexión ha fallado.'),
    # ---- why a login ended (client_state, state lost)
    'rcon_why_closed': ('Die Verbindung ist abgerissen.', 'The connection broke.', 'De verbinding is verbroken.',
                        'La connexion a été coupée.', 'Spojení se přerušilo.', 'Połączenie zostało zerwane.',
                        'A ligação caiu.', 'La connessione si è interrotta.', 'Соединение оборвалось.',
                        'Зʼєднання обірвалося.', 'La conexión se cortó.'),
    'rcon_why_password': ('Das GUI-Passwort wurde geändert.', 'The GUI password was changed.',
                          'Het GUI-wachtwoord is gewijzigd.', 'Le mot de passe GUI a été modifié.',
                          'Heslo GUI bylo změněno.', 'Hasło GUI zostało zmienione.',
                          'A palavra-passe GUI foi alterada.', 'La password GUI è stata cambiata.',
                          'Пароль GUI был изменён.', 'Пароль GUI було змінено.', 'La contraseña GUI se cambió.'),
    'rcon_why_account': ('Das Konto wurde geändert.', 'The account was changed.', 'Het account is gewijzigd.',
                         'Le compte a été modifié.', 'Účet byl změněn.', 'Konto zostało zmienione.',
                         'A conta foi alterada.', 'L\'account è stato cambiato.', 'Учётная запись изменена.',
                         'Обліковий запис змінено.', 'La cuenta se cambió.'),
    # GUI-2-176 (R83): the client says remote_off also when the core ended (listener_stop) - both named
    'rcon_why_remote_off': ('Die Station hat den Fernzugang beendet (Kern beendet oder Fernzugang gesperrt).',
                            'The station ended remote access (core ended or remote access locked).',
                            'Het station heeft de toegang op afstand beëindigd (kern gestopt of toegang vergrendeld).',
                            'La station a mis fin à l\'accès distant (noyau arrêté ou accès verrouillé).',
                            'Stanice ukončila vzdálený přístup (jádro ukončeno nebo přístup zamčen).',
                            'Stacja zakończyła zdalny dostęp (rdzeń zatrzymany lub dostęp zablokowany).',
                            'A estação terminou o acesso remoto (núcleo parado ou acesso bloqueado).',
                            'La stazione ha chiuso l\'accesso remoto (core fermato o accesso bloccato).',
                            'Станция завершила удалённый доступ (ядро остановлено или доступ заблокирован).',
                            'Станція завершила віддалений доступ (ядро зупинено або доступ заблоковано).',
                            'La estación terminó el acceso remoto (núcleo detenido o acceso bloqueado).'),
    'rcon_why_idle': ('Zu lange keine Anfrage.', 'No request for too long.', 'Te lang geen verzoek.',
                      'Aucune requête depuis trop longtemps.', 'Příliš dlouho žádný požadavek.',
                      'Zbyt długo brak żądania.', 'Demasiado tempo sem pedido.', 'Nessuna richiesta da troppo tempo.',
                      'Слишком долго нет запросов.', 'Занадто довго немає запитів.', 'Demasiado tiempo sin petición.'),
    'rcon_why_max': ('Die längste Anmeldedauer ist erreicht.', 'The longest login time is reached.',
                     'De langste aanmeldduur is bereikt.', 'La durée de connexion maximale est atteinte.',
                     'Byla dosažena nejdelší doba přihlášení.', 'Osiągnięto najdłuższy czas logowania.',
                     'Foi atingido o tempo máximo de sessão.', 'È stata raggiunta la durata massima di accesso.',
                     'Достигнута максимальная длительность входа.', 'Досягнуто найдовшої тривалості входу.',
                     'Se alcanzó el tiempo máximo de sesión.'),
    'rcon_why_replaced': ('Dasselbe Rufzeichen hat sich an anderer Stelle angemeldet.',
                          'The same call logged in somewhere else.',
                          'Dezelfde roepnaam heeft zich elders aangemeld.',
                          'Le même indicatif s\'est connecté ailleurs.',
                          'Stejná značka se přihlásila jinde.',
                          'Ten sam znak zalogował się gdzie indziej.',
                          'O mesmo indicativo entrou noutro lugar.',
                          'Lo stesso nominativo ha effettuato l\'accesso altrove.',
                          'Тот же позывной вошёл в другом месте.',
                          'Той самий позивний увійшов в іншому місці.',
                          'El mismo indicativo ha entrado en otro lugar.'),
    'rcon_why_unavailable': ('Die Station hat den Fernzugang beendet oder fährt herunter.',
                             'The station ended remote access or is shutting down.',
                             'Het station heeft de toegang op afstand beëindigd of sluit af.',
                             'La station a arrêté l\'accès distant ou s\'arrête.',
                             'Stanice ukončila vzdálený přístup nebo se vypíná.',
                             'Stacja zakończyła zdalny dostęp lub się wyłącza.',
                             'A estação terminou o acesso remoto ou está a desligar.',
                             'La stazione ha terminato l\'accesso remoto o si sta spegnendo.',
                             'Станция завершила удалённый доступ или выключается.',
                             'Станція завершила віддалений доступ або вимикається.',
                             'La estación terminó el acceso remoto o se está apagando.'),
    'rcon_why_resume_misuse': ('Die Anmeldung wurde aus Sicherheitsgründen beendet (Wiederaufnahme ungültig). Bitte '
                               'neu anmelden; der Sysop der Station wurde informiert.',
                               'The login was ended for security reasons (invalid resume). Please log in again; the '
                               'sysop of the station was notified.',
                               'De aanmelding is om veiligheidsredenen beëindigd (ongeldige hervatting). Meld u '
                               'opnieuw aan; de sysop van het station is ingelicht.',
                               'La session a été fermée pour raisons de sécurité (reprise invalide). Reconnectez-vous ; '
                               'le sysop de la station a été informé.',
                               'Přihlášení bylo ukončeno z bezpečnostních důvodů (neplatné obnovení). Přihlaste se '
                               'znovu; sysop stanice byl informován.',
                               'Logowanie zakończono ze względów bezpieczeństwa (nieprawidłowe wznowienie). Zaloguj '
                               'się ponownie; sysop stacji został powiadomiony.',
                               'A sessão foi terminada por razões de segurança (retoma inválida). Ligue-se de novo; o '
                               'sysop da estação foi avisado.',
                               'L\'accesso è stato chiuso per motivi di sicurezza (ripresa non valida). Accedere di '
                               'nuovo; il sysop della stazione è stato avvisato.',
                               'Вход завершён по соображениям безопасности (недопустимое возобновление). Войдите '
                               'снова; сисоп станции уведомлён.',
                               'Вхід завершено з міркувань безпеки (недійсне відновлення). Увійдіть знову; сисопа '
                               'станції повідомлено.',
                               'La sesión se cerró por seguridad (reanudación no válida). Inicie sesión de nuevo; el '
                               'sysop de la estación ha sido avisado.'),
    'rcon_why_cert': ('Das Zertifikat der Station hat sich geändert. Ein Klick öffnet ein neues Fenster; dort den '
                      'Fingerabdruck mit dem Sysop vergleichen.',
                      'The certificate of the station changed. A click opens a new window; compare the fingerprint '
                      'with the sysop there.',
                      'Het certificaat van het station is gewijzigd. Een klik opent een nieuw venster; vergelijk daar '
                      'de vingerafdruk met de sysop.',
                      'Le certificat de la station a changé. Un clic ouvre une nouvelle fenêtre ; comparez-y '
                      'l\'empreinte avec le sysop.',
                      'Certifikát stanice se změnil. Klik otevře nové okno; tam porovnejte otisk se sysopem.',
                      'Certyfikat stacji się zmienił. Kliknięcie otwiera nowe okno; tam porównaj odcisk z sysopem.',
                      'O certificado da estação mudou. Um clique abre uma nova janela; compare lá a impressão '
                      'digital com o sysop.',
                      'Il certificato della stazione è cambiato. Un clic apre una nuova finestra; lì confronta '
                      'l\'impronta con il sysop.',
                      'Сертификат станции изменился. Щелчок открывает новое окно; сверьте там отпечаток с сисопом.',
                      'Сертифікат станції змінився. Клік відкриває нове вікно; звірте там відбиток із сисопом.',
                      'El certificado de la estación cambió. Un clic abre una ventana nueva; compare allí la huella '
                      'con el sysop.'),
    'rcon_why_other': ('Die Anmeldung ist beendet.', 'The login has ended.', 'De aanmelding is beëindigd.',
                       'La session est terminée.', 'Přihlášení skončilo.', 'Logowanie zakończone.',
                       'A sessão terminou.', 'L\'accesso è terminato.', 'Вход завершён.', 'Вхід завершено.',
                       'La sesión ha terminado.'),
    # ---- status line entry and its tooltip
    'rcon_st_connecting': ('verbinde', 'connecting', 'verbinden', 'connexion', 'připojuji', 'łączenie', 'a ligar',
                           'connessione', 'подключение', 'підключення', 'conectando'),
    'rcon_st_connected': ('verbunden', 'connected', 'verbonden', 'connecté', 'připojeno', 'połączono', 'ligado',
                          'connesso', 'подключено', 'підключено', 'conectado'),
    'rcon_st_events_lost': ('Ereignisse holen neu an', 'events reconnecting', 'gebeurtenissen opnieuw',
                            'événements en reprise', 'události znovu', 'zdarzenia ponownie', 'eventos a religar',
                            'eventi in ripresa', 'события переподключаются', 'події перепідключаються',
                            'eventos reconectando'),
    'rcon_st_resuming': ('nimmt wieder auf – nur lesbar', 'resuming - read only', 'hervat – alleen lezen',
                         'reprise – lecture seule', 'obnovuji – jen čtení', 'wznawianie – tylko odczyt',
                         'a retomar – só leitura', 'ripresa – sola lettura', 'возобновление – только чтение',
                         'відновлення – лише читання', 'reanudando – solo lectura'),
    'rcon_st_lost': ('getrennt – nur lesbar', 'disconnected - read only', 'verbroken – alleen lezen',
                     'déconnecté – lecture seule', 'odpojeno – jen čtení', 'rozłączono – tylko odczyt',
                     'desligado – só leitura', 'disconnesso – sola lettura', 'отключено – только чтение',
                     'відключено – лише читання', 'desconectado – solo lectura'),
    'rcon_st_closed': ('abgemeldet', 'logged out', 'afgemeld', 'déconnecté', 'odhlášeno', 'wylogowano',
                       'sessão terminada', 'disconnesso', 'вышли', 'вийшли', 'sesión cerrada'),
    'rcon_role_admin': ('admin', 'admin', 'admin', 'admin', 'admin', 'admin', 'admin', 'admin', 'админ', 'адмін',
                        'admin'),
    'rcon_role_operator': ('Bediener', 'operator', 'operator', 'opérateur', 'operátor', 'operator', 'operador',
                           'operatore', 'оператор', 'оператор', 'operador'),
    'rcon_role_viewer': ('Zuschauer', 'viewer', 'kijker', 'spectateur', 'divák', 'widz', 'espectador', 'spettatore',
                         'зритель', 'глядач', 'espectador'),
    'rcon_sys_on': ('an', 'on', 'aan', 'activé', 'zapnuto', 'włączony', 'ligado', 'attivo', 'вкл.', 'увімк.',
                    'activado'),
    'rcon_sys_off': ('aus', 'off', 'uit', 'désactivé', 'vypnuto', 'wyłączony', 'desligado', 'spento', 'выкл.',
                     'вимк.', 'desactivado'),
    'rcon_tip': ('Fern-GUI: {} an {}\nRolle: {}\nSystemzugriff: {}\nZustand: {}\nKlick: Verbindungsdialog',
                 'Remote GUI: {} at {}\nRole: {}\nSystem access: {}\nState: {}\nClick: connect dialog',
                 'GUI op afstand: {} op {}\nRol: {}\nSysteemtoegang: {}\nToestand: {}\nKlik: verbindingsvenster',
                 'GUI distante : {} sur {}\nRôle : {}\nAccès système : {}\nÉtat : {}\nClic : dialogue de connexion',
                 'Vzdálené GUI: {} na {}\nRole: {}\nSystémový přístup: {}\nStav: {}\nKlik: dialog připojení',
                 'Zdalne GUI: {} na {}\nRola: {}\nDostęp systemowy: {}\nStan: {}\nKlik: okno połączenia',
                 'GUI remota: {} em {}\nPapel: {}\nAcesso ao sistema: {}\nEstado: {}\nClique: janela de ligação',
                 'GUI remota: {} su {}\nRuolo: {}\nAccesso di sistema: {}\nStato: {}\nClic: finestra di connessione',
                 'Удалённый GUI: {} на {}\nРоль: {}\nСистемный доступ: {}\nСостояние: {}\nЩелчок: окно подключения',
                 'Віддалений GUI: {} на {}\nРоль: {}\nСистемний доступ: {}\nСтан: {}\nКлік: вікно підключення',
                 'GUI remota: {} en {}\nRol: {}\nAcceso al sistema: {}\nEstado: {}\nClic: ventana de conexión'),
    # ---- refusals of the core (core/ui_port/commands.refusal_key)
    'rcon_chan_write_denied': (
        'Nur ein admin darf diese Verbindung bedienen (Verbindung von admin, Forward oder Sysop).',
        'Only an admin may use this connection (a connection of admin, forward or sysop).',
        'Alleen een admin mag deze verbinding bedienen (verbinding van admin, forward of sysop).',
        'Seul un admin peut utiliser cette connexion (connexion d’un admin, d’un forward ou du sysop).',
        'Toto spojení smí obsluhovat jen admin (spojení admina, forwardu nebo sysopa).',
        'Tylko admin może obsługiwać to połączenie (połączenie admina, forwardu lub sysopa).',
        'Só um admin pode usar esta ligação (ligação de admin, forward ou sysop).',
        'Solo un admin può usare questa connessione (connessione di admin, forward o sysop).',
        'Это соединение может обслуживать только admin (соединение admin, форварда или сисопа).',
        'Це з’єднання може обслуговувати лише admin (з’єднання admin, форварду або сисопа).',
        'Solo un admin puede usar esta conexión (conexión de admin, forward o sysop).'),
    # PRIO 108 (core/ui_port/net_chan.py): the remote limit of an operator (bytes per second, commands per minute)
    'rcon_chan_send_limit': (
        'Zu viel auf einmal von der Fern-GUI: kurz warten, dann weiter.',
        'Too much at once from the remote GUI: wait a moment, then go on.',
        'Te veel tegelijk vanuit de remote-GUI: even wachten, dan verder.',
        'Trop d’un coup depuis la GUI distante : attendez un instant, puis continuez.',
        'Z dálkového GUI příliš mnoho najednou: chvíli počkejte a pokračujte.',
        'Za dużo naraz ze zdalnego GUI: chwilę poczekaj, potem dalej.',
        'Demasiado de uma vez a partir da GUI remota: espere um momento e continue.',
        'Troppo in una volta dalla GUI remota: attendi un momento, poi continua.',
        'Слишком много сразу из удалённого GUI: подождите немного, затем продолжайте.',
        'Забагато одразу з віддаленого GUI: зачекайте трохи, потім продовжуйте.',
        'Demasiado a la vez desde la GUI remota: espera un momento y sigue.'),
    'rcon_chan_not_readable': (
        'Dieser Kanal ist für die Fern-GUI nicht frei (keine eigene Verbindung mehr).',
        'This channel is not open to the remote GUI (no own connection any more).',
        'Dit kanaal is niet vrij voor de remote-GUI (geen eigen verbinding meer).',
        'Ce canal n’est pas ouvert à la GUI distante (plus de connexion propre).',
        'Tento kanál není pro dálkové GUI volný (už žádné vlastní spojení).',
        'Ten kanał nie jest dostępny dla zdalnego GUI (brak własnego połączenia).',
        'Este canal não está livre para a GUI remota (já não há ligação própria).',
        'Questo canale non è libero per la GUI remota (nessuna connessione propria).',
        'Этот канал недоступен для удалённого GUI (больше нет своего соединения).',
        'Цей канал недоступний для віддаленого GUI (більше немає власного зʼєднання).',
        'Este canal no está libre para la GUI remota (ya no hay conexión propia).'),
    # ---- GUI (gui/guiMain/chan_refusal.py): a channel command local only below admin, refused before it runs
    'rcon_chan_local_only': (     # PRIO 108 d: writing, connecting ... reach the net now; the setters do not
        'Aus der Fern-GUI nur als admin: T2, MaxFrame, PacLen und weitere Einstellungen der Verbindung.',
        'From the remote GUI only as admin: T2, MaxFrame, PacLen and other settings of the connection.',
        'Vanuit de GUI op afstand alleen als admin: T2, MaxFrame, PacLen en andere instellingen van de verbinding.',
        'Depuis la GUI distante seulement en admin : T2, MaxFrame, PacLen et autres réglages de la connexion.',
        'Ze vzdáleného GUI jen jako admin: T2, MaxFrame, PacLen a další nastavení spojení.',
        'Ze zdalnego GUI tylko jako admin: T2, MaxFrame, PacLen i inne ustawienia połączenia.',
        'Na GUI remota só como admin: T2, MaxFrame, PacLen e outras definições da ligação.',
        'Dalla GUI remota solo come admin: T2, MaxFrame, PacLen e altre impostazioni della connessione.',
        'Из удалённого GUI только как admin: T2, MaxFrame, PacLen и другие настройки соединения.',
        'З віддаленого GUI лише як admin: T2, MaxFrame, PacLen та інші налаштування зʼєднання.',
        'Desde la GUI remota solo como admin: T2, MaxFrame, PacLen y otros ajustes de la conexión.'),
    # ---- GUI (gui/guiMain/frames/guiMain_PreTxtFrame.py, PRIO 117): Enter in the input field, the text not sent
    'pre_not_sent_no_link': (
        'Nicht gesendet: Kanal {ch} hat keine Verbindung. Der Text bleibt im Vorschreibfenster.',
        'Not sent: channel {ch} has no connection. The text stays in the input window.',
        'Niet verzonden: kanaal {ch} heeft geen verbinding. De tekst blijft in het invoervenster.',
        'Non envoyé : le canal {ch} n’a pas de connexion. Le texte reste dans la fenêtre de saisie.',
        'Neodesláno: kanál {ch} nemá spojení. Text zůstává v okně pro psaní.',
        'Nie wysłano: kanał {ch} nie ma połączenia. Tekst zostaje w oknie wpisywania.',
        'Não enviado: o canal {ch} não tem ligação. O texto fica na janela de escrita.',
        'Non inviato: il canale {ch} non ha connessione. Il testo resta nella finestra di scrittura.',
        'Не отправлено: у канала {ch} нет соединения. Текст остаётся в окне ввода.',
        'Не надіслано: канал {ch} не має зʼєднання. Текст лишається у вікні введення.',
        'No enviado: el canal {ch} no tiene conexión. El texto queda en la ventana de escritura.'),
    'pre_not_sent_why': (
        'Nicht gesendet (Kanal {ch}): {why}. Der Text bleibt im Vorschreibfenster, Enter sendet ihn erneut.',
        'Not sent (channel {ch}): {why}. The text stays in the input window, Enter sends it again.',
        'Niet verzonden (kanaal {ch}): {why}. De tekst blijft in het invoervenster, Enter verzendt hem opnieuw.',
        'Non envoyé (canal {ch}) : {why}. Le texte reste dans la fenêtre de saisie, Entrée le renvoie.',
        'Neodesláno (kanál {ch}): {why}. Text zůstává v okně pro psaní, Enter jej odešle znovu.',
        'Nie wysłano (kanał {ch}): {why}. Tekst zostaje w oknie wpisywania, Enter wyśle go ponownie.',
        'Não enviado (canal {ch}): {why}. O texto fica na janela de escrita, Enter envia-o de novo.',
        'Non inviato (canale {ch}): {why}. Il testo resta nella finestra di scrittura, Invio lo rinvia.',
        'Не отправлено (канал {ch}): {why}. Текст остаётся в окне ввода, Enter отправит его снова.',
        'Не надіслано (канал {ch}): {why}. Текст лишається у вікні введення, Enter надішле його знову.',
        'No enviado (canal {ch}): {why}. El texto queda en la ventana de escritura, Intro lo envía de nuevo.'),
}

STR_TABLE_REMOTE = dict(_REMOTE)
# GUI-2-176 (R83): the texts of the lost login (band, titles, reconnect) in a file of their own
from cfg.string_tab_remote_lost import STR_TABLE_REMOTE_LOST  # noqa: E402
STR_TABLE_REMOTE.update(STR_TABLE_REMOTE_LOST)

__all__ = ['STR_TABLE_REMOTE']
