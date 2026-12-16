#include <stdio.h>
#include <string.h>

const char * CalculerNote(int note);

const char * CalculerNote(int note) {

    if (note >= 10) {
        return "Admis";
    } else {
        return "Refusé";
    }

}


int main() {
    char resultat[256];

    snprintf(resultat, 256, "%s", CalculerNote(5));
    printf("%s\n", resultat);

    return 0;
}