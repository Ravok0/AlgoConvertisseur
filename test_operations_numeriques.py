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
            [gcc, str(c_file), "-o", str(executable)],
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

        expected = [
            "5.000000",
            "5.000000",
            "5",
            "-4",
            "5.000000",
            "3.500000",
            "2.000000",
        ]
        actual = executed.stdout.splitlines()
        if actual != expected:
            print(f"ECHEC : sortie incorrecte. Attendu : {expected}, obtenu : {actual}")
            return 1
        print("[OK] Compilation C et exécution : résultats corrects.")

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
