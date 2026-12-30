#!/bin/bash
# AX25_PoPT installer for Linux (desktop, server and Raspberry Pi) - PRIO 166.
#
# Variants: Full (core + GUI, default), Core only (station without GUI, optionally as a service), GUI only
# (remote GUI that connects to a PoPT core). Branch: master (stable, default) or ai-dev (development).
#
# Tested target: Debian, Ubuntu, Raspberry Pi OS (apt). The dnf/pacman/zypper branches are untested.
# Python 3.8 or newer (3.10+ recommended).
#
# install_popt.sh and install_popt_de.sh are identical except for the line INST_LANG=... below.
# Change both files in the same commit (or copy this file and set INST_LANG=de).
#
# Usage: run as a normal user (not root), in the folder where AX25_PoPT should be created,
#        or inside an existing PoPT folder (then that folder is used, no second clone).
#   --dry-run        show every command (also the sudo ones), change nothing
# Without questions (all optional; only these values are taken, anything else stops the script):
#   POPT_VARIANT=full|core|gui   POPT_BRANCH=master|ai-dev   POPT_SERVICE=A|B|N   POPT_SUDO=yes
#   POPT_MESHTASTIC=0|1 (full and core only: optional Meshtastic add-on from requirements-meshtastic.txt)
#   POPT_MQTT=0|1 (full and core only: optional paho-mqtt for MQTT / Home Assistant, "paho-mqtt>=2.1,<2.2")
#   POPT_INSTANCE=<name> (PRIO 194: a second PoPT on this computer, a-z 0-9 -, at most 16; empty = the default
#   names popt, /opt/popt, popt.service, ax25-popt.desktop; with a name: popt-<name>, /opt/popt-<name> ...)
#   (sudo never runs without a terminal unless POPT_SUDO=yes)

INST_LANG=de

set -euo pipefail

t() {   # t <english> <german>
    if [ "$INST_LANG" = de ]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
}
tty_open() { { : </dev/tty; } 2>/dev/null; }    # a controlling terminal exists (not only the device file)
have_tty() { [ -t 0 ] || tty_open; }
ask() {     # ask <prompt> -> REPLY (also works with "curl ... | bash"); empty without a terminal
    REPLY=""
    if [ -t 0 ]; then read -r -p "$1" REPLY || true
    elif tty_open; then read -r -p "$1" REPLY </dev/tty || true
    fi
}

DRY_RUN=0
for arg in "$@"; do
    case "$arg" in
        --dry-run) DRY_RUN=1 ;;
        *) t "❌ Unknown option: $arg (only --dry-run)" "❌ Unbekannte Option: $arg (nur --dry-run)"; exit 2 ;;
    esac
done

REPO_URL="https://github.com/DerHirschi/AX25_POPT.git"      # fixed: a changed remote is reported, never used
# awthemes 10.4.0: SHA-256 over the unpacked folder (sha256sum of all files, sorted by path, then sha256sum of
# that list). Taken from the existing, identical awthemes-10.4.0 folders of the developer installations.
AWT_NAME="awthemes-10.4.0"
AWT_URL="https://sourceforge.net/projects/tcl-awthemes/files/awthemes-10.4.0.zip/download"
AWT_TREE_SHA256="027b89d18ece41d77bd902254a972c2068d8279e86a963110364ad1ff99a2894"
SYS_DIR=/opt/popt           # root:root 0755 (the limits are app/ and run/); service way A: app/ (code + app/venv, yours, read-only for popt), run/ (working dir), run/data

# ---------------------------------------------------------------------------------------- helpers
q() { printf '%q ' "$@"; }
run() {     # run <cmd...>: a command that changes something; --dry-run only shows it
    if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] $(q "$@")"; return 0; fi
    "$@"
}
SUDO_OK=""
sudo_run() {    # sudo_run <what> <cmd...>: shows the command, asks once per step; never without a terminal
    local what="$1"; shift
    echo ""
    t "🔐 $what - needs sudo:" "🔐 $what - braucht sudo:"
    echo "     sudo $(q "$@")"
    if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] sudo $(q "$@")"; return 0; fi
    if [ "${POPT_SUDO:-}" != yes ]; then
        if ! have_tty; then
            t "❌ No terminal to ask: set POPT_SUDO=yes to allow sudo, or run the step by hand." \
              "❌ Kein Terminal zum Fragen: POPT_SUDO=yes setzen, um sudo zu erlauben, oder den Schritt von Hand ausführen."
            exit 1
        fi
        if [ "$SUDO_OK" != "$what" ]; then
            ask "   $(t 'Run it now? [Y/n]: ' 'Jetzt ausführen? [J/n]: ')"
            if [[ "$REPLY" =~ ^[NnQq] ]]; then
                t "❌ Not done - stopped. Nothing else was changed in this step." \
                  "❌ Nicht ausgeführt - abgebrochen. In diesem Schritt wurde sonst nichts geändert."
                exit 1
            fi
            SUDO_OK="$what"
        fi
    fi
    sudo "$@"
}
write_file() {  # write_file <path> <mode>  (content from stdin)
    local path="$1" mode="$2" body
    body="$(cat)"
    if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] write $path (mode $mode, $(printf '%s\n' "$body" | wc -l) lines)"; return 0; fi
    printf '%s\n' "$body" > "$path"
    chmod "$mode" "$path"
}
valid_instance() {  # valid_instance <name>: a-z 0-9 -, starts with a letter or digit, at most 16 (empty = default)
    # tun, xvfb, user, gui: names of the helper units popt-tun/-xvfb/-user.service, popt-gui.conf (SECURITY-31)
    [[ "$1" =~ ^[a-z0-9][a-z0-9-]{0,15}$ ]] || return 1
    case "$1" in tun|xvfb|user|gui) return 1 ;; esac
}
foreign_unit() {    # foreign_unit <unit file> <own path>: 0 if the unit exists and is not this instance's
    [ -f "$1" ] && ! grep -qF -- "$2" "$1"
}
choose() {  # choose <value> <allowed...> -> 0 when value is one of them (positive list, nothing else)
    local v="$1"; shift
    local a
    for a in "$@"; do [ "$v" = "$a" ] && return 0; done
    return 1
}
read_install_file() {   # .popt_install: read line by line, never sourced; only fixed keys with fixed values
    local file="$1" line key val
    [ -f "$file" ] || return 0
    while IFS= read -r line || [ -n "$line" ]; do
        case "$line" in ''|'#'*) continue ;; esac
        key="${line%%=*}"; val="${line#*=}"
        case "$key" in
            POPT_VARIANT) if choose "$val" full core gui; then SAVED_VARIANT="$val"; else BAD_LINES=1; fi ;;
            POPT_BRANCH)  if choose "$val" master ai-dev; then SAVED_BRANCH="$val"; else BAD_LINES=1; fi ;;
            POPT_MESHTASTIC) if choose "$val" 1; then SAVED_MESH=1; else BAD_LINES=1; fi ;;
            POPT_MQTT) if choose "$val" 1; then SAVED_MQTT=1; else BAD_LINES=1; fi ;;
            POPT_INSTANCE) if valid_instance "$val"; then SAVED_INSTANCE="$val"; else BAD_LINES=1; fi ;;
            *) BAD_LINES=1 ;;
        esac
    done < "$file"
    if [ "${BAD_LINES:-0}" = 1 ]; then
        t "⚠️ $file: lines with unknown keys or values were ignored (only POPT_VARIANT=full|core|gui, POPT_BRANCH=master|ai-dev, POPT_MESHTASTIC=1, POPT_MQTT=1, POPT_INSTANCE=<name>)." \
          "⚠️ $file: Zeilen mit unbekannten Schlüsseln oder Werten wurden ignoriert (nur POPT_VARIANT=full|core|gui, POPT_BRANCH=master|ai-dev, POPT_MESHTASTIC=1, POPT_MQTT=1, POPT_INSTANCE=<Name>)."
    fi
}

