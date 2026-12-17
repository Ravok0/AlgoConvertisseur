# AlgoConvertisseur

Traducteur d'algorithmes écrits en français vers le langage C.

## Lancer localement (Windows)

1. Ouvrir PowerShell à la racine du projet.
2. Activer l'environnement virtuel si nécessaire :

   `.venv\\Scripts\\Activate.ps1`

3. Lancer le serveur :

   `python app.py`

4. Ouvrir http://127.0.0.1:8000.

Le serveur utilise uniquement la bibliothèque standard de Python.

## Utilisation

- Écrire un algorithme ou ouvrir un fichier texte (.txt, .algo, .alg).
- Cliquer sur **Traduire**.
- Copier le code C généré.
- Consulter les exemples, les ressources d'apprentissage et le guide.
- Les exemples personnels sont conservés dans le stockage local du navigateur. Ils ne sont pas synchronisés entre appareils.

L'interface ne compile pas et n'exécute pas le code C. Le moteur traduit le contenu fourni sans ajouter de contrôles d'exécution qui ne figurent pas dans l'algorithme source. Une instruction `Ecrire` dont le texte se termine par un espace sert d'invite et reste sur la même ligne que la saisie suivante.

## Tests

Lancer toute la campagne localement :

`python test_complet.py`

Les tests qui compilent le code C nécessitent GCC. Les opérations mathématiques nécessitent l'édition de liens avec la bibliothèque mathématique, déjà prévu dans le test.

Une campagne GitHub Actions est configurée dans `.github/workflows/tests.yml`.

## Déploiement

Le fichier `render.yaml` prépare le déploiement sur Render :

1. Connecter le dépôt GitHub à Render.
2. Créer le Web Service à partir du fichier Blueprint.
3. Laisser Render utiliser `python app.py` comme commande de démarrage.
4. Après attribution du domaine public, définir la variable d'environnement `SITE_URL` avec l'URL HTTPS exacte du site, sans slash final.

En local, le serveur écoute uniquement sur `127.0.0.1`. Sur Render, il écoute sur `0.0.0.0` et utilise le port fourni par l'hébergeur. L'API limite le corps d'une requête à 100 Ko, un algorithme à 5 000 lignes et chaque adresse IP à 30 traductions par minute. Les routes `/robots.txt` et `/sitemap.xml` utilisent le domaine courant ou `SITE_URL`.

Après mise en ligne, ajouter le domaine à Google Search Console et envoyer le sitemap. L'indexation et le classement dans Google ne sont jamais garantis.

## Structure

- `app.py` : serveur HTTP et API de traduction.
- `interface/index.html` : interface et ressources pédagogiques.
- `converter/generator_c.py` : moteur de traduction.
- `test_complet.py` : campagne de tests.
- `render.yaml` : configuration de déploiement.
