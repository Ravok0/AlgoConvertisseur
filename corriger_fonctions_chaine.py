
from pathlib import Path
import shutil

path = Path("converter/generator_c.py")
source = path.read_text(encoding="utf-8")
lines = source.splitlines(keepends=True)

# Chercher le bloc qui interdit les fonctions retournant une chaîne.
target = 'if return_type in ("chaîne", "chaine"):'

start = None

for i, line in enumerate(lines):
    if target in line:
        start = i
        break

if start is None:
    raise RuntimeError("Le bloc de refus est introuvable.")

# Inclure les commentaires qui précèdent le bloc, s'ils existent.
while start > 0 and lines[start - 1].lstrip().startswith("#"):
    start -= 1

# Trouver la fin du raise ValueError.
end = None

for i in range(start, len(lines)):
    if lines[i].strip() == ")":
        if i > start and "raise ValueError" in "".join(lines[start:i + 1]):
            end = i + 1
            break

if end is None:
    raise RuntimeError("Fin du bloc de refus introuvable.")

# Sauvegarder avant modification.
backup = path.with_suffix(".py.bak")
shutil.copy2(path, backup)

# Supprimer uniquement le bloc de refus.
del lines[start:end]

new_source = "".join(lines)

# Vérifier la syntaxe Python.
compile(new_source, str(path), "exec")

path.write_text(new_source, encoding="utf-8")

print("Bloc de refus supprimé avec succès !")
print(f"Sauvegarde : {backup}")
