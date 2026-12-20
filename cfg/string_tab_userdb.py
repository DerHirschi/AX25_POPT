"""
DEV-UserDB texts, merged into cfg/string_tab.STR_TABLE.

Rights level editor (R1: U17 'guest' protected, U18 affected entries on rename/delete).
Order like STR_TABLE: DE, EN, NL, FR, CZ, PL, PT, IT, RU, UA, ESP (index 10).
"""

STR_TABLE_USERDB = {
    'error_level_guest_protected': (
        "Das Level 'guest' kann nicht gelöscht oder umbenannt werden (Rückfall für alle Rechteprüfungen).",
        "The level 'guest' cannot be deleted or renamed (fallback of all rights checks).",
        "Het niveau 'guest' kan niet worden verwijderd of hernoemd (terugval voor alle rechtencontroles).",
        "Le niveau 'guest' ne peut pas être supprimé ni renommé (repli de tous les contrôles de droits).",
        "Úroveň 'guest' nelze smazat ani přejmenovat (záloha pro všechny kontroly práv).",
        "Poziomu 'guest' nie można usunąć ani zmienić jego nazwy (rezerwa dla wszystkich kontroli praw).",
        "O nível 'guest' não pode ser excluído nem renomeado (alternativa de todas as verificações de direitos).",
        "Il livello 'guest' non può essere eliminato né rinominato (ripiego di tutti i controlli dei diritti).",
        "Уровень 'guest' нельзя удалить или переименовать (запасной для всех проверок прав).",
        "Рівень 'guest' не можна видалити чи перейменувати (запасний для всіх перевірок прав).",
        "El nivel 'guest' no se puede eliminar ni renombrar (respaldo de todas las comprobaciones de derechos).",
    ),
    'level_delete_affected': (
        "{} Einträge haben dieses Level und fallen danach auf 'guest' zurück:\n{}",
        "{} entries have this level and will fall back to 'guest':\n{}",
        "{} items hebben dit niveau en vallen daarna terug op 'guest':\n{}",
        "{} entrées ont ce niveau et passeront ensuite à 'guest' :\n{}",
        "{} záznamů má tuto úroveň a poté přejde na 'guest':\n{}",
        "{} wpisów ma ten poziom i potem wróci do 'guest':\n{}",
        "{} entradas têm este nível e passarão para 'guest':\n{}",
        "{} voci hanno questo livello e passeranno poi a 'guest':\n{}",
        "{} записей имеют этот уровень и затем перейдут на 'guest':\n{}",
        "{} записів мають цей рівень і потім перейдуть на 'guest':\n{}",
        "{} entradas tienen este nivel y pasarán después a 'guest':\n{}",
    ),
    'level_rename_affected': (
        "{} Einträge auf das neue Level umgestellt:\n{}",
        "{} entries changed to the new level:\n{}",
        "{} items naar het nieuwe niveau omgezet:\n{}",
        "{} entrées passées au nouveau niveau :\n{}",
        "{} záznamů převedeno na novou úroveň:\n{}",
        "{} wpisów przestawiono na nowy poziom:\n{}",
        "{} entradas mudadas para o novo nível:\n{}",
        "{} voci passate al nuovo livello:\n{}",
        "{} записей переведено на новый уровень:\n{}",
        "{} записів переведено на новий рівень:\n{}",
        "{} entradas cambiadas al nuevo nivel:\n{}",
    ),
}
