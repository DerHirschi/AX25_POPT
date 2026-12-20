#!/bin/bash
# AX25_PoPT installer for Linux (desktop and Raspberry Pi).
#
# Tested target: Debian, Ubuntu, Raspberry Pi OS (apt). The dnf/pacman/zypper branches are untested.
# Requires Python 3.10 or newer (requirements.txt). The PoPT code itself still runs on Python 3.8/3.9,
# but only with a manual installation (see README.md).
#
# install_popt.sh and install_popt_de.sh are identical except for the line INST_LANG=... below.
# Change both files in the same commit (or copy this file and set INST_LANG=de).
#
# Usage: run as a normal user (not root), in the folder where AX25_PoPT should be created,
#        or inside an existing PoPT folder (then that folder is used, no second clone).

INST_LANG=en

set -euo pipefail

t() {   # t <english> <german>
    if [ "$INST_LANG" = de ]; then printf '%s\n' "$2"; else printf '%s\n' "$1"; fi
}
ask() {     # ask <prompt> -> REPLY (also works with "curl ... | bash")
    REPLY=""
    if [ -t 0 ]; then read -r -p "$1" REPLY || true
    elif [ -r /dev/tty ]; then read -r -p "$1" REPLY </dev/tty || true
    fi
}

REPO_URL="https://github.com/DerHirschi/AX25_POPT.git"
# awthemes 10.4.0: SHA-256 over the unpacked folder (sha256sum of all files, sorted by path, then sha256sum of
# that list). Taken from the existing, identical awthemes-10.4.0 folders of the developer installations.
AWT_NAME="awthemes-10.4.0"
AWT_URL="https://sourceforge.net/projects/tcl-awthemes/files/awthemes-10.4.0.zip/download"
AWT_TREE_SHA256="027b89d18ece41d77bd902254a972c2068d8279e86a963110364ad1ff99a2894"

echo "🚀 AX25_PoPT – $(t 'installation for Linux' 'Installation für Linux')"
echo "=============================================="

# 0. not as root ------------------------------------------------------------------------------------
if [ "$(id -u)" -eq 0 ]; then
    t "❌ Please run as a normal user, not as root/sudo. sudo is only used for the system packages." \
      "❌ Bitte als normaler Benutzer starten, nicht als root/sudo. sudo wird nur für die Systempakete benutzt."
    exit 1
fi

# 1. system packages -------------------------------------------------------------------------------
t "📦 Installing system packages (sudo) ..." "📦 Installiere Systempakete (sudo) ..."
if command -v apt-get >/dev/null 2>&1; then
    sudo apt-get update
    sudo apt-get install -y git python3 python3-tk python3-venv wget unzip
elif command -v dnf >/dev/null 2>&1; then          # untested
    sudo dnf install -y git python3 python3-tkinter wget unzip
elif command -v pacman >/dev/null 2>&1; then       # untested
    sudo pacman -S --needed --noconfirm git python tk wget unzip
elif command -v zypper >/dev/null 2>&1; then       # untested
    sudo zypper install -y git python3 python3-tk wget unzip
else
    t "⚠️ Unknown package manager. Please install manually: git, python3 (3.10+), python3-tk, python3-venv, wget, unzip" \
      "⚠️ Unbekannter Paketmanager. Bitte selbst installieren: git, python3 (3.10+), python3-tk, python3-venv, wget, unzip"
    ask "$(t '   Press Enter to continue (at your own risk) ...' '   Enter zum Fortfahren (auf eigenes Risiko) ...')"
fi

# 2. Python 3.10+ ------------------------------------------------------------------------------------
if ! python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 10) else 1)' 2>/dev/null; then
    t "❌ Python 3.10 or newer is required (found: $(python3 -V 2>&1 || echo none))." \
      "❌ Python 3.10 oder neuer wird benötigt (gefunden: $(python3 -V 2>&1 || echo keins))."
    t "   Older systems (e.g. Debian 11, Ubuntu 20.04): PoPT itself runs from Python 3.8 with a manual" \
      "   Ältere Systeme (z. B. Debian 11, Ubuntu 20.04): PoPT selbst läuft ab Python 3.8 mit einer manuellen"
    t "   installation and an older Pillow – see README.md." \
      "   Installation und einem älteren Pillow – siehe README.md."
    exit 1
fi
t "✅ $(python3 -V)" "✅ $(python3 -V)"

# 3. project folder: existing PoPT folder, or clone ---------------------------------------------------
SCRIPT_DIR="$(cd "$(dirname "$(readlink -f "${BASH_SOURCE[0]:-$0}")")" 2>/dev/null && pwd || pwd)"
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
    t "📥 Cloning $REPO_URL ..." "📥 Klone $REPO_URL ..."
    git clone "$REPO_URL" "$PROJECT_DIR"
fi
cd "$PROJECT_DIR"
if [ ! -f PoPT.py ]; then
    t "❌ PoPT.py not found in $PROJECT_DIR." "❌ PoPT.py nicht gefunden in $PROJECT_DIR."
    exit 1
fi
t "📁 PoPT folder: $PROJECT_DIR" "📁 PoPT-Ordner: $PROJECT_DIR"
if [ -d .git ]; then
    t "   (existing code is not updated here – use ./update_popt.sh for that)" \
      "   (vorhandener Code wird hier nicht aktualisiert – dafür ./update_popt.sh)"
fi

