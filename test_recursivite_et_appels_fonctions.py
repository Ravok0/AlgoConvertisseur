import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Fonction Factorielle(n : entier) : entier
Début
    Si n <= 1 Alors
        Retourner 1
    Sinon
        Retourner n * Factorielle(n - 1)
    Fin Si
Fin Fonction

Fonction Doubler(n : entier) : entier
Début
    Retourner n * 2
Fin Fonction

Fonction Additionner(a : entier, b : entier) : entier
Début
    Retourner a + b
Fin Fonction

Fonction Calculer(n : entier) : entier
Début
    Retourner Additionner(Doubler(n), 3)
Fin Fonction

Algorithme TestRecursiviteEtAppels

Variables
    resultat : entier

Début
    resultat ← Factorielle(5)
    Écrire(resultat)

    resultat ← Calculer(4)
    Écrire(resultat)

    resultat ← Additionner(Doubler(3), Factorielle(4))
    Écrire(resultat)
Fin
"""


def main():
    print("=== TEST RECURSIVITE ET APPELS ENTRE FONCTIONS ===")

    try:
        generated_c = generate_c(ALGORITHM)
    except Exception as error:
        print("ECHEC : la traduction a déclenché une erreur.")
        print(f"Détail : {error}")
        return 1

    c_file = Path("programme_test_recursivite_et_appels.c")
    c_file.write_text(generated_c, encoding="utf-8")
    print("[OK] Code C généré.")
    print(f"[OK] Fichier créé : {c_file}")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC n'est pas trouvé sur cet ordinateur.")
        print("[OK] Génération vérifiée, compilation non vérifiée.")
        return 0

    executable = Path(
        "programme_test_recursivite_et_appels.exe"
        if sys.platform == "win32"
        else "programme_test_recursivite_et_appels"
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

    expected = ["120", "11", "30"]
    actual = run_result.stdout.splitlines()

    if actual != expected:
        print("ECHEC : résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print("\n===== CODE C GENERE =====")
        print(generated_c)
        return 1

    checks = [
        "Récursivité (factorielle de 5) : 120",
        "Appel d'une fonction depuis une autre : 11",
        "Appels imbriqués dans une expression : 30",
    ]

    for check in checks:
        print(f"[OK] {check}")

    print("\nTOUS LES TESTS DE RECURSIVITE ET D'APPELS SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