echo "🚀 AX25_PoPT – $(t 'installation for Linux' 'Installation für Linux')"
echo "=============================================="
[ "$DRY_RUN" = 1 ] && t "🧪 Dry run: commands are shown, nothing is changed." "🧪 Trockenlauf: Befehle werden gezeigt, nichts wird geändert."

# 0. not as root ------------------------------------------------------------------------------------
if [ "$(id -u)" -eq 0 ]; then
    t "❌ Please run as a normal user, not as root/sudo. sudo is only used where needed, after asking." \
      "❌ Bitte als normaler Benutzer starten, nicht als root/sudo. sudo wird nur wo nötig und nach Nachfrage benutzt."
    exit 1
fi

# 1. project folder (existing PoPT folder or a new clone) - found first, its .popt_install gives the defaults --
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]:-$0}")")" 2>/dev/null && pwd || pwd)"
EXISTING=1
if [ -f PoPT.py ]; then
    PROJECT_DIR="$(pwd)"
elif [ -f "$SCRIPT_DIR/../../PoPT.py" ]; then
    PROJECT_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"
elif [ -d AX25_PoPT ]; then
    PROJECT_DIR="$(pwd)/AX25_PoPT"
    if [ ! -f "$PROJECT_DIR/PoPT.py" ]; then
        t "❌ The folder $PROJECT_DIR exists but holds no PoPT. Rename it or start elsewhere." \
          "❌ Der Ordner $PROJECT_DIR existiert, enthält aber kein PoPT. Bitte umbenennen oder woanders starten."
        exit 1
    fi
else
    PROJECT_DIR="$(pwd)/AX25_PoPT"
    EXISTING=0
fi
SAVED_VARIANT=""; SAVED_BRANCH=""; SAVED_MESH=0; SAVED_MQTT=0; SAVED_INSTANCE=""
read_install_file "$PROJECT_DIR/.popt_install"

# 2. variant and branch -----------------------------------------------------------------------------
VARIANT="${POPT_VARIANT:-}"
if [ -n "$VARIANT" ]; then
    choose "$VARIANT" full core gui || { t "❌ POPT_VARIANT must be full, core or gui." "❌ POPT_VARIANT muss full, core oder gui sein."; exit 2; }
elif have_tty; then
    echo ""
    t "Which PoPT?" "Welches PoPT?"
    t "  1) Full: station with GUI (default)" "  1) Full: Station mit GUI (Standard)"
    t "  2) Core only: station without GUI (server, Raspberry Pi), optionally as a service" \
      "  2) Core-only: Station ohne GUI (Server, Raspberry Pi), auf Wunsch als Dienst"
    t "  3) GUI only: remote GUI for a PoPT on another computer" "  3) GUI-only: Fern-GUI für ein PoPT auf einem anderen Rechner"
    def=1; case "$SAVED_VARIANT" in core) def=2 ;; gui) def=3 ;; esac
    ask "   [1-3, Enter = $def]: "
    case "${REPLY:-$def}" in 1) VARIANT=full ;; 2) VARIANT=core ;; 3) VARIANT=gui ;;
        *) t "❌ Please answer 1, 2 or 3." "❌ Bitte 1, 2 oder 3 antworten."; exit 2 ;; esac
else
    VARIANT="${SAVED_VARIANT:-full}"
fi
BRANCH="${POPT_BRANCH:-}"
if [ -n "$BRANCH" ]; then
    choose "$BRANCH" master ai-dev || { t "❌ POPT_BRANCH must be master or ai-dev." "❌ POPT_BRANCH muss master oder ai-dev sein."; exit 2; }
elif have_tty; then
    echo ""
    t "Which version?" "Welche Version?"
    t "  1) master: stable (default)" "  1) master: stabil (Standard)"
    t "  2) ai-dev: development, newest functions, can have errors" "  2) ai-dev: Entwicklung, neueste Funktionen, kann Fehler haben"
    def=1; [ "$SAVED_BRANCH" = ai-dev ] && def=2
    ask "   [1-2, Enter = $def]: "
    case "${REPLY:-$def}" in 1) BRANCH=master ;; 2) BRANCH=ai-dev ;;
        *) t "❌ Please answer 1 or 2." "❌ Bitte 1 oder 2 antworten."; exit 2 ;; esac
else
    BRANCH="${SAVED_BRANCH:-master}"
fi
# optional Meshtastic add-on (port type MESHTASTIC, GPL-3.0, never bundled): full and core only, default no
MESH=0
if [ "$VARIANT" != gui ]; then
    if [ -n "${POPT_MESHTASTIC:-}" ]; then
        choose "$POPT_MESHTASTIC" 0 1 || { t "❌ POPT_MESHTASTIC must be 0 or 1." "❌ POPT_MESHTASTIC muss 0 oder 1 sein."; exit 2; }
        MESH="$POPT_MESHTASTIC"
    elif have_tty; then
        echo ""
        def=N; [ "$SAVED_MESH" = 1 ] && def=Y
        ask "$(t "Also install Meshtastic support? (y/N, Enter = $def): " "Meshtastic-Unterstützung zusätzlich installieren? (j/N, Enter = $def): ")"
        [[ "${REPLY:-$def}" =~ ^[JjYy]$ ]] && MESH=1
    else
        MESH="$SAVED_MESH"
    fi
