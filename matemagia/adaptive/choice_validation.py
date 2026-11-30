"""Проверка того, что в задании с выбором ровно один правильный вариант.

GigaChat часто составляет вопросы, где подходят сразу несколько вариантов
(«Какая дробь равна 1/2?» с вариантами 1/2, 2/4, 3/6, 4/8). Здесь собраны
независимые от модели проверки. Они срабатывают только там, где ответ можно
вычислить самостоятельно; всё остальное закрывается промптом.

Модуль не зависит от Django, поэтому его можно тестировать отдельно.
"""

import ast
import re
from fractions import Fraction

_MAX_EXPRESSION_LENGTH = 100

# Формулировки, при которых правильных ответов по определению может быть несколько.
_MULTI_ANSWER_PATTERNS = (
    r"выберите\s+все",
    r"укажите\s+все",
    r"отметьте\s+все",
    r"найдите\s+все",
    r"все\s+(?:верные|правильные|подходящие)",
    r"\bкакие\s+из\b",
    r"\bкакие\s+(?:числа|дроби|утверждения|выражения|ответы)\b",
    r"\bнесколько\s+(?:верных|правильных|вариантов|ответов)",
)

# Варианты-«ловушки», которые ломают принцип «ровно один правильный».
_BAD_OPTION_PATTERNS = (
    r"все\s+(?:перечисленные|вышеперечисленные|варианты|ответы|верны|правильные)",
    r"верны\s+все",
    r"все\s+(?:выше|ответы\s+верны)",
    r"ни\s+один",
    r"ни\s+одно",
    r"ни\s+одна",
    r"\bоба\s+(?:варианта|ответа|верны)",
    r"\bобе\s+(?:верны|правильные)",
    r"нет\s+правильного",
    r"нет\s+верного",
)

_SELECTION_START = re.compile(
    r"^\s*(?:какое|какая|какой|какие|выберите|укажите|найдите|определите|отметьте)\b",
    re.IGNORECASE,
)

_NUMBER_PATTERN = r"[+-]?(?:\d+(?:[.,]\d+)?|\d+\s*/\s*\d+)"

_EXPRESSION_PATTERN = re.compile(
    r"(?:сколько\s+будет|вычисли(?:те)?|найди(?:те)?\s+значение\s+выражения|"
    r"чему\s+равно(?:\s+значение\s+выражения)?|значение\s+выражения|"
    r"результат(?:\s+выражения)?)\s*:?\s*"
    r"(?P<expr>[\d\s+\-−*×÷:/().,]+?)\s*[?.!]?\s*$",
    re.IGNORECASE,
)

_EQUALS_TARGET_PATTERN = re.compile(
    rf"равн\w*\s+(?:числу\s+|значению\s+)?(?P<target>{_NUMBER_PATTERN})\s*[?.!]?\s*$",
    re.IGNORECASE,
)

_EXTREMUM_SCOPE = re.compile(
    r"\bиз\s+(?:следующих|данных|этих|предложенных|указанных|чисел|дробей|значений)",
    re.IGNORECASE,
)
_EXTREMUM_EXCLUDE = re.compile(r"общ\w+|делител|кратн|\bнод\b|\bнок\b", re.IGNORECASE)


def parse_number(value):
    """Число, десятичная дробь или обыкновенная дробь → Fraction, иначе None."""
    if not isinstance(value, str):
        return None
    text = value.strip().replace("−", "-").replace(",", ".")
    if not re.fullmatch(_NUMBER_PATTERN, text):
        return None
    try:
        return Fraction(re.sub(r"\s+", "", text))
    except (ValueError, ZeroDivisionError):
        return None


def evaluate_expression(text):
    """Безопасно считает выражение из чисел и + − × ÷ скобок. Иначе ValueError."""
    if len(text) > _MAX_EXPRESSION_LENGTH:
        raise ValueError("Слишком длинное выражение")
    normalized = (
        text.replace("×", "*").replace("÷", "/").replace(":", "/")
        .replace("−", "-").replace(",", ".")
    )
    try:
        tree = ast.parse(normalized.strip(), mode="eval")
    except SyntaxError as exc:
        raise ValueError("Не удалось разобрать выражение") from exc

    def walk(node):
        if isinstance(node, ast.Expression):
            return walk(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)) \
                and not isinstance(node.value, bool):
            return Fraction(str(node.value))
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.UAdd, ast.USub)):
            value = walk(node.operand)
            return -value if isinstance(node.op, ast.USub) else value
        if isinstance(node, ast.BinOp):
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Add):
                return left + right
            if isinstance(node.op, ast.Sub):
                return left - right
            if isinstance(node.op, ast.Mult):
                return left * right
            if isinstance(node.op, ast.Div):
                if right == 0:
                    raise ValueError("Деление на ноль")
                return left / right
        raise ValueError("Недопустимое выражение")

    return walk(tree)