# 4. virtual environment + Python packages --------------------------------------------------------------
t "🌍 Virtual environment (venv) ..." "🌍 Virtuelle Umgebung (venv) ..."
if [ ! -x venv/bin/python ]; then
    python3 -m venv venv
fi
venv/bin/python -m pip install --upgrade pip
venv/bin/python -m pip install -r requirements.txt
t "✅ Python packages installed" "✅ Python-Pakete installiert"

# 5. start script ---------------------------------------------------------------------------------------
cat > start_popt.sh << 'EOF'
#!/bin/bash
# Starts PoPT with the Python of the venv; arguments are passed on (e.g. ./start_popt.sh --nogui).
cd "$(dirname "$(readlink -f "$0")")" || exit 1
exec ./venv/bin/python PoPT.py "$@"
EOF
chmod +x start_popt.sh
t "✅ start_popt.sh created" "✅ start_popt.sh angelegt"

# 6. update script (copy of doc/Scripts/update_popt.sh, refreshed by every update) -------------------------
if [ -f doc/Scripts/update_popt.sh ]; then
    sed "s/^DEFAULT_LANG=.*/DEFAULT_LANG=$INST_LANG/" doc/Scripts/update_popt.sh > update_popt.sh
    chmod +x update_popt.sh
    t "✅ update_popt.sh created" "✅ update_popt.sh angelegt"
else
    t "⚠️ doc/Scripts/update_popt.sh is missing in this PoPT version – no update_popt.sh created." \
      "⚠️ doc/Scripts/update_popt.sh fehlt in dieser PoPT-Version – kein update_popt.sh angelegt."
    t "   Update by hand: git pull, then ./venv/bin/python -m pip install -r requirements.txt" \
      "   Update von Hand: git pull, danach ./venv/bin/python -m pip install -r requirements.txt"
fi

# 7. optional: awthemes (checked against a fixed SHA-256) ---------------------------------------------
echo ""
t "🎨 Install the awthemes design? (improves the look of PoPT; download from SourceForge)" \
  "🎨 awthemes-Design installieren? (verbessert das Aussehen von PoPT; Download von SourceForge)"
ask "   $(t '[y/N]: ' '[j/N]: ')"
if [[ "$REPLY" =~ ^[JjYy]$ ]]; then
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

# 8. menu entry and desktop icon (XDG) ------------------------------------------------------------------
XDG_APPS_DIR="${XDG_DATA_HOME:-$HOME/.local/share}/applications"
mkdir -p "$XDG_APPS_DIR"
ICON="utilities-terminal"
[ -f popt.png ] && ICON="$PROJECT_DIR/popt.png"
cat > "$XDG_APPS_DIR/ax25-popt.desktop" << EOF
[Desktop Entry]
Name=AX25 PoPT
Comment=$(t 'Packet radio terminal for AX.25' 'Packet-Radio-Terminal für AX.25')
Exec="$PROJECT_DIR/start_popt.sh"
Icon=$ICON
Terminal=true
Type=Application
Categories=Network;HamRadio;
StartupNotify=true
EOF
update-desktop-database "$XDG_APPS_DIR" 2>/dev/null || true

DESKTOP_DIR="$(xdg-user-dir DESKTOP 2>/dev/null || true)"
[ -n "$DESKTOP_DIR" ] && [ "$DESKTOP_DIR" != "$HOME" ] || DESKTOP_DIR="$HOME/Desktop"
if [ -d "$DESKTOP_DIR" ] && [ "${XDG_CURRENT_DESKTOP:-}" != "KDE" ]; then
    cp "$XDG_APPS_DIR/ax25-popt.desktop" "$DESKTOP_DIR/AX25_PoPT.desktop"
    chmod +x "$DESKTOP_DIR/AX25_PoPT.desktop"
    gio set "$DESKTOP_DIR/AX25_PoPT.desktop" metadata::trusted true 2>/dev/null || true
    t "✅ Desktop icon: $DESKTOP_DIR" "✅ Desktop-Symbol: $DESKTOP_DIR"
fi
t "✅ Menu entry created" "✅ Menüeintrag angelegt"

# 9. notification (no desktop session, e.g. over SSH: simply nothing) ---------------------------------------
if command -v notify-send >/dev/null 2>&1; then
    notify-send "AX25 PoPT" "$(t 'Installation complete!' 'Installation abgeschlossen!')" --icon=dialog-information 2>/dev/null || true
fi

echo ""
t "✅ Installation complete!" "✅ Installation abgeschlossen!"
echo ""
t "🚀 Start:  $PROJECT_DIR/start_popt.sh   (or via the application menu → 'AX25 PoPT')" \
  "🚀 Start:  $PROJECT_DIR/start_popt.sh   (oder über das Anwendungsmenü → 'AX25 PoPT')"
t "   Without GUI: ./start_popt.sh --nogui" "   Ohne GUI: ./start_popt.sh --nogui"
if [ -x update_popt.sh ]; then
    t "🔄 Update: ./update_popt.sh   (master or ai-dev, backs up data/ first)" \
      "🔄 Update: ./update_popt.sh   (master oder ai-dev, sichert vorher data/)"
fi
echo ""
t "💡 AX.25 kernel/TNC (optional): sudo apt-get install ax25-tools direwolf; configure /etc/ax25/axports" \
  "💡 AX.25-Kernel/TNC (optional): sudo apt-get install ax25-tools direwolf; /etc/ax25/axports einrichten"
echo ""
t "Have fun with AX25_PoPT! 🎉" "Viel Spaß mit AX25_PoPT! 🎉"
