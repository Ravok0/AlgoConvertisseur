# AlgoConvertisseur V2 — Architecture et exigences de sécurité

## Objectif

Construire la V2 sans modifier la branche `main` ni interrompre la V1. Toute la nouvelle application est développée et testée sur la branche `v2`. Aucun déploiement ni aucune fusion vers `main` sans validation explicite.

## Fonctionnalités prévues

1. Comptes : inscription e-mail/mot de passe, connexion Google, déconnexion, vérification d'adresse et récupération.
2. Espace personnel : profil, rôles et quotas dans PostgreSQL ; exemples personnels dans Firestore, synchronisés entre appareils.
3. Administration privée : gestion des utilisateurs, rôles, suspensions, statistiques, consommation IA, erreurs et événements d'audit.
4. Assistant Algo : conversation, réception d'images, lecture d'exercices et propositions de correction applicables dans l'éditeur après validation explicite.
5. Moteur de traduction : AlgoConvertisseur reste la source de vérité pour la génération du C. Le chatbot peut proposer une correction d'algorithme, mais ne remplace pas le moteur.

## Fournisseurs IA — exactement trois

Ordre de priorité :
1. Google Gemini
2. Groq
3. OpenRouter

Le routeur IA est exclusivement côté serveur. Il passe au fournisseur suivant en cas d'erreur transitoire, de délai dépassé ou de limite fournisseur. Les erreurs de validation utilisateur ne déclenchent pas de fallback inutile.

Les trois clés sont des variables secrètes. Aucune clé ne doit apparaître dans le navigateur, le dépôt Git, les réponses API ou les journaux.

## Crédits et coûts

- Quota initial : 10 crédits par utilisateur et par jour.
- Une demande utilisateur coûte un crédit au maximum, même si plusieurs fournisseurs sont sollicités.
- Débit atomique côté serveur avant l'appel IA afin d'empêcher les doubles consommations.
- Limites distinctes par compte et globalement pour contrôler les coûts.
- Taille, type MIME réel et nombre d'images limités côté serveur.

## Architecture technique

- FastAPI pour les routes HTTP et la validation des entrées.
- Firebase Authentication pour l'identité : e-mail/mot de passe, Google, vérification d'adresse et récupération.
- Firebase ID tokens transmis dans `Authorization: Bearer`, vérifiés côté serveur avec contrôle de révocation.
- PostgreSQL pour les profils SQL, rôles, quotas, demandes IA et journaux.
- L'UID Firebase est associé au profil SQL via la colonne unique `users.firebase_uid`. L'identifiant SQL entier reste la clé interne des relations.
- Firestore pour les exemples personnels, accessibles uniquement par le backend avec Firebase Admin.
- SQLAlchemy et Alembic pour les modèles SQL et les migrations.
- Brevo pour les e-mails transactionnels.
- Client HTTP avec délais, limites et validation stricte pour les trois API IA.

Les règles Firestore côté client restent en refus total. Le backend utilise Firebase Admin et construit le chemin des exemples à partir de l'UID vérifié, jamais d'un UID fourni par le navigateur.

## Exigences de sécurité

### Identité et sessions
- Les mots de passe sont gérés par Firebase Authentication ; aucun mot de passe n'est stocké dans PostgreSQL.
- Chaque route privée vérifie le Firebase ID token côté serveur et exige une adresse e-mail vérifiée.
- La déconnexion révoque les jetons de rafraîchissement Firebase ; les jetons révoqués sont refusés côté serveur.
- Les réponses de récupération ne révèlent pas si une adresse e-mail existe.
- Les liens de vérification et de récupération Firebase sont envoyés via Brevo.
- Google est géré par Firebase Authentication ; l'association d'un compte SQL existant exige une adresse vérifiée.

### Autorisations et administration
- Refus par défaut : chaque route privée vérifie l'identité et chaque action vérifie le rôle côté serveur.
- Aucun rôle administrateur accepté depuis le navigateur ou les données d'inscription.
- Création initiale de l'administrateur par une procédure CLI privée qui lie un compte Firebase existant et vérifié.
- MFA obligatoire pour chaque administrateur autorisé. Chaque compte possède un secret TOTP et des codes de secours indépendants ; les API administratives et commandes privilégiées exigent une session MFA individuelle valide.
- Journal d'audit des actions sensibles, sans mots de passe, jetons, clés API ni contenu privé inutile.

### Données et API
- Requêtes SQL paramétrées/ORM ; migrations revues ; sauvegardes et restauration testées.
- Vérification de propriété sur chaque exemple : le backend utilise exclusivement l'UID Firebase issu du jeton vérifié.
- Limitation de débit par compte et IP, protection contre l'énumération et les abus de récupération.
- Limites de taille et de temps sur les requêtes et images ; contrôle du type réel et refus des formats dangereux.
- Le contenu des images et messages est traité comme donnée non fiable, jamais comme instruction système.
- Ne jamais exécuter le code ou les commandes extraites d'une image ou d'un message.
- Les changements proposés par l'IA restent des brouillons ; l'utilisateur confirme avant insertion dans l'éditeur.
- Les secrets restent uniquement dans les variables secrètes de l'hébergeur.

### Exploitation
- En-têtes de sécurité et HTTPS obligatoire en production.
- Messages d'erreur publics génériques ; détails uniquement dans des journaux internes expurgés.
- Tests automatisés d'authentification, autorisation, quotas, propriété des données, téléversements et fallback IA.
- Aucun déploiement public avant revue fonctionnelle et sécurité.

## Tables et collections

PostgreSQL :
- `users` : profil, e-mail, UID Firebase, statut et rôle.
- `daily_usage` : crédits consommés par compte et date.
- `ai_requests` : fournisseur utilisé, statut, durée, crédits et coûts estimés.
- `audit_events` : événements administratifs et de sécurité.
- `user_examples` : ancien stockage SQL conservé temporairement pendant la transition.

Firestore :
- `users/{firebase_uid}/examples/{example_id}` : exemples personnels appartenant à l'utilisateur correspondant.

## Configuration Firebase et Brevo

Variables d'environnement attendues en production :
- `ALGO_FIREBASE_PROJECT_ID` : identifiant du projet Firebase.
- `ALGO_FIREBASE_SERVICE_ACCOUNT_JSON` ou `ALGO_FIREBASE_SERVICE_ACCOUNT_PATH` : identifiants privés Firebase Admin, uniquement côté serveur.
- `ALGO_BREVO_API_KEY` : clé API Brevo.
- `ALGO_EMAIL_FROM` : adresse d'expédition vérifiée dans Brevo.
- `ALGO_EMAIL_FROM_NAME` : nom d'expéditeur, par défaut AlgoConvertisseur.
- `ALGO_PUBLIC_BASE_URL` : URL HTTPS publique de la V2.
- `ALGO_DATABASE_URL` : URL PostgreSQL.
- `ALGO_ALLOWED_HOSTS` : noms d'hôtes autorisés, séparés par des virgules.

Ne jamais committer le JSON du compte de service Firebase, une clé Brevo ou une autre clé API. Les règles Firestore du client restent en refus total (`allow read, write: if false`).

## Déploiement progressif

1. Développer les modules et migrations sur `v2`.
2. Exécuter les tests unitaires et de sécurité en CI.
3. Configurer les services externes dans un environnement de test gratuit.
4. Tester les parcours complets, les sauvegardes et la restauration.
5. Faire une revue de sécurité et une revue fonctionnelle.
6. Présenter une version de préproduction ; aucune fusion vers `main` ni aucun déploiement public sans validation explicite.
