from converter.generator_c import generate_c


CASES = [
    (
        "Fin Si manquant",
        """
Algorithme Test
Début
    SI 5 > 2 ALORS
        Écrire(1)
Fin
""",
        ("fin si",),
    ),
    (
        "Fin Tant Que manquant",
        """
Algorithme Test
Variables
    i : entier
Début
    i ← 0
    TANT QUE i < 3 FAIRE
        i ← i + 1
Fin
""",
        ("fin tant que",),
    ),
    (
        "Jusqu'à manquant",
        """
Algorithme Test
Début
    RÉPÉTER
        Écrire(1)
Fin
""",
        ("jusqu",),
    ),
    (
        "Déclaration de constante invalide",
        """
Algorithme Test
Constantes
    MAXIMUM
Début
    Écrire(1)
Fin
""",
        ("constante", "invalide"),
    ),
    (
        "Variable déclarée deux fois",
        """
Algorithme Test
Variables
    nombre : entier
    nombre : réel
Début
    Écrire(1)
Fin
""",
        ("déjà utilisé", "nombre"),
    ),
    (
        "Bornes de tableau inversées",
        """
Algorithme Test
Variables
    valeurs : Tableau[5..2] d'entiers
Début
    Écrire(1)
Fin
""",
        ("bornes", "tableau"),
    ),
]


def main():
    print("=== TEST DES LIMITES ET ERREURS DE SYNTAXE ===")
    failures = 0

    for name, algorithm, expected_words in CASES:
        try:
            generate_c(algorithm)
        except ValueError as error:
            message = str(error).lower()
            if any(word in message for word in expected_words):
                print(f"[OK] {name} : erreur détectée ({error}).")
            else:
                print(f"[ECHEC] {name} : message inattendu : {error}")
                failures += 1
        except Exception as error:
            print(f"[ECHEC] {name} : type d'erreur inattendu : {error}")
            failures += 1
        else:
            print(f"[ECHEC] {name} : aucune erreur détectée.")
            failures += 1

    if failures:
        print(f"\n{failures} TEST(S) EN ECHEC.")
        return 1

    print("\nTOUS LES TESTS DE SYNTAXE SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
