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
        c_file = os.path.join(directory, "matrice_3d.c")
        exe_file = os.path.join(directory, "matrice_3d.exe")

        with open(c_file, "w", encoding="utf-8") as file:
            file.write(generate_c(algorithm))

        compilation = subprocess.run(
            [gcc, c_file, "-o", exe_file],
            capture_output=True,
            text=True
        )
        if compilation.returncode != 0:
            raise AssertionError(
                "Compilation C échouée :\\n" + compilation.stderr
            )

        return subprocess.run(
            [exe_file],
            capture_output=True,
            text=True
        )


def verifier_indice_invalide(titre, algorithm):
    result = compile_and_run(algorithm)

    if result.returncode != 0 and "Indice hors limites" in result.stderr:
        print(f"[OK] {titre} : indice invalide bloqué.")
        return True

    print(f"[ECHEC] {titre} : indice invalide non bloqué.")
    print(result.stdout)
    print(result.stderr)
    return False


def main():
    print("=== TEST DES MATRICES A TROIS DIMENSIONS ===")

    algorithm = """
Algorithme TestMatriceTroisDimensions
Variables
    matrice : Tableau[1..2, 1..2, 1..2] d'entiers
    profondeur, ligne, colonne : entier
Début
    Pour profondeur ← 1 À 2 Faire
        Pour ligne ← 1 À 2 Faire
            Pour colonne ← 1 À 2 Faire
                matrice[profondeur, ligne, colonne] ← profondeur * 100 + ligne * 10 + colonne
            Fin Pour
        Fin Pour
    Fin Pour

    Pour profondeur ← 1 À 2 Faire
        Pour ligne ← 1 À 2 Faire
            Pour colonne ← 1 À 2 Faire
                Écrire(matrice[profondeur, ligne, colonne])
            Fin Pour
        Fin Pour
    Fin Pour
Fin
"""

    try:
        result = compile_and_run(algorithm)
    except Exception as error:
        print(f"[ECHEC] Traduction ou compilation : {error}")
        return 1

    expected = ["111", "112", "121", "122", "211", "212", "221", "222"]
    actual = result.stdout.splitlines()

    if result.returncode != 0 or actual != expected:
        print("[ECHEC] Résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print(result.stderr)
        return 1

    print("[OK] Remplissage et parcours avec trois boucles Pour.")

    generated = generate_c(algorithm)
    if "verifier_indice(" in generated or "Indice hors limites" in generated:
        print("[ECHEC] Un contrôle d'indice a été ajouté au C.")
        return 1
    print("[OK] Les trois dimensions sont traduites sans vérification ajoutée.")

    print("\\nTOUS LES TESTS DES MATRICES A TROIS DIMENSIONS SONT PRETS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
