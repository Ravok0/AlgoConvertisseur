from converter.generator_c import generate_c


CASES = [
    (
        "Fonction inconnue",
        """
Algorithme Test
Variables
    resultat : entier
Début
    resultat ← FonctionInconnue(5)
Fin
""",
        ("inconnue", "fonction"),
    ),
    (
        "Nombre insuffisant de paramètres",
        """
Fonction Additionner(a : entier, b : entier) : entier
Début
    Retourner a + b
Fin Fonction

Algorithme Test
Variables
    resultat : entier
Début
    resultat ← Additionner(5)
Fin
""",
        ("paramètre", "argument", "additionner"),
    ),
    (
        "Nombre excessif de paramètres",
        """
Fonction Doubler(n : entier) : entier
Début
    Retourner n * 2
Fin Fonction

Algorithme Test
Variables
    resultat : entier
Début
    resultat ← Doubler(5, 3)
Fin
""",
        ("paramètre", "argument", "doubler"),
    ),
    (
        "Paramètres déclarés deux fois",
        """
Fonction Additionner(a : entier, a : entier) : entier
Début
    Retourner a + a
Fin Fonction

Algorithme Test
Début
    Écrire(1)
Fin
""",
        ("double", "déjà", "additionner"),
    ),
    (
        "Variable locale portant le nom d'un paramètre",
        """
Fonction Calculer(n : entier) : entier
Variables
    n : entier
Début
    Retourner n
Fin Fonction

Algorithme Test
Début
    Écrire(1)
Fin
""",
        ("nom déjà utilisé", "calculer"),
    ),
]


def main():
    print("=== TEST DE GESTION DES ERREURS ===")
    failures = 0

    for name, algorithm, expected_words in CASES:
        try:
            generate_c(algorithm)
        except ValueError as error:
            message = str(error).lower()
            if any(word in message for word in expected_words):
                print(f"[OK] {name} : erreur détectée.")
            else:
                print(f"[ECHEC] {name} : message imprécis : {error}")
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

    print("\nTOUS LES TESTS DE GESTION DES ERREURS SONT REUSSIS.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
