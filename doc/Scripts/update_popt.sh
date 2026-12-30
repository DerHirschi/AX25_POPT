#!/bin/bash
# AX25_PoPT update script (DE/EN).
#
# install_popt.sh copies this file to update_popt.sh in the PoPT folder. After every successful update the copy
# is refreshed from doc/Scripts/update_popt.sh, so fixes reach existing installations.
#
# Usage:  ./update_popt.sh [master|ai-dev]      (without an argument it asks)
#
# Order (nothing is changed before git has succeeded):
#   1. checks (PoPT not running, git repository, no local changes in tracked files, Python >= 3.8)
#   2. backup of the user data in data/ -> backups/popt_data_<time>.tgz (mode 600, the last 5 are kept);
#      data/help, data/image and data/sound come from git and are not in it (own files there neither,
#      git does not delete them)
#   3. git fetch + switch + merge --ff-only           -> on any error: stop, venv untouched
#   4. Python packages into the existing venv          (new venv only if the Python version changed)
#   5. clean up old venv_backup_* folders of the former update script, refresh menu entry and this copy
#
# The whole script runs inside main(): bash reads it completely before git may replace this file.

DEFAULT_LANG=en    # set to de by install_popt_de.sh
REPO_URL="https://github.com/DerHirschi/AX25_POPT.git"      # fixed, as in install_popt.sh (PRIO 166)

# popt_running_here DIR: 0 if a PoPT of this folder runs (PRIO 194: a PoPT of a second install in another
# folder must not block the update). Its own lock data/popt.lock (held while PoPT runs, core/instance_lock.py);
# a PoPT process started from DIR (working folder DIR, or DIR/PoPT*.py on its command line);
# popt.service whose ExecStart names DIR or whose WorkingDirectory is DIR (the service runs in /opt/popt/run, its code is in /opt/popt/app).
popt_running_here() {     # popt_running_here DIR [UNIT]  (UNIT: popt or popt-<instance>, default popt)
    local dir="$1" unit="${2:-popt}" pid cmd exe
    # locked or not readable (other user, 0600) = running; without flock the same with Python (SECURITY-30)
    if [ -f "$dir/data/popt.lock" ]; then
        if command -v flock >/dev/null 2>&1; then
            flock -n "$dir/data/popt.lock" true 2>/dev/null || return 0
        else
            python3 -I -c 'import fcntl,sys;f=open(sys.argv[1],"rb");fcntl.flock(f,fcntl.LOCK_EX|fcntl.LOCK_NB)' \
                "$dir/data/popt.lock" 2>/dev/null || return 0
        fi
    fi
    for pid in $(pgrep -f 'PoPT(_core)?\.py( |$)' 2>/dev/null); do
        [ "$(readlink -f "/proc/$pid/cwd" 2>/dev/null)" = "$dir" ] && return 0
        cmd="$(tr '\0' ' ' < "/proc/$pid/cmdline" 2>/dev/null)"
        case "$cmd" in *"$dir/PoPT"*) return 0 ;; esac
    done
    if systemctl is-active --quiet "$unit.service" 2>/dev/null; then
        exe="$(systemctl show -p ExecStart --value "$unit.service" 2>/dev/null)"
        # unknown start line: careful, count it as running
        [ -z "$exe" ] && return 0
        case "$exe" in *"$dir/PoPT"*) return 0 ;; esac
        [ "$(readlink -f "$(systemctl show -p WorkingDirectory --value "$unit.service" 2>/dev/null)" 2>/dev/null)" = "$dir" ] \
            && return 0
    fi
    return 1
}

PAHO_REQ='paho-mqtt>=2.1,<2.2'      # = install_popt.sh (POPT_MQTT=1), the pin of mqtt_client/paho_check