fi
# optional paho-mqtt for MQTT / Home Assistant (R83, user decision: optional, offered here): full and core only,
# default no; the pin = mqtt_client/paho_check (2.1 is the last release for Python 3.8)
MQTT=0
PAHO_REQ='paho-mqtt>=2.1,<2.2'
if [ "$VARIANT" != gui ]; then
    if [ -n "${POPT_MQTT:-}" ]; then
        choose "$POPT_MQTT" 0 1 || { t "❌ POPT_MQTT must be 0 or 1." "❌ POPT_MQTT muss 0 oder 1 sein."; exit 2; }
        MQTT="$POPT_MQTT"
    elif have_tty; then
        echo ""
        def=N; [ "$SAVED_MQTT" = 1 ] && def=Y
        ask "$(t "MQTT / Home Assistant? (installs paho-mqtt) [y/N, Enter = $def]: " "MQTT / Home Assistant? (installiert paho-mqtt) [j/N, Enter = $def]: ")"
        [[ "${REPLY:-$def}" =~ ^[JjYy]$ ]] && MQTT=1
    else
        MQTT="$SAVED_MQTT"
    fi
fi
# instance name (PRIO 194): only for a second PoPT on this computer; empty = the default names (no migration)
if [ -n "${POPT_INSTANCE+x}" ]; then
    INSTANCE="$POPT_INSTANCE"
    [ -z "$INSTANCE" ] || valid_instance "$INSTANCE" || {
        t "❌ POPT_INSTANCE: only a-z, 0-9 and -, at most 16, starting with a letter or digit; not tun, xvfb, user, gui." \
          "❌ POPT_INSTANCE: nur a-z, 0-9 und -, höchstens 16, beginnt mit Buchstabe oder Ziffer; nicht tun, xvfb, user, gui."; exit 2; }
elif have_tty; then
    echo ""
    t "Instance name - only for a second PoPT on this computer (e.g. cb); Enter = ${SAVED_INSTANCE:-none, default names}" \
      "Instanzname - nur für ein zweites PoPT auf diesem Rechner (z. B. cb); Enter = ${SAVED_INSTANCE:-keiner, Standardnamen}"
    ask "   [a-z 0-9 -]: "
    INSTANCE="${REPLY:-$SAVED_INSTANCE}"
    [ -z "$INSTANCE" ] || valid_instance "$INSTANCE" || {
        t "❌ Only a-z, 0-9 and -, at most 16, starting with a letter or digit; not tun, xvfb, user, gui." \
          "❌ Nur a-z, 0-9 und -, höchstens 16, beginnt mit Buchstabe oder Ziffer; nicht tun, xvfb, user, gui."; exit 2; }
else
    INSTANCE="$SAVED_INSTANCE"
fi
SFX="${INSTANCE:+-$INSTANCE}"
SYS_DIR="/opt/popt$SFX"     # service way A of this instance
SVC="popt$SFX"              # system user, system and user unit
DESK_ID="ax25-popt$SFX"     # menu entry ax25-popt[-name].desktop, desktop icon AX25_PoPT[-name].desktop
DESK_ICON="AX25_PoPT$SFX.desktop"

MESH_TXT=""; [ "$MESH" = 1 ] && MESH_TXT=" + Meshtastic"; [ "$MQTT" = 1 ] && MESH_TXT="$MESH_TXT + MQTT"
INST_TXT=""; [ -n "$INSTANCE" ] && INST_TXT=", $(t instance Instanz) $INSTANCE"
t "➡️  $VARIANT, $BRANCH$MESH_TXT$INST_TXT" "➡️  $VARIANT, $BRANCH$MESH_TXT$INST_TXT"

# 3. system packages (sudo, asked) ----------------------------------------------------------------------
if [ "$VARIANT" = core ]; then
    APT_PKGS=(git python3 python3-venv)
    DNF_PKGS=(git python3); PAC_PKGS=(git python); ZYP_PKGS=(git python3)
else
    APT_PKGS=(git python3 python3-tk python3-venv wget unzip)
    DNF_PKGS=(git python3 python3-tkinter wget unzip); PAC_PKGS=(git python tk wget unzip)
    ZYP_PKGS=(git python3 python3-tk wget unzip)
fi
t "📦 System packages: ${APT_PKGS[*]}" "📦 Systempakete: ${APT_PKGS[*]}"
if command -v apt-get >/dev/null 2>&1; then
    sudo_run "$(t 'System packages' 'Systempakete')" apt-get update
    sudo_run "$(t 'System packages' 'Systempakete')" apt-get install -y "${APT_PKGS[@]}"
elif command -v dnf >/dev/null 2>&1; then          # untested
    sudo_run "$(t 'System packages' 'Systempakete')" dnf install -y "${DNF_PKGS[@]}"
elif command -v pacman >/dev/null 2>&1; then       # untested
    sudo_run "$(t 'System packages' 'Systempakete')" pacman -S --needed --noconfirm "${PAC_PKGS[@]}"
elif command -v zypper >/dev/null 2>&1; then       # untested
    sudo_run "$(t 'System packages' 'Systempakete')" zypper install -y "${ZYP_PKGS[@]}"
else
    t "⚠️ Unknown package manager. Please install yourself: ${APT_PKGS[*]}" \
      "⚠️ Unbekannter Paketmanager. Bitte selbst installieren: ${APT_PKGS[*]}"
    ask "$(t '   Press Enter to continue (at your own risk) ...' '   Enter zum Fortfahren (auf eigenes Risiko) ...')"
fi

# 4. Python 3.8+ (3.10+ recommended) --------------------------------------------------------------------
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 8) else 1)' 2>/dev/null; then
    t "❌ Python 3.8 or newer is required (found: $(python3 -V 2>&1 || echo none))." \
      "❌ Python 3.8 oder neuer wird benötigt (gefunden: $(python3 -V 2>&1 || echo keins))."
    exit 1
fi
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    t "⚠️ $(python3 -V): works, 3.10 or newer is recommended (older packages, e.g. Pillow 10.4 on 3.8)." \
      "⚠️ $(python3 -V): läuft, empfohlen ist 3.10 oder neuer (ältere Pakete, z. B. Pillow 10.4 auf 3.8)."
