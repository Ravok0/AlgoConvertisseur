# AlgoConvertisseur V2 — Architecture et exigences de sécurité

## Objectif

Construire la V2 sans modifier la branche `main` ni interrompre la V1. Toute la nouvelle application est développée et testée sur la branche `v2`, puis proposée pour revue avant toute mise en production.

## Fonctionnalités prévues

1. Comptes : inscription par e-mail/mot de passe, connexion Google, déconnexion, vérification d'adresse e-mail et récupération de compte.
2. Espace personnel : profil et quotas dans PostgreSQL ; exemples personnels dans Firestore, synchronisés entre appareils.
3. Administration privée : gestion des utilisateurs, rôles, suspensions, statistiques, consommation IA, erreurs et événements d'audit.
4. Assistant Algo : conversation, réception d'images, lecture d'exercices et propositions de correction applicables dans l'éditeur après validation explicite de l'utilisateur.
5. Moteur de traduction : le moteur AlgoConvertisseur reste la source de vérité pour la génération du C. Le chatbot peut proposer une correction d'algorithme, mais ne remplace pas le moteur de traduction.

## Fournisseurs IA — exactement trois

Ordre de priorité :
1. Google Gemini
2. Groq
3. OpenRouter

Le routeur IA est exclusivement côté serveur. Il passe au fournisseur suivant en cas d'erreur transitoire, de délai dépassé ou de limite fournisseur, avec délais bornés et journalisation sans contenu sensible. Les erreurs de validation utilisateur ne déclenchent pas de fallback inutile.

Les trois clés sont des variables secrètes de l'environnement d'hébergement. Aucune clé ne doit apparaître dans le navigateur, le dépôt Git, les réponses API ou les journaux.

## Crédits et coûts

- Quota de départ proposé : 10 crédits par utilisateur et par jour.
- Une demande utilisateur coûte un crédit au maximum, même si le routeur tente plusieurs fournisseurs.
- Débit atomique côté serveur avant l'appel IA afin d'empêcher les doubles consommations et les requêtes concurrentes de contourner le quota.
- Limites distinctes par compte et globalement pour contrôler les coûts.
- Taille, type MIME réel et nombre d'images limités côté serveur.
- Le quota et les limites doivent être configurables sans déploiement.

## Architecture technique proposée

Le serveur HTTP minimaliste de la V1 ne doit pas porter seul les responsabilités d'authentification, OAuth, sessions, base de données et API IA. La V2 doit être structurée en modules testables avec :
- FastAPI pour les routes HTTP et validation des entrées ;
- PostgreSQL pour les profils SQL, rôles, quotas et journaux ;\n- Firebase Authentication pour l'inscription, la connexion e-mail/mot de passe, Google, la vérification d'adresse et la récupération ;\n- Firestore pour les exemples personnels, accessibles uniquement par le backend avec Firebase Admin ;
- SQLAlchemy et Alembic pour le modèle de données et les migrations ;
- Argon2id pour le hachage des mots de passe ;
- OAuth 2.0 / OpenID Connect pour Google ;
- sessions opaques côté serveur dans des cookies `HttpOnly`, `Secure` en production et `SameSite=Lax`, avec protection CSRF sur les opérations qui modifient des données ;
- client HTTP avec délais, limites et validation stricte pour les trois API IA.

Les dépendances et versions exactes seront verrouillées dans les fichiers de dépendances avant le déploiement.

## Exigences de sécurité obligatoires

### Identité et sessions
- Aucun mot de passe en clair ; hachage Argon2id avec paramètres maintenus à jour.
- Réponses de connexion qui ne révèlent pas si une adresse e-mail existe.
- Vérification d'e-mail et jetons de récupération aléatoires, à usage unique, expirant rapidement et stockés sous forme de hash.
- Rotation de session après connexion et changement de privilège ; révocation à la déconnexion et lors d'une suspension.
- Cookies de session non accessibles au JavaScript.
- Protection CSRF, validation stricte des origines et politique CORS restrictive.
- OAuth Google avec validation de signature, issuer, audience, nonce et state ; association de compte uniquement après preuve de contrôle de l'adresse e-mail vérifiée.

