
from converter.generator_c import generate_c

algorithm = """
Algorithme TestSinonSi

Variables
    note : entier

Début
    note ← 15

    Si note >= 16 Alors
        Écrire("Très bien")

    Sinon Si note >= 14 Alors
        Écrire("Bien")

    Sinon Si note >= 10 Alors
        Écrire("Passable")

    Sinon
        Écrire("Insuffisant")

    Fin Si

Fin
"""

code = generate_c(algorithm)

print("===== CODE C GÉNÉRÉ =====")
print(code)

with open("programme_sinon_si.c", "w", encoding="utf-8") as file:
    file.write(code)

print("Fichier programme_sinon_si.c créé avec succès.")
