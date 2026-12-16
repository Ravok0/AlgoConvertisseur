import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Fonction SansParametres() : entier
Début
    Retourner 7
Fin Fonction

Fonction FonctionA(n : entier) : entier
Début
    Si n <= 0 Alors
        Retourner 0
    Sinon
        Retourner FonctionB(n - 1) + 1
    Fin Si
Fin Fonction

Fonction FonctionB(n : entier) : entier
Début
    Si n <= 0 Alors
        Retourner 0
    Sinon
        Retourner FonctionA(n - 1) + 1
    Fin Si
Fin Fonction

Fonction DoublerAvecLocal(n : entier) : entier
Variables
    resultat : entier
Début
    resultat ← n * 2
    Retourner resultat
Fin Fonction

Procédure AfficherSansParametres()
Début
    Écrire(99)
Fin Procédure

Algorithme TestRobustesseFonctions

Variables
    resultat : entier

Début
    resultat ← SansParametres()
    Écrire(resultat)

    resultat ← FonctionA(4)
    Écrire(resultat)

    resultat ← DoublerAvecLocal(6)
    Écrire(resultat)

    AfficherSansParametres()
Fin
"""


def main():
    print("=== TEST ROBUSTESSE DES FONCTIONS ET PROCEDURES ===")

    try:
        generated_c = generate_c(ALGORITHM)
    except Exception as error:
        print("ECHEC : la traduction a déclenché une erreur.")
        print(f"Détail : {error}")
        return 1

    c_file = Path("programme_test_robustesse_fonctions.c")
    c_file.write_text(generated_c, encoding="utf-8")
    print("[OK] Code C généré.")
    print(f"[OK] Fichier créé : {c_file}")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC n'est pas trouvé sur cet ordinateur.")
        print("[OK] Génération vérifiée, compilation non vérifiée.")
        return 0

    executable = Path(
        "programme_test_robustesse_fonctions.exe"
        if sys.platform == "win32"
        else "programme_test_robustesse_fonctions"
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

    expected = ["7", "4", "12", "99"]
    actual = run_result.stdout.splitlines()

    if actual != expected:
        print("ECHEC : résultats incorrects.")
        print(f"Attendus : {expected}")
        print(f"Obtenus  : {actual}")
        print("\n===== CODE C GENERE =====")
        print(generated_c)
        return 1

    print("[OK] Fonction sans paramètre : 7")
    print("[OK] Deux fonctions qui s'appellent mutuellement : 4")
    print("[OK] Variable locale dans une fonction : 12")
    print("[OK] Procédure sans paramètre : 99")
    print("\nTOUS LES TESTS DE ROBUSTESSE SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
