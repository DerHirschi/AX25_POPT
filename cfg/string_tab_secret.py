"""
Texts of the masked secrets of the remote GUI (Fern-GUI S4 secret_read, doc/protokolle/fern_gui.md 5.1 / 8). Each key:
(DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP), the order of the language index. Merged into STR_TABLE by
cfg/string_tab.py.
"""

_SECRET = {
    'secret_show': ('Anzeigen', 'Show', 'Tonen', 'Afficher', 'Zobrazit', 'Pokaż', 'Mostrar', 'Mostra',
                    'Показать', 'Показати', 'Mostrar'),
    'secret_hide': ('Verbergen', 'Hide', 'Verbergen', 'Masquer', 'Skrýt', 'Ukryj', 'Ocultar', 'Nascondi',
                    'Скрыть', 'Сховати', 'Ocultar'),
    'secret_tip': ('Über das Netz verdeckt. „Anzeigen“ fragt die Station; das wird dort protokolliert.',
                   'Hidden over the network. "Show" asks the station; it is logged there.',
                   'Verborgen via het netwerk. "Tonen" vraagt het station; dat wordt daar gelogd.',
                   'Masqué sur le réseau. « Afficher » le demande à la station ; c’est journalisé là-bas.',
                   'Přes síť skryto. „Zobrazit“ se zeptá stanice; tam se to zaznamená.',
                   'Ukryte w sieci. „Pokaż” pyta stację; tam jest to zapisywane.',
                   'Oculto na rede. "Mostrar" pergunta à estação; isso fica registado lá.',
                   'Nascosto in rete. "Mostra" lo chiede alla stazione; lì viene registrato.',
                   'Скрыто в сети. «Показать» спрашивает станцию; там это записывается.',
                   'Приховано в мережі. «Показати» питає станцію; там це записується.',
                   'Oculto en la red. "Mostrar" lo pide a la estación; allí queda registrado.'),
    'secret_step_up_title': ('Passwort erneut nötig', 'Password needed again', 'Wachtwoord opnieuw nodig',
                             'Mot de passe à nouveau requis', 'Znovu je třeba heslo', 'Ponownie wymagane hasło',
                             'Palavra-passe necessária de novo', 'Password di nuovo necessaria',
                             'Снова нужен пароль', 'Знову потрібен пароль', 'Se necesita de nuevo la contraseña'),
    'secret_step_up': ('Die Station zeigt Geheimnisse erst nach erneuter Eingabe des GUI-Passworts '
                       '(gilt 10 Minuten).',
                       'The station shows secrets only after the GUI password is entered again (valid 10 minutes).',
                       'Het station toont geheimen pas nadat het GUI-wachtwoord opnieuw is ingevoerd '
                       '(10 minuten geldig).',
                       'La station n’affiche les secrets qu’après une nouvelle saisie du mot de passe GUI '
                       '(valable 10 minutes).',
                       'Stanice ukáže tajné údaje až po novém zadání hesla GUI (platí 10 minut).',
                       'Stacja pokaże sekrety dopiero po ponownym podaniu hasła GUI (ważne 10 minut).',
                       'A estação só mostra segredos depois de voltar a introduzir a palavra-passe da GUI '
                       '(válido 10 minutos).',
                       'La stazione mostra i segreti solo dopo aver reinserito la password della GUI '
                       '(valida 10 minuti).',
                       'Станция покажет секреты только после повторного ввода пароля GUI (действует 10 минут).',
                       'Станція покаже секрети лише після повторного введення пароля GUI (діє 10 хвилин).',
                       'La estación muestra secretos solo tras volver a introducir la contraseña de la GUI '
                       '(válida 10 minutos).'),
    'secret_refused': ('Die Station zeigt das nicht (Rolle zu niedrig oder mehr als 30 Abfragen in der Stunde).',
                       'The station does not show it (role too low or more than 30 reads in an hour).',
                       'Het station toont dit niet (rol te laag of meer dan 30 opvragingen per uur).',
                       'La station ne l’affiche pas (rôle trop bas ou plus de 30 lectures par heure).',
                       'Stanice to neukáže (příliš nízká role nebo více než 30 dotazů za hodinu).',
                       'Stacja tego nie pokaże (za niska rola lub ponad 30 odczytów na godzinę).',
                       'A estação não mostra isto (função demasiado baixa ou mais de 30 leituras por hora).',
                       'La stazione non lo mostra (ruolo troppo basso o più di 30 letture all’ora).',
                       'Станция этого не покажет (роль слишком низкая или больше 30 запросов в час).',
                       'Станція цього не покаже (роль занизька або понад 30 запитів на годину).',
                       'La estación no lo muestra (rol demasiado bajo o más de 30 lecturas por hora).'),
    'secret_failed': ('Nicht angezeigt: keine Antwort der Station.', 'Not shown: no answer from the station.',
                      'Niet getoond: geen antwoord van het station.', 'Non affiché : pas de réponse de la station.',
                      'Nezobrazeno: stanice neodpověděla.', 'Nie pokazano: brak odpowiedzi stacji.',
                      'Não mostrado: sem resposta da estação.', 'Non mostrato: nessuna risposta dalla stazione.',
                      'Не показано: нет ответа станции.', 'Не показано: станція не відповіла.',
                      'No mostrado: sin respuesta de la estación.'),
    'secret_step_up_pw': ('GUI-Passwort', 'GUI password', 'GUI-wachtwoord', 'Mot de passe GUI', 'Heslo GUI',
                          'Hasło GUI', 'Palavra-passe da GUI', 'Password della GUI', 'Пароль GUI', 'Пароль GUI',
                          'Contraseña de la GUI'),
    'secret_step_up_send': ('Bestätigen', 'Confirm', 'Bevestigen', 'Confirmer', 'Potvrdit', 'Potwierdź',
                            'Confirmar', 'Conferma', 'Подтвердить', 'Підтвердити', 'Confirmar'),
    'secret_cancel': ('Abbrechen', 'Cancel', 'Annuleren', 'Annuler', 'Zrušit', 'Anuluj', 'Cancelar', 'Annulla',
                      'Отмена', 'Скасувати', 'Cancelar'),
    'secret_step_up_failed': ('Passwort nicht angenommen.', 'Password not accepted.', 'Wachtwoord niet aanvaard.',
                              'Mot de passe refusé.', 'Heslo nebylo přijato.', 'Hasło nie zostało przyjęte.',
                              'Palavra-passe não aceite.', 'Password non accettata.', 'Пароль не принят.',
                              'Пароль не прийнято.', 'Contraseña no aceptada.'),
}

STR_TABLE_SECRET = dict(_SECRET)

__all__ = ['STR_TABLE_SECRET']
