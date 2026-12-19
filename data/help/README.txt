# PoPT CLI help files (DEV-CLI). Format and rules:
#
#   data/help/<lang>/<key>.txt          help page of a command (key = command
#                                       name in lower case, C! = c_excl,
#                                       ? = shelp, L< = l_from ...)
#   data/help/<lang>/topics/<name>.txt  topic without a command (HELP <name>)
#   data/userdata/help/<lang>/...       sysop changes, same layout: they win
#                                       over the shipped files and survive
#                                       updates. Changes work without restart.
#
#   <lang> = de en nl fr cz pl pt it ru ua esp. Missing language -> en.
#   UTF-8, lines <= 79 characters, no tabs. '#' at the start = comment.
#   Marks at the start of a line:
#     @short <text>   one-liner (? <cmd>, HELP list)
#     @syntax <text>  syntax line, several allowed
#     @see a, b       see also
#     @sysop          following lines only for sysops (until @sub or end)
#     @sub <NAME>     sub topic: HELP <cmd> <NAME>
#   Command name, short form and access line are added by PoPT.