def _is_prime(n):
    if n < 2:
        return False
    divisor = 2
    while divisor * divisor <= n:
        if n % divisor == 0:
            return False
        divisor += 1
    return True


def _integer_property(condition):
    """Предикат для вопроса о свойстве целого числа или None, если вопрос другой."""
    text = condition.lower().replace("ё", "е")
    if "сколько" in text or " или " in text or not _SELECTION_START.match(text):
        return None

    kinds = {}
    if re.search(r"\bнечетн", text):
        kinds["odd"] = lambda n: n % 2 != 0
    if re.search(r"\bчетн", text):
        kinds["even"] = lambda n: n % 2 == 0
    if re.search(r"\bсоставн", text):
        kinds["composite"] = lambda n: n > 3 and not _is_prime(n)
    if re.search(r"\bпрост(?:ое|ым|ая|ой|ые)\b", text):
        kinds["prime"] = _is_prime
    divisors = [
        int(d) for d in re.findall(r"(?:кратн\w*|делит\w*\s+на)\s+(?:числу\s+)?(\d+)", text)
        if int(d) > 0
    ]
    if divisors:
        kinds["divisible"] = lambda n: all(n % d == 0 for d in divisors)

    # Одно свойство — проверяем; несколько разных — автоматически не разобрать.
    if len(kinds) != 1:
        return None
    (check,) = kinds.values()
    negated = bool(re.search(r"\bне\b|\bкроме\b", text))
    return (lambda n: not check(n)) if negated else check


def _require_exactly_one(matching, answer_value, description):
    if len(matching) != 1:
        raise ValueError(
            f"Неоднозначное задание: {description} подходят варианты {matching}"
            if matching else
            f"Ни один вариант не подходит: {description}"
        )
    if matching[0] != answer_value:
        raise ValueError(f"correct_answer не совпадает с вычисленным ответом ({description})")


def ensure_single_correct_option(condition, options, answer):
    """Бросает ValueError, если в задании не ровно один правильный вариант.

    Проверки, не требующие вычислений:
      * формулировки вида «выберите все», «какие из»;
      * варианты «все верны», «ни один», «оба»;
    Проверки с самостоятельным вычислением (если все варианты — числа):
      * нет двух численно равных вариантов (1/2 и 2/4);
      * «Вычисли/Сколько будет …» — подходит ровно один вариант;
      * «…равно числу X» — подходит ровно один вариант;
      * вопросы о чётности, простоте, кратности — ровно одно число с этим свойством;
      * «наибольшее/наименьшее из чисел» — ответ совпадает с max/min.
    """
    lowered = condition.lower().replace("ё", "е")

    for pattern in _MULTI_ANSWER_PATTERNS:
        if re.search(pattern, lowered):
            raise ValueError("Вопрос допускает несколько правильных ответов")

    for option in options:
        option_text = option.lower().replace("ё", "е")
        for pattern in _BAD_OPTION_PATTERNS:
            if re.search(pattern, option_text):
                raise ValueError(f"Недопустимый вариант ответа: {option!r}")

    values = [parse_number(option) for option in options]
    if any(value is None for value in values):
        return  # нечисловые варианты автоматически не проверить
    answer_value = parse_number(answer)
    if answer_value is None:
        return

    if len(set(values)) != len(values):
        raise ValueError("Два варианта ответа численно равны")

    expression = _EXPRESSION_PATTERN.search(condition)
    if expression:
        try:
            expected = evaluate_expression(expression.group("expr"))
        except ValueError:
            expected = None
        if expected is not None:
            _require_exactly_one([v for v in values if v == expected], answer_value, "значение выражения")
            return

    target_match = _EQUALS_TARGET_PATTERN.search(condition)
    if target_match:
        target = parse_number(target_match.group("target"))
        if target is not None:
            _require_exactly_one([v for v in values if v == target], answer_value, f"равно {target}")
            return

    if all(value.denominator == 1 for value in values):
        predicate = _integer_property(condition)
        if predicate is not None:
            _require_exactly_one(
                [v for v in values if predicate(int(v))], answer_value, "свойство числа"
            )
            return

    if _EXTREMUM_SCOPE.search(lowered) and not _EXTREMUM_EXCLUDE.search(lowered) \
            and not re.search(r"\bне\b|\bкроме\b", lowered):
        if re.search(r"наибольш|самое\s+больш|максимальн", lowered):
            _require_exactly_one([max(values)], answer_value, "наибольшее из чисел")
        elif re.search(r"наименьш|самое\s+меньш|самое\s+мал|минимальн", lowered):
            _require_exactly_one([min(values)], answer_value, "наименьшее из чисел")