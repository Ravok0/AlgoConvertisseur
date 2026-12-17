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

    generated = generate_c(valid_algorithm)
    if "verifier_indice(" in generated or "Indice hors limites" in generated:
        print("[ECHEC] Un contrôle d'indice a été ajouté au C.")
        return 1
    print("[OK] Les indices dynamiques de matrice sont traduits directement.")

    print("\nTOUS LES TESTS DES INDICES DYNAMIQUES DES MATRICES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
