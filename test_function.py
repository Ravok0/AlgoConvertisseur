from converter.generator_c import generate_c


algorithm = """
Fonction CalculerNote(note : entier) : chaîne
Début
    Si note >= 10 Alors
        Retourner "Admis"
    Sinon
        Retourner "Refusé"
    Fin Si
Fin Fonction


Algorithme TestFonction

Variables
    resultat : chaîne

Début
    resultat ← CalculerNote(5)
    Écrire(resultat)
Fin
"""

code = generate_c(algorithm)

print("===== CODE C GÉNÉRÉ =====")
print(code)

with open("programme_fonction.c", "w", encoding="utf-8") as file:
    file.write(code)

print("Fichier programme_fonction.c créé avec succès.")