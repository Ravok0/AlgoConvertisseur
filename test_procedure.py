import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c


ALGORITHM = """
Algorithme TestProcedure

Procédure AfficherDouble(nombre : entier)
Début
    Écrire(nombre * 2)
Fin Procédure

Variables
    valeur : entier

Début
    valeur ← 10
    AfficherDouble(valeur)
Fin
"""


def main():
    print("=== TEST DES PROCEDURES ===")

    try:
        generated_c = generate_c(ALGORITHM)
    except Exception as error:
        print("ECHEC : la traduction a déclenché une erreur.")
        print(f"Détail : {error}")
        return 1

    required_fragments = [
        "void AfficherDouble(int nombre);",
        "void AfficherDouble(int nombre) {",
        "AfficherDouble(valeur);",
    ]

    for fragment in required_fragments:
        if fragment not in generated_c:
            print(f"ECHEC : code C attendu absent : {fragment}")
            print("\n===== CODE C GENERE =====")
            print(generated_c)
            return 1

    c_file = Path("programme_procedure.c")
    c_file.write_text(generated_c, encoding="utf-8")
    print("[OK] Le code C de la procédure a été généré.")
    print(f"[OK] Fichier créé : {c_file}")

    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC n'est pas trouvé sur cet ordinateur.")
        print("[OK] Le test de génération est réussi, mais l'exécution C n'a pas été vérifiée.")
        return 0

    executable = Path("programme_procedure.exe" if sys.platform == "win32" else "programme_procedure")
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
    if actual != "20":
        print("ECHEC : résultat incorrect.")
        print(f"Attendu : 20")
        print(f"Obtenu  : {actual!r}")
        return 1

    print("[OK] Exécution réussie : la procédure affiche 20.")
    print("\nTOUS LES TESTS DES PROCEDURES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
