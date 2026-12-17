import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestOperationsNumeriques
Variables
    valeur : reel
    resultat : entier
Début
    valeur ← Abs(-5)
    Écrire(valeur)
    valeur ← Racine(25)
    Écrire(valeur)
    resultat ← Arrondir(4.7)
    Écrire(resultat)
    resultat ← Entier(-4.9)
    Écrire(resultat)
    valeur ← Reel(5)
    Écrire(valeur)
    valeur ← Réel(6)
    Écrire(valeur)
    Écrire(Abs(-3.5))
    Écrire(Racine(Arrondir(4.1)))
Fin
"""


def main():
    print("=== TEST DES OPERATIONS NATIVES NUMERIQUES ===")
    try:
        generated = generate_c(ALGORITHM)
    except Exception as error:
        print(f"ECHEC : traduction impossible : {error}")
        return 1

    fragments = (
        "fabs(-5)",
        "sqrt(25)",
        "algo_arrondir(4.7)",
        "algo_entier(-4.9)",
        "algo_reel(5)",
    )
    for fragment in fragments:
        if fragment not in generated:
            print(f"ECHEC : code C attendu absent : {fragment}")
            print(generated)
            return 1
    print("[OK] Abs, Racine, Arrondir, Entier et Reel sont traduites.")

    c_file = Path("programme_test_operations_numeriques.c")
    c_file.write_text(generated, encoding="utf-8")
    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC absent : compilation ignorée.")
    else:
        executable = Path(
            "programme_test_operations_numeriques.exe"
            if sys.platform == "win32"
            else "programme_test_operations_numeriques"
        )
        compiled = subprocess.run(
            [gcc, str(c_file), "-o", str(executable), "-lm"],
            capture_output=True,
            text=True,
        )
        if compiled.returncode:
            print("ECHEC : compilation C impossible.")
            print(compiled.stderr)
            print(generated)
            return 1

        executed = subprocess.run(
            [str(executable.resolve())],
            capture_output=True,
            text=True,
        )
        if executed.returncode:
            print("ECHEC : exécution impossible.")
            print(executed.stderr)
            return 1

        # Ecrire utilise volontairement le format %g pour les nombres :
        # les zéros décimaux inutiles ne sont donc pas affichés.
        expected = [
            "5",
            "5",
            "5",
            "-4",
            "5",
            "6",
            "3.5",
            "2",
        ]
        actual = executed.stdout.splitlines()
        if actual != expected:
            print(f"ECHEC : sortie incorrecte. Attendu : {expected}, obtenu : {actual}")
            return 1
        print("[OK] Compilation C et exécution : résultats corrects.")

    routine_algorithm = """
Fonction Calculer(x : réel) : réel
Début
    Retourner Racine(Arrondir(x))
Fin Fonction

Algorithme TestAvecFonction
Variables
    resultat : reel
Début
    resultat ← Calculer(4.1)
    Écrire(resultat)
Fin
"""
    try:
        routine_generated = generate_c(routine_algorithm)
    except Exception as error:
        print(f"ECHEC : traduction avec fonction utilisateur impossible : {error}")
        return 1

    if "static int algo_arrondir" not in routine_generated:
        print("ECHEC : les assistants numériques manquent avec une fonction utilisateur.")
        print(routine_generated)
        return 1

    if gcc is not None:
        routine_file = Path("programme_test_operations_numeriques_fonction.c")
        routine_file.write_text(routine_generated, encoding="utf-8")
        routine_executable = Path(
            "programme_test_operations_numeriques_fonction.exe"
            if sys.platform == "win32"
            else "programme_test_operations_numeriques_fonction"
        )
        compiled = subprocess.run(
            [gcc, str(routine_file), "-o", str(routine_executable), "-lm"],
            capture_output=True,
            text=True,
        )
        if compiled.returncode:
            print("ECHEC : compilation C avec fonction utilisateur impossible.")
            print(compiled.stderr)
            print(routine_generated)
            return 1
        executed = subprocess.run(
            [str(routine_executable.resolve())],
            capture_output=True,
            text=True,
        )
        if executed.returncode or executed.stdout.splitlines() != ["2"]:
            print("ECHEC : résultat incorrect avec fonction utilisateur.")
            print(executed.stdout)
            print(executed.stderr)
            return 1
    print("[OK] Les opérations numériques fonctionnent aussi dans une fonction utilisateur.")

    invalid = [
        ("Abs sans paramètre", 'Algorithme Test\nDébut\nÉcrire(Abs())\nFin'),
        ("Racine avec deux paramètres", 'Algorithme Test\nDébut\nÉcrire(Racine(4, 9))\nFin'),
        ("Arrondir sans paramètre", 'Algorithme Test\nDébut\nÉcrire(Arrondir())\nFin'),
        ("Entier avec deux paramètres", 'Algorithme Test\nDébut\nÉcrire(Entier(4, 2))\nFin'),
        ("Reel sans paramètre", 'Algorithme Test\nDébut\nÉcrire(Reel())\nFin'),
    ]
    for label, source in invalid:
        try:
            generate_c(source)
        except ValueError as error:
            if "attend" not in str(error):
                print(f"ECHEC : erreur inattendue pour {label} : {error}")
                return 1
            print(f"[OK] {label} : erreur détectée.")
        else:
            print(f"ECHEC : {label} aurait dû être refusé.")
            return 1

    print("\nTOUS LES TESTS DES OPERATIONS NUMERIQUES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
