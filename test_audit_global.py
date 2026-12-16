import shutil
import subprocess
import sys
from pathlib import Path

from converter.generator_c import generate_c, translate_expression


def compile_and_run(source, name, input_text=""):
    generated = generate_c(source)
    c_file = Path(f"{name}.c")
    c_file.write_text(generated, encoding="utf-8")
    gcc = shutil.which("gcc")
    if gcc is None:
        print("[ATTENTION] GCC absent : test de compilation ignoré.")
        return None, generated
    executable = Path(f"{name}.exe" if sys.platform == "win32" else name)
    compiled = subprocess.run([gcc, str(c_file), "-o", str(executable)], capture_output=True, text=True)
    if compiled.returncode:
        raise AssertionError("Compilation impossible :\n" + compiled.stderr + "\n" + generated)
    executed = subprocess.run([str(executable.resolve())], input=input_text, capture_output=True, text=True)
    return executed, generated


def main():
    print("=== AUDIT GLOBAL : EXPRESSIONS, ENTREES/SORTIES, BOUCLES ET SYNTAXE ===")

    literal = 'Ecrire("A=B <> ET OU NON VRAI FAUX DIV MOD")'
    if translate_expression(literal) != literal:
        raise AssertionError("Le contenu d'un littéral a été modifié.")
    print("[OK] Les chaînes contenant des opérateurs sont préservées.")

    io_source = """
Algorithme AuditEntreesSorties
Variables
    nombre : entier
    prix : réel
    lettre : caractère
    phrase : chaîne
Début
    Lire(nombre)
    Lire(prix)
    Lire(lettre)
    Lire(phrase)
    Ecrire(nombre)
    Ecrire(prix)
    Ecrire(lettre)
    Ecrire(phrase)
Fin
"""
    generated = generate_c(io_source)
    for fragment in ('scanf("%d", &nombre) != 1', 'scanf("%f", &prix) != 1',
                     'scanf(" %c", &lettre) != 1', 'fgets(phrase, 256, stdin) == NULL',
                     'exit(EXIT_FAILURE)'):
        if fragment not in generated:
            raise AssertionError(f"Contrôle de saisie absent : {fragment}")
    print("[OK] Lire vérifie les saisies numériques, caractères et chaînes.")

    if shutil.which("gcc"):
        executed, _ = compile_and_run(io_source, "audit_entrees_sorties",
                                      "42\n3.5\nZ\nBonjour tout le monde\n")
        if executed.returncode != 0:
            raise AssertionError("Echec de Lire : " + executed.stderr)
        expected = ["42", "3.5", "Z", "Bonjour tout le monde"]
        if executed.stdout.splitlines() != expected:
            raise AssertionError(f"Sortie Lire/Ecrire incorrecte : {executed.stdout!r}")
        print("[OK] Lire/Ecrire gère une phrase contenant des espaces.")

    loop_source = """
Algorithme AuditBoucles
Variables
    i, pas : entier
Début
    Pour i de 5 à 1 Pas -2 Faire
        Ecrire(i)
    FinPour
    pas ← -2
    Pour i de 5 à 1 Pas pas Faire
        Ecrire(i)
    FinPour
Fin
"""
    if shutil.which("gcc"):
        executed, _ = compile_and_run(loop_source, "audit_boucles")
        if executed.returncode != 0:
            raise AssertionError("Boucle avec pas négatif : " + executed.stderr)
        expected = ["5", "3", "1", "5", "3", "1"]
        if executed.stdout.splitlines() != expected:
            raise AssertionError(f"Parcours avec pas négatif incorrect : {executed.stdout!r}")
        print("[OK] Pour gère les pas négatifs constants et calculés.")

    invalid_sources = [
        ("Fin principal manquant", "Algorithme Test\nDébut\nEcrire(1)"),
        ("Début principal manquant", "Algorithme Test\nEcrire(1)\nFin"),
        ("Instruction après Fin", "Algorithme Test\nDébut\nEcrire(1)\nFin\nEcrire(2)"),
        ("Deux Début", "Algorithme Test\nDébut\nDébut\nEcrire(1)\nFin"),
    ]
    for label, source in invalid_sources:
        try:
            generate_c(source)
        except ValueError:
            print(f"[OK] {label} : erreur détectée.")
        else:
            raise AssertionError(f"{label} aurait dû être refusé.")

    print("\nAUDIT GLOBAL : TOUS LES NOUVEAUX CONTROLES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
