import re
import unicodedata


STRING_SIZE = 256


def remove_accents(text):
    """Convertit les caractères accentués en caractères ASCII simples."""
    text = unicodedata.normalize("NFD", text)

    return "".join(
        char
        for char in text
        if unicodedata.category(char) != "Mn"
    )


def split_comment(line):
    """Sépare une instruction de son commentaire // sans toucher aux chaînes."""
    quote = None
    escaped = False

    for i, char in enumerate(line):
        if escaped:
            escaped = False
            continue

        if char == "\\":
            escaped = True
            continue

        if quote:
            if char == quote:
                quote = None
            continue

        if char in ('"', "'"):
            quote = char
            continue

        if char == "/" and i + 1 < len(line) and line[i + 1] == "/":
            return line[:i].rstrip(), line[i:].strip()

    return line.rstrip(), None


def normalize_instruction(instruction):
    """Normalise les mots-clés structurels."""
    instruction = re.sub(r"\s+", " ", instruction.strip()).upper()

    replacements = {
        r"FIN\s+SI": "FINSI",
        r"FIN\s+POUR": "FINPOUR",
        r"FIN\s+TANT\s+QUE": "FINTANTQUE",
        r"FIN\s+TANTQUE": "FINTANTQUE",
        r"FIN\s+SELON": "FINSELON",
        r"FIN\s+PARA": "FINPOUR",
        r"FINPARA": "FINPOUR",
        r"END\s+FOR": "FINPOUR",
        r"ENDFOR": "FINPOUR",
    }

    for pattern, replacement in replacements.items():
        instruction = re.sub(pattern + r"$", replacement, instruction)

    return instruction


def translate_expression(expression):
    """Traduit les opérateurs C sans modifier le contenu des chaînes."""
    def translate_code(segment):
        replacements = (
            (r"\bET\b", "&&"),
            (r"\bOU\b", "||"),
            (r"\bNON\b", "!"),
            (r"\bVRAI\b", "1"),
            (r"\bFAUX\b", "0"),
            (r"\bDIV\b", "/"),
            (r"\bMOD\b", "%"),
            (r"\bLongueur\s*\(", "strlen("),
            (r"\bComparer\s*\(", "strcmp("),
            (r"\bConcatener\s*\(", "concatener("),
            (r"\bAbs\s*\(", "fabs("),
            (r"\bRacine\s*\(", "sqrt("),
            (r"\bArrondir\s*\(", "algo_arrondir("),
            (r"\bEntier\s*\(", "algo_entier("),
            (r"\bR[eé]el\s*\(", "algo_reel("),
        )
        for pattern, replacement in replacements:
            segment = re.sub(pattern, replacement, segment, flags=re.IGNORECASE)
        segment = re.sub(r"<>", "!=", segment)
        segment = re.sub(r"(?<![<>=!])=(?!=)", "==", segment)
        return segment

    result = []
    start = 0
    index = 0
    quote = None
    escaped = False

    while index < len(expression):
        char = expression[index]
        if quote:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == quote:
                result.append(expression[start:index + 1])
                start = index + 1
                quote = None
        elif char in ('"', "'"):
            result.append(translate_code(expression[start:index]))
            start = index
            quote = char
        index += 1

    if quote:
        result.append(expression[start:])
    else:
        result.append(translate_code(expression[start:]))

    return "".join(result)


def escape_c_string(value):
    """Échappe une chaîne C en préservant les caractères accentués."""
    value = value.replace("\\", "\\\\")
    value = value.replace('"', '\\"')
    value = value.replace("\n", "\\n")
    value = value.replace("\r", "\\r")
    value = value.replace("\t", "\\t")
    return value


def escape_c_character(value):
    """Prépare un caractère pour son utilisation dans le code C."""
    value = remove_accents(value)
    value = value.replace("\\", "\\\\")
    value = value.replace("'", "\\'")
    value = value.replace("\n", "\\n")
    value = value.replace("\t", "\\t")
    return value


def infer_constant(value):
    """Détermine le type C d'une constante."""
    value = value.strip()

    if value.upper() == "VRAI":
        return "int", "1"

    if value.upper() == "FAUX":
        return "int", "0"

    if re.fullmatch(r"-?\d+", value):
        return "int", value

    if re.fullmatch(
        r"-?(?:\d+\.\d*|\.\d+)(?:[Ee][+-]?\d+)?",
        value
    ) or re.fullmatch(r"-?\d+[Ee][+-]?\d+", value):
        return "float", value

    if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
        content = escape_c_string(value[1:-1])
        return "string", f'"{content}"'

    if len(value) >= 3 and value.startswith("'") and value.endswith("'"):
        content = value[1:-1]

        if len(content) != 1 and content not in (
            r"\n", r"\t", r"\\", r"\'"
        ):
            raise ValueError(
                f"Une constante caractère doit contenir un seul caractère : {value}"
            )

        content = escape_c_character(content)
        return "char", f"'{content}'"

    raise ValueError(f"Valeur de constante non reconnue : {value}")


