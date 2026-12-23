#!/usr/bin/env bash
# Installe ou met à jour LocalMCP Connector pour l'utilisateur courant.
# Les données (~/.local/share/localmcp-connector) ne sont jamais modifiées par ce script.
set -euo pipefail

SOURCE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
APP="$HOME/.local/lib/localmcp-connector"
STAGE="$APP.new"
PREVIOUS="$APP.old"
BIN="$HOME/.local/bin"
UNITS="$HOME/.config/systemd/user"
SHARE="$HOME/.local/share"
UNIT="localmcp-connector.service"
APP_ID="org.localmcp.Connector"
FILES_ONLY="${LOCALMCP_FILES_ONLY:-0}" # 1 : ne touche pas à systemd (tests)

info() { printf '\033[1;35m==>\033[0m %s\n' "$*"; }
fail() { printf '\033[1;31mErreur :\033[0m %s\n' "$*" >&2; exit 1; }

[[ $EUID -ne 0 ]] || fail "lance ce script sans sudo."
[[ "$(uname -s)-$(uname -m)" == "Linux-x86_64" ]] || fail "seul Linux x86_64 est pris en charge."

info "Vérification des dépendances"
missing=()
python3 -c 'import ensurepip, venv' 2>/dev/null || missing+=(python3-venv)
python3 -c 'import gi; gi.require_version("Gtk", "3.0")' 2>/dev/null || missing+=(python3-gi gir1.2-gtk-3.0)
python3 -c 'import gi; gi.require_version("WebKit2", "4.1")' 2>/dev/null || missing+=(gir1.2-webkit2-4.1)
python3 -c 'import gi; gi.require_version("Secret", "1")' 2>/dev/null || missing+=(gir1.2-secret-1)
command -v notify-send >/dev/null || missing+=(libnotify-bin)
command -v npm >/dev/null || missing+=(nodejs npm)
if ((${#missing[@]})); then
  echo "Paquets manquants : ${missing[*]}"
  read -r -p "Les installer avec sudo apt install ? [o/N] " answer
  [[ "$answer" =~ ^[oOyY]$ ]] || fail "installe ces paquets, puis relance ce script."
  sudo apt install -y "${missing[@]}"
fi
python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' || fail "Python 3.11 ou plus récent est nécessaire."
node -e 'process.exit(Number(process.versions.node.split(".")[0]) < 20 ? 1 : 0)' || fail "Node.js 20 ou plus récent est nécessaire."

info "Construction de l'interface"
(cd "$SOURCE/frontend" && npm ci --no-fund --no-audit --loglevel=error && npm run --silent build)

info "Préparation de l'application"
rm -rf "$STAGE"
mkdir -p "$STAGE/backend" "$STAGE/frontend" "$STAGE/gateway"
cp -r "$SOURCE/backend/localmcp" "$SOURCE/backend/requirements.txt" "$STAGE/backend/"
find "$STAGE/backend" -name __pycache__ -type d -prune -exec rm -rf {} +
cp -r "$SOURCE/frontend/dist" "$STAGE/frontend/"
cp "$SOURCE/gateway/package.json" "$SOURCE/gateway/package-lock.json" "$STAGE/gateway/"
(cd "$STAGE/gateway" && npm ci --omit=dev --no-fund --no-audit --loglevel=error)
python3 -m venv --system-site-packages "$STAGE/backend/.venv"
"$STAGE/backend/.venv/bin/python" -m pip install -q --disable-pip-version-check --only-binary=:all: -r "$STAGE/backend/requirements.txt"

info "Installation dans $APP"
if [[ "$FILES_ONLY" != 1 ]]; then
  systemctl --user stop "$UNIT" 2>/dev/null || true
fi
rm -rf "$PREVIOUS"
[[ ! -d "$APP" ]] || mv "$APP" "$PREVIOUS"
mv "$STAGE" "$APP"

mkdir -p "$BIN" "$UNITS" "$SHARE/applications" "$SHARE/icons/hicolor/scalable/apps"
cat > "$BIN/localmcp-connector" <<EOF
#!/bin/sh
cd "$APP/backend" && exec .venv/bin/python -m localmcp.window "\$@"
EOF
chmod 755 "$BIN/localmcp-connector"

cat > "$UNITS/$UNIT" <<EOF
[Unit]
Description=LocalMCP Connector, gestionnaire de serveurs MCP
After=graphical-session.target

[Service]
WorkingDirectory=$APP/backend
ExecStart=$APP/backend/.venv/bin/python -m localmcp.manager
Environment="PATH=$(dirname "$(command -v node)"):$BIN:/usr/local/bin:/usr/bin:/bin:/snap/bin"
Environment=PYTHONUNBUFFERED=1
Restart=on-failure
RestartSec=3
KillMode=mixed
TimeoutStopSec=45

[Install]
WantedBy=default.target
EOF

cp "$SOURCE/config/$APP_ID.svg" "$SHARE/icons/hicolor/scalable/apps/"
cat > "$SHARE/applications/$APP_ID.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=LocalMCP Connector
Comment=Gérer les serveurs MCP locaux et leur accès distant
Exec="$BIN/localmcp-connector"
Icon=$APP_ID
Terminal=false
Categories=Development;
StartupWMClass=$APP_ID
EOF
update-desktop-database "$SHARE/applications" 2>/dev/null || true

if [[ "$FILES_ONLY" != 1 ]]; then
  info "Démarrage du gestionnaire"
  systemctl --user daemon-reload
  systemctl --user reset-failed "$UNIT" 2>/dev/null || true
  systemctl --user start "$UNIT" || true
  sleep 4
  if ! systemctl --user is-active --quiet "$UNIT"; then
    journalctl --user -u "$UNIT" -n 20 --no-pager || true
    if [[ -d "$PREVIOUS" ]]; then
      systemctl --user stop "$UNIT" 2>/dev/null || true
      rm -rf "$APP"
      mv "$PREVIOUS" "$APP"
      systemctl --user start "$UNIT" || true
      fail "la nouvelle version ne démarre pas : la précédente a été rétablie."
    fi
    fail "le gestionnaire ne démarre pas."
  fi
fi
rm -rf "$PREVIOUS"

info "Terminé. Ouvre « LocalMCP Connector » depuis le menu, ou lance : localmcp-connector"
