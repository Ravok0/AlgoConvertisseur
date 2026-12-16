import os
import shutil
import subprocess
import tempfile

from converter.generator_c import generate_c


def compile_and_run(algorithm):
    gcc = shutil.which("gcc")
    if not gcc:
        raise RuntimeError("GCC introuvable. Vérifie le PATH de GCC.")

    with tempfile.TemporaryDirectory() as directory:
        c_file = os.path.join(directory, "matrice.c")
        exe_file = os.path.join(directory, "matrice.exe")

        with open(c_file, "w", encoding="utf-8") as file:
            file.write(generate_c(algorithm))

        compilation = subprocess.run(
            [gcc, c_file, "-o", exe_file],
            capture_output=True,
            text=True
        )
        if compilation.returncode != 0:
            raise AssertionError(
                "Compilation C échouée :\n" + compilation.stderr
            )

        return subprocess.run(
            [exe_file],
            capture_output=True,
            text=True
        )


def verifier_erreur_indice(titre, algorithm):
    result = compile_and_run(algorithm)

    if result.returncode != 0 and "Indice hors limites" in result.stderr:
        print(f"[OK] {titre} : erreur détectée à l'exécution.")
        return True

    print(f"[ECHEC] {titre} : l'indice invalide n'a pas été bloqué.")
    print(result.stdout)
    print(result.stderr)
    return False


def main():
    print("=== TEST DES INDICES DYNAMIQUES DES MATRICES ===")

    valid_algorithm = """
Algorithme TestMatriceValide
Variables
    matrice : Tableau[1..2, 1..3] d'entiers
    ligne, colonne : entier
Début
    ligne ← 2
    colonne ← 3
    matrice[ligne, colonne] ← 42
    Écrire(matrice[ligne, colonne])
Fin
"""
    try:
        result = compile_and_run(valid_algorithm)
        if result.returncode == 0 and result.stdout.strip() == "42":
            print("[OK] Indices dynamiques valides : matrice[2, 3] affiche 42.")
        else:
            print("[ECHEC] Indices valides : sortie inattendue.")
            print(result.stdout)
            print(result.stderr)
            return 1
    except Exception as error:
        print(f"[ECHEC] Indices valides : {error}")
        return 1

    invalid_row_algorithm = """
Algorithme TestLigneInvalide
Variables
    matrice : Tableau[1..2, 1..3] d'entiers
    ligne, colonne : entier
Début
    ligne ← 3
    colonne ← 2
    Écrire(matrice[ligne, colonne])
Fin
"""
    invalid_column_algorithm = """
Algorithme TestColonneInvalide
Variables
    matrice : Tableau[1..2, 1..3] d'entiers
    ligne, colonne : entier
Début
    ligne ← 1
    colonne ← 4
    Écrire(matrice[ligne, colonne])
Fin
"""

    try:
        if not verifier_erreur_indice(
            "Ligne au-dessus de la limite (3 au lieu de 1..2)",
            invalid_row_algorithm
        ):
            return 1

        if not verifier_erreur_indice(
            "Colonne au-dessus de la limite (4 au lieu de 1..3)",
            invalid_column_algorithm
        ):
            return 1
    except Exception as error:
        print(f"[ECHEC] Vérification des limites : {error}")
        return 1

    print("\nTOUS LES TESTS DES INDICES DYNAMIQUES DES MATRICES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
