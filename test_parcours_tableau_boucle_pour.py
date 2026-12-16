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
    print("=== TEST DU PARCOURS DE TABLEAU AVEC POUR ===")

    algorithm = """
Algorithme TestParcoursTableau
Variables
    valeurs : Tableau[1..5] d'entiers
    i : entier
Début
    Pour i ← 1 À 5 Faire
        valeurs[i] ← i * 10
    Fin Pour

    Pour i ← 1 À 5 Faire
        Écrire(valeurs[i])
    Fin Pour
Fin
"""

    try:
        result = compile_and_run(algorithm)
    except Exception as error:
        print(f"[ECHEC] Génération ou compilation : {error}")
        return 1

    if result.returncode != 0:
        print("[ECHEC] Le programme s'est terminé avec une erreur.")
        print(result.stderr)
        return 1

    expected = ["10", "20", "30", "40", "50"]
    actual = result.stdout.splitlines()

    if actual != expected:
        print("[ECHEC] Résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print(result.stderr)
        return 1

    for value in expected:
        print(f"[OK] Élément du tableau : {value}")

    print("\nLE PARCOURS DU TABLEAU AVEC POUR EST REUSSI.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
