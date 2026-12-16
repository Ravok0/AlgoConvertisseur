import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestExpressionsComplexes

Variables
    a, b : entier
    x : réel

Début
    a ← 10
    b ← 3
    x ← 2.5

    Écrire(((2 + 3) * (4 - 1)))
    Écrire(a + b * 2)
    Écrire(x + 1.5 * 2)
    Écrire(17 MOD 5)
    Écrire(2 + 3 * 4 - 8 / 2)
    Écrire(20.0 / (2.0 + 3.0))
Fin
"""


def main():
    print("=== TEST DES EXPRESSIONS COMPLEXES ===")

    try:
        generated_c = generate_c(ALGORITHM)
    except Exception as error:
        print("ECHEC : la traduction a déclenché une erreur.")
        print(f"Détail : {error}")
        return 1

    c_file = Path("programme_test_expressions_complexes.c")
    c_file.write_text(generated_c, encoding="utf-8")
    print("[OK] Code C généré.")
    print(f"[OK] Fichier créé : {c_file}")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC n'est pas trouvé sur cet ordinateur.")
        print("[OK] Génération vérifiée, compilation non vérifiée.")
        return 0

    executable = Path(
        "programme_test_expressions_complexes.exe"
        if sys.platform == "win32"
        else "programme_test_expressions_complexes"
    )

    compile_result = subprocess.run(
        [gcc, str(c_file), "-o", str(executable)],
        capture_output=True,
        text=True,
    )

    if compile_result.returncode != 0:
        print("ECHEC : compilation C impossible.")
        print(compile_result.stderr)
        print("\n===== CODE C GENERE =====")
        print(generated_c)
        return 1

    print("[OK] Compilation C réussie.")

    run_result = subprocess.run(
        [str(executable.resolve())],
        capture_output=True,
        text=True,
    )

    if run_result.returncode != 0:
        print("ECHEC : le programme s'est terminé avec une erreur.")
        print(run_result.stderr)
        return 1

    expected = ["15", "16", "5.5", "2", "10", "4"]
    actual = run_result.stdout.splitlines()

    if actual != expected:
        print("ECHEC : résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print("\n===== CODE C GENERE =====")
        print(generated_c)
        return 1

    checks = [
        "Parenthèses imbriquées : 15",
        "Variables dans un calcul : 16",
        "Nombres décimaux : 5.5",
        "Modulo (MOD) : 2",
        "Plusieurs opérateurs : 10",
        "Division décimale : 4",
    ]

    for check in checks:
        print(f"[OK] {check}")

    print("\nTOUS LES TESTS DES EXPRESSIONS COMPLEXES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
