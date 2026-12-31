"""Tests des variantes internationales de la boucle POUR."""
from converter.generator_c import generate_c


CASES = [
    ("Pour i allant de 1 à 3 faire", "Fin Pour"),
    ("i allant de 1, 3 faire", "Fin Pour"),
    ("Para i desde 1 hasta 3 Hacer", "FinPara"),
    ("For i from 1 to 3 do", "End For"),
]


def main():
    for header, ending in CASES:
        algorithm = f"""
Algorithme TestBoucle
Variables
    i : entier
Début
    {header}
        Écrire(i)
    {ending}
Fin
"""
        generated = generate_c(algorithm)
        expected = "for (i = 1; i <= 3; i++) {"
        if expected not in generated:
            raise AssertionError(
                f"Syntaxe non reconnue : {header}\\nCode généré :\\n{generated}"
            )
        print(f"[OK] {header}")

    print("Toutes les variantes de boucle sont reconnues.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
