
from converter.generator_c import generate_c

algorithm = """
Fonction CalculerTVA(prix : réel) : réel

Début
    Retourner prix * 0.16

Fin Fonction


Algorithme TestFonctionReel

Variables
    prix : réel
    tva : réel

Début
    prix ← 100.0
    tva ← CalculerTVA(prix)

    Écrire(tva)

Fin
"""

code = generate_c(algorithm)

print("===== CODE C GÉNÉRÉ =====")
print(code)

with open("programme_fonction_reel.c", "w", encoding="utf-8") as file:
    file.write(code)

print("Fichier programme_fonction_reel.c créé avec succès.")