def _generate_c_without_functions(algorithm):
    # On conserve les commentaires au lieu de les supprimer.
    lines = []

    for raw_line in algorithm.splitlines():
        code_part, comment = split_comment(raw_line)

        if code_part.strip():
            lines.append(code_part.strip())

        if comment:
            lines.append(comment)

    constants = []
    variables = []
    instructions = []

    in_constants = False
    in_variables = False
    in_begin = False
    found_begin = False
    found_fin = False

    # Lecture des différentes parties de l'algorithme.
    for line in lines:
        if not line:
            continue

        lower = line.lower()

        if found_fin:
            if line.startswith("//"):
                continue
            raise ValueError(f"Instruction après Fin : {line}")

        if lower.startswith("constantes"):
            in_constants = True
            in_variables = False
            in_begin = False
            remainder = line[len("constantes"):].strip()
            if remainder:
                constants.append(remainder)
            continue

        if lower.startswith("variables"):
            in_constants = False
            in_variables = True
            in_begin = False
            remainder = line[len("variables"):].strip()
            if remainder:
                variables.append(remainder)
            continue

        if lower == "début":
            if found_begin:
                raise ValueError("Début principal déclaré plusieurs fois.")
            found_begin = True
            in_constants = False
            in_variables = False
            in_begin = True
            continue

        if lower == "fin":
            if not found_begin:
                raise ValueError("Début manquant avant Fin.")
            found_fin = True
            in_constants = False
            in_variables = False
            in_begin = False
            continue

        if in_constants:
            constants.append(line)
        elif in_variables:
            variables.append(line)
        elif in_begin:
            instructions.append(line)

    if not found_begin:
        raise ValueError("Début principal manquant.")
    if not found_fin:
        raise ValueError("Fin principal manquant.")

    # CONSTANTES
    constant_types = {}
    constant_declarations = []

    for constant in constants:
        if constant.startswith("//"):
            constant_declarations.append(
                "    " + remove_accents(constant)
            )
            continue

        match = re.fullmatch(
            r"([A-Za-z_]\w*)\s*=\s*(.+)",
            constant
        )

        if not match:
            raise ValueError(
                f"Déclaration de constante invalide : {constant}"
            )

        name, value = match.groups()

        if name in constant_types:
            raise ValueError(f"Constante déjà déclarée : {name}")

        c_type, c_value = infer_constant(value)
        constant_types[name] = c_type

        if c_type == "string":
            declaration = f"    const char *{name} = {c_value};"
        else:
            declaration = f"    const {c_type} {name} = {c_value};"

        constant_declarations.append(declaration)

    # VARIABLES ET TABLEAUX
    variable_types = {}
    array_info = {}
    declarations = []

    type_mapping = {
        "entier": "int",
        "réel": "float",
        "reel": "float",
        "booléen": "bool",
        "booleen": "bool",
        "caractère": "char",
        "caractere": "char",
        "chaîne": "string",
        "chaine": "string",
    }

    array_type_mapping = {
        "entier": "int",
        "entiers": "int",
        "réel": "float",
        "réels": "float",
        "reel": "float",
        "reels": "float",
        "booléen": "bool",
        "booléens": "bool",
        "booleen": "bool",
        "booleens": "bool",
        "caractère": "char",
        "caractères": "char",
        "caractere": "char",
        "caracteres": "char",
    }

    for variable in variables:
        if variable.startswith("//"):
            declarations.append(
                "    " + remove_accents(variable)
            )
            continue

        if ":" not in variable:
            raise ValueError(f"Déclaration invalide : {variable}")

        names, var_type = variable.split(":", 1)
        var_type = var_type.strip().lower()

        array_match = re.fullmatch(
            r"tableau\s*\[(.*?)\]\s+d['’]?"
            r"(entiers?|réels?|reels?|booléens?|booleens?|caractères?|caracteres?)",
            var_type,
            flags=re.IGNORECASE
        )

        names_list = [name.strip() for name in names.split(",")]

        if array_match:
            bounds_text, array_type = array_match.groups()
            dimension_parts = bounds_text.split(",")

            if not 1 <= len(dimension_parts) <= 3:
                raise ValueError(
                    "Un tableau doit avoir entre une et trois dimensions : "
                    f"{variable}"
                )

            dimensions = []
            for dimension_part in dimension_parts:
                bounds_match = re.fullmatch(
                    r"\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*",
                    dimension_part
                )
                if not bounds_match:
                    raise ValueError(
                        f"Déclaration de tableau invalide : {variable}"
                    )
                dimensions.append(
                    (int(bounds_match.group(1)), int(bounds_match.group(2)))
                )

            for lower_bound, upper_bound in dimensions:
                if upper_bound < lower_bound:
                    raise ValueError(
                        f"Bornes de tableau invalides : {variable}"
                    )

            sizes = [upper - lower + 1 for lower, upper in dimensions]
            c_type = array_type_mapping[array_type.lower()]
        else:
            if var_type not in type_mapping:
                raise ValueError(f"Type de variable inconnu : {var_type}")
            c_type = type_mapping[var_type]

        # On conserve le regroupement de l'algorithme :
        # "Variables n, i : entier" devient "int n, i;" en C.
        for name in names_list:
            if not re.fullmatch(r"[A-Za-z_]\w*", name):
                raise ValueError(f"Nom invalide : {name}")

            if name in variable_types or name in constant_types:
                raise ValueError(f"Nom déjà utilisé : {name}")

            variable_types[name] = c_type

        if array_match:
            real_c_type = "int" if c_type == "bool" else c_type
            c_dimensions = "".join(f"[{size}]" for size in sizes)
            for name in names_list:
                array_info[name] = {
                    "dimensions": dimensions,
                    "type": c_type,
                }
                declarations.append(
                    f"    {real_c_type} {name}{c_dimensions};"
                )
        elif c_type == "string":
            for name in names_list:
                declarations.append(
                    f"    char {name}[{STRING_SIZE}];"
                )
        else:
            real_c_type = "int" if c_type == "bool" else c_type
            declarations.append(
                f"    {real_c_type} {', '.join(names_list)};"
            )

    # OUTILS POUR LES TABLEAUX
    def split_array_indices(index):
        """Sépare les indices sans couper les virgules dans les appels imbriqués."""
        parts = []
        start = 0
        depth = 0
        quote = None
        escaped = False

        for position, char in enumerate(index):
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\\\":
                    escaped = True
                elif char == quote:
                    quote = None
                continue

            if char in ('"', "'"):
                quote = char
            elif char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
                if depth < 0:
                    raise ValueError(f"Expression d'indice invalide : {index}")
            elif char == "," and depth == 0:
                parts.append(index[start:position].strip())
                start = position + 1

        if quote or depth != 0:
            raise ValueError(f"Expression d'indice invalide : {index}")

        parts.append(index[start:].strip())
        return parts

    def build_array_index(name, index, info):
        raw_indices = split_array_indices(index)
        dimensions = info["dimensions"]

        if len(raw_indices) != len(dimensions):
            raise ValueError(
                f"Le tableau {name} attend {len(dimensions)} indice(s), "
                f"mais {len(raw_indices)} ont été fournis."
            )

        translated = []
        for raw_index, (lower_bound, upper_bound) in zip(raw_indices, dimensions):
            if not raw_index:
                raise ValueError(f"Indice manquant pour le tableau {name}")

            if re.fullmatch(r"-?\d+\.\d+", raw_index):
                raise ValueError(
                    f"Indice non entier pour le tableau {name} : {raw_index}"
                )

            if re.fullmatch(r"-?\d+", raw_index):
                numeric_index = int(raw_index)
                if numeric_index < lower_bound or numeric_index > upper_bound:
                    raise ValueError(
                        f"Indice hors limites pour le tableau {name} : "
                        f"{numeric_index} (limites {lower_bound}..{upper_bound})"
                    )
                translated_index = raw_index
            else:
                if raw_index in variable_types and variable_types[raw_index] not in ("int", "bool"):
                    raise ValueError(
                        f"Indice non entier pour le tableau {name} : {raw_index}"
                    )
                translated_index = translate_expression(raw_index)

            offset = lower_bound
            if offset != 0:
                translated_index = f"({translated_index} - ({offset}))"
            translated.append(translated_index)

        return "][".join(translated)

    def get_array_element(expression):
        match = re.fullmatch(
            r"([A-Za-z_]\w*)\s*\[\s*(.+?)\s*\]",
            expression.strip()
        )

        if not match:
            return None

        name, indices = match.groups()

        if name not in array_info:
            raise ValueError(f"Tableau inconnu : {name}")

        info = array_info[name]
        c_indices = build_array_index(name, indices, info)
        return name, c_indices, info["type"]

    def translate_array_indices(expression):
        for name, info in array_info.items():
            pattern = rf"\b{re.escape(name)}\s*\[\s*(.*?)\s*\]"

            def replace_index(match):
                indices = match.group(1).strip()
                c_indices = build_array_index(name, indices, info)
                return f"{name}[{c_indices}]"

            expression = re.sub(pattern, replace_index, expression)

        return expression

    def validate_expression_variables(expression):
        """Refuse les variables non déclarées dans une expression."""
        cleaned = []
        index = 0
        quote = None
        escaped = False

        while index < len(expression):
            char = expression[index]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\\\":
                    escaped = True
                elif char == quote:
                    quote = None
                cleaned.append(" ")
            elif char in ('"', "'"):
                quote = char
                cleaned.append(" ")
            else:
                cleaned.append(char)
            index += 1

        source = "".join(cleaned)
        ignored = {
            "ET", "OU", "NON", "VRAI", "FAUX", "DIV", "MOD",
        }

        for match in re.finditer(r"\b[A-Za-z_]\w*\b", source):
            name = match.group(0)
            if name.upper() in ignored:
                continue

            position = match.end()
            while position < len(source) and source[position].isspace():
                position += 1

            # Les noms de fonctions sont contrôlés par validate_function_calls.
            if position < len(source) and source[position] == "(":
                continue

            # Un identifiant suivi de [ est un accès à un tableau.
            if position < len(source) and source[position] == "[":
                if name not in array_info:
                    raise ValueError(f"Tableau inconnu : {name}")
                continue

            if name not in variable_types and name not in constant_types:
                raise ValueError(f"Variable inconnue : {name}")

    def translate_full_expression(expression, allow_procedures=False):
        reject_constant_division_by_zero(expression)
        validate_function_calls(expression, allow_procedures=allow_procedures, array_info=array_info)
        validate_expression_variables(expression)
        expression = translate_string_comparisons(expression)
        expression = translate_expression(expression)
        expression = translate_array_indices(expression)
        return expression

    def get_value_type(value):
        value = value.strip()
        element = get_array_element(value)

        if element:
            return element[2]

        if value in variable_types:
            return variable_types[value]

        if value in constant_types:
            return constant_types[value]

        function_call = re.fullmatch(r"([A-Za-z_]\w*)\s*\(.*\)", value)
        if function_call:
            function_name = function_call.group(1)
            builtin_return_types = {
                "longueur": "int", "comparer": "int", "concatener": "string",
                "abs": "float", "racine": "float", "arrondir": "int",
                "entier": "int", "reel": "float", "réel": "float",
            }
            if function_name.lower() in builtin_return_types:
                return builtin_return_types[function_name.lower()]
            return _FUNCTION_RETURN_TYPES.get(function_name)

        # Inférence du type d'une expression composée (ex. n * i ou x + 2).
        # Les chaînes et caractères sont ignorés pendant l'analyse.
        cleaned = re.sub(
            r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
            " ",
            value
        )

        if re.search(r"(?:<=|>=|==|!=|<|>|&&|\|\|)", cleaned):
            return "int"

        # On conserve le traitement générique actuel pour la division.
        if "/" in cleaned or re.search(r"\bDIV\b", cleaned, re.IGNORECASE):
            return None

        if re.search(r"(?<![A-Za-z_])(?:\d+\.\d*|\.\d+)(?:[Ee][+-]?\d+)?", cleaned) or re.search(
            r"(?<![A-Za-z_])\d+[Ee][+-]?\d+",
            cleaned
        ):
            return "float"

        inferred_types = []
        ignored_words = {"ET", "OU", "NON", "VRAI", "FAUX", "MOD"}

        for token in re.finditer(r"\b[A-Za-z_]\w*\b", cleaned):
            name = token.group(0)
            if name.upper() in ignored_words:
                continue

            position = token.end()
            while position < len(cleaned) and cleaned[position].isspace():
                position += 1

            if position < len(cleaned) and cleaned[position] == "(":
                builtin_types = {
                    "longueur": "int", "comparer": "int", "concatener": "string",
                    "abs": "float", "racine": "float", "arrondir": "int",
                    "entier": "int", "reel": "float", "réel": "float",
                }
                inferred = builtin_types.get(name.lower(), _FUNCTION_RETURN_TYPES.get(name))
            elif position < len(cleaned) and cleaned[position] == "[":
                inferred = array_info.get(name, {}).get("type")
            else:
                inferred = variable_types.get(name, constant_types.get(name))

            if inferred is None:
                return None
            inferred_types.append(inferred)

        if not inferred_types:
            return "int" if re.fullmatch(r"[\d\s()+*%-]+", cleaned) else None

        if "float" in inferred_types:
            return "float"
        if all(item in ("int", "bool") for item in inferred_types):
            return "int"
        if len(inferred_types) == 1 and inferred_types[0] in ("char", "string"):
            return inferred_types[0]

        return None

    def strip_outer_parentheses(value):
        value = value.strip()
        while value.startswith("(") and value.endswith(")"):
            depth = 0
            quote = None
            escaped = False
            closes_at_end = False
            for position, char in enumerate(value):
                if quote:
                    if escaped:
                        escaped = False
                    elif char == "\\":
                        escaped = True
                    elif char == quote:
                        quote = None
                    continue
                if char in ('"', "'"):
                    quote = char
                elif char == "(":
                    depth += 1
                elif char == ")":
                    depth -= 1
                    if depth == 0:
                        closes_at_end = position == len(value) - 1
                        break
            if not closes_at_end:
                break
            value = value[1:-1].strip()
        return value

    def split_top_level_comparison(value):
        depth = 0
        bracket_depth = 0
        quote = None
        escaped = False
        index = 0
        operators = ("<>", "!=", "==", "<=", ">=", "=", "<", ">")
        while index < len(value):
            char = value[index]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
                index += 1
                continue
            if char in ('"', "'"):
                quote = char
                index += 1
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "[":
                bracket_depth += 1
            elif char == "]":
                bracket_depth -= 1
            elif depth == 0 and bracket_depth == 0:
                operator = next(
                    (candidate for candidate in operators if value.startswith(candidate, index)),
                    None
                )
                if operator:
                    if operator == "=" and (
                        (index > 0 and value[index - 1] in "<>=!")
                        or (index + 1 < len(value) and value[index + 1] == "=")
                    ):
                        index += 1
                        continue
                    return value[:index].strip(), operator, value[index + len(operator):].strip()
            index += 1
        return None

    def split_top_level_logical(value):
        depth = 0
        bracket_depth = 0
        quote = None
        escaped = False
        index = 0
        while index < len(value):
            char = value[index]
            if quote:
                if escaped:
                    escaped = False
                elif char == "\\":
                    escaped = True
                elif char == quote:
                    quote = None
                index += 1
                continue
            if char in ('"', "'"):
                quote = char
                index += 1
                continue
            if char == "(":
                depth += 1
            elif char == ")":
                depth -= 1
            elif char == "[":
                bracket_depth += 1
            elif char == "]":
                bracket_depth -= 1
            elif depth == 0 and bracket_depth == 0:
                match = re.match(r"(?i)\s+(ET|OU)\s+", value[index:])
                if match:
                    return (
                        value[:index].strip(),
                        match.group(1).upper(),
                        value[index + match.end():].strip()
                    )
            index += 1
        return None

    def translate_string_comparisons(expression):
        """Utilise strcmp lorsque les deux opérandes comparées sont des chaînes."""
        expression = expression.strip()
        wrapped = strip_outer_parentheses(expression)
        if wrapped != expression:
            return f"({translate_string_comparisons(wrapped)})"

        negated = re.fullmatch(r"(?i)(NON|!)\s*\((.*)\)", expression)
        if negated:
            return f"!({translate_string_comparisons(negated.group(2))})"

        logical = split_top_level_logical(expression)
        if logical:
            left, operator, right = logical
            c_operator = "&&" if operator == "ET" else "||"
            return (
                f"({translate_string_comparisons(left)}) {c_operator} "
                f"({translate_string_comparisons(right)})"
            )

        comparison = split_top_level_comparison(expression)
        if not comparison:
            return expression

        left, operator, right = comparison
        left_value = strip_outer_parentheses(left)
        right_value = strip_outer_parentheses(right)

        def operand_type(value):
            if len(value) >= 2 and value.startswith('"') and value.endswith('"'):
                return "string"
            known = get_value_type(value)
            if known:
                return known
            try:
                return infer_constant(value)[0]
            except ValueError:
                return None

        if operand_type(left_value) == "string" and operand_type(right_value) == "string":
            c_operator = {
                "=": "==", "==": "==",
                "<>": "!=", "!=": "!=",
                "<": "<", ">": ">", "<=": "<=", ">=": ">=",
            }[operator]
            c_left = translate_array_indices(translate_expression(left))
            c_right = translate_array_indices(translate_expression(right))
            return f"strcmp({c_left}, {c_right}) {c_operator} 0"

        return expression

    def reject_constant_division_by_zero(expression):
        """Refuse les dénominateurs littéraux nuls sans ajouter de garde au C généré."""
        code_only = re.sub(
            r'"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\'',
            " ",
            expression
        )
        if re.search(
            r"(?:/|\bDIV\b)\s*(?:\(\s*[+-]?0+(?:\.0+)?\s*\)|[+-]?0+(?:\.0+)?)(?=$|[\s+*/%<>=)&|\-])",
            code_only,
            re.IGNORECASE
        ):
            raise ValueError(
                f"Division par zéro détectée dans l'expression : {expression}"
            )

    # État de lecture : scanf laisse généralement le retour à la ligne
    # dans le tampon. On le nettoie avant le prochain fgets.
    input_state = {"pending_newline": False}

    # ANALYSE DES INSTRUCTIONS
    def parse_block(index, level=1, stop_tokens=()):
        output = []
        indent = "    " * level

        while index < len(instructions):
            instruction = instructions[index].strip()

            # Conservation des commentaires dans le code C.
            if instruction.startswith("//"):
                output.append(
                    f"{indent}{remove_accents(instruction)}"
                )
                index += 1
                continue

            upper = normalize_instruction(instruction)

            until_match = re.fullmatch(
                r"Jusqu(?:['’]à|à|a)\s+(.+)",
                instruction,
                flags=re.IGNORECASE
            )

            if "JUSQUA" in stop_tokens and until_match:
                return output, index, "JUSQUA"

            case_match = re.fullmatch(
                r"CAS\s+(-?\d+|'(?:\\.|[^'\\])')\s*:?",
                instruction,
                flags=re.IGNORECASE
            )

            if "CAS" in stop_tokens and case_match:
                return (
                    output,
                    index,
                    ("CAS", case_match.group(1))
                )

            # Reconnaissance de SINON SI.
            sinon_si_match = re.fullmatch(
                r"SINON\s+SI\s+(.+?)\s+ALORS",
                instruction,
                flags=re.IGNORECASE
            )

            if "SINON_SI" in stop_tokens and sinon_si_match:
                return (
                    output,
                    index,
                    ("SINON_SI", sinon_si_match.group(1))
                )

            if "SINON" in stop_tokens and re.fullmatch(
                r"SINON\s*:?",
                instruction,
                flags=re.IGNORECASE
            ):
                return output, index, "SINON"

            if upper in stop_tokens:
                return output, index, upper

            # REPETER / JUSQU'A
            if instruction.casefold() in ("répéter", "repeter"):
                output.append(f"{indent}do {{")

                block, index, stop = parse_block(
                    index + 1,
                    level + 1,
                    ("JUSQUA",)
                )

                output.extend(block)

                if stop != "JUSQUA":
                    raise ValueError("Jusqu'à manquant.")

                condition_match = re.fullmatch(
                    r"Jusqu(?:['’]à|à|a)\s+(.+)",
                    instructions[index].strip(),
                    flags=re.IGNORECASE
                )

                if not condition_match:
                    raise ValueError("Condition Jusqu'à invalide.")

                condition = translate_full_expression(
                    condition_match.group(1)
                )

                output.append(
                    f"{indent}}} while (!({condition}));"
                )

                index += 1
                continue

            # SI / SINON SI / SINON
            match = re.fullmatch(
                r"SI\s+(.+?)\s+ALORS",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                condition = translate_full_expression(match.group(1))
                output.append(f"{indent}if ({condition}) {{")

                block, index, stop = parse_block(
                    index + 1,
                    level + 1,
                    ("SINON", "SINON_SI", "FINSI")
                )

                output.extend(block)

                # Traitement de toutes les branches SINON SI.
                while isinstance(stop, tuple) and stop[0] == "SINON_SI":
                    sinon_si_condition = translate_full_expression(stop[1])

                    output.append(
                        f"{indent}}} else if ({sinon_si_condition}) {{"
                    )

                    block, index, stop = parse_block(
                        index + 1,
                        level + 1,
                        ("SINON", "SINON_SI", "FINSI")
                    )

                    output.extend(block)

                # Traitement du SINON final.
                if stop == "SINON":
                    output.append(f"{indent}}} else {{")

                    block, index, stop = parse_block(
                        index + 1,
                        level + 1,
                        ("FINSI",)
                    )

                    output.extend(block)

                if stop != "FINSI":
                    raise ValueError("Fin Si manquant.")

                output.append(f"{indent}}}")
                index += 1
                continue

            # TANT QUE
            match = re.fullmatch(
                r"TANT\s*QUE\s+(.+?)\s+FAIRE",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                condition = translate_full_expression(match.group(1))
                output.append(f"{indent}while ({condition}) {{")

                block, index, stop = parse_block(
                    index + 1,
                    level + 1,
                    ("FINTANTQUE",)
                )

                output.extend(block)

                if stop != "FINTANTQUE":
                    raise ValueError("Fin Tant que manquant.")

                output.append(f"{indent}}}")
                index += 1
                continue

            # POUR
            match = re.fullmatch(
                r"(?:(?:POUR|PARA|FOR)\s+)?(\w+)\s*(?:←|<-|DE|ALLANT\s+DE|FROM|DESDE)\s*(.+?)(?:\s+(?:À|A|HASTA|TO)\s+|\s*,\s*)(.+?)(?:\s+(?:PAS|STEP|CON\s+PASO)\s+(.+?))?\s+(?:FAIRE|HACER|DO)",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                variable, start, end, step = match.groups()

                if variable not in variable_types:
                    raise ValueError(f"Variable inconnue : {variable}")

                if variable_types[variable] != "int":
                    raise ValueError("La variable Pour doit être un entier.")

                start = translate_full_expression(start.strip())
                end = translate_full_expression(end.strip())
                step = translate_full_expression(step.strip()) if step else "1"

                # Un pas numérique constant garde un code C simple.
                # Un pas calculé est évalué une seule fois dans l'initialisation
                # du for, puis détermine le sens de parcours à l'exécution.
                try:
                    step_value = int(step)
                except ValueError:
                    step_value = None

                if step_value == 0:
                    raise ValueError("Le pas de Pour ne peut pas être zéro.")

                if step_value is not None:
                    comparison = "<=" if step_value > 0 else ">="
                    if step_value == 1:
                        increment = f"{variable}++"
                    elif step_value == -1:
                        increment = f"{variable}--"
                    else:
                        increment = f"{variable} += {step_value}"

                    output.append(
                        f"{indent}for ({variable} = {start}; "
                        f"{variable} {comparison} {end}; {increment}) {{"
                    )
                else:
                    step_name = f"__pas_pour_{index}"
                    while step_name in variable_types or step_name in constant_types:
                        step_name += "_"
                    output.append(f"{indent}int {step_name} = {step};")
                    output.append(
                        f"{indent}for ({variable} = {start}; "
                        f"({step_name} > 0 ? {variable} <= {end} : "
                        f"{variable} >= {end}); "
                        f"{variable} += {step_name}) {{"
                    )

                block, index, stop = parse_block(
                    index + 1,
                    level + 1,
                    ("FINPOUR",)
                )

                output.extend(block)

                if stop != "FINPOUR":
                    raise ValueError("Fin Pour manquant.")

                output.append(f"{indent}}}")
                index += 1
                continue

            # SELON / CAS / SINON
            match = re.fullmatch(
                r"SELON\s+(.+?)\s+FAIRE",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                selector = match.group(1).strip()

                if selector not in variable_types:
                    raise ValueError(
                        f"Variable inconnue dans Selon : {selector}"
                    )

                if variable_types[selector] not in ("int", "char"):
                    raise ValueError(
                        "Selon accepte une variable entière ou caractère."
                    )

                output.append(f"{indent}switch ({selector}) {{")
                index += 1

                while True:
                    if index >= len(instructions):
                        raise ValueError("Fin Selon manquant.")

                    current = instructions[index].strip()

                    if current.startswith("//"):
                        output.append(
                            f"{indent}    {remove_accents(current)}"
                        )
                        index += 1
                        continue

                    current_upper = normalize_instruction(current)

                    case_header = re.fullmatch(
                        r"CAS\s+(-?\d+|'(?:\\.|[^'\\])')\s*:?",
                        current,
                        flags=re.IGNORECASE
                    )

                    if case_header:
                        case_value = case_header.group(1)
                        output.append(f"{indent}    case {case_value}:")

                        block, index, stop = parse_block(
                            index + 1,
                            level + 2,
                            ("CAS", "SINON", "FINSELON")
                        )

                        output.extend(block)
                        output.append(f"{indent}        break;")

                        if isinstance(stop, tuple) and stop[0] == "CAS":
                            continue

                        if stop == "SINON":
                            continue

                        if stop == "FINSELON":
                            break

                        raise ValueError("Fin Selon manquant.")

                    elif re.fullmatch(
                        r"SINON\s*:?",
                        current,
                        flags=re.IGNORECASE
                    ):
                        output.append(f"{indent}    default:")

                        block, index, stop = parse_block(
                            index + 1,
                            level + 2,
                            ("FINSELON",)
                        )

                        output.extend(block)
                        output.append(f"{indent}        break;")

                        if stop != "FINSELON":
                            raise ValueError("Fin Selon manquant.")

                        break

                    elif current_upper == "FINSELON":
                        break

                    else:
                        raise ValueError(
                            f"Cas ou Sinon attendu dans Selon : {current}"
                        )

                output.append(f"{indent}}}")
                index += 1
                continue

            # RETOURNER : utilisable dans une fonction.
            match = re.fullmatch(
                r"RETOURNER\s+(.+)",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                value = match.group(1).strip()
                translated_value = translate_full_expression(value)
                output.append(f"{indent}return {translated_value};")
                index += 1
                continue

            # LIRE
            match = re.fullmatch(
                r"LIRE\s*\(\s*(.*?)\s*\)",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                variable = match.group(1).strip()

                if variable in constant_types:
                    raise ValueError(
                        f"Impossible de lire une constante : {variable}"
                    )

                element = get_array_element(variable)

                if element:
                    name, c_index, c_type = element
                    target = f"{name}[{c_index}]"
                else:
                    if variable not in variable_types:
                        raise ValueError(f"Variable inconnue : {variable}")

                    c_type = variable_types[variable]
                    target = variable

                if c_type == "bool":
                    output.append(f'{indent}scanf("%d", &{target});')
                    input_state["pending_newline"] = True

                elif c_type == "int":
                    output.append(f'{indent}scanf("%d", &{target});')
                    input_state["pending_newline"] = True

                elif c_type == "float":
                    output.append(f'{indent}scanf("%f", &{target});')
                    input_state["pending_newline"] = True

                elif c_type == "char":
                    output.append(f'{indent}scanf(" %c", &{target});')
                    input_state["pending_newline"] = True

                elif c_type == "string":
                    if input_state["pending_newline"]:
                        output.append(f"{indent}{{")
                        output.append(f"{indent}    int caractere;")
                        output.append(
                            f"{indent}    while ((caractere = getchar()) != '\\n' "
                            f"&& caractere != EOF) {{}}"
                        )
                        output.append(f"{indent}}}")

                    output.append(f"{indent}fgets({target}, {STRING_SIZE}, stdin);")
                    output.append(f'{indent}{target}[strcspn({target}, "\\n")] = \'\\0\';')
                    output.append(f"{indent}if (strchr({target}, '\\n') == NULL) {{")
                    output.append(f"{indent}    int caractere;")
                    output.append(
                        f"{indent}    while ((caractere = getchar()) != '\\n' "
                        f"&& caractere != EOF) {{}}"
                    )
                    output.append(f"{indent}}}")
                    input_state["pending_newline"] = False

                index += 1
                continue

            # ECRIRE
            match = re.fullmatch(
                r"(?:ÉCRIRE|ECRIRE)\s*\(\s*(.*?)\s*\)",
                instruction,
                flags=re.IGNORECASE
            )

            if match:
                value = match.group(1).strip()

                if value.startswith('"') and value.endswith('"'):
                    raw_message = value[1:-1]
                    message = escape_c_string(raw_message)
                    # Un texte qui se termine par un espace est traité comme
                    # une invite : il reste sur la même ligne que la saisie.
                    line_ending = "" if raw_message.endswith((" ", "\t")) else r"\n"
                    output.append(f'{indent}printf("{message}{line_ending}");')

                elif (
                    value.startswith("'")
                    and value.endswith("'")
                    and len(value) >= 3
                ):
                    character = escape_c_character(value[1:-1])
                    output.append(
                        f"{indent}printf(\"%c\\n\", '{character}');"
                    )

                else:
                    c_type = get_value_type(value)

                    if c_type:
                        translated_value = translate_full_expression(value)

                        if c_type in ("int", "bool"):
                            fmt = "%d"
                        elif c_type == "float":
                            # %g évite les zéros décimaux inutiles (5.5 au lieu de 5.500000).
                            fmt = "%g"
                        elif c_type == "char":
                            fmt = "%c"
                        else:
                            fmt = "%s"

                        output.append(
                            f'{indent}printf("{fmt}\\n", {translated_value});'
                        )

                    else:
                        expression = translate_full_expression(value)
                        output.append(
                            f'{indent}printf("%g\\n", (double)({expression}));'
                        )

                index += 1
                continue

            # AFFECTATION
            if "←" in instruction:
                left, raw_right = instruction.split("←", 1)
                left = left.strip()
                raw_right = raw_right.strip()

                if left in constant_types:
                    raise ValueError(
                        f"Impossible de modifier une constante : {left}"
                    )

                element = get_array_element(left)

                if element:
                    name, c_index, c_type = element
                    translated_left = f"{name}[{c_index}]"
                else:
                    if left not in variable_types:
                        raise ValueError(f"Variable inconnue : {left}")

                    c_type = variable_types[left]
                    translated_left = left

                # AFFECTATION DES CHAÎNES
                if c_type == "string":
                    if raw_right.startswith('"') and raw_right.endswith('"'):
                        content = escape_c_string(raw_right[1:-1])

                        if len(raw_right[1:-1]) >= STRING_SIZE:
                            raise ValueError(
                                f"La chaîne affectée à {left} est trop longue "
                                f"(maximum {STRING_SIZE - 1} caractères)."
                            )

                        output.append(
                            f'{indent}strcpy({translated_left}, "{content}");'
                        )

                    elif (
                        raw_right in variable_types
                        and variable_types[raw_right] == "string"
                    ):
                        output.append(
                            f'{indent}snprintf({translated_left}, {STRING_SIZE}, "%s", {raw_right});'
                        )

                    elif (
                        raw_right in constant_types
                        and constant_types[raw_right] == "string"
                    ):
                        output.append(
                            f'{indent}snprintf({translated_left}, {STRING_SIZE}, "%s", {raw_right});'
                        )

                    elif re.fullmatch(
                        r"[A-Za-z_]\w*\s*\(.*\)",
                        raw_right
                    ):
                        function_match = re.match(
                            r"([A-Za-z_]\w*)",
                            raw_right
                        )
                        function_name = function_match.group(1)

                        if (
                            _FUNCTION_RETURN_TYPES.get(function_name) != "const char *"
                            and function_name.lower() != "concatener"
                        ):
                            raise ValueError(
                                f"La fonction {function_name} ne retourne pas une chaîne."
                            )

                        translated_call = translate_full_expression(raw_right)

                        output.append(
                            f'{indent}snprintf({translated_left}, '
                            f'{STRING_SIZE}, "%s", {translated_call});'
                        )

                    else:
                        raise ValueError(
                            f"Affectation de chaîne invalide pour {left}. "
                            "Utilise une chaîne entre guillemets, une variable "
                            "chaîne ou une fonction retournant une chaîne."
                        )

                else:
                    right = translate_full_expression(raw_right)
                    output.append(
                        f"{indent}{translated_left} = {right};"
                    )

                index += 1
                continue

            # APPEL DE PROCEDURE : une instruction autonome Nom(arguments).
            procedure_call = re.fullmatch(
                r"([A-Za-z_]\w*)\s*\((.*)\)\s*;?",
                instruction
            )

            if procedure_call:
                procedure_name, raw_arguments = procedure_call.groups()

                if procedure_name not in _PROCEDURE_NAMES:
                    raise ValueError(
                        f"Fonction ou procédure inconnue dans cette instruction : {procedure_name}"
                    )

                translated_call = translate_full_expression(
                    f"{procedure_name}({raw_arguments})",
                    allow_procedures=True
                )
                output.append(f"{indent}{translated_call};")
                index += 1
                continue

            raise ValueError(
                f"Instruction non reconnue : {instruction}"
            )

        return output, index, None

    # Génération des instructions.
    generated, index, stop = parse_block(0)

    if stop is not None:
        raise ValueError(f"Bloc incomplet : {stop}")

    # PROGRAMME C FINAL
    needs_string_header = any(
        function in line
        for line in generated
        for function in ("strcspn(", "strchr(", "strcpy(", "strcmp(", "strlen(", "strcat(")
    )
    needs_concat_helper = any("concatener(" in line for line in generated)
    needs_numeric_helpers = any(
        function in line
        for line in generated
        for function in ("algo_arrondir(", "algo_entier(", "algo_reel(")
    )
    needs_math_header = any(
        function in line
        for line in generated
        for function in ("fabs(", "sqrt(", "algo_arrondir(")
    )

    code = ["#include <stdio.h>"]
    if needs_string_header:
        code.append("#include <string.h>")
    if needs_math_header:
        code.append("#include <math.h>")
    code.append("")

    if needs_concat_helper:
        code.extend([
            "static const char *concatener(const char *gauche, const char *droite) {",
            "    static char buffers[4][512];",
            "    static unsigned int prochain = 0;",
            "    char *resultat = buffers[prochain++ % 4];",
            '    snprintf(resultat, sizeof(buffers[0]), "%s%s", gauche, droite);',
            "    return resultat;",
            "}",
            "",
        ])

    if needs_numeric_helpers:
        code.extend([
            "static int algo_arrondir(double valeur) {",
            "    return (int)round(valeur);",
            "}",
            "static int algo_entier(double valeur) {",
            "    return (int)valeur;",
            "}",
            "static float algo_reel(double valeur) {",
            "    return (float)valeur;",
            "}",
            "",
        ])

    code.append("int main() {")

    code.extend(constant_declarations)

    if constant_declarations and declarations:
        code.append("")

    code.extend(declarations)

    if declarations:
        code.append("")

    code.extend(generated)

    code.extend([
        "",
        "    return 0;",
        "}"
    ])

    return "\n".join(code)


# Types et signatures connus pendant la génération du programme.
_FUNCTION_RETURN_TYPES = {}
_FUNCTION_PARAMETER_COUNTS = {}
_PROCEDURE_PARAMETER_COUNTS = {}
_PROCEDURE_NAMES = set()
_ROUTINE_PARAMETER_SPECS = {}


def validate_array_argument(routine_name, parameter_number, argument, expected, array_info):
    """Vérifie qu'un argument tableau correspond au type et aux bornes attendus."""
    if array_info is None:
        return
    actual_name = argument.strip()
    if not re.fullmatch(r"[A-Za-z_]\w*", actual_name):
        raise ValueError(
            f"Le paramètre {parameter_number} de {routine_name} attend un tableau "
            "transmis par son nom, sans indice."
        )
    actual = array_info.get(actual_name)
    if actual is None:
        raise ValueError(
            f"Le paramètre {parameter_number} de {routine_name} attend un tableau, "
            f"mais {actual_name} n'est pas un tableau déclaré."
        )
    _, expected_type, expected_dimensions = expected
    actual_dimensions = actual["dimensions"]
    if actual["type"] != expected_type:
        raise ValueError(
            f"Type incompatible pour le tableau {actual_name} transmis à {routine_name}."
        )
    if len(actual_dimensions) != len(expected_dimensions):
        raise ValueError(
            f"Nombre de dimensions incompatible pour le tableau {actual_name} "
            f"transmis à {routine_name}."
        )
    if actual_dimensions != expected_dimensions:
        raise ValueError(
            f"Bornes incompatibles pour le tableau {actual_name} transmis à {routine_name}."
        )


def validate_scalar_argument(routine_name, parameter_number, argument, array_info):
    """Empêche de transmettre un tableau non indexé à un paramètre scalaire."""
    if not array_info:
        return

    index = 0
    length = len(argument)

    while index < length:
        char = argument[index]

        if char in ('"', "'"):
            quote = char
            index += 1
            escaped = False
            while index < length:
                current = argument[index]
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == quote:
                    index += 1
                    break
                index += 1
            continue

        if char.isalpha() or char == "_":
            start = index
            index += 1
            while index < length and (argument[index].isalnum() or argument[index] == "_"):
                index += 1

            name = argument[start:index]
            cursor = index
            while cursor < length and argument[cursor].isspace():
                cursor += 1

            # Les appels de fonctions sont validés séparément, argument par argument.
            if cursor < length and argument[cursor] == "(":
                depth = 1
                cursor += 1
                quote = None
                escaped = False
                while cursor < length and depth:
                    current = argument[cursor]
                    if quote:
                        if escaped:
                            escaped = False
                        elif current == "\\":
                            escaped = True
                        elif current == quote:
                            quote = None
                    elif current in ('"', "'"):
                        quote = current
                    elif current == "(":
                        depth += 1
                    elif current == ")":
                        depth -= 1
                    cursor += 1
                index = cursor
                continue

            # Un tableau indexé représente une valeur scalaire.
            if name in array_info and not (cursor < length and argument[cursor] == "["):
                raise ValueError(
                    f"Le paramètre {parameter_number} de {routine_name} attend une valeur simple, "
                    f"mais {name} est un tableau. Transmets un élément avec un indice."
                )
            continue

        index += 1


def validate_function_calls(expression, allow_procedures=False, array_info=None):
    """Vérifie les appels, leurs parenthèses et le nombre d'arguments."""
    index = 0
    length = len(expression)

    while index < length:
        char = expression[index]

        # Ignore le contenu des chaînes et des caractères.
        if char in ('"', "'"):
            quote = char
            index += 1
            escaped = False
            while index < length:
                current = expression[index]
                if escaped:
                    escaped = False
                elif current == "\\":
                    escaped = True
                elif current == quote:
                    index += 1
                    break
                index += 1
            continue

        if char.isalpha() or char == "_":
            start = index
            index += 1
            while index < length and (expression[index].isalnum() or expression[index] == "_"):
                index += 1

            name = expression[start:index]

            # Les opérateurs logiques suivis d'une parenthèse, comme
            # NON (condition), ne sont pas des appels de fonction.
            if name.upper() in {"ET", "OU", "NON", "VRAI", "FAUX"}:
                continue

            opening = index
            while opening < length and expression[opening].isspace():
                opening += 1

            if opening >= length or expression[opening] != "(":
                continue

            # Cherche la parenthèse fermante correspondante.
            depth = 1
            cursor = opening + 1
            quote = None
            escaped = False
            while cursor < length and depth:
                current = expression[cursor]
                if quote:
                    if escaped:
                        escaped = False
                    elif current == "\\":
                        escaped = True
                    elif current == quote:
                        quote = None
                elif current in ('"', "'"):
                    quote = current
                elif current == "(":
                    depth += 1
                elif current == ")":
                    depth -= 1
                cursor += 1

            if depth != 0:
                raise ValueError(f"Parenthèses non fermées dans l'appel de {name}.")

            raw_arguments = expression[opening + 1:cursor - 1].strip()
            arguments = []
            if raw_arguments:
                arg_start = 0
                nested = 0
                bracket_depth = 0
                quote = None
                escaped = False
                for pos, current in enumerate(raw_arguments):
                    if quote:
                        if escaped:
                            escaped = False
                        elif current == "\\":
                            escaped = True
                        elif current == quote:
                            quote = None
                    elif current in ('"', "'"):
                        quote = current
                    elif current == "(":
                        nested += 1
                    elif current == ")":
                        nested -= 1
                    elif current == "[":
                        bracket_depth += 1
                    elif current == "]":
                        bracket_depth -= 1
                        if bracket_depth < 0:
                            raise ValueError("Crochets invalides dans les arguments d'une fonction.")
                    elif current == "," and nested == 0 and bracket_depth == 0:
                        arguments.append(raw_arguments[arg_start:pos].strip())
                        arg_start = pos + 1
                if bracket_depth != 0:
                    raise ValueError("Crochets non fermés dans les arguments d'une fonction.")
                arguments.append(raw_arguments[arg_start:].strip())

            builtin_arities = {
                "longueur": 1, "comparer": 2, "concatener": 2,
                "abs": 1, "racine": 1, "arrondir": 1, "entier": 1, "reel": 1, "réel": 1,
            }
            if name.lower() in builtin_arities:
                expected = builtin_arities[name.lower()]
                if len(arguments) != expected:
                    raise ValueError(
                        f"La fonction native {name} attend {expected} paramètre(s), "
                        f"mais {len(arguments)} argument(s) ont été fournis."
                    )
                for argument in arguments:
                    validate_function_calls(argument, array_info=array_info)
                index = cursor
                continue

            if name not in _FUNCTION_PARAMETER_COUNTS:
                if name in _PROCEDURE_NAMES and allow_procedures:
                    expected = _PROCEDURE_PARAMETER_COUNTS.get(name, 0)
                    actual = len(arguments)
                    if actual != expected:
                        raise ValueError(
                            f"La procédure {name} attend {expected} paramètre(s), "
                            f"mais {actual} argument(s) ont été fournis."
                        )
                    specs = _ROUTINE_PARAMETER_SPECS.get(name, [])
                    for position, argument in enumerate(arguments):
                        validate_function_calls(argument, array_info=array_info)
                        if position < len(specs) and specs[position][0] == "array":
                            validate_array_argument(name, position + 1, argument, specs[position], array_info)
                        else:
                            validate_scalar_argument(name, position + 1, argument, array_info)
                    index = cursor
                    continue
                if name in _PROCEDURE_NAMES:
                    raise ValueError(f"La procédure {name} ne peut pas être utilisée comme une fonction.")
                raise ValueError(f"Fonction inconnue : {name}.")

            expected = _FUNCTION_PARAMETER_COUNTS[name]
            actual = len(arguments)
            if actual != expected:
                raise ValueError(
                    f"La fonction {name} attend {expected} paramètre(s), "
                    f"mais {actual} argument(s) ont été fournis."
                )

            # Vérifie également les appels imbriqués dans les arguments.
            specs = _ROUTINE_PARAMETER_SPECS.get(name, [])
            for position, argument in enumerate(arguments):
                validate_function_calls(argument, array_info=array_info)
                if position < len(specs) and specs[position][0] == "array":
                    validate_array_argument(name, position + 1, argument, specs[position], array_info)
                else:
                    validate_scalar_argument(name, position + 1, argument, array_info)

            index = cursor
            continue

        index += 1


def generate_c(algorithm):
    """
    Traduit un algorithme pouvant contenir des fonctions déclarées avant
    l'algorithme principal.

    Syntaxe prise en charge :
        Fonction Nom(param1 : entier, param2 : réel) : entier
        Variables
            local : entier
        Début
            Retourner ...
        Fin Fonction

    Les fonctions réutilisent le même analyseur que le programme principal,
    donc elles acceptent aussi Si, Selon, Pour, Tant que et Répéter.
    """
    global _FUNCTION_RETURN_TYPES, _FUNCTION_PARAMETER_COUNTS
    global _PROCEDURE_PARAMETER_COUNTS, _PROCEDURE_NAMES
    global _ROUTINE_PARAMETER_SPECS

    lines = algorithm.splitlines()
    routine_blocks = []
    main_lines = []
    i = 0

    function_header = re.compile(
        r"Fonction\s+([A-Za-z_]\w*)\s*\((.*?)\)\s*:\s*"
        r"(entier|réel|reel|booléen|booleen|caractère|caractere|chaîne|chaine)",
        re.IGNORECASE
    )
    procedure_header = re.compile(
        r"Procédure\s+([A-Za-z_]\w*)\s*\((.*?)\)\s*",
        re.IGNORECASE
    )

    type_names = {
        "entier": ("int", "entier"),
        "réel": ("float", "réel"),
        "reel": ("float", "réel"),
        "booléen": ("int", "booléen"),
        "booleen": ("int", "booléen"),
        "caractère": ("char", "caractère"),
        "caractere": ("char", "caractère"),
        "chaîne": ("const char *", "chaîne"),
        "chaine": ("const char *", "chaîne"),
    }

    def split_routine_parameters(raw):
        """Sépare les paramètres sans couper les virgules des dimensions."""
        parts = []
        start = 0
        bracket_depth = 0
        for position, char in enumerate(raw):
            if char == "[":
                bracket_depth += 1
            elif char == "]":
                bracket_depth -= 1
                if bracket_depth < 0:
                    raise ValueError("Crochets invalides dans les paramètres.")
            elif char == "," and bracket_depth == 0:
                parts.append(raw[start:position].strip())
                start = position + 1
        if bracket_depth != 0:
            raise ValueError("Crochets non fermés dans les paramètres.")
        parts.append(raw[start:].strip())
        return parts

    def parse_array_parameter_type(parameter_type):
        match = re.fullmatch(
            r"tableau\s*\[(.*?)\]\s+d['’]?"
            r"(entiers?|réels?|reels?|booléens?|booleens?|caractères?|caracteres?)",
            parameter_type.strip(),
            re.IGNORECASE
        )
        if not match:
            return None
        bounds_text, element_type = match.groups()
        type_mapping = {
            "entier": "int", "entiers": "int",
            "réel": "float", "réels": "float",
            "reel": "float", "reels": "float",
            "booléen": "int", "booléens": "int",
            "booleen": "int", "booleens": "int",
            "caractère": "char", "caractères": "char",
            "caractere": "char", "caracteres": "char",
        }
        dimensions = []
        for part in bounds_text.split(","):
            bounds = re.fullmatch(r"\s*(-?\d+)\s*\.\.\s*(-?\d+)\s*", part)
            if not bounds:
                raise ValueError(f"Dimensions de tableau invalides : {parameter_type}")
            lower, upper = map(int, bounds.groups())
            if upper < lower:
                raise ValueError(f"Bornes de tableau invalides : {parameter_type}")
            dimensions.append((lower, upper))
        if not 1 <= len(dimensions) <= 3:
            raise ValueError("Un paramètre tableau doit avoir entre une et trois dimensions.")
        return type_mapping[element_type.lower()], dimensions

    while i < len(lines):
        stripped = lines[i].strip()
        match = function_header.fullmatch(stripped)
        procedure_match = procedure_header.fullmatch(stripped)

        if not match and not procedure_match:
            main_lines.append(lines[i])
            i += 1
            continue

        is_procedure = procedure_match is not None
        if is_procedure:
            name, raw_parameters = procedure_match.groups()
            raw_return_type = "void"
            end_pattern = r"Fin\s+Procédure"
        else:
            name, raw_parameters, raw_return_type = match.groups()
            end_pattern = r"Fin\s+Fonction"

        parameters = []

        if raw_parameters.strip():
            for item in split_routine_parameters(raw_parameters):
                parameter_match = re.fullmatch(
                    r"\s*([A-Za-z_]\w*)\s*:\s*(.+?)\s*",
                    item,
                    re.IGNORECASE
                )
                if not parameter_match:
                    raise ValueError(
                        f"Paramètre invalide dans la fonction {name} : {item.strip()}"
                    )
                parameter_name, parameter_type = parameter_match.groups()
                normalized_type = parameter_type.strip().lower()
                if normalized_type not in type_names and parse_array_parameter_type(normalized_type) is None:
                    raise ValueError(
                        f"Type de paramètre invalide dans la fonction {name} : {normalized_type}"
                    )
                parameters.append((parameter_name, normalized_type))

        body_lines = []
        i += 1
        found_end = False

        while i < len(lines):
            current = lines[i].strip()
            if re.fullmatch(end_pattern, current, re.IGNORECASE):
                found_end = True
                i += 1
                break
            body_lines.append(lines[i])
            i += 1

        if not found_end:
            ending = "Procédure" if is_procedure else "Fonction"
            raise ValueError(f"Fin {ending} manquant pour {name}.")

        routine_blocks.append({
            "name": name,
            "parameters": parameters,
            "return_type": raw_return_type.lower(),
            "body": body_lines,
            "is_procedure": is_procedure,
        })

    if not routine_blocks:
        _FUNCTION_RETURN_TYPES = {}
        _FUNCTION_PARAMETER_COUNTS = {}
        _PROCEDURE_PARAMETER_COUNTS = {}
        _PROCEDURE_NAMES = set()
        _ROUTINE_PARAMETER_SPECS = {}
        return _generate_c_without_functions(algorithm)

    routine_names = [routine["name"] for routine in routine_blocks]
    if len(routine_names) != len(set(routine_names)):
        raise ValueError("Deux fonctions ou procédures portent le même nom.")

    _PROCEDURE_NAMES = {
        routine["name"] for routine in routine_blocks if routine["is_procedure"]
    }
    _FUNCTION_RETURN_TYPES = {
        routine["name"]: ("void" if routine["is_procedure"] else type_names[routine["return_type"]][0])
        for routine in routine_blocks
    }
    _FUNCTION_PARAMETER_COUNTS = {
        routine["name"]: len(routine["parameters"])
        for routine in routine_blocks if not routine["is_procedure"]
    }
    _PROCEDURE_PARAMETER_COUNTS = {
        routine["name"]: len(routine["parameters"])
        for routine in routine_blocks if routine["is_procedure"]
    }

    _ROUTINE_PARAMETER_SPECS = {}
    for routine in routine_blocks:
        specifications = []
        for parameter_name, parameter_type in routine["parameters"]:
            array_parameter = parse_array_parameter_type(parameter_type)
            if array_parameter:
                element_type, dimensions = array_parameter
                specifications.append(("array", element_type, dimensions))
            else:
                specifications.append(("scalar", type_names[parameter_type][0], None))
        _ROUTINE_PARAMETER_SPECS[routine["name"]] = specifications

    generated_functions = []

    for function in routine_blocks:
        name = function["name"]
        parameters = function["parameters"]
        return_type = function["return_type"]
        c_return_type = "void" if function["is_procedure"] else type_names[return_type][0]

        parameter_names = [param[0] for param in parameters]
        if function["is_procedure"] and any(
            re.fullmatch(r"Retourner(?:\s+.+)?", line.strip(), re.IGNORECASE)
            for line in function["body"]
        ):
            raise ValueError(f"La procédure {name} ne peut pas utiliser Retourner.")
        if len(parameter_names) != len(set(parameter_names)):
            raise ValueError(
                f"Paramètres en double dans la fonction {name}."
            )

        # Convertit les paramètres en déclarations de variables temporaires
        # afin de réutiliser le parseur existant.
        variable_lines = [
            f"{parameter_name} : {parameter_type}"
            for parameter_name, parameter_type in parameters
        ]

        local_body = []
        in_declarations = False
        has_begin = False

        for line in function["body"]:
            stripped = line.strip()
            if stripped.lower().startswith("variables"):
                in_declarations = True
                continue
            if stripped.lower() == "début":
                in_declarations = False
                has_begin = True
                local_body.append("Début")
                continue
            if in_declarations:
                variable_lines.append(stripped)
            else:
                local_body.append(line)

        if not has_begin:
            raise ValueError(
                f"Début manquant dans la fonction {name}."
            )

        # Les paramètres chaîne sont transmis en lecture seule (const char *).
        string_parameter_names = {
            parameter_name
            for parameter_name, parameter_type in parameters
            if parameter_type in ("chaîne", "chaine")
        }
        for source_line in local_body:
            instruction = source_line.strip()
            if not instruction or instruction.startswith("//"):
                continue
            read_match = re.fullmatch(
                r"LIRE\s*\(\s*([A-Za-z_]\w*)\s*\)",
                instruction,
                re.IGNORECASE
            )
            if read_match and read_match.group(1) in string_parameter_names:
                raise ValueError(
                    f"Le paramètre chaîne {read_match.group(1)} de {name} "
                    "est en lecture seule et ne peut pas être utilisé avec Lire."
                )
            if "←" in instruction:
                left = instruction.split("←", 1)[0].strip()
                if left in string_parameter_names:
                    raise ValueError(
                        f"Le paramètre chaîne {left} de {name} est en lecture seule."
                    )

        # Une fonction ne doit pas retourner l'adresse d'une chaîne locale,
        # car cette mémoire n'existe plus après le retour de la fonction.
        if return_type in ("chaîne", "chaine") and not function["is_procedure"]:
            local_string_names = set()
            for declaration in variable_lines[len(parameters):]:
                if ":" not in declaration or declaration.startswith("//"):
                    continue
                declared_part, declared_type = declaration.split(":", 1)
                if declared_type.strip().lower() in ("chaîne", "chaine"):
                    local_string_names.update(
                        item.strip() for item in declared_part.split(",")
                    )
            for source_line in local_body:
                returned = re.fullmatch(
                    r"RETOURNER\s+([A-Za-z_]\w*)",
                    source_line.strip(),
                    re.IGNORECASE
                )
                if returned and returned.group(1) in local_string_names:
                    raise ValueError(
                        f"La fonction {name} ne peut pas retourner sa chaîne locale "
                        f"{returned.group(1)}."
                    )

        # Vérification des collisions entre paramètres et variables locales.
        declared_names = set(parameter_names)
        for declaration in variable_lines[len(parameters):]:
            if ":" in declaration and not declaration.startswith("//"):
                declared_part = declaration.split(":", 1)[0]
                for local_name in declared_part.split(","):
                    local_name = local_name.strip()
                    if local_name in declared_names:
                        raise ValueError(
                            f"Nom déjà utilisé dans la fonction {name} : {local_name}"
                        )
                    declared_names.add(local_name)

        synthetic_algorithm = (
            f"Algorithme __fonction_{name}\n"
            "Variables\n"
            + "\n".join(f"    {line}" for line in variable_lines)
            + "\n"
            + "\n".join(local_body)
            + "\nFin\n"
        )

        translated = _generate_c_without_functions(synthetic_algorithm)
        translated_lines = translated.splitlines()

        try:
            main_start = translated_lines.index("int main() {") + 1
            main_end = translated_lines.index("    return 0;", main_start)
        except ValueError:
            raise ValueError(
                f"Impossible de générer le corps de la fonction {name}."
            )

        body = translated_lines[main_start:main_end]

        # Les paramètres sont déjà présents dans la signature C.
        filtered_body = []
        for line in body:
            stripped = line.strip()
            is_parameter_declaration = False
            for param_name, param_type in parameters:
                array_parameter = parse_array_parameter_type(param_type)
                if array_parameter:
                    if re.fullmatch(
                        rf"(?:int|float|char)\s+{re.escape(param_name)}(?:\[\d+\])+;",
                        stripped
                    ):
                        is_parameter_declaration = True
                        break
                elif re.fullmatch(
                    rf"(?:int|float|char)\s+{re.escape(param_name)}\s*;",
                    stripped
                ):
                    is_parameter_declaration = True
                    break
                elif param_type in ("chaîne", "chaine") and re.fullmatch(
                    rf"char\s+{re.escape(param_name)}\[{STRING_SIZE}\];",
                    stripped
                ):
                    is_parameter_declaration = True
                    break
            if not is_parameter_declaration:
                filtered_body.append(line)

        def build_c_parameter(parameter_name, parameter_type):
            array_parameter = parse_array_parameter_type(parameter_type)
            if array_parameter:
                c_type, dimensions = array_parameter
                sizes = [upper - lower + 1 for lower, upper in dimensions]
                inner_dimensions = "".join(f"[{size}]" for size in sizes[1:])
                return f"{c_type} {parameter_name}{inner_dimensions or '[]'}"
            return f"{type_names[parameter_type][0]} {parameter_name}"

        signature_parameters = [
            build_c_parameter(parameter_name, parameter_type)
            for parameter_name, parameter_type in parameters
        ]

        signature = (
            f"{c_return_type} {name}("
            + (", ".join(signature_parameters) if signature_parameters else "void")
            + ")"
        )

        generated_functions.extend([
            signature + " {",
            *filtered_body,
            "}",
            ""
        ])

    # Traduit le programme principal sans les blocs de fonctions.
    main_algorithm = "\n".join(main_lines)
    main_code = _generate_c_without_functions(main_algorithm)
    main_lines_c = main_code.splitlines()

    # Le corps principal commence à int main(); on exclut les includes
    # et l'assistant éventuellement générés dans main_code.
    try:
        main_start = main_lines_c.index("int main() {")
    except ValueError:
        raise ValueError("Impossible de retrouver le programme principal généré.")

    main_body = main_lines_c[main_start:]
    all_generated = generated_functions + main_body
    needs_string_header = any(
        function in line
        for line in all_generated
        for function in ("strcspn(", "strchr(", "strcpy(", "strcmp(", "strlen(", "strcat(")
    )
    needs_concat_helper = any("concatener(" in line for line in all_generated)
    needs_numeric_helpers = any(
        function in line
        for line in all_generated
        for function in ("algo_arrondir(", "algo_entier(", "algo_reel(")
    )
    needs_math_header = any(
        function in line
        for line in all_generated
        for function in ("fabs(", "sqrt(", "algo_arrondir(")
    )

    final_code = ["#include <stdio.h>"]
    if needs_string_header:
        final_code.append("#include <string.h>")
    if needs_math_header:
        final_code.append("#include <math.h>")
    final_code.append("")

    if needs_concat_helper:
        final_code.extend([
            "static const char *concatener(const char *gauche, const char *droite) {",
            "    static char buffers[4][512];",
            "    static unsigned int prochain = 0;",
            "    char *resultat = buffers[prochain++ % 4];",
            '    snprintf(resultat, sizeof(buffers[0]), "%s%s", gauche, droite);',
            "    return resultat;",
            "}",
            "",
        ])

    if needs_numeric_helpers:
        final_code.extend([
            "static int algo_arrondir(double valeur) {",
            "    return (int)round(valeur);",
            "}",
            "static int algo_entier(double valeur) {",
            "    return (int)valeur;",
            "}",
            "static float algo_reel(double valeur) {",
            "    return (float)valeur;",
            "}",
            "",
        ])

    # Prototypes : permettent d'appeler une fonction définie plus bas.
    for function in routine_blocks:
        name = function["name"]
        c_return_type = "void" if function["is_procedure"] else type_names[function["return_type"]][0]
        params = [
            build_c_parameter(param_name, param_type)
            for param_name, param_type in function["parameters"]
        ]
        final_code.append(
            f"{c_return_type} {name}("
            + (", ".join(params) if params else "void")
            + ");"
        )

    if routine_blocks:
        final_code.append("")

    final_code.extend(generated_functions)

    final_code.extend(main_body)
    return "\n".join(final_code)