else
    t "✅ $(python3 -V)" "✅ $(python3 -V)"
fi

# 5. code: clone, or the existing folder on the chosen branch -------------------------------------------------
if [ "$EXISTING" = 0 ]; then
    t "📥 Cloning $REPO_URL ($BRANCH) ..." "📥 Klone $REPO_URL ($BRANCH) ..."
    run git clone --branch "$BRANCH" "$REPO_URL" "$PROJECT_DIR"
fi
if [ "$DRY_RUN" = 1 ] && [ "$EXISTING" = 0 ]; then
    t "  [dry-run] the following steps work in $PROJECT_DIR" "  [dry-run] die folgenden Schritte arbeiten in $PROJECT_DIR"
else
    cd "$PROJECT_DIR"
fi
t "📁 PoPT folder: $PROJECT_DIR" "📁 PoPT-Ordner: $PROJECT_DIR"
if [ "$EXISTING" = 1 ] && [ -d .git ]; then
    origin="$(git remote get-url origin 2>/dev/null || true)"
    if [ "$origin" != "$REPO_URL" ]; then
        t "⚠️ This folder fetches from '$origin', not from $REPO_URL - the branch is left as it is." \
          "⚠️ Dieser Ordner holt von '$origin', nicht von $REPO_URL - der Branch bleibt, wie er ist."
    else
        current="$(git branch --show-current 2>/dev/null || true)"
        t "   Branch now: ${current:-?}" "   Branch jetzt: ${current:-?}"
        if [ "$current" != "$BRANCH" ]; then
            if [ -n "$(git status --porcelain --untracked-files=no)" ]; then
                t "❌ Local changes in tracked files: no switch to $BRANCH. Save or undo them first (nothing was changed)." \
                  "❌ Lokale Änderungen an versionierten Dateien: kein Wechsel auf $BRANCH. Bitte erst sichern oder verwerfen (nichts geändert)."
                exit 1
            fi
            ask "   $(t "Switch to $BRANCH? [y/N]: " "Auf $BRANCH wechseln? [j/N]: ")"
            if [[ "$REPLY" =~ ^[JjYy]$ ]]; then
                run git fetch "$REPO_URL" "$BRANCH:refs/remotes/origin/$BRANCH"
                if git show-ref --verify --quiet "refs/heads/$BRANCH"; then run git switch "$BRANCH"
                else run git switch --track "origin/$BRANCH"; fi
                run git merge --ff-only "origin/$BRANCH"
            else
                BRANCH="${current:-$BRANCH}"
            fi
        fi
    fi
    t "   (updating the code later: ./update_popt.sh)" "   (Code später aktualisieren: ./update_popt.sh)"
fi

# 6. virtual environment + Python packages of the variant ------------------------------------------------
case "$VARIANT" in full) REQ=requirements.txt ;; core) REQ=requirements-core.txt ;; gui) REQ=requirements-gui.txt ;; esac
if [ "$DRY_RUN" = 0 ] && [ ! -f "$REQ" ]; then
    t "⚠️ $REQ is missing in this PoPT version - using requirements.txt (all packages)." \
      "⚠️ $REQ fehlt in dieser PoPT-Version - nehme requirements.txt (alle Pakete)."
    REQ=requirements.txt
fi
t "🌍 Virtual environment (venv), packages from $REQ ..." "🌍 Virtuelle Umgebung (venv), Pakete aus $REQ ..."
[ -x venv/bin/python ] || run python3 -m venv venv
run venv/bin/python -m pip install --upgrade pip
run venv/bin/python -m pip install -r "$REQ"
if [ "$MESH" = 1 ]; then
    if [ "$DRY_RUN" = 1 ] || [ -f requirements-meshtastic.txt ]; then
        t "📦 Meshtastic add-on (requirements-meshtastic.txt) ..." "📦 Meshtastic-Zusatz (requirements-meshtastic.txt) ..."
        run venv/bin/python -m pip install -r requirements-meshtastic.txt
    else
        t "⚠️ requirements-meshtastic.txt is missing in this PoPT version - Meshtastic add-on skipped." \
          "⚠️ requirements-meshtastic.txt fehlt in dieser PoPT-Version - Meshtastic-Zusatz übersprungen."
        MESH=0
    fi
fi
if [ "$MQTT" = 1 ]; then
    t "📦 MQTT / Home Assistant: $PAHO_REQ ..." "📦 MQTT / Home Assistant: $PAHO_REQ ..."
    run venv/bin/python -m pip install "$PAHO_REQ"
fi

# 7. the choice is kept for update_popt.sh (two plain lines, read back line by line, never sourced) ------------
{ printf 'POPT_VARIANT=%s\nPOPT_BRANCH=%s\n' "$VARIANT" "$BRANCH"; [ "$MESH" = 1 ] && echo 'POPT_MESHTASTIC=1'; [ "$MQTT" = 1 ] && echo 'POPT_MQTT=1'; [ -n "$INSTANCE" ] && echo "POPT_INSTANCE=$INSTANCE"; true; } | write_file .popt_install 600

# 8. start scripts -----------------------------------------------------------------------------------------
case "$VARIANT" in
    full) START_ARGS='' ;;
    core) START_ARGS='--nogui' ;;
    gui)  START_ARGS='--remote' ;;
esac
write_file start_popt.sh 755 << EOF
#!/bin/bash
# Starts PoPT ($VARIANT) with the Python of the venv; arguments are passed on.
cd "\$(dirname "\$(readlink -f "\$0")")" || exit 1
exec ./venv/bin/python PoPT.py $START_ARGS "\$@"
EOF
t "✅ start_popt.sh ($VARIANT)" "✅ start_popt.sh ($VARIANT)"

# 9. update script (copy of doc/Scripts/update_popt.sh, refreshed by every update) -------------------------
if [ -f doc/Scripts/update_popt.sh ] || [ "$DRY_RUN" = 1 ]; then
    if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] write update_popt.sh (copy of doc/Scripts/update_popt.sh)"
    else
        sed "s/^DEFAULT_LANG=.*/DEFAULT_LANG=$INST_LANG/" doc/Scripts/update_popt.sh > update_popt.sh
        chmod +x update_popt.sh
    fi
    t "✅ update_popt.sh" "✅ update_popt.sh"
fi