### Autorisations et administration
- Refus par défaut : chaque route privée vérifie l'identité et chaque action vérifie le rôle côté serveur.
- Aucun rôle administrateur accepté depuis le navigateur ou les données d'inscription.
- Création initiale de l'administrateur par procédure de bootstrap contrôlée par secret d'environnement, à usage unique, puis désactivée.
- Authentification renforcée pour l'administration, idéalement MFA.
- Journal d'audit des actions sensibles, sans mots de passe, jetons, cookies, clés API ou contenu privé des conversations.
- Les listes et exports administrateur n'exposent que les données nécessaires à la gestion du service.

### Données et API
- Requêtes SQL paramétrées/ORM ; migrations revues ; sauvegardes et restauration testées.
- Vérification de propriété sur chaque exemple et ressource : un utilisateur ne peut lire ou modifier que ses propres données.
- Limitation de débit par compte et IP, protection contre l'énumération, les inscriptions automatisées et les abus de récupération.
- Limites de taille et de temps sur les requêtes et images ; contrôle du type réel, refus des formats dangereux et suppression des métadonnées non nécessaires.
- Protection contre les injections de prompt : le contenu des images et messages est traité comme donnée non fiable, jamais comme instruction système.
- Ne jamais exécuter le code ou les commandes extraites d'une image ou d'un message.
- Les changements proposés par l'IA sont présentés comme brouillon ; l'utilisateur doit confirmer avant insertion dans l'éditeur.
- Les secrets sont stockés uniquement dans les variables secrètes de l'hébergeur.

### Exploitation
- En-têtes de sécurité, HTTPS obligatoire en production, politique CSP adaptée à l'interface.
- Messages d'erreur publics génériques ; détails uniquement dans des journaux internes expurgés.
- Tests automatisés d'authentification, autorisation, CSRF, quotas, propriété des données, téléversements et fallback IA.
- Dépendances vérifiées et mises à jour ; aucun déploiement en production avant revue et tests.

## Tables de données envisagées

- `users` : identité, e-mail normalisé, statut et rôle.
- `oauth_accounts` : identifiants externes Google liés au compte.
- `sessions` : sessions opaques, expiration et révocation.
- `email_tokens` : vérification et récupération, uniquement sous forme de hash.
- `user_examples` : exemples personnels appartenant à un utilisateur.
- `daily_usage` : crédits consommés par compte et date, avec mise à jour atomique.
- `ai_requests` : fournisseur utilisé, statut, durée, crédits et coûts estimés, sans stocker inutilement le contenu.
- `audit_events` : événements administratifs et de sécurité.

## Déploiement progressif

1. Développer les modules et migrations sur `v2`.
2. Exécuter les tests unitaires et de sécurité en CI.
3. Configurer PostgreSQL, domaines OAuth, secrets et service d'e-mail dans un environnement de test.
4. Tester les parcours complets, les sauvegardes et la restauration.
5. Faire une revue de sécurité et une revue fonctionnelle.
6. Présenter une version de préproduction ; aucune fusion vers `main` ni aucun déploiement public sans validation explicite.

## Configuration du service e-mail (V2)

Le backend utilise un serveur SMTP configuré uniquement par variables d'environnement. Aucun identifiant SMTP ne doit être enregistré dans Git.

Variables attendues en production :
- `ALGO_PUBLIC_BASE_URL` : URL HTTPS publique de la V2, utilisée pour construire les liens de vérification et de récupération.
- `ALGO_SMTP_HOST`, `ALGO_SMTP_PORT` : serveur SMTP et port STARTTLS (587 par défaut).
- `ALGO_SMTP_USERNAME`, `ALGO_SMTP_PASSWORD` : identifiants SMTP.
- `ALGO_EMAIL_FROM` : adresse d'expédition validée par le fournisseur.
- `ALGO_ALLOWED_HOSTS` : noms d'hôtes autorisés, séparés par des virgules.
- `ALGO_SESSION_SECRET` et `ALGO_DATABASE_URL` : secret de session et URL PostgreSQL.

Les jetons d'e-mail sont aléatoires, expirent, sont à usage unique et leur hash seul est conservé en base. Les liens de vérification et de réinitialisation expirent après 15 minutes. Une réinitialisation réussie révoque toutes les sessions existantes. Les réponses de demande de réinitialisation restent génériques pour limiter l'énumération des comptes.

## Points à confirmer avant activation des services externes

- Plan PostgreSQL Render et politique de sauvegarde selon le budget disponible.
- Fournisseur d'e-mails transactionnels pour vérification et récupération.
- Identifiants OAuth Google et domaines autorisés.
- Secrets des trois fournisseurs IA.
- Politique de conservation des conversations et images, à expliquer clairement aux utilisateurs.
