# Configuration Neon + Render pour AlgoConvertisseur V2

Cette procédure concerne uniquement la branche `v2`. Ne jamais copier ces secrets dans GitHub, dans le code source ou dans une conversation.

## 1. Créer la base Neon

1. Créer un compte sur https://neon.tech/ et rester sur l'offre Free.
2. Créer un projet PostgreSQL pour AlgoConvertisseur V2.
3. Choisir une région proche de l'hébergement Render si possible.
4. Dans le tableau de bord Neon, ouvrir **Connect** et copier la chaîne de connexion PostgreSQL.
5. Garder le mot de passe privé. Ne pas le mettre dans un fichier suivi par Git.

Le backend accepte la forme standard `postgresql://...` de Neon et la convertit vers le pilote SQLAlchemy `psycopg 3` déjà installé. Conserver le paramètre TLS `sslmode=require` fourni par Neon.

## 2. Variables Render nécessaires

Dans les variables d'environnement du service Render V2, définir :

| Variable | Valeur |
|---|---|
| `ALGO_ENVIRONMENT` | `production` |
| `ALGO_DATABASE_URL` | Chaîne de connexion Neon complète, privée |
| `ALGO_FIREBASE_PROJECT_ID` | `algoconvertisseur-v2-e5930` |
| `ALGO_FIREBASE_SERVICE_ACCOUNT_JSON` | Contenu JSON du compte de service Firebase, privé |
| `ALGO_BREVO_API_KEY` | Clé API Brevo, privée |
| `ALGO_EMAIL_FROM` | Adresse expéditrice vérifiée dans Brevo |
| `ALGO_PUBLIC_BASE_URL` | URL HTTPS publique exacte du service |
| `ALGO_ALLOWED_HOSTS` | Nom d'hôte exact du service, sans protocole |

Les valeurs privées doivent être saisies directement dans le tableau de bord Render, jamais dans ce dépôt. Pour `ALGO_FIREBASE_SERVICE_ACCOUNT_JSON`, utiliser le contenu du fichier de compte de service local ; ne jamais téléverser ce fichier dans GitHub.

## 3. Migrations et démarrage

La commande de démarrage Render exécute `alembic upgrade head` avant Uvicorn. Les migrations créent/actualisent le schéma PostgreSQL avant que l'application accepte le trafic.

Le déploiement ne doit être lancé qu'après avoir créé Neon et renseigné toutes les variables requises. Un premier démarrage en mode production échouera volontairement si une variable obligatoire manque.

## 4. Sécurité

- Ne jamais publier `ALGO_DATABASE_URL`, le mot de passe Neon, le JSON Firebase ou la clé Brevo.
- Ne pas utiliser le compte Firebase Admin côté navigateur.
- Ne pas committer de fichier `.env` ou de JSON de service account.
- Garder les tests et les changements sur la branche `v2` ; ne pas fusionner dans `main` sans décision explicite.


## Chatbot IA (Gemini, Groq et OpenRouter)

Le backend V2 expose le chatbot authentifié sur `POST /api/chat`.
Les fournisseurs sont appelés dans cet ordre : Gemini, Groq, puis OpenRouter.
Les clés sont des variables secrètes Render : `ALGO_GEMINI_API_KEY`,
`ALGO_GROQ_API_KEY` et `ALGO_OPENROUTER_API_KEY`. Ne jamais les ajouter
au dépôt Git ou au code du navigateur.

Les modèles peuvent être ajustés sans modifier le code avec
`ALGO_GEMINI_MODEL`, `ALGO_GROQ_MODEL` et `ALGO_OPENROUTER_MODEL`.
Les valeurs par défaut sont définies dans `v2_backend/config.py`.

Chaque requête du chatbot exige un compte avec une adresse vérifiée.
Le serveur réserve atomiquement un crédit avant l'appel IA : 10 crédits
maximum par utilisateur et par jour UTC, un seul crédit pour toute la chaîne
de secours. Une requête en échec après réservation consomme également son
crédit. L'historique des conversations n'est pas enregistré dans cette version.

Aucun déploiement n'est déclenché par ces changements. Configure les clés
uniquement dans les variables d'environnement du service, après vérification
et accord explicite avant tout déploiement.
