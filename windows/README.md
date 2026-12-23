# LocalMCP Connector pour Windows

Gestionnaire de serveurs MCP pour Windows 10 et 11 (x64). Il lance tes serveurs, vérifie qu'ils répondent, les protège par clé API et les publie par un tunnel si tu le demandes.

## Installation

Copie ce dossier sur le PC, puis double-clique sur `install.cmd`. Les droits administrateur ne sont pas nécessaires pour l'application.

Python 3.11 à 3.14 et Node.js 20 ou plus récent sont nécessaires. S'ils manquent, le script propose de les installer avec `winget`.

Ouvre ensuite **LocalMCP Connector** depuis le menu Démarrer.

**Mise à jour** : remplace le dossier par la nouvelle version, puis relance `install.cmd`. Tes données sont conservées. Si la nouvelle version ne démarre pas, la précédente est rétablie.

**Désinstallation** : `uninstall.cmd`, ou **Paramètres > Applications installées**. Les données ne sont supprimées que si tu écris `SUPPRIMER`.

## État des tests

La suite de tests a été exécutée avec Python pour Windows sous Wine, pas sur un vrai Windows. La fenêtre WebView2, les notifications et l'installation PowerShell restent à essayer sur un vrai PC.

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

### Roblox Studio

1. Dans Studio : **Assistant**, **Manage MCP Servers**, **Enable Studio as MCP server**.
2. Ouvre une place, puis ajoute et démarre le service Roblox.

Ne lance pas `mcp.bat` à la main en parallèle. Tant que Studio est fermé, le service est affiché « Déconnecté ».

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

Le gestionnaire tourne en arrière-plan. Fermer la fenêtre n'arrête rien. L'ouverture automatique avec Windows se règle dans **Paramètres**.

| Élément | Emplacement |
|---|---|
| Application | `%LOCALAPPDATA%\Programs\localmcp-connector` |
| Données et base SQLite | `%LOCALAPPDATA%\localmcp-connector` |
| Journal de démarrage | `%LOCALAPPDATA%\localmcp-connector\manager.log` |
| Secrets | Gestionnaire d'identification, entrées « LocalMCP Connector/... » |

Pour arrêter complètement le gestionnaire, dans PowerShell :

```powershell
cd "$env:LOCALAPPDATA\Programs\localmcp-connector\backend"
.venv\Scripts\python.exe start.pyw stop
```

## Sécurité

- Les passerelles n'écoutent que sur `127.0.0.1`.
- Un service sans authentification ne peut pas être publié.
- Seule l'empreinte des clés d'accès est conservée.
- Un serveur MCP exécute du code avec tes droits : n'ajoute que des serveurs de confiance.
- Mets les jetons dans les **variables secrètes**. Les variables ordinaires et les arguments sont enregistrés en clair.

## Développement

```powershell
py -m venv backend\.venv
backend\.venv\Scripts\python -m pip install -r backend\requirements-dev.txt
npm ci --prefix gateway
npm ci --prefix frontend
npm run build --prefix frontend
cd backend
.venv\Scripts\python -m pytest
```

Test réel facultatif de France Student : définis `FRANCE_STUDENT_SESSION` avant de lancer `pytest`.

Voir aussi [l'architecture](docs/ARCHITECTURE.md).
