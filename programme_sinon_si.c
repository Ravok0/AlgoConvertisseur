#include <stdio.h>
#include <string.h>

int main() {
    int note;

    note = 15;
    if (note >= 16) {
        printf("Tres bien\n");
    } else if (note >= 14) {
        printf("Bien\n");
    } else if (note >= 10) {
        printf("Passable\n");
    } else {
        printf("Insuffisant\n");
    }

    return 0;
}