# Architecture, version Windows

## Vue d'ensemble

```mermaid
flowchart TD
UI[Fenêtre WebView2] -->|HTTP + jeton local| M[Gestionnaire en arrière-plan]
M --> DB[(SQLite)]
M --> K[Gestionnaire d'identification]
M --> S[Services MCP]
M --> T[Tunnels]
M --> AI[Fournisseur IA]
C[Client distant] --> TU[Tunnel] --> G[Passerelle authentifiée 127.0.0.1:8004, 8005...]
G --> SG[supergateway, port interne] --> ST[Serveur STDIO]
```

La fenêtre n'est qu'un client. La fermer n'a aucun effet sur le gestionnaire ni sur les services.

## Choix techniques

| Élément | Choix | Raison |
|---|---|---|
| Gestionnaire | Python 3, asyncio, aiohttp | Un seul langage côté backend |
| Interface | React, TypeScript, Vite 6 | Compatible avec Node 20 |
| Fenêtre | pywebview et WebView2, Edge en secours | WebView2 est fourni avec Windows 11 et Edge |
| Conversion STDIO → HTTP | supergateway 4.5.0, version épinglée | Protocole MCP maintenu par un projet dédié |
| Persistance | SQLite | Module standard de Python |
| Secrets | Gestionnaire d'identification | Stockage natif, protégé par le compte Windows |

La version Linux est un projet séparé. Les modules sans lien avec le système sont identiques.

## Modules du backend

| Module | Responsabilité |
|---|---|
| `database.py` | Connexion SQLite et migrations |
| `events.py` | Diffusion des événements vers l'interface |
| `journal.py` | Journal persistant et masquage des secrets |
| `secret_store.py` | Accès au Gestionnaire d'identification |
| `keys.py` | Création, vérification, rotation et révocation des clés |
| `win32.py` | Appels à l'API Windows : jobs, mutex, secrets, ports |
| `background.py` | Relance le gestionnaire après un arrêt anormal |
| `session.py` | Lien entre la fenêtre, l'installation et le gestionnaire |
| `processes.py` | Lancement, surveillance et arrêt des processus |
| `mcp_probe.py` | Vérification réelle par le protocole MCP |
| `gateway.py` | Authentification, limitation, relais et routeur commun |
| `services.py` | Cycle de vie des serveurs MCP |
| `tunnels.py` | `TunnelManager` et fournisseurs de tunnels |
| `providers/` | Interface IA générique et `FranceStudentProvider` |
| `api.py` | API locale de l'interface |
| `manager.py` | Assemblage des modules et vie du gestionnaire |
| `window.py` | Fenêtre de l'interface |
| `desktop.py` | Notifications et démarrage automatique |
| `integrations.py` | Assistants Blender et Roblox Studio |
| `roblox.py` | Recherche et lancement du serveur MCP de Studio |
| `cloudflared.py` | Téléchargement vérifié de cloudflared |
| `assistant.py` | Préparation des demandes à l'IA et historique local |
| `sse.py` | Lecture des flux SSE |

## Cycle de vie d'un service

`stopped → starting → active → stopping → stopped`

- `active` exige une poignée de main MCP réussie (`initialize`, puis `tools/list`).
- `disconnected` signale un service lancé mais injoignable, une application compagnon absente ou un serveur qui n'annonce aucun outil. Exemples : l'add-on Blender n'écoute pas sur le port 9876, Roblox Studio est fermé.
- `error` signale un échec de démarrage ou un crash.

Une vérification légère a lieu toutes les 10 secondes. La liste d'outils n'est redemandée que si elle était vide. La poignée de main complète n'est pas répétée en boucle, car chaque session de supergateway démarre un nouveau processus STDIO.

### Processus orphelins

1. Chaque service est créé suspendu, placé dans un objet Job, puis démarré. Ses descendants y restent.
2. L'arrêt termine le job entier. Windows n'a pas d'équivalent de `SIGTERM` pour un programme sans fenêtre : l'arrêt est donc immédiat.
3. Si le gestionnaire disparaît, Windows ferme le job et tue ses processus.

### Ligne de commande

supergateway lance les serveurs STDIO avec `cmd.exe`. Les arguments sont échappés pour que `&`, `|`, `%` ou les guillemets arrivent intacts, y compris par un script `.cmd` comme `npx`.

### Redémarrage

Le redémarrage automatique attend 2, 4, 8, 16, puis 32 secondes. Il s'arrête après cinq échecs consécutifs. Le compteur repart de zéro après cinq minutes de fonctionnement.

## Accès distant

### Passerelle

Chaque service possède une passerelle sur son port local. Elle écoute uniquement sur `127.0.0.1` et :

- vérifie une clé `Authorization: Bearer` ou `X-API-Key` ;
- refuse les requêtes envoyées par une page web (`Origin`) ;
- limite le débit et la taille des requêtes ;
- journalise les accès sans enregistrer les clés ;
- relaie les réponses au fil de l'eau.

Supergateway écoute sur un autre port local, protégé par une clé interne renouvelée à chaque démarrage. Il n'est jamais relié à un tunnel.

Un tunnel est refusé si l'authentification du service est désactivée.

### Routeur commun

Un routeur local expose `/<service>/mcp`. Il permet de servir plusieurs services avec un seul domaine, ce qui convient au domaine unique de l'offre gratuite de ngrok.

### Fournisseurs

| Fournisseur | URL stable | Remarque |
|---|---|---|
| ngrok | Oui, domaine attribué au compte | Offre gratuite : 1 domaine, 3 endpoints, 3 agents |
| Cloudflare, tunnel nommé | Oui | Demande un compte et un domaine |
| Cloudflare, tunnel rapide | Non | Essais uniquement : pas de SSE officiel, URL variable |

Sources : <https://ngrok.com/docs/pricing-limits> et <https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/>.

## Sécurité locale

- L'API du gestionnaire écoute sur `127.0.0.1` et exige un jeton aléatoire.
- Ce jeton est placé dans `%LOCALAPPDATA%\localmcp-connector\run`, réservé à l'utilisateur.
- Les clés d'accès aux services sont stockées sous forme d'empreinte SHA-256. Elles contiennent 256 bits aléatoires : un hachage lent n'apporterait rien.
- Les secrets ne sont jamais renvoyés à l'interface, seulement leur présence.
- Les exports de configuration excluent les secrets.

**Limite** : un programme lancé par le même utilisateur peut accéder aux mêmes ressources que l'application. Les serveurs MCP ajoutés doivent être de confiance.

## Intelligence artificielle

Les fonctionnalités IA dépendent de l'interface `AIProvider`, pas de France Student. `FranceStudentProvider` utilise la session du compte de l'utilisateur (`next-auth.session-token`), envoyée dans l'en-tête `Authorization`. Ses routes sont documentées par l'API : `/user/usage`, `/chats/agents` et `/chats/stream`. Le jeton est vérifié avant d'être enregistré, puis conservé dans le Gestionnaire d'identification.

Une panne de l'IA n'a aucun effet sur les services MCP. Les journaux sont masqués avant tout envoi, et l'envoi a toujours lieu à la demande de l'utilisateur.

## Base de données

| Table | Contenu |
|---|---|
| `services` | Configuration des serveurs MCP |
| `settings` | Paramètres |
| `events` | Journal |
| `api_keys` | Empreintes et métadonnées des clés |
| `clients` | Clients MCP observés |
| `tunnels` | Configuration et métadonnées des tunnels |
| `ai_exchanges` | Historique local des échanges IA |

Les migrations sont numérotées par `PRAGMA user_version` et appliquées chacune dans une transaction.

## Roblox Studio

L'intégration lance `%LOCALAPPDATA%\Roblox\mcp.bat`, fourni par Studio. À défaut, elle prend le `StudioMCP.exe` le plus récent dans `Roblox\Versions`.

La page Roblox vérifie la présence de ce serveur, le réglage MCP de Studio, si Studio est ouvert et les outils reçus.
