# AlgoConverter

Traducteur d'algorithmes en français vers le langage C.

## Lancer l'application (Windows)

1. Ouvrir PowerShell à la racine du projet.
2. Activer l'environnement virtuel si le projet en utilise un :
   `.venv\Scripts\Activate.ps1`
3. Lancer le serveur :

   `python app.py`

4. Ouvrir dans le navigateur : http://127.0.0.1:8000

Aucune dépendance web externe n'est nécessaire : le serveur utilise la bibliothèque standard de Python.

## Utilisation

- Écrire un algorithme ou ouvrir un fichier texte (.txt, .algo, .alg).
- Cliquer sur **Traduire**.
- Copier le code C généré.

Le moteur de traduction est celui de `converter/generator_c.py`. Cette interface ne compile pas et n'exécute pas le code C.

## Structure

- `app.py` : serveur HTTP local et API de traduction.
- `interface/index.html` : interface web.
- `converter/generator_c.py` : moteur de traduction.
