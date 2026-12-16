import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestLogiqueComparaisonsSelon
Variables
    a, b, choix : entier
Début
    a ← 5
    b ← 3

    Si a = 5 Alors
        Ecrire(1)
    Sinon
        Ecrire(0)
    FinSi

    Si a <> b Alors
        Ecrire(2)
    Sinon
        Ecrire(0)
    FinSi

    Si a > b ET b < a Alors
        Ecrire(3)
    Sinon
        Ecrire(0)
    FinSi

    Si a >= 5 OU b = 0 Alors
        Ecrire(4)
    Sinon
        Ecrire(0)
    FinSi

    Si NON (a < b) Alors
        Ecrire(5)
    Sinon
        Ecrire(0)
    FinSi

    Si a <= 5 Alors
        Ecrire(6)
    Sinon
        Ecrire(0)
    FinSi

    Si a > 10 Alors
        Ecrire(0)
    Sinon Si a = 5 Alors
        Ecrire(7)
    Sinon
        Ecrire(0)
    FinSi

    choix ← 2
    Selon choix Faire
        Cas 1 :
            Ecrire(10)
        Cas 2 :
            Ecrire(20)
        Sinon :
            Ecrire(0)
    FinSelon
Fin
"""


def main():
    print("=== TEST LOGIQUE, COMPARAISONS ET SELON/CAS ===")
    try:
        generated = generate_c(ALGORITHM)
    except Exception as error:
        print(f"ECHEC : traduction impossible : {error}")
        return 1

    required = ("&&", "||", "!(", "!=", "switch (choix)", "case 1:", "case 2:", "default:")
    for fragment in required:
        if fragment not in generated:
            print(f"ECHEC : élément C attendu absent : {fragment}")
            print(generated)
            return 1
    print("[OK] Opérateurs logiques, comparaisons et Selon/Cas traduits.")

    c_file = Path("programme_test_logique_comparaisons_selon.c")
    c_file.write_text(generated, encoding="utf-8")
    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC absent : génération vérifiée, compilation ignorée.")
        return 0

    executable = Path(
        "programme_test_logique_comparaisons_selon.exe"
        if sys.platform == "win32"
        else "programme_test_logique_comparaisons_selon"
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

    expected = ["1", "2", "3", "4", "5", "6", "7", "20"]
    actual = executed.stdout.splitlines()
    if actual != expected:
        print(f"ECHEC : sortie incorrecte. Attendu : {expected}, obtenu : {actual}")
        print(generated)
        return 1

    print("[OK] Comparaisons =, <>, <, >, <= et >=.")
    print("[OK] Combinaisons ET, OU et NON.")
    print("[OK] Branche Sinon Si.")
    print("[OK] Sélection Selon/Cas/Sinon.")
    print("[OK] Compilation C et exécution : résultats corrects.")
    print("\nTOUS LES TESTS LOGIQUES ET SELON/CAS SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