# 10. GUI variants: awthemes (fixed SHA-256), menu entry and desktop icon (only with a desktop) -----------------
HAS_DESKTOP=0
[ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ] && HAS_DESKTOP=1
if [ "$VARIANT" != core ]; then
    echo ""
    t "🎨 Install the awthemes design? (improves the look of PoPT; download from SourceForge)" \
      "🎨 awthemes-Design installieren? (verbessert das Aussehen von PoPT; Download von SourceForge)"
    ask "   $(t '[y/N]: ' '[j/N]: ')"
    if [[ "$REPLY" =~ ^[JjYy]$ ]] && [ "$DRY_RUN" = 1 ]; then
        echo "  [dry-run] wget $AWT_URL, check SHA-256, unzip to data/$AWT_NAME"
    elif [[ "$REPLY" =~ ^[JjYy]$ ]]; then
        TMP_AWT="$(mktemp -d)"
        trap 'rm -rf "$TMP_AWT"' EXIT
        if wget --quiet --timeout=20 --tries=2 -O "$TMP_AWT/awt.zip" "$AWT_URL" \
            && unzip -q "$TMP_AWT/awt.zip" -d "$TMP_AWT/x" \
            && [ -d "$TMP_AWT/x/$AWT_NAME" ]; then
            GOT_SHA="symlink"     # links are never part of awthemes: refuse the archive
            [ -n "$(find "$TMP_AWT/x" -type l -print -quit)" ] || GOT_SHA=""
            [ -n "$GOT_SHA" ] || GOT_SHA="$(cd "$TMP_AWT/x" && find "$AWT_NAME" -type f -print0 | LC_ALL=C sort -z | xargs -0 sha256sum | sha256sum | cut -c1-64)"
            if [ "$GOT_SHA" = "$AWT_TREE_SHA256" ]; then
                mkdir -p data
                rm -rf "data/$AWT_NAME"
                mv "$TMP_AWT/x/$AWT_NAME" "data/$AWT_NAME"
                t "✅ awthemes installed (checksum ok)" "✅ awthemes installiert (Prüfsumme ok)"
            else
                t "⚠️ awthemes checksum does NOT match – not installed. PoPT works without it." \
                  "⚠️ awthemes-Prüfsumme stimmt NICHT – nicht installiert. PoPT läuft auch ohne."
            fi
        else
            t "⚠️ awthemes download failed – skipped. PoPT works without it." \
              "⚠️ awthemes-Download fehlgeschlagen – übersprungen. PoPT läuft auch ohne."
        fi
        rm -rf "$TMP_AWT"
        trap - EXIT
    else
        t "⏭️ awthemes skipped" "⏭️ awthemes übersprungen"
    fi

    if [ "$HAS_DESKTOP" = 1 ]; then
        XDG_APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
        run mkdir -p "$XDG_APPS_DIR"
        ICON="utilities-terminal"
        [ -f popt.png ] && ICON="$PROJECT_DIR/popt.png"
        NAME="AX25 PoPT"; [ "$VARIANT" = gui ] && NAME="AX25 PoPT (remote GUI)"
        [ -n "$INSTANCE" ] && NAME="$NAME [$INSTANCE]"
        write_file "$XDG_APPS_DIR/$DESK_ID.desktop" 644 << EOF
[Desktop Entry]
Name=$NAME
Comment=$(t 'Packet radio terminal for AX.25' 'Packet-Radio-Terminal für AX.25')
Exec="$PROJECT_DIR/start_popt.sh"
Icon=$ICON
Terminal=true
Type=Application
Categories=Network;HamRadio;
StartupNotify=true
EOF
        [ "$DRY_RUN" = 1 ] || update-desktop-database "$XDG_APPS_DIR" 2>/dev/null || true
        DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
        [ -n "$DESKTOP_DIR" ] && [ "$DESKTOP_DIR" != "$HOME" ] || DESKTOP_DIR="$HOME/Desktop"
        if [ -d "$DESKTOP_DIR" ] && [ "${XDG_CURRENT_DESKTOP:-}" != "KDE" ]; then
            run cp "$XDG_APPS_DIR/$DESK_ID.desktop" "$DESKTOP_DIR/$DESK_ICON"
            run chmod +x "$DESKTOP_DIR/$DESK_ICON"
            [ "$DRY_RUN" = 1 ] || gio set "$DESKTOP_DIR/$DESK_ICON" metadata::trusted true 2>/dev/null || true
            t "✅ Desktop icon: $DESKTOP_DIR" "✅ Desktop-Symbol: $DESKTOP_DIR"
        fi
        t "✅ Menu entry created" "✅ Menüeintrag angelegt"
    else
        t "ℹ️ No desktop session (no DISPLAY/WAYLAND_DISPLAY): no menu entry, no icon." \
          "ℹ️ Keine Desktop-Sitzung (kein DISPLAY/WAYLAND_DISPLAY): kein Menüeintrag, kein Symbol."
    fi
fi

# 11. core only: as a service? ---------------------------------------------------------------------------------
SERVICE="${POPT_SERVICE:-}"
if [ "$VARIANT" = core ]; then
    if [ -n "$SERVICE" ]; then
        choose "$SERVICE" A B N || { t "❌ POPT_SERVICE must be A, B or N." "❌ POPT_SERVICE muss A, B oder N sein."; exit 2; }
    elif have_tty; then
        echo ""
        t "Install as a service with autostart?" "Als Dienst mit Autostart installieren?"
        t "  A) System service (recommended): own user '$SVC', code read-only under $SYS_DIR/app," \
          "  A) Systemdienst (empfohlen): eigener Benutzer '$SVC', Code nur lesbar unter $SYS_DIR/app,"
        t "     the station's data only in $SYS_DIR/run/data; starts at boot, also without a login; needs sudo." \
          "     Daten der Station nur in $SYS_DIR/run/data; startet beim Hochfahren, auch ohne Anmeldung; braucht sudo."
        t "  B) User service (weaker isolation: code and data belong to you): runs as you from this folder" \
          "  B) Benutzerdienst (schwächer abgeschottet: Code und Daten gehören dir): läuft unter dir aus diesem Ordner"
        t "     (systemctl --user); sudo only once for 'loginctl enable-linger' (start without a login)." \
          "     (systemctl --user); sudo nur einmal für 'loginctl enable-linger' (Start ohne Anmeldung)."
        t "  N) no service (start by hand: ./start_popt.sh)" "  N) kein Dienst (von Hand starten: ./start_popt.sh)"
        ask "   [A/B/N, Enter = N]: "
        SERVICE="$(printf '%s' "${REPLY:-N}" | tr '[:lower:]' '[:upper:]' | cut -c1)"
        choose "$SERVICE" A B N || { t "❌ Please answer A, B or N." "❌ Bitte A, B oder N antworten."; exit 2; }
    else
        SERVICE=N
    fi
