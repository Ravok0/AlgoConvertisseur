from converter.generator_c import generate_c


CASES = [
    (
        "Indice de tableau inférieur aux limites",
        """
Algorithme Test
Variables
    valeurs : Tableau[1..5] d'entiers
Début
    Écrire(valeurs[0])
Fin
""",
    ),
    (
        "Indice de tableau supérieur aux limites",
        """
Algorithme Test
Variables
    valeurs : Tableau[1..5] d'entiers
Début
    Écrire(valeurs[6])
Fin
""",
    ),
    (
        "Tableau utilisé sans déclaration",
        """
Algorithme Test
Début
    Écrire(notes[2])
Fin
""",
    ),
    (
        "Variable utilisée sans déclaration",
        """
Algorithme Test
Début
    Écrire(age)
Fin
""",
    ),
    (
        "Indice de tableau non entier",
        """
Algorithme Test
Variables
    valeurs : Tableau[1..5] d'entiers
Début
    Écrire(valeurs[1.5])
Fin
""",
    ),
]


def main():
    print("=== TEST DES LIMITES DES TABLEAUX ET VARIABLES ===")
    failures = 0

    for name, algorithm in CASES:
        try:
            generate_c(algorithm)
        except ValueError as error:
            print(f"[OK] {name} : erreur détectée ({error}).")
        except Exception as error:
            print(f"[ECHEC] {name} : type d'erreur inattendu : {error}")
            failures += 1
        else:
            print(f"[ECHEC] {name} : aucune erreur détectée.")
            failures += 1

    if failures:
        print(f"\n{failures} TEST(S) EN ECHEC.")
        print("Ces cas nécessitent une validation supplémentaire dans le générateur.")
        return 1

    print("\nTOUS LES TESTS DES TABLEAUX ET VARIABLES SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
