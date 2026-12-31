"""Lance la campagne de tests AlgoConverter en une seule commande.

Usage : python test_complet.py
Les tests sont exécutés séparément pour éviter qu'un test interrompe les autres.
"""
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent

TESTS = [
    "test_expressions_complexes.py",
    "test_gestion_erreurs_fonctions.py",
    "test_indices_dynamiques_matrices.py",
    "test_indices_dynamiques_tableaux.py",
    "test_limites_et_erreurs_syntaxe.py",
    "test_limites_tableaux_variables.py",
    "test_matrices_boucles_pour.py",
    "test_syntaxes_internationales.py",
    "test_matrices_trois_dimensions.py",
    "test_moteur_expressions.py",
    "test_parcours_tableau_boucle_pour.py",
    "test_procedure.py",
    "test_procedures_avancees.py",
    "test_recursivite_et_appels_fonctions.py",
    "test_robustesse_fonctions_procedures.py",
    "test_chaines_fonctions_procedures.py",
    "test_operations_chaines.py",
    "test_operations_numeriques.py",
    "test_logique_comparaisons_selon.py",
    "test_audit_global.py",
    "test_interface.py",
    "test_securite_serveur.py",
]


def main():
    print("=" * 68)
    print("                 CAMPAGNE COMPLETE — ALGOCONVERTER")
    print("=" * 68)

    missing = [name for name in TESTS if not (ROOT / name).is_file()]
    if missing:
        print("\n[ERREUR] Fichiers de test manquants :")
        for name in missing:
            print(f"  - {name}")
        return 1

    if shutil.which("gcc") is None:
        print("\n[ATTENTION] GCC n'est pas détecté dans le PATH.")
        print("Les tests qui compilent et exécutent du C risquent d'échouer.")
        print("Sous Windows/MSYS2, ajoute si nécessaire :")
        print('  $env:Path += ";C:\\msys64\\ucrt64\\bin"')

    results = []
    for index, name in enumerate(TESTS, start=1):
        print(f"\n[{index}/{len(TESTS)}] {name}")
        print("-" * 68)
        completed = subprocess.run(
            [sys.executable, str(ROOT / name)],
            cwd=ROOT,
            text=True,
        )
        results.append((name, completed.returncode))
        print(f"\nRésultat : {'RÉUSSI' if completed.returncode == 0 else 'ÉCHEC'}")

    successes = sum(code == 0 for _, code in results)
    failures = len(results) - successes

    print("\n" + "=" * 68)
    print(f"BILAN : {successes}/{len(results)} tests réussis — {failures} échec(s)")
    if failures:
        print("\nTests à corriger :")
        for name, code in results:
            if code != 0:
                print(f"  - {name} (code de sortie {code})")
        print("\nAlgoConverter nécessite encore des corrections.")
        return 1

    print("\nTOUTE LA CAMPAGNE DE TESTS EST RÉUSSIE.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
