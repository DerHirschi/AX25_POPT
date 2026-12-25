"""
RUN_COMMAND of the PRP admin (AdminSystemModule): the whitelist constants and the text helpers of the settings
field, without the admin module, its subprocess handling or the config (R61). Standard library only.
AdminSystemModule keeps every name as the same object (RUN_CMD_ALL, RUN_CMD_RISKY, RUN_CMD_REFUSED_EXT,
parse_whitelist_text, format_whitelist_text, risky_entries).
"""
import os

RUN_CMD_ALL = '*'
# Stehen diese in der Whitelist, ist faktisch jeder Befehl erlaubt (Argumente sind frei).
# Nur ein Warnhinweis für die Einstellungen, nicht vollständig.
RUN_CMD_RISKY = frozenset({
    'sh', 'bash', 'dash', 'zsh', 'ksh', 'csh', 'tcsh', 'fish', 'busybox', 'cmd', 'cmd.exe',
    'powershell', 'powershell.exe', 'pwsh', 'python', 'python3', 'python2', 'perl', 'ruby', 'php',
    'node', 'lua', 'tclsh', 'wish', 'awk', 'gawk', 'mawk', 'sed', 'env', 'find', 'xargs', 'sudo',
    'su', 'doas', 'nohup', 'timeout', 'nice', 'ionice', 'strace', 'gdb', 'vi', 'vim', 'less',
    'more', 'man', 'git', 'tar', 'zip', 'rsync', 'ssh', 'scp', 'curl', 'wget', 'nc', 'socat',
    'docker', 'systemctl', 'crontab', 'at', 'make', 'cp', 'mv', 'dd', 'tee', 'install', 'chmod',
    'ld.so', 'setsid', 'stdbuf', 'chroot', 'nsenter', 'unshare', 'script', 'expect', 'watch',
    'pkexec', 'runuser', 'openssl', 'rm', 'ln', 'kill', 'pkill', 'killall',
})
RUN_CMD_REFUSED_EXT = ('.bat', '.cmd')      # Windows runs them via cmd.exe: arguments injectable


def parse_whitelist_text(text: str) -> list:
    """ Settings field -> list. Separated by spaces, "df -h" in double quotes = one entry
    (exact command line). Backslashes stay (Windows paths). """
    entries, cur, quoted, has = [], [], False, False
    for c in str(text or ''):
        if c == '"':
            quoted, has = not quoted, True
        elif c.isspace() and not quoted:
            if has and ''.join(cur).strip():
                entries.append(' '.join(''.join(cur).split()))
            cur, has = [], False
        else:
            cur.append(c)
            has = True
    if ''.join(cur).strip():
        entries.append(' '.join(''.join(cur).split()))
    return entries


def format_whitelist_text(entries) -> str:
    """ list -> settings field (entries with spaces in double quotes) """
    return ' '.join(f'"{e}"' if any(c.isspace() for c in str(e)) else str(e) for e in entries or [])


def risky_entries(whitelist) -> list:
    """ Einträge, die faktisch alles freigeben ('*', Shells, Interpreter, Werkzeuge mit Befehlsausführung) """
    risky = []
    for w in whitelist:
        if any(c.isspace() for c in str(w)):
            continue        # exakte Befehlszeile: gibt keine anderen Argumente frei
        prog = os.path.basename(str(w).replace('\\', '/')).lower()
        if w == RUN_CMD_ALL or prog in RUN_CMD_RISKY or prog.startswith(('python', 'ld-linux')) \
                or prog.endswith(RUN_CMD_REFUSED_EXT):
            risky.append(w)
    return risky
