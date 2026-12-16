import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Fonction Identite(texte : chaine) : chaine
Début
    Retourner texte
Fin Fonction

Fonction MessageFixe() : chaine
Début
    Retourner "Bonjour"
Fin Fonction

Procédure AfficherMessage(message : chaine)
Début
    Écrire(message)
Fin Procédure

Algorithme TestChainesFonctionsProcedures

Variables
    nom, resultat : chaine

Début
    nom ← "Mariam"

    resultat ← Identite(nom)
    Écrire(resultat)

    resultat ← Identite("Ali")
    Écrire(resultat)

    resultat ← MessageFixe()
    Écrire(resultat)

    AfficherMessage("Bienvenue")
    AfficherMessage(nom)
Fin
"""


def compile_and_run(source, output_name):
    c_file = Path(f"{output_name}.c")
    c_file.write_text(source, encoding="utf-8")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC absent : compilation et exécution ignorées.")
        return None

    executable = Path(
        f"{output_name}.exe" if sys.platform == "win32" else output_name
    )
    compiled = subprocess.run(
        [gcc, str(c_file), "-o", str(executable)],
        capture_output=True,
        text=True,
    )
    if compiled.returncode != 0:
        raise RuntimeError(f"Compilation C impossible :\n{compiled.stderr}")

    executed = subprocess.run(
        [str(executable.resolve())],
        capture_output=True,
        text=True,
    )
    if executed.returncode != 0:
        raise RuntimeError(f"Exécution C impossible :\n{executed.stderr}")
    return executed.stdout.splitlines()


def main():
    print("=== TEST DES CHAINES DANS LES FONCTIONS ET PROCEDURES ===")

    try:
        generated = generate_c(ALGORITHM)
    except Exception as error:
        print(f"ECHEC : traduction impossible : {error}")
        return 1

    expected_fragments = [
        "const char * Identite(const char * texte);",
        "const char * MessageFixe(void);",
        "void AfficherMessage(const char * message);",
        "return texte;",
        'return "Bonjour";',
        "AfficherMessage(\"Bienvenue\");",
    ]
    for fragment in expected_fragments:
        if fragment not in generated:
            print(f"ECHEC : élément C attendu absent : {fragment}")
            print("\n===== CODE C GENERE =====")
            print(generated)
            return 1

    print("[OK] Paramètre chaîne dans une fonction.")
    print("[OK] Fonction retournant une chaîne.")
    print("[OK] Paramètre chaîne dans une procédure.")
    print("[OK] Appels avec variable et texte littéral.")

    try:
        actual = compile_and_run(
            generated,
            "programme_test_chaines_fonctions_procedures"
        )
    except Exception as error:
        print(f"ECHEC : {error}")
        print("\n===== CODE C GENERE =====")
        print(generated)
        return 1

    if actual is not None:
        expected_output = ["Mariam", "Ali", "Bonjour", "Bienvenue", "Mariam"]
        if actual != expected_output:
            print("ECHEC : sortie incorrecte.")
            print(f"Attendu : {expected_output}")
            print(f"Obtenu  : {actual}")
            return 1
        print("[OK] Compilation C et exécution : résultats corrects.")

    invalid_algorithms = [
        (
            "Modification d'un paramètre chaîne",
            """
Fonction Modifier(texte : chaine) : chaine
Début
    texte ← "modifié"
    Retourner texte
Fin Fonction

Algorithme Test
Début
Fin
""",
            "lecture seule",
        ),
        (
            "Retour d'une chaîne locale",
            """
Fonction Mauvaise() : chaine
Variables
    mot : chaine
Début
    mot ← "bonjour"
    Retourner mot
Fin Fonction

Algorithme Test
Début
Fin
""",
            "chaîne locale",
        ),
    ]

    for label, algorithm, expected_error in invalid_algorithms:
        try:
            generate_c(algorithm)
        except ValueError as error:
            if expected_error not in str(error):
                print(f"ECHEC : mauvais message pour {label} : {error}")
                return 1
            print(f"[OK] {label} : refusée proprement.")
        else:
            print(f"ECHEC : {label} aurait dû être refusée.")
            return 1

    print("\nTOUS LES TESTS DES CHAINES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
