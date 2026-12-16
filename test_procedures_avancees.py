import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestProceduresAvancees

Procédure AfficherDouble(nombre : entier)
Début
    Écrire(nombre * 2)
Fin Procédure

Procédure CalculerEtAfficher(a : entier, b : entier)
Début
    AfficherDouble(a + b)
Fin Procédure

Début
    CalculerEtAfficher(10, 5)
Fin
"""


def main():
    print("=== TEST DES PROCEDURES AVANCEES ===")

    try:
        generated_c = generate_c(ALGORITHM)
    except Exception as error:
        print("ECHEC : la traduction a déclenché une erreur.")
        print(f"Détail : {error}")
        return 1

    required_fragments = [
        "void AfficherDouble(int nombre);",
        "void CalculerEtAfficher(int a, int b);",
        "AfficherDouble(a + b);",
        "CalculerEtAfficher(10, 5);",
    ]

    for fragment in required_fragments:
        if fragment not in generated_c:
            print(f"ECHEC : code C attendu absent : {fragment}")
            print("\n===== CODE C GENERE =====")
            print(generated_c)
            return 1

    c_file = Path("programme_procedures_avancees.c")
    c_file.write_text(generated_c, encoding="utf-8")
    print("[OK] Plusieurs paramètres et appel entre procédures générés.")
    print(f"[OK] Fichier créé : {c_file}")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC n'est pas trouvé sur cet ordinateur.")
        print("[OK] Génération vérifiée, mais compilation et exécution non vérifiées.")
        return 0

    executable = Path(
        "programme_procedures_avancees.exe"
        if sys.platform == "win32"
        else "programme_procedures_avancees"
    )
    compile_result = subprocess.run(
        [gcc, str(c_file), "-o", str(executable)],
        capture_output=True,
        text=True,
    )

    if compile_result.returncode != 0:
        print("ECHEC : le compilateur C a refusé le code généré.")
        print(compile_result.stderr)
        return 1

    print("[OK] Compilation C réussie.")

    run_result = subprocess.run(
        [str(executable.resolve())],
        capture_output=True,
        text=True,
    )

    if run_result.returncode != 0:
        print("ECHEC : le programme C s'est terminé avec une erreur.")
        print(run_result.stderr)
        return 1

    actual = run_result.stdout.strip()
    if actual != "30":
        print("ECHEC : résultat incorrect.")
        print("Attendu : 30")
        print(f"Obtenu  : {actual!r}")
        print("\n===== CODE C GENERE =====")
        print(generated_c)
        return 1

    print("[OK] Exécution réussie : le programme affiche 30.")
    print("\nTOUS LES TESTS DES PROCEDURES AVANCEES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