fi

ask_groups() {  # -> GROUPS_ADD (dialout for serial/KISS ports, gpio only with GPIO in use)
    GROUPS_ADD=""
    ask "   $(t 'Serial or KISS ports (USB TNC, Dire Wolf over serial)? Adds group dialout [y/N]: ' 'Serielle oder KISS-Ports (USB-TNC, Dire Wolf seriell)? Fügt Gruppe dialout hinzu [j/N]: ')"
    [[ "$REPLY" =~ ^[JjYy]$ ]] && GROUPS_ADD="dialout"
    if getent group gpio >/dev/null 2>&1; then
        ask "   $(t 'GPIO in use (PTT, DCD, automation)? Adds group gpio [y/N]: ' 'GPIO genutzt (PTT, DCD, Automation)? Fügt Gruppe gpio hinzu [j/N]: ')"
        [[ "$REPLY" =~ ^[JjYy]$ ]] && GROUPS_ADD="${GROUPS_ADD:+$GROUPS_ADD,}gpio"
    fi
    return 0
}
AX25_FAMILY=""
ask_ax25() {
    ask "   $(t 'Kernel AX.25 ports (AX25KERNEL, axports)? Allows the socket family AF_AX25 [y/N]: ' 'Kernel-AX.25-Ports (AX25KERNEL, axports)? Erlaubt die Socket-Familie AF_AX25 [j/N]: ')"
    [[ "$REPLY" =~ ^[JjYy]$ ]] && AX25_FAMILY=" AF_AX25"
    return 0
}

if [ "$SERVICE" = A ] && foreign_unit "/etc/systemd/system/$SVC.service" "$SYS_DIR/"; then
    t "❌ /etc/systemd/system/$SVC.service exists and is not this instance's ($SYS_DIR) - nothing was changed. Choose another instance name." \
      "❌ /etc/systemd/system/$SVC.service gibt es schon, und sie gehört nicht zu dieser Instanz ($SYS_DIR) - nichts geändert. Bitte anderen Instanznamen wählen."
    exit 1
fi
if [ "$SERVICE" = B ] && foreign_unit "${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user/$SVC.service" "$PROJECT_DIR"; then
    t "❌ The user unit $SVC.service exists and belongs to another folder - nothing was changed. Choose another instance name." \
      "❌ Die Benutzer-Unit $SVC.service gibt es schon, und sie gehört zu einem anderen Ordner - nichts geändert. Bitte anderen Instanznamen wählen."
    exit 1
