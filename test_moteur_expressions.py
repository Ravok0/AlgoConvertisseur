import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestMoteurExpressions

Début
    Écrire(2 + 3 * 4)
    Écrire((2 + 3) * 4)
    Écrire(10 - 2 * 3)
    Écrire(20 / (2 + 3))
Fin
"""


def main():
    print("=== TEST PRIORITES ET PARENTHESES ===")

    try:
        generated_c = generate_c(ALGORITHM)
    except Exception as error:
        print("ECHEC : la traduction a déclenché une erreur.")
        print(f"Détail : {error}")
        return 1

    c_file = Path("programme_test_expressions.c")
    c_file.write_text(generated_c, encoding="utf-8")
    print("[OK] Code C généré.")
    print(f"[OK] Fichier créé : {c_file}")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC n'est pas trouvé sur cet ordinateur.")
        print("[OK] Génération vérifiée, compilation non vérifiée.")
        return 0

    executable = Path(
        "programme_test_expressions.exe"
        if sys.platform == "win32"
        else "programme_test_expressions"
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

    expected = ["14", "20", "4", "4"]
    actual = run_result.stdout.splitlines()

    if actual != expected:
        print("ECHEC : résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print("\n===== CODE C GENERE =====")
        print(generated_c)
        return 1

    print("[OK] 2 + 3 * 4 = 14")
    print("[OK] (2 + 3) * 4 = 20")
    print("[OK] 10 - 2 * 3 = 4")
    print("[OK] 20 / (2 + 3) = 4")

    # Vérifie que les expressions arithmétiques conservent leur type.
    type_algorithm = """
Algorithme TestTypesEcrire
Variables n, i : entier
          x : réel
Début
    Écrire(n * i)
    Écrire(n + 2)
    Écrire(x + n)
Fin
"""
    typed_c = generate_c(type_algorithm)
    if 'printf("%d\\n", n * i);' not in typed_c:
        print("ECHEC : n * i devrait être affiché comme un entier.")
        print(typed_c)
        return 1
    if 'printf("%d\\n", n + 2);' not in typed_c:
        print("ECHEC : n + 2 devrait être affiché comme un entier.")
        print(typed_c)
        return 1
    if 'printf("%g\\n", x + n);' not in typed_c:
        print("ECHEC : x + n devrait être affiché comme un réel avec un format compact.")
        print(typed_c)
        return 1

    print("[OK] n * i est reconnu comme entier.")
    print("[OK] n + 2 est reconnu comme entier.")
    print("[OK] x + n est reconnu comme réel.")
    print("\nTOUS LES TESTS DU MOTEUR D'EXPRESSIONS SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
