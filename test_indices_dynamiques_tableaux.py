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
        c_file = os.path.join(directory, "programme.c")
        exe_file = os.path.join(directory, "programme.exe")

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
    print("=== TEST DES INDICES DYNAMIQUES DES TABLEAUX ===")

    valid_algorithm = """
Algorithme TestIndiceValide
Variables
    valeurs : Tableau[1..5] d'entiers
    i : entier
Début
    i ← 2
    valeurs[i + 1] ← 42
    Écrire(valeurs[i + 1])
Fin
"""
    try:
        result = compile_and_run(valid_algorithm)
        if result.returncode == 0 and result.stdout.strip() == "42":
            print("[OK] Indice calculé : valeurs[i + 1] affiche 42.")
        else:
            print("[ECHEC] Indice valide : sortie inattendue.")
            print(result.stdout)
            print(result.stderr)
            return 1
    except Exception as error:
        print(f"[ECHEC] Indice valide : {error}")
        return 1

    invalid_algorithm = """
Algorithme TestIndiceInvalide
Variables
    valeurs : Tableau[1..5] d'entiers
    i : entier
Début
    i ← 6
    Écrire(valeurs[i])
Fin
"""
    try:
        result = compile_and_run(invalid_algorithm)
        if result.returncode != 0 and "Indice hors limites" in result.stderr:
            print("[OK] Indice dynamique hors limites : erreur détectée à l'exécution.")
        else:
            print("[ECHEC] L'indice dynamique hors limites n'a pas été bloqué.")
            print(result.stdout)
            print(result.stderr)
            return 1
    except Exception as error:
        print(f"[ECHEC] Indice invalide : {error}")
        return 1

    print("\nTOUS LES TESTS DES INDICES DYNAMIQUES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
