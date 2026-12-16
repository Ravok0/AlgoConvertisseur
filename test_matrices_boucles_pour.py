import os
import shutil
import subprocess
import tempfile

from converter.generator_c import generate_c


def main():
    print("=== TEST DES MATRICES AVEC DEUX BOUCLES POUR ===")

    algorithm = """
Algorithme TestMatrice
Variables
    matrice : Tableau[1..2, 1..3] d'entiers
    ligne, colonne : entier
Début
    Pour ligne ← 1 À 2 Faire
        Pour colonne ← 1 À 3 Faire
            matrice[ligne, colonne] ← ligne * 10 + colonne
        Fin Pour
    Fin Pour

    Pour ligne ← 1 À 2 Faire
        Pour colonne ← 1 À 3 Faire
            Écrire(matrice[ligne, colonne])
        Fin Pour
    Fin Pour
Fin
"""

    try:
        generated_c = generate_c(algorithm)
    except Exception as error:
        print(f"[ECHEC] Traduction de la matrice : {error}")
        return 1

    gcc = shutil.which("gcc")
    if not gcc:
        print("[ECHEC] GCC introuvable. Vérifie le PATH de GCC.")
        return 1

    with tempfile.TemporaryDirectory() as directory:
        c_file = os.path.join(directory, "matrice.c")
        exe_file = os.path.join(directory, "matrice.exe")

        with open(c_file, "w", encoding="utf-8") as file:
            file.write(generated_c)

        compilation = subprocess.run(
            [gcc, c_file, "-o", exe_file],
            capture_output=True,
            text=True
        )
        if compilation.returncode != 0:
            print("[ECHEC] Compilation C impossible.")
            print(compilation.stderr)
            return 1

        result = subprocess.run(
            [exe_file],
            capture_output=True,
            text=True
        )

    if result.returncode != 0:
        print("[ECHEC] Exécution impossible.")
        print(result.stderr)
        return 1

    expected = ["11", "12", "13", "21", "22", "23"]
    actual = result.stdout.splitlines()

    if actual != expected:
        print("[ECHEC] Résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print(result.stderr)
        return 1

    for value in expected:
        print(f"[OK] Valeur de la matrice : {value}")

    print("\nTOUS LES TESTS DES MATRICES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