fi
if [ "$SERVICE" = A ]; then
    # MUSS 1-2 (SECURITY>PLAN-HEADLESS-24): code + venv belong to you (group popt, read-only for popt);
    # popt writes only into run/data; popt is a system user without login, password or sudo.
    ME="$(id -un)"
    if getent passwd "$SVC" >/dev/null 2>&1; then
        t "⚠️ A user '$SVC' exists already: $(id "$SVC" 2>/dev/null || true)" \
          "⚠️ Ein Benutzer '$SVC' existiert schon: $(id "$SVC" 2>/dev/null || true)"
        ask "   $(t 'Use this user for the service? [y/N]: ' 'Diesen Benutzer für den Dienst nehmen? [j/N]: ')"
        if ! [[ "$REPLY" =~ ^[JjYy]$ ]] && [ "$DRY_RUN" = 0 ]; then
            t "❌ Stopped: no service installed." "❌ Abgebrochen: kein Dienst installiert."; exit 1
        fi
    else
        sudo_run "$(t "Service user $SVC" "Dienstbenutzer $SVC")" useradd --system --no-create-home \
            --home-dir "$SYS_DIR/run" --shell /usr/sbin/nologin "$SVC"
        sudo_run "$(t "Service user $SVC" "Dienstbenutzer $SVC")" passwd --lock "$SVC"
    fi
    ask_groups
    if [ -n "$GROUPS_ADD" ]; then
        sudo_run "$(t "Groups for $SVC" "Gruppen für $SVC")" usermod -a -G "$GROUPS_ADD" "$SVC"
    fi
    ask_ax25
    sudo_run "$(t "Folders in $SYS_DIR" "Ordner in $SYS_DIR")" install -d -o root -g root -m 0755 "$SYS_DIR"
    sudo_run "$(t "Folders in $SYS_DIR" "Ordner in $SYS_DIR")" install -d -o "$ME" -g "$SVC" -m 0750 "$SYS_DIR/app"
    sudo_run "$(t "Folders in $SYS_DIR" "Ordner in $SYS_DIR")" install -d -o "$SVC" -g "$SVC" -m 0700 "$SYS_DIR/run" "$SYS_DIR/run/data"
    # SOLL 3: only the versioned files, never the data of this folder
    t "📥 Code to $SYS_DIR/app ($BRANCH, versioned files only) ..." "📥 Code nach $SYS_DIR/app ($BRANCH, nur versionierte Dateien) ..."
    run git clone --branch "$BRANCH" "$REPO_URL" "$SYS_DIR/app"
    run chmod -R u=rwX,g=rX,o= "$SYS_DIR/app"
    run python3 -m venv "$SYS_DIR/app/venv"
    run "$SYS_DIR/app/venv/bin/python" -m pip install --upgrade pip
    run "$SYS_DIR/app/venv/bin/python" -m pip install -r "$SYS_DIR/app/requirements-core.txt"
    [ "$MESH" = 1 ] && run "$SYS_DIR/app/venv/bin/python" -m pip install -r "$SYS_DIR/app/requirements-meshtastic.txt"
    [ "$MQTT" = 1 ] && run "$SYS_DIR/app/venv/bin/python" -m pip install "$PAHO_REQ"
    run "$SYS_DIR/app/venv/bin/python" -m compileall -q "$SYS_DIR/app"
    run chmod -R u=rwX,g=rX,o= "$SYS_DIR/app"
    if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] write $SYS_DIR/app/update_popt.sh (copy of doc/Scripts/update_popt.sh)"
    else sed "s/^DEFAULT_LANG=.*/DEFAULT_LANG=$INST_LANG/" "$SYS_DIR/app/doc/Scripts/update_popt.sh" > "$SYS_DIR/app/update_popt.sh"
         chmod 750 "$SYS_DIR/app/update_popt.sh"; fi
    { printf 'POPT_VARIANT=core\nPOPT_BRANCH=%s\n' "$BRANCH"; [ "$MESH" = 1 ] && echo 'POPT_MESHTASTIC=1'; [ "$MQTT" = 1 ] && echo 'POPT_MQTT=1'; [ -n "$INSTANCE" ] && echo "POPT_INSTANCE=$INSTANCE"; true; } | write_file "$SYS_DIR/app/.popt_install" 600
    # station data first (only on request; rights of the source never taken), then the shipped parts as links
    if [ -d "$PROJECT_DIR/data" ] && [ "$PROJECT_DIR" != "$SYS_DIR/app" ]; then
        ask "   $(t "Copy the station data of $PROJECT_DIR/data to the service? (config, UserDB, keys) [y/N]: " "Stationsdaten aus $PROJECT_DIR/data für den Dienst kopieren? (Konfiguration, UserDB, Schlüssel) [j/N]: ")"
        if [[ "$REPLY" =~ ^[JjYy]$ ]]; then
            sudo_run "$(t 'Copy the station data' 'Stationsdaten kopieren')" \
                cp -R --no-preserve=mode,ownership,timestamps -T "$PROJECT_DIR/data" "$SYS_DIR/run/data"
            # CORE>PLAN-HEADLESS-39: paths the user typed in are relative to the working directory, which is now run/
            t "ℹ️ Paths you entered yourself without a leading / (own direwolf.conf, beacon text files such as data/bake.txt)" \
              "ℹ️ Selbst eingetragene Pfade ohne führendes / (eigene direwolf.conf, Bakentexte wie data/bake.txt)"
            t "   now count from $SYS_DIR/run, not from $PROJECT_DIR: copy those files there or enter absolute paths." \
              "   gelten jetzt ab $SYS_DIR/run, nicht ab $PROJECT_DIR: diese Dateien dorthin kopieren oder absolute Pfade eintragen."
            if [ -d "$PROJECT_DIR/ft_downloads" ]; then
                t "   Received files (ft_downloads/) were not copied; the service keeps new ones in $SYS_DIR/run/ft_downloads." \
                  "   Empfangene Dateien (ft_downloads/) wurden nicht kopiert; der Dienst legt neue unter $SYS_DIR/run/ft_downloads ab."
            fi
        fi
    fi
    for d in help image sound; do
        sudo_run "$(t 'Links to the shipped data' 'Links auf die mitgelieferten Daten')" rm -rf "$SYS_DIR/run/data/$d"
        sudo_run "$(t 'Links to the shipped data' 'Links auf die mitgelieferten Daten')" \
            ln -sfn "$SYS_DIR/app/data/$d" "$SYS_DIR/run/data/$d"
    done
    sudo_run "$(t 'Data folder rights' 'Rechte des Datenordners')" chown -R -h "$SVC:$SVC" "$SYS_DIR/run"
    sudo_run "$(t 'Data folder rights' 'Rechte des Datenordners')" chmod -R u=rwX,go= "$SYS_DIR/run"
    # the unit: doc/Scripts/popt.service, AF_AX25 only when asked
    UNIT_SRC="$PROJECT_DIR/doc/Scripts/popt.service"
    TMP_UNIT="$(mktemp)"
    if [ -f "$UNIT_SRC" ]; then
        # instance (PRIO 194): own folder, user and unit; the default names stay as they are
        sed -e "s|^RestrictAddressFamilies=.*|&$AX25_FAMILY|" -e "s|/opt/popt/|$SYS_DIR/|g" \
            -e "s|^User=popt\$|User=$SVC|" -e "s|^Group=popt\$|Group=$SVC|" "$UNIT_SRC" > "$TMP_UNIT"
    else
        echo "# $UNIT_SRC missing" > "$TMP_UNIT"
    fi
    sudo_run "$(t 'Service unit' 'Dienst-Unit')" install -o root -g root -m 0644 "$TMP_UNIT" "/etc/systemd/system/$SVC.service"
    rm -f "$TMP_UNIT"
    echo ""
    t "ℹ️ The first setup of the station runs on the console (call, ports):" \
      "ℹ️ Die erste Einrichtung der Station läuft auf der Konsole (Rufzeichen, Ports):"
    echo "     cd $SYS_DIR/run && sudo -u "$SVC" $SYS_DIR/app/venv/bin/python $SYS_DIR/app/PoPT.py --setup --add-port"
    ask "   $(t 'Run it now? [y/N]: ' 'Jetzt ausführen? [j/N]: ')"
    if [[ "$REPLY" =~ ^[JjYy]$ ]]; then
        if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] (cd $SYS_DIR/run && sudo -u "$SVC" ... --setup --add-port)"
        else (cd "$SYS_DIR/run" && sudo -u "$SVC" "$SYS_DIR/app/venv/bin/python" "$SYS_DIR/app/PoPT.py" --setup --add-port) || true; fi
    fi
    sudo_run "$(t 'Start the service' 'Dienst starten')" systemctl daemon-reload
    sudo_run "$(t 'Start the service' 'Dienst starten')" systemctl enable --now "$SVC"
    if [ "$DRY_RUN" = 0 ]; then
        sudo systemctl --no-pager --lines=5 status "$SVC" || true
        loose="$(sudo find "$SYS_DIR/run/data" -perm /077 ! -type l 2>/dev/null | head -5 || true)"
        if [ -n "$loose" ]; then
            t "⚠️ Readable for group/others in the data folder (check!):" "⚠️ Für Gruppe/andere lesbar im Datenordner (prüfen!):"
            printf '     %s\n' "$loose"
        fi
    fi
    t "✅ Service $SVC: sudo systemctl status|stop|start $SVC; log: $SYS_DIR/run/data/logs/" \
      "✅ Dienst $SVC: sudo systemctl status|stop|start $SVC; Log: $SYS_DIR/run/data/logs/"
    t "   Update: cd $SYS_DIR/app && ./update_popt.sh, then sudo systemctl restart $SVC" \
      "   Update: cd $SYS_DIR/app && ./update_popt.sh, danach sudo systemctl restart $SVC"
