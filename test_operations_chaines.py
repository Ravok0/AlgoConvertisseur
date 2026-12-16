import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestOperationsChaines
Variables
    prenom, nom, complet : chaine
    taille, comparaison : entier
Début
    prenom ← "Ali"
    nom ← "Baba"
    taille ← Longueur(prenom)
    comparaison ← Comparer(prenom, "Ali")
    complet ← Concatener(prenom, nom)
    Écrire(taille)
    Écrire(comparaison)
    Écrire(Comparer("Ali", "Baba") < 0)
    Écrire(Comparer("Baba", "Ali") > 0)
    Écrire(complet)
    Écrire(Longueur(complet))
    Écrire(Concatener("Bonjour ", "Mariam"))
Fin
"""


def main():
    print("=== TEST DES OPERATIONS NATIVES SUR LES CHAINES ===")
    try:
        generated = generate_c(ALGORITHM)
    except Exception as error:
        print(f"ECHEC : traduction impossible : {error}")
        return 1

    for fragment in ("strlen(prenom)", "strcmp(prenom, \"Ali\")", "concatener(prenom, nom)"):
        if fragment not in generated:
            print(f"ECHEC : code C attendu absent : {fragment}")
            print(generated)
            return 1
    print("[OK] Longueur, Comparer et Concatener sont traduites.")

    c_file = Path("programme_test_operations_chaines.c")
    c_file.write_text(generated, encoding="utf-8")
    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC absent : compilation ignorée.")
    else:
        executable = Path(
            "programme_test_operations_chaines.exe"
            if sys.platform == "win32"
            else "programme_test_operations_chaines"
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
        expected = ["3", "0", "1", "1", "AliBaba", "7", "Bonjour Mariam"]
        actual = executed.stdout.splitlines()
        if actual != expected:
            print(f"ECHEC : sortie incorrecte. Attendu : {expected}, obtenu : {actual}")
            return 1
        print("[OK] Compilation C et exécution : résultats corrects.")

    invalid = [
        (
            "Longueur avec trop de paramètres",
            'Algorithme Test\nDébut\nÉcrire(Longueur("a", "b"))\nFin',
        ),
        (
            "Comparer avec un seul paramètre",
            'Algorithme Test\nDébut\nÉcrire(Comparer("a"))\nFin',
        ),
        (
            "Concatener avec un seul paramètre",
            'Algorithme Test\nDébut\nÉcrire(Concatener("a"))\nFin',
        ),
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

    print("\nTOUS LES TESTS DES OPERATIONS SUR LES CHAINES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
