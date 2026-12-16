
from converter.generator_c import generate_c

algorithm = """
Fonction CalculerDouble(nombre : entier) : entier

Variables
    resultat : entier

Début
    resultat ← nombre * 2
    Retourner resultat

Fin Fonction


Algorithme TestVariableLocale

Variables
    valeur : entier

Début
    valeur ← CalculerDouble(20)
    Écrire(valeur)

Fin
"""

code = generate_c(algorithm)

print("===== CODE C GÉNÉRÉ =====")
print(code)

with open("programme_fonction_locale.c", "w", encoding="utf-8") as file:
    file.write(code)

print("Fichier programme_fonction_locale.c créé avec succès.")