mqtt_on_in_cfg() {      # mqtt_on_in_cfg PYTHON: rc 0 MQTT on in data/popt_cfg.popt, 1 off, 2 not readable here
    # a restricted unpickler: plain values only (no class of the file is ever built - nothing of it runs)
    "$1" -I -c '
import pickle, sys
OK = {("builtins", "set"), ("builtins", "frozenset"), ("__builtin__", "set"), ("__builtin__", "frozenset"),
      ("datetime", "datetime"), ("datetime", "date"),
      ("datetime", "time"), ("datetime", "timedelta"), ("collections", "OrderedDict")}
class Plain(pickle.Unpickler):
    def find_class(self, module, name):
        if (module, name) in OK:
            return super().find_class(module, name)
        raise pickle.UnpicklingError("not plain")
try:
    with open("data/popt_cfg.popt", "rb") as f:
        cfg = Plain(f).load()
except FileNotFoundError:
    sys.exit(1)
except Exception:
    sys.exit(2)
mqtt = cfg.get("mqtt_cfg") if isinstance(cfg, dict) else None
sys.exit(0 if isinstance(mqtt, dict) and mqtt.get("enabled") is True else 1)
' 2>/dev/null
}

mqtt_paho() {   # mqtt_paho PYTHON WANTED: R83 - paho-mqtt kept only when .popt_install says POPT_MQTT=1
    local py="$1" want="$2" rc=0
    if [ "$want" = 1 ]; then
        t "📦 MQTT / Home Assistant: $PAHO_REQ ..." "📦 MQTT / Home Assistant: $PAHO_REQ ..."
        "$py" -m pip install --upgrade "$PAHO_REQ" || t "⚠️ paho-mqtt could not be installed - MQTT will not start." \
                                                         "⚠️ paho-mqtt ließ sich nicht installieren - MQTT startet nicht."
        return 0
    fi
    "$py" -I -c 'import paho.mqtt.client' >/dev/null 2>&1 && return 0
    mqtt_on_in_cfg "$py" || rc=$?
    [ "$rc" = 1 ] && return 0
    echo ""
    if [ "$rc" = 0 ]; then
        t "⚠️⚠️ MQTT is switched on, but paho-mqtt is missing in the venv - MQTT will NOT start." \
          "⚠️⚠️ MQTT ist eingeschaltet, aber paho-mqtt fehlt im venv - MQTT startet NICHT."
    else
        t "⚠️ paho-mqtt is missing in the venv (the configuration could not be read here): if MQTT is on, it will not start." \
          "⚠️ paho-mqtt fehlt im venv (die Konfiguration ließ sich hier nicht lesen): ist MQTT an, startet es nicht."
    fi
    t "   Install it:  $py -m pip install '$PAHO_REQ'" "   Installieren:  $py -m pip install '$PAHO_REQ'"
    t "   Or answer the MQTT question of install_popt.sh with yes (then every update keeps it)." \
      "   Oder die MQTT-Frage von install_popt.sh mit Ja beantworten (dann hält jedes Update es nach)."
    return 0
}

