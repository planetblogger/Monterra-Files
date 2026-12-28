#!/usr/bin/env bash
# Monterra Files – installer (no root rights needed)
#   bash install.sh             graphical installer (falls back to the terminal)
#   bash install.sh --text      installer in the terminal
#   bash install.sh --remove    remove
#   needs a Wayland session (removing works in every session)
#   options: --yes (no questions), --default=yes|no, --lang=de|en|es
set -u

SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP_DIR="$HOME/.local/share/monterra-files"
BIN="$HOME/.local/bin/monterra-files"
DESKTOP="$HOME/.local/share/applications/monterra-files.desktop"
ICON_DIR="$HOME/.local/share/icons/hicolor/scalable/apps"
SERVICE="$HOME/.local/share/dbus-1/services/org.freedesktop.FileManager1.service"
BLUR="monterra-files-blur@monterra"     # Cinnamon extension: blur behind windows and menus
EXTENSIONS="$HOME/.local/share/cinnamon/extensions"
MODE=install; YES=0; DEFAULT=""; L="${LANG:-en}"; TEXT=0; ARGS=$#

for a in "$@"; do
  case "$a" in
    --remove|--uninstall) MODE=remove ;;
    --yes|-y) YES=1 ;;
    --default=*) DEFAULT="${a#*=}" ;;
    --lang=*) L="${a#*=}" ;;
    --text) TEXT=1 ;;
    --help|-h) sed -n '2,7p' "$0"; exit 0 ;;
    *) echo "unknown option: $a"; exit 2 ;;
  esac
done
L="${L:0:2}"

case "$L" in
de)
  T_ROOT="Bitte ohne sudo starten – Monterra Files wird nur für dein Benutzerkonto installiert."
  T_WAYLAND="Monterra Files läuft nur unter Wayland. Bitte abmelden, auf dem Anmeldebildschirm „Cinnamon (Wayland)“ wählen und erneut starten."
  T_MISSING="Es fehlen Pakete. Bitte zuerst ausführen:"
  T_ASK="Monterra Files als Standard-Dateimanager verwenden? Nemo bleibt installiert. [j/N] "
  T_DONE="Fertig. Monterra Files steht im Menü unter Zubehör."
  T_REMOVED="Monterra Files wurde entfernt. Nemo ist wieder der Standard-Dateimanager."
  T_FAIL="Die Installation ist fehlgeschlagen." ;;
es)
  T_ROOT="Inícialo sin sudo: Monterra Files se instala solo para tu usuario."
  T_WAYLAND="Monterra Files solo funciona con Wayland. Cierra la sesión, elige «Cinnamon (Wayland)» en la pantalla de inicio y vuelve a intentarlo."
  T_MISSING="Faltan paquetes. Ejecuta primero:"
  T_ASK="¿Usar Monterra Files como gestor de archivos predeterminado? Nemo sigue instalado. [s/N] "
  T_DONE="Listo. Monterra Files está en el menú, en Accesorios."
  T_REMOVED="Monterra Files se ha eliminado. Nemo vuelve a ser el gestor predeterminado."
  T_FAIL="La instalación ha fallado." ;;
*)
  T_ROOT="Please start without sudo – Monterra Files is installed for your user account only."
  T_WAYLAND="Monterra Files runs under Wayland only. Please log out, choose “Cinnamon (Wayland)” on the login screen and start again."
  T_MISSING="Packages are missing. Please run first:"
  T_ASK="Use Monterra Files as the default file manager? Nemo stays installed. [y/N] "
  T_DONE="Done. You will find Monterra Files in the menu under Accessories."
  T_REMOVED="Monterra Files has been removed. Nemo is the default file manager again."
  T_FAIL="The installation failed." ;;
esac

if [ "$(id -u)" -eq 0 ]; then echo "$T_ROOT"; exit 1; fi

have_gtk() {
  /usr/bin/python3 -c "import gi; gi.require_version('Gtk','3.0'); from gi.repository import Gtk; gi.require_foreign('cairo')" >/dev/null 2>&1
}

# switch the extension on or off, everything else in the list stays
blur() {   # $1 = on|off
  /usr/bin/python3 - "$1" "$BLUR" <<'PY' >/dev/null 2>&1
import sys
from gi.repository import Gio
src = Gio.SettingsSchemaSource.get_default()
if src and src.lookup("org.cinnamon", True):
    g = Gio.Settings.new("org.cinnamon")
    old = g.get_strv("enabled-extensions")
    new = [x for x in old if x != sys.argv[2]] + ([sys.argv[2]] if sys.argv[1] == "on" else [])
    if new != old:
        g.set_strv("enabled-extensions", new)
        Gio.Settings.sync()
PY
}

if [ "$MODE" = remove ]; then
  blur off
  if [ -f "$APP_DIR/monterra-files.py" ]; then
    timeout 8 /usr/bin/python3 "$APP_DIR/monterra-files.py" --quit >/dev/null 2>&1
    /usr/bin/python3 "$APP_DIR/monterra-files.py" --set-default=no >/dev/null 2>&1
  fi
  # only our own service file, never somebody else's
  grep -qs "monterra-files" "$SERVICE" && rm -f "$SERVICE"
  [ -f "$HOME/.config/mimeapps.list" ] && sed -i -E 's/monterra-files\.desktop;?//; /^[^=[]+=$/d' "$HOME/.config/mimeapps.list"
  rm -rf "$APP_DIR" "$HOME/.config/monterra-files" "${EXTENSIONS:?}/$BLUR"
  rm -f "$BIN" "$DESKTOP" "$ICON_DIR/monterra-files.svg"
  update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1
  gtk-update-icon-cache -q -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1
  echo "✓ $T_REMOVED"
  exit 0