elif [ "$SERVICE" = B ]; then
    UNIT_DIR="${XDG_CONFIG_HOME:-$HOME/.config}/systemd/user"
    ask_ax25
    run mkdir -p "$UNIT_DIR"
    run mkdir -p data
    run chmod 700 data
    if [ -f doc/Scripts/popt-user.service ] || [ "$DRY_RUN" = 1 ]; then
        if [ "$DRY_RUN" = 1 ]; then echo "  [dry-run] write $UNIT_DIR/$SVC.service from doc/Scripts/popt-user.service"
        else
            sdir="$(printf '%s' "$PROJECT_DIR" | sed 's/[\\|&]/\\&/g')"
            sed -e "s|@POPT_DIR@|$sdir|g" -e "s|^RestrictAddressFamilies=.*|&$AX25_FAMILY|" \
                doc/Scripts/popt-user.service > "$UNIT_DIR/$SVC.service"
            chmod 644 "$UNIT_DIR/$SVC.service"
        fi
    fi
    t "ℹ️ First setup on the console: ./start_popt.sh --setup --add-port (before the service starts)" \
      "ℹ️ Erste Einrichtung auf der Konsole: ./start_popt.sh --setup --add-port (bevor der Dienst startet)"
    t "   Start without a login needs 'loginctl enable-linger': your user services then run from boot on." \
      "   Start ohne Anmeldung braucht 'loginctl enable-linger': deine Benutzerdienste laufen dann ab dem Hochfahren."
    ask "   $(t 'Allow that (sudo)? [y/N]: ' 'Das erlauben (sudo)? [j/N]: ')"
    if [[ "$REPLY" =~ ^[JjYy]$ ]]; then
        sudo_run "$(t 'Start without login' 'Start ohne Anmeldung')" loginctl enable-linger "$(id -un)"
    fi
    run systemctl --user daemon-reload
    run systemctl --user enable "$SVC"
    t "✅ User service $SVC: systemctl --user start|stop|status $SVC; log: $PROJECT_DIR/data/logs/" \
      "✅ Benutzerdienst $SVC: systemctl --user start|stop|status $SVC; Log: $PROJECT_DIR/data/logs/"
    t "   (weaker isolation than a system service; serial ports: your user needs the group dialout)" \
      "   (schwächer abgeschottet als ein Systemdienst; serielle Ports: dein Benutzer braucht die Gruppe dialout)"
fi

# 12. notification (no desktop session, e.g. over SSH: simply nothing) ---------------------------------------
if [ "$DRY_RUN" = 0 ] && command -v notify-send >/dev/null 2>&1; then
    notify-send "AX25 PoPT" "$(t 'Installation complete!' 'Installation abgeschlossen!')" --icon=dialog-information 2>/dev/null || true
fi

echo ""
t "✅ Installation complete! ($VARIANT, $BRANCH)" "✅ Installation abgeschlossen! ($VARIANT, $BRANCH)"
echo ""
case "$VARIANT" in
    full) t "🚀 Start:  $PROJECT_DIR/start_popt.sh   (or via the application menu → 'AX25 PoPT')" \
            "🚀 Start:  $PROJECT_DIR/start_popt.sh   (oder über das Anwendungsmenü → 'AX25 PoPT')"
          t "   Without GUI: ./start_popt.sh --nogui" "   Ohne GUI: ./start_popt.sh --nogui" ;;
    core) t "🚀 Start:  $PROJECT_DIR/start_popt.sh   (without GUI; in a terminal: [B] quit, [S] status)" \
            "🚀 Start:  $PROJECT_DIR/start_popt.sh   (ohne GUI; im Terminal: [B]eenden, [S]tatus)"
          t "   Remote GUI access: only on this computer (loopback) by default; without TLS only in the home network." \
            "   Fern-GUI-Zugang: ab Werk nur auf diesem Rechner (Loopback); ohne TLS nur im Heimnetz."
          t "   Open it for the network: PoPT.py --web gui on --web-host ... --web-tls ... (see --help)" \
            "   Fürs Netz öffnen: PoPT.py --web gui on --web-host ... --web-tls ... (siehe --help)" ;;
    gui)  t "🚀 Start:  $PROJECT_DIR/start_popt.sh   (remote GUI: asks host, call and password)" \
            "🚀 Start:  $PROJECT_DIR/start_popt.sh   (Fern-GUI: fragt Rechner, Rufzeichen und Passwort)" ;;
esac
if [ -n "$INSTANCE" ] && [ "$VARIANT" != gui ]; then
    # PRIO 194: both PoPT have the same ports from the factory; a port in use only stops that one service
    t "⚠️ Instance $INSTANCE: the other PoPT on this computer uses the same ports from the factory." \
      "⚠️ Instanz $INSTANCE: das andere PoPT auf diesem Rechner hat ab Werk dieselben Ports."
    t "   Set other ports in this PoPT during the first setup; example values (+100), not fixed:" \
      "   Bei der ersten Einrichtung in diesem PoPT andere Ports einstellen; Beispielwerte (+100), keine feste Vorgabe:"
    t "     Telnet 4819, Web BBS/System/remote GUI 10181/10182/10183, TNC emulator 10193, AXIP 10193 (UDP)," \
      "     Telnet 4819, Web BBS/System/Fern-GUI 10181/10182/10183, TNC-Emulator 10193, AXIP 10193 (UDP),"
    t "     APRS server 14680, Direwolf KISS/AGW 8101/8100, FTP, Converse TCP and POP3 also on their own ports." \
      "     APRS-Server 14680, Direwolf KISS/AGW 8101/8100, FTP, Converse-TCP und POP3 ebenfalls auf eigene Ports."
    t "   A radio, TNC or serial port belongs to one PoPT only. Xvfb (popt-xvfb.service) and TUN (popt-tun.service):" \
      "   Ein Funkgerät, TNC oder serieller Port gehört nur einem PoPT. Xvfb (popt-xvfb.service) und TUN (popt-tun.service):"
    t "   copy them as popt-xvfb$SFX / popt-tun$SFX with a display and interface/network of your own choice." \
      "   als popt-xvfb$SFX / popt-tun$SFX kopieren, mit selbst gewähltem Display und eigener Schnittstelle bzw. eigenem Netz."
    t "   AFU and CB stay apart: no connect, forward or gateway between the two PoPT (also not via AXIP, Converse, APRS)." \
      "   AFU und CB bleiben getrennt: kein Connect, Forward oder Gateway zwischen den beiden PoPT (auch nicht über AXIP, Converse, APRS)."
fi
[ -x update_popt.sh ] && t "🔄 Update: ./update_popt.sh   (backs up data/ first)" "🔄 Update: ./update_popt.sh   (sichert vorher data/)"
echo ""
t "Have fun with AX25_PoPT! 🎉" "Viel Spaß mit AX25_PoPT! 🎉"
