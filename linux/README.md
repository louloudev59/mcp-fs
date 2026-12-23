# LocalMCP Connector

Gestionnaire de serveurs MCP pour Ubuntu (GNOME, x86_64). Il lance tes serveurs, vérifie qu'ils répondent, les protège par clé API et les publie par un tunnel si tu le demandes.

## Installation

```bash
./install.sh
```

Lance le script sans `sudo`. Il demande ton accord s'il doit installer des paquets Ubuntu. Node.js 20 et Python 3.11 sont les versions minimales.

Ouvre ensuite **LocalMCP Connector** depuis le menu des applications, ou lance `localmcp-connector`.

**Mise à jour** : récupère la nouvelle version du code, puis relance `./install.sh`. Tes données sont conservées. Si la nouvelle version ne démarre pas, la précédente est rétablie.

**Désinstallation** : `./uninstall.sh`. Les données ne sont supprimées que si tu écris `SUPPRIMER`.

## Premiers pas

1. Ajoute un service, ou choisis Blender dans la barre latérale.
2. Démarre-le. Il devient « Actif » après une vraie réponse MCP.
3. Crée une clé dans **Clés API** et copie-la : elle n'est affichée qu'une fois.
4. Pour un accès distant, crée un tunnel, puis copie l'URL publique dans **Clients MCP**.

### Blender

1. Ouvre la page Blender et ajoute le service.
2. Clique sur **Installer l'add-on**.
3. Dans Blender, active « MCP for Blender » dans les préférences, puis **Start MCP Server** dans le panneau N.

Tant que l'add-on ne répond pas, le service est affiché « Déconnecté ».

### Roblox Studio (expérimental)

Studio n'existe pas en version Linux. L'intégration lance `StudioMCP.exe` avec le Wine de Vinegar, dans le bac à sable de Studio.

1. Dans Studio : **Assistant**, **Manage MCP Servers**, **Enable Studio as MCP server**.
2. Ouvre une place, puis démarre le service Roblox.

La page Roblox vérifie chaque étape. Tant que Studio est fermé, le service est affiché « Déconnecté » ; il se relie seul à son ouverture. Studio n'affiche un client connecté que pendant qu'une IA utilise ses outils.

Essayé avec Vinegar 1.9.4 (Flatpak) et fs-cli : les 50 outils sont reçus et la lecture du Workspace fonctionne. Les outils qui modifient la place n'ont pas encore été essayés.

Alternative : lance Studio sur un PC Windows, protège son endpoint MCP, puis ajoute-le ici comme service HTTP.

### Tunnels

| Fournisseur | À savoir |
|---|---|
| ngrok | Installe l'agent officiel et ajoute ton authtoken. L'offre gratuite a un seul domaine : choisis le routeur commun pour publier plusieurs services. |
| Cloudflare Tunnel | Demande un domaine et le jeton du tunnel. Le nom d'hôte doit pointer vers le port local affiché. |
| Cloudflare, tunnel rapide | Pour les essais : l'adresse change à chaque démarrage et SSE n'est pas pris en charge. |

### France Student

Dans **Paramètres**, lie ton compte avec ton jeton de session :

1. Connecte-toi sur <https://ia.francestudent.org>.
2. Appuie sur F12, ouvre **Application** (Chrome, Edge) ou **Stockage** (Firefox), puis **Cookies**.
3. Copie la valeur de `next-auth.session-token`, colle-la dans l'application, puis choisis un modèle.

Ce jeton donne accès à ton compte, comme un mot de passe. Quand la session expire, lie de nouveau ton compte. Les échanges apparaissent dans tes discussions France Student. Les serveurs MCP fonctionnent sans ce compte.

## Fonctionnement

Le gestionnaire est un service utilisateur systemd. Fermer la fenêtre n'arrête rien.

```bash
systemctl --user status localmcp-connector
systemctl --user stop localmcp-connector
journalctl --user -u localmcp-connector
```

| Élément | Emplacement |
|---|---|
| Application | `~/.local/lib/localmcp-connector` |
| Base SQLite | `~/.local/share/localmcp-connector` |
| Secrets | Trousseau GNOME |

## Sécurité

- Les passerelles n'écoutent que sur `127.0.0.1`.
- Un service sans authentification ne peut pas être publié.
- Seule l'empreinte des clés d'accès est conservée.
- Un serveur MCP exécute du code avec tes droits : n'ajoute que des serveurs de confiance.
- Mets les jetons dans les **variables secrètes**. Les variables ordinaires et les arguments sont enregistrés en clair.

## Développement

```bash
python3 -m venv --system-site-packages backend/.venv
backend/.venv/bin/pip install -r backend/requirements-dev.txt
npm ci --prefix gateway
npm ci --prefix frontend
npm run build --prefix frontend
cd backend && .venv/bin/python -m pytest
```

Test réel facultatif de France Student : définis `FRANCE_STUDENT_SESSION` avant de lancer `pytest`.

`scripts/check_app.py` contrôle une application installée dans Chrome et dans sa fenêtre, avec des données temporaires.

Voir aussi [l'architecture](docs/ARCHITECTURE.md).