fi

# The terminal does not always pass the name of the display on; GTK looks for this one as well
if [ -z "${WAYLAND_DISPLAY:-}" ] && [ -S "${XDG_RUNTIME_DIR:-/nowhere}/wayland-0" ]; then export WAYLAND_DISPLAY=wayland-0; fi
if [ "${XDG_SESSION_TYPE:-}" != wayland ] && [ -z "${WAYLAND_DISPLAY:-}" ] && [ -z "${MONTERRA_SKIP_CHECK:-}" ]; then
  echo "$T_WAYLAND"
  exit 1
fi

if ! have_gtk; then
  echo "$T_MISSING"
  echo "  sudo apt install python3-gi python3-gi-cairo gir1.2-gtk-3.0"
  exit 1
fi

# Without options: start the graphical installer, if possible
if [ "$ARGS" -eq 0 ] && [ -n "${WAYLAND_DISPLAY:-}" ]; then
  exec /usr/bin/python3 "$SRC/installer.py"
fi

# ------------------------------------------------------------------- files
# build the new version next to the old one, then swap – a running program is not disturbed
NEW="$APP_DIR.new"
rm -rf "$NEW"
mkdir -p "$NEW" "$(dirname "$BIN")" "$(dirname "$DESKTOP")" "$ICON_DIR" &&
cp -r "$SRC/monterra_files" "$SRC/icons" "$SRC/assets" "$SRC/extension" "$SRC/monterra-files.py" "$SRC/installer.py" "$SRC/install.sh" "$SRC/LICENSE" "$NEW/" ||
  { echo "✗ $T_FAIL"; rm -rf "$NEW"; exit 1; }
rm -rf "$NEW/monterra_files/__pycache__"
if [ "$SRC" != "$APP_DIR" ]; then rm -rf "$APP_DIR"; mv "$NEW" "$APP_DIR"; else rm -rf "$NEW"; fi
/usr/bin/python3 -m compileall -q "$APP_DIR/monterra_files" >/dev/null 2>&1

cp "$APP_DIR/icons/monterra-files.svg" "$ICON_DIR/monterra-files.svg"
cat > "$BIN" <<EOF
#!/bin/sh
exec /usr/bin/python3 "$APP_DIR/monterra-files.py" "\$@"
EOF
chmod +x "$BIN"

# the extension: off, exchange, on – only then Cinnamon loads the new version
if ! diff -rq "$APP_DIR/extension/$BLUR" "$EXTENSIONS/$BLUR" >/dev/null 2>&1; then
  blur off
  sleep 1
  rm -rf "${EXTENSIONS:?}/$BLUR"
  mkdir -p "$EXTENSIONS" && cp -r "$APP_DIR/extension/$BLUR" "$EXTENSIONS/$BLUR"
fi
blur on

cat > "$DESKTOP" <<EOF
[Desktop Entry]
Type=Application
Version=1.0
Name=Monterra Files
GenericName=File Manager
GenericName[de]=Dateimanager
GenericName[es]=Gestor de archivos
Comment=Browse and organise files
Comment[de]=Dateien durchsuchen und ordnen
Comment[es]=Explora y organiza archivos
Exec="$BIN" %U
TryExec=$BIN
Icon=monterra-files
Terminal=false
StartupNotify=true
StartupWMClass=monterra-files
Categories=GTK;Utility;Core;FileManager;
Keywords=files;folders;file manager;explorer;Dateien;Ordner;archivos;carpetas;
MimeType=inode/directory;application/x-gnome-saved-search;
Actions=home;trash;recent;

[Desktop Action home]
Name=Home folder
Name[de]=Persönlicher Ordner
Name[es]=Carpeta personal
Exec="$BIN" $HOME

[Desktop Action trash]
Name=Trash
Name[de]=Papierkorb
Name[es]=Papelera
Exec="$BIN" trash:///

[Desktop Action recent]
Name=Recents
Name[de]=Zuletzt benutzt
Name[es]=Recientes
Exec="$BIN" recent:///
EOF

# Installing alone must not change the default: remember it while nothing is set explicitly
CURRENT="$(LC_ALL=C gio mime inode/directory 2>/dev/null | head -1)"
update-desktop-database "$HOME/.local/share/applications" >/dev/null 2>&1
gtk-update-icon-cache -q -t "$HOME/.local/share/icons/hicolor" >/dev/null 2>&1

if [ -z "$DEFAULT" ]; then
  if [[ "$CURRENT" == *monterra-files.desktop ]]; then DEFAULT=yes
  elif [ "$YES" = 1 ]; then DEFAULT=no
  else
    read -r -p "$T_ASK" r
    case "$r" in [jJyYsS]*) DEFAULT=yes ;; *) DEFAULT=no ;; esac
  fi
fi
/usr/bin/python3 "$APP_DIR/monterra-files.py" "--set-default=$DEFAULT" >/dev/null 2>&1

echo "✓ $T_DONE"
exit 0
