# LocalMCP Connector

Gestionnaire de serveurs MCP pour **Linux** et **Windows**. Il lance tes serveurs, vérifie qu'ils répondent, les protège par clé d'accès et les publie par un tunnel si tu le demandes.

- Serveurs STDIO, HTTP, SSE et personnalisés
- Intégrations Blender et Roblox Studio
- Tunnels ngrok et Cloudflare, facultatifs
- Secrets gardés dans le stockage sécurisé du système
- Écoute sur `127.0.0.1` uniquement

## Installation

Télécharge l'archive de ton système dans l'onglet **Releases**, puis décompresse-la. Tu peux aussi cloner ce dépôt.

| Système | Installation | Guide |
|---|---|---|
| Ubuntu, GNOME, x86_64 | `./install.sh`, sans `sudo` | [Guide Linux](linux/README.md) |
| Windows 10 et 11, x64 | Double-clic sur `install.cmd` | [Guide Windows](windows/README.md) |

Dans un clone, ces scripts sont dans les dossiers `linux/` et `windows/`. Python 3.11 et Node.js 20 sont les versions minimales. Une connexion Internet est nécessaire pendant l'installation.

## État du projet

| Élément | État |
|---|---|
| Linux | Installé et utilisé sur Ubuntu 26.04 |
| Windows | Tests exécutés sous Wine ; fenêtre, notifications et Studio à essayer sur un vrai PC |
| Roblox Studio sous Linux | Expérimental, avec Vinegar ; lecture essayée, modification de la place non essayée |
| Tunnels ngrok et Cloudflare | À essayer avec de vrais comptes |

## Organisation

```text
linux/      application Linux complète, avec ses tests
windows/    application Windows complète, avec ses tests
.github/    tests et publication automatiques
```

Les deux versions sont indépendantes. Une correction commune doit être reportée dans les deux dossiers.

## Publier une version

1. Mets le même numéro dans `linux/backend/localmcp/__init__.py` et `windows/backend/localmcp/__init__.py`.
2. Crée et envoie l'étiquette correspondante :

```bash
git tag v1.0.0
git push origin v1.0.0
```

GitHub lance les tests des deux versions. S'ils réussissent, il crée la release avec une archive Linux et une archive Windows.

## Sécurité

Un serveur MCP exécute du code avec tes droits : n'ajoute que des serveurs de confiance. Ne mets jamais de clé, de jeton de session ou de base SQLite dans une issue ou un commit.

LocalMCP Connector est un projet indépendant, sans lien officiel avec Roblox, Blender, ngrok, Cloudflare ou France Student.