main() {
    set -euo pipefail

    local lang="${POPT_LANG:-$DEFAULT_LANG}"
    t() {   # t <english> <german>
        if [ "$lang" = de ]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
    }
    ask() {     # ask <prompt>  -> REPLY (also works when started through a pipe)
        REPLY=""
        if [ -t 0 ]; then read -r -p "$1" REPLY || true
        elif [ -r /dev/tty ]; then read -r -p "$1" REPLY </dev/tty || true
        fi
    }

    local dir
    dir="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]}")")" && pwd)"
    cd "$dir"
    # started as doc/Scripts/update_popt.sh: work in the PoPT folder two levels up
    if [ ! -f PoPT.py ] && [ -f ../../PoPT.py ]; then cd ../..; dir="$(pwd)"; fi

    if [ "$(id -u)" -eq 0 ]; then
        t "❌ Please do not run as root (the files would then belong to root)." \
          "❌ Bitte nicht als root starten (die Dateien gehörten dann root)."
        exit 1
    fi
    if [ ! -f PoPT.py ] || ! git rev-parse --is-inside-work-tree >/dev/null 2>&1; then
        t "❌ $dir is not a PoPT git folder." "❌ $dir ist kein PoPT-Git-Ordner."
        exit 1
    fi

    t "🔄 Updating AX25_PoPT in $dir" "🔄 Aktualisiere AX25_PoPT in $dir"
    local current
    current="$(git branch --show-current)"
    t "Current branch: ${current:-?}" "Aktueller Branch: ${current:-?}"

    # PRIO 194: instance name of install_popt.sh (POPT_INSTANCE, a-z 0-9 -, max 16): unit popt-<name>, menu entry
    # ax25-popt-<name>.desktop; none = the default names. Only a valid line counts (read, never sourced).
    local inst="" unit=popt
    if [ -f .popt_install ]; then
        inst="$(sed -n 's/^POPT_INSTANCE=\([a-z0-9][a-z0-9-]\{0,15\}\)$/\1/p' .popt_install | tail -n 1)"
    fi
    case "$inst" in tun|xvfb|user|gui) inst="" ;; esac     # helper unit names, refused by install_popt.sh
    [ -n "$inst" ] && unit="popt-$inst"

    # 1. checks ------------------------------------------------------------------------------------
    # a running PoPT would get an inconsistent backup (SQLite) and could lose its venv
    if popt_running_here "$(pwd -P)" "$unit"; then
        t "❌ PoPT is running. Please close it first (service: sudo systemctl stop $unit) – nothing was changed." \
          "❌ PoPT läuft. Bitte erst beenden (Dienst: sudo systemctl stop $unit) – es wurde nichts geändert."
        exit 1
    fi
    if ! git diff --quiet || ! git diff --cached --quiet; then
        t "❌ Local changes in tracked files – nothing was changed. Save or undo them first:" \
          "❌ Lokale Änderungen an versionierten Dateien – es wurde nichts geändert. Bitte erst sichern oder verwerfen:"
        git status --short --untracked-files=no
        exit 1
    fi
    if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
        t "❌ Python 3.8 or newer is required (found: $(python3 -V 2>&1 || echo none))." \
          "❌ Python 3.8 oder neuer wird benötigt (gefunden: $(python3 -V 2>&1 || echo keins))."
        exit 1
    fi
    if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
        t "⚠️ $(python3 -V): works, 3.10 or newer is recommended." "⚠️ $(python3 -V): läuft, empfohlen ist 3.10 oder neuer."
    fi

    # PRIO 166: variant and branch of install_popt.sh - read line by line, never sourced, fixed values only
    local variant=full saved_branch="" mesh=0 mqtt=0 line key val
    if [ -f .popt_install ]; then
        while IFS= read -r line || [ -n "$line" ]; do
            key="${line%%=*}"; val="${line#*=}"
            case "$key=$val" in
                POPT_VARIANT=full|POPT_VARIANT=core|POPT_VARIANT=gui) variant="$val" ;;
                POPT_BRANCH=master|POPT_BRANCH=ai-dev) saved_branch="$val" ;;
                POPT_MESHTASTIC=1) mesh=1 ;;
                POPT_MQTT=1) mqtt=1 ;;
                POPT_INSTANCE=*) [ "$val" = "$inst" ] || t "⚠️ .popt_install: invalid POPT_INSTANCE ignored." "⚠️ .popt_install: ungültiger POPT_INSTANCE ignoriert." ;;
                ''|'#'*) ;;
                *) t "⚠️ .popt_install: line ignored (unknown key or value)." "⚠️ .popt_install: Zeile ignoriert (unbekannter Schlüssel oder Wert)." ;;
            esac
        done < .popt_install
    fi
    local req=requirements.txt
    case "$variant" in core) req=requirements-core.txt ;; gui) req=requirements-gui.txt ;; esac

    local branch="${1:-}"
    if [ -z "$branch" ]; then
        echo ""
        t "Which branch would you like to update to?" "Auf welchen Branch soll aktualisiert werden?"
        t "   1) master  (stable)" "   1) master  (stabil)"
        t "   2) ai-dev  (development)" "   2) ai-dev  (Entwicklung)"
        local def=""
        case "$saved_branch" in master) def=1 ;; ai-dev) def=2 ;; esac
        ask "   [1/2${def:+, Enter = $def}]: "
        case "${REPLY:-$def}" in
            1) branch=master ;;
            2) branch=ai-dev ;;
            *) t "❌ Invalid choice – nothing was changed." "❌ Ungültige Auswahl – es wurde nichts geändert."
               exit 1 ;;
        esac
    fi
    case "$branch" in
        master|ai-dev) ;;
        *) t "❌ Unknown branch '$branch' (master or ai-dev)." "❌ Unbekannter Branch '$branch' (master oder ai-dev)."
           exit 1 ;;
    esac
    if [ "$current" = ai-dev ] && [ "$branch" = master ]; then
        t "⚠️ ai-dev -> master is a downgrade. Newer data formats may not be readable by master;" \
          "⚠️ ai-dev -> master ist ein Downgrade. Neuere Datenformate kann master evtl. nicht lesen;"
        t "   the data backup below is the way back." "   die folgende Datensicherung ist der Weg zurück."
        ask "   Continue? [y/N]: "
        [[ "$REPLY" =~ ^[JjYy]$ ]] || { t "Cancelled." "Abgebrochen."; exit 1; }
    fi

    # 2. backup of the user data ---------------------------------------------------------------------
    local ts backup
    ts="$(date +%Y%m%d_%H%M%S)"
    local old_umask
    old_umask="$(umask)"
    umask 077          # the backup holds passwords (UserDB, configuration); only for the backup
    mkdir -p backups
    backup="backups/popt_data_${ts}.tgz"
    if [ -d data ]; then
        # data/help, data/image and data/sound come from git
        tar czf "$backup" --exclude='data/help' --exclude='data/image' --exclude='data/sound' data
        t "💾 Data backup: $dir/$backup" "💾 Datensicherung: $dir/$backup"
        # keep the last 5
        ls -1t backups/popt_data_*.tgz 2>/dev/null | tail -n +6 | while read -r old; do rm -f -- "$old"; done
    fi
    umask "$old_umask"

    # 3. git -----------------------------------------------------------------------------------------
    t "⬇️ Fetching $branch ..." "⬇️ Hole $branch ..."
    local origin
    origin="$(git remote get-url origin 2>/dev/null || true)"
    if [ "$origin" != "$REPO_URL" ]; then
        t "⚠️ This folder's origin is '$origin', not $REPO_URL. The update fetches from $REPO_URL only." \
          "⚠️ origin dieses Ordners ist '$origin', nicht $REPO_URL. Das Update holt nur von $REPO_URL."
        ask "   $(t 'Go on? [y/N]: ' 'Weiter? [j/N]: ')"
        if ! [[ "$REPLY" =~ ^[JjYy]$ ]]; then
            t "❌ Stopped – nothing was changed." "❌ Abgebrochen – es wurde nichts geändert."
            exit 1
        fi
    fi
    if ! git fetch "$REPO_URL" "+refs/heads/$branch:refs/remotes/origin/$branch"; then
        t "❌ git fetch failed (network? branch?) – code and venv unchanged." \
          "❌ git fetch fehlgeschlagen (Netz? Branch?) – Code und venv unverändert."
        exit 1
    fi
    if [ "$current" != "$branch" ]; then
        if git show-ref --verify --quiet "refs/heads/$branch"; then
            git switch "$branch"
        else
            git switch --track "origin/$branch"
        fi
    fi
    if ! git merge --ff-only "origin/$branch"; then
        t "❌ No fast-forward possible (local commits on $branch?) – venv unchanged." \
          "❌ Kein Fast-Forward möglich (lokale Commits auf $branch?) – venv unverändert."
        exit 1
    fi
    t "✅ Code is up to date ($branch, $(git rev-parse --short HEAD))." \
      "✅ Code ist aktuell ($branch, $(git rev-parse --short HEAD))."

    # 4. Python packages -----------------------------------------------------------------------------
    [ -f "$req" ] || req=requirements.txt       # an older version without the split files
    # optional Meshtastic add-on: from .popt_install, or an older install whose venv already has it
    # (checked here, before a venv rebuild removes the old venv)
    if [ "$mesh" != 1 ] && [ -x venv/bin/python ] && venv/bin/python -I -c 'import meshtastic' >/dev/null 2>&1; then
        mesh=1
    fi
    local mesh_txt=""
    if [ "$mesh" = 1 ]; then
        if [ -f requirements-meshtastic.txt ]; then
            mesh_txt=" + Meshtastic"
        else
            t "⚠️ requirements-meshtastic.txt not found - Meshtastic add-on skipped." \
              "⚠️ requirements-meshtastic.txt fehlt - Meshtastic-Zusatz übersprungen."
            mesh=0
        fi
    fi
    t "📦 Packages: $req ($variant)$mesh_txt" "📦 Pakete: $req ($variant)$mesh_txt"
    local sys_ver venv_ver=""
    sys_ver="$(python3 -c 'import sys; print("%d.%d" % sys.version_info[:2])')"
    if [ -x venv/bin/python ]; then
        venv_ver="$(venv/bin/python -c 'import sys; print("%d.%d" % sys.version_info[:2])' 2>/dev/null || true)"
    fi
    if [ "$venv_ver" = "$sys_ver" ]; then
        t "📦 Updating the Python packages in venv ..." "📦 Aktualisiere die Python-Pakete im venv ..."
        venv/bin/python -m pip install --upgrade pip
        venv/bin/python -m pip install --upgrade -r "$req"
        [ "$mesh" = 1 ] && venv/bin/python -m pip install --upgrade -r requirements-meshtastic.txt
    else
        t "📦 Building a new venv (Python ${venv_ver:-none} -> $sys_ver) ..." \
          "📦 Baue ein neues venv (Python ${venv_ver:-keins} -> $sys_ver) ..."
        rm -rf venv.new
        python3 -m venv venv.new
        venv.new/bin/python -m pip install --upgrade pip
        venv.new/bin/python -m pip install -r "$req"
        [ "$mesh" = 1 ] && venv.new/bin/python -m pip install -r requirements-meshtastic.txt
        rm -rf venv
        mv venv.new venv
    fi
    [ "$variant" = gui ] || mqtt_paho "$dir/venv/bin/python" "$mqtt"

    # 5. clean up, menu entry, refresh this copy ------------------------------------------------------
    local old
    for old in venv_backup_*; do
        [ -d "$old" ] || continue
        rm -rf -- "$old"
        t "🧹 Removed old $old" "🧹 Altes $old entfernt"
    done

    local apps="${XDG_DATA_HOME:-$HOME/.local/share}/applications/ax25-popt${inst:+-$inst}.desktop"
    if [ -f "$apps" ]; then
        local sdir
        sdir="$(printf '%s' "$dir" | sed 's/[\\|&]/\\&/g')"     # escape \ | & for sed
        sed -i "s|^Exec=.*|Exec=\"$sdir/start_popt.sh\"|" "$apps"
        if [ -f popt.png ]; then sed -i "s|^Icon=.*|Icon=$sdir/popt.png|" "$apps"; fi
        update-desktop-database "$(dirname "$apps")" 2>/dev/null || true
    fi

    if [ -f doc/Scripts/update_popt.sh ] && [ "$(readlink -f "${BASH_SOURCE[0]}")" != "$dir/doc/Scripts/update_popt.sh" ]; then
        local tmp
        tmp="$(mktemp "$dir/.update_popt.XXXXXX")"
        sed "s/^DEFAULT_LANG=.*/DEFAULT_LANG=$lang/" doc/Scripts/update_popt.sh > "$tmp"
        chmod +x "$tmp"
        mv -f "$tmp" "$dir/update_popt.sh"      # new file (new inode): the running copy is not touched
    fi

    echo ""
    t "🎉 Update complete! Start with ./start_popt.sh" "🎉 Update fertig! Start mit ./start_popt.sh"
    t "💡 Data backups: $dir/backups/ (the last 5 are kept)" "💡 Datensicherungen: $dir/backups/ (die letzten 5 bleiben)"
}

main "$@"; exit
