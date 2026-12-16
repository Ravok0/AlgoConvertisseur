
from converter.generator_c import generate_c


algorithm = """
Algorithme TestComplet

Constantes
    MAX = 3
    BONUS = 2

Variables
    entiers : Tableau[3] d'entiers
    reels : Tableau[3] d'réels
    lettres : Tableau[3] d'caractères
    drapeaux : Tableau[3] d'booléens

    i : entier
    somme : entier
    choix : entier
    note : entier
    texte : chaîne
    nom : chaîne

Début

    // Test affectation de chaîne
    nom ← "Mohamed Nourdine"
    Écrire(nom)

    // Initialisation des tableaux
    entiers[1] ← 10
    entiers[2] ← 20

    reels[1] ← 1.5
    reels[2] ← 2.5

    lettres[1] ← 'A'
    lettres[2] ← 'B'

    drapeaux[1] ← VRAI
    drapeaux[2] ← FAUX

    // Lecture des valeurs
    Lire(entiers[3])
    Lire(reels[3])
    Lire(lettres[3])
    Lire(drapeaux[3])
    Lire(choix)
    Lire(note)

    // Test lecture d'une phrase complète
    Lire(texte)
    Écrire(texte)

    // Affichage des tableaux
    Écrire("TABLEAU ENTIER")
    Écrire(entiers[1])
    Écrire(entiers[2])
    Écrire(entiers[3])

    Écrire("TABLEAU REEL")
    Écrire(reels[1])
    Écrire(reels[2])
    Écrire(reels[3])

    Écrire("TABLEAU CARACTERE")
    Écrire(lettres[1])
    Écrire(lettres[2])
    Écrire(lettres[3])

    Écrire("TABLEAU BOOLEEN")
    Écrire(drapeaux[1])
    Écrire(drapeaux[2])
    Écrire(drapeaux[3])

    // Calcul de la somme
    somme ← 0

    Pour i de 1 à MAX faire
        somme ← somme + entiers[i]
    Fin Pour

    Écrire("SOMME")
    Écrire(somme)

    // Condition classique
    Si somme > 0 Alors
        Écrire("Somme positive")
    Sinon
        Écrire("Somme nulle ou negative")
    Fin Si

    // Test de Sinon Si
    Si note >= 16 Alors
        Écrire("Très bien")
    Sinon Si note >= 14 Alors
        Écrire("Bien")
    Sinon Si note >= 10 Alors
        Écrire("Passable")
    Sinon
        Écrire("Échec")
    Fin Si

    // Boucle Tant que
    i ← 1

    Tant que i <= MAX faire
        Écrire(i)
        i ← i + 1
    Fin Tant que

    // Boucle Répéter
    i ← 4

    Répéter
        i ← i - 1
    Jusqu'à i = 1

    Écrire(i)

    // Selon / Cas
    Selon choix faire
        Cas 1
            Écrire("Choix numero 1")
        Cas 2
            Écrire("Choix numero 2")
        Sinon
            Écrire("Autre choix")
    Fin Selon

    Écrire("FIN DU TEST")

Fin
"""


try:
    result = generate_c(algorithm)

    print("===== CODE C GÉNÉRÉ =====")
    print(result)

    with open("programme_test.c", "w", encoding="utf-8") as file:
        file.write(result)

    print("\nFichier programme_test.c créé avec succès.")

except ValueError as error:
    print("ERREUR DE TRADUCTION :", error)
from converter.generator_c import generate_c

algorithm = """
Fonction Additionner(a : entier, b : entier) : entier
Début
    Retourner a + b
Fin Fonction

Algorithme TestFonction

Variables
    resultat : entier

Début
    resultat ← Additionner(10, 20)
    Écrire(resultat)
Fin
"""

print(generate_c(algorithm))