#include <stdio.h>
#include <string.h>

int main() {
    const int MAX = 3;
    const int BONUS = 2;

    int entiers[3];
    float reels[3];
    char lettres[3];
    int drapeaux[3];
    int i;
    int somme;
    int choix;
    int note;
    char texte[256];
    char nom[256];

    // Test affectation de chaine
    strcpy(nom, "Mohamed Nourdine");
    printf("%s\n", nom);
    // Initialisation des tableaux
    entiers[(1 - (1))] = 10;
    entiers[(2 - (1))] = 20;
    reels[(1 - (1))] = 1.5;
    reels[(2 - (1))] = 2.5;
    lettres[(1 - (1))] = 'A';
    lettres[(2 - (1))] = 'B';
    drapeaux[(1 - (1))] = 1;
    drapeaux[(2 - (1))] = 0;
    // Lecture des valeurs
    printf("Entrez la valeur de entiers[3] : ");
    scanf("%d", &entiers[(3 - (1))]);
    printf("Entrez la valeur de reels[3] : ");
    scanf("%f", &reels[(3 - (1))]);
    printf("Entrez la valeur de lettres[3] : ");
    scanf(" %c", &lettres[(3 - (1))]);
    printf("Entrez la valeur de drapeaux[3] : ");
    if (scanf("%d", &drapeaux[(3 - (1))]) != 1) {
        printf("Entree invalide.\n");
        return 1;
    }
    while (drapeaux[(3 - (1))] != 0 && drapeaux[(3 - (1))] != 1) {
        printf("Valeur invalide. Saisissez 0 ou 1 : ");
        if (scanf("%d", &drapeaux[(3 - (1))]) != 1) {
            printf("Entree invalide.\n");
            return 1;
        }
    }
    printf("Entrez la valeur de choix : ");
    scanf("%d", &choix);
    printf("Entrez la valeur de note : ");
    scanf("%d", &note);
    // Test lecture d'une phrase complete
    printf("Entrez la valeur de texte : ");
    {
        int caractere;
        while ((caractere = getchar()) != '\n' && caractere != EOF) {}
    }
    fgets(texte, 256, stdin);
    texte[strcspn(texte, "\n")] = '\0';
    printf("%s\n", texte);
    // Affichage des tableaux
    printf("TABLEAU ENTIER\n");
    printf("%d\n", entiers[(1 - (1))]);
    printf("%d\n", entiers[(2 - (1))]);
    printf("%d\n", entiers[(3 - (1))]);
    printf("TABLEAU REEL\n");
    printf("%f\n", reels[(1 - (1))]);
    printf("%f\n", reels[(2 - (1))]);
    printf("%f\n", reels[(3 - (1))]);
    printf("TABLEAU CARACTERE\n");
    printf("%c\n", lettres[(1 - (1))]);
    printf("%c\n", lettres[(2 - (1))]);
    printf("%c\n", lettres[(3 - (1))]);
    printf("TABLEAU BOOLEEN\n");
    printf("%d\n", drapeaux[(1 - (1))]);
    printf("%d\n", drapeaux[(2 - (1))]);
    printf("%d\n", drapeaux[(3 - (1))]);
    // Calcul de la somme
    somme = 0;
    for (i = 1; i <= MAX; i++) {
        somme = somme + entiers[(i - (1))];
    }
    printf("SOMME\n");
    printf("%d\n", somme);
    // Condition classique
    if (somme > 0) {
        printf("Somme positive\n");
    } else {
        printf("Somme nulle ou negative\n");
    }
    // Test de Sinon Si
    if (note >= 16) {
        printf("Tres bien\n");
    } else if (note >= 14) {
        printf("Bien\n");
    } else if (note >= 10) {
        printf("Passable\n");
    } else {
        printf("Echec\n");
    }
    // Boucle Tant que
    i = 1;
    while (i <= MAX) {
        printf("%d\n", i);
        i = i + 1;
    }
    // Boucle Repeter
    i = 4;
    do {
        i = i - 1;
    } while (!(i == 1));
    printf("%d\n", i);
    // Selon / Cas
    switch (choix) {
        case 1:
            printf("Choix numero 1\n");
            break;
        case 2:
            printf("Choix numero 2\n");
            break;
        default:
            printf("Autre choix\n");
            break;
    }
    printf("FIN DU TEST\n");

    return 0;
}