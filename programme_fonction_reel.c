#include <stdio.h>
#include <string.h>

float CalculerTVA(float prix);

float CalculerTVA(float prix) {

    return prix * 0.16;

}


int main() {
    float prix;
    float tva;

    prix = 100.0;
    tva = CalculerTVA(prix);
    printf("%f\n", tva);

    return 0;
}