#include <stdio.h>
#include <string.h>

int CalculerDouble(int nombre);

int CalculerDouble(int nombre) {
    int resultat;

    resultat = nombre * 2;
    return resultat;

}


int main() {
    int valeur;

    valeur = CalculerDouble(20);
    printf("%d\n", valeur);

    return 0;
}