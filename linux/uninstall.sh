#!/usr/bin/env bash
# Désinstalle LocalMCP Connector. Les données sont conservées, sauf confirmation explicite.
set -euo pipefail

APP="$HOME/.local/lib/localmcp-connector"
SHARE="$HOME/.local/share"
DATA="$SHARE/localmcp-connector"
UNIT="localmcp-connector.service"
APP_ID="org.localmcp.Connector"

read -r -p "Désinstaller LocalMCP Connector ? [o/N] " answer
[[ "$answer" =~ ^[oOyY]$ ]] || exit 0

if [[ "${LOCALMCP_FILES_ONLY:-0}" != 1 ]]; then
  systemctl --user disable --now "$UNIT" 2>/dev/null || true
fi
rm -f "$HOME/.config/systemd/user/$UNIT" "$HOME/.local/bin/localmcp-connector" \
  "$SHARE/applications/$APP_ID.desktop" "$SHARE/icons/hicolor/scalable/apps/$APP_ID.svg"
rm -rf "$APP" "$APP.new" "$APP.old"
if [[ "${LOCALMCP_FILES_ONLY:-0}" != 1 ]]; then
  systemctl --user daemon-reload
fi

echo "L'application est désinstallée."
if [[ -d "$DATA" ]]; then
  echo "Tes données sont dans $DATA (services, clés, journal)."
  read -r -p "Pour les supprimer définitivement, écris SUPPRIMER. Sinon, appuie sur Entrée : " answer
  if [[ "$answer" == "SUPPRIMER" ]]; then
    rm -rf "$DATA"
    echo "Données supprimées. Les secrets restent dans le trousseau :"
    echo "ouvre « Mots de passe et clés » et supprime les entrées « LocalMCP Connector »."
  else
    echo "Données conservées."
  fi
fi
