"""Дозаполняет банк задач до 10 уникальных заданий каждого формата по каждой теме."""
import json
import random
from fractions import Fraction

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from learning.models import Topic
from tests.models import Task
from tests.checker import AnswerChecker


FORMATS = ("choice", "input", "matching", "boolean", "ordering")
TOPICS = (
    "natural-numbers", "add-sub", "mul-div", "fractions",
    "decimals", "word-problems", "geometry", "area-volume",
)
MINIMUM = 10


def number(value, decimal=False):
    value = Fraction(value)
    if value.denominator == 1:
        return str(value.numerator)
    if decimal:
        # В десятичной теме все значения кратны 1/100.
        cents = value * 100
        assert cents.denominator == 1
        n = cents.numerator
        sign = "-" if n < 0 else ""
        n = abs(n)
        return sign + f"{n // 100},{n % 100:02d}".rstrip("0")
    return f"{value.numerator}/{value.denominator}"


def exercise(slug, variant, rng):
    """Возвращает (условие, точный числовой ответ, пояснение)."""
    a, b = rng.randint(12, 90), rng.randint(3, 9)
    if slug == "natural-numbers":
        n = rng.randint(101, 9999)
        if variant == 0:
            return f"Округлите {n} до десятков", (n + 5) // 10 * 10, "По цифре единиц округляем до ближайшего десятка."
        if variant == 1:
            return f"Округлите {n} до сотен", (n + 50) // 100 * 100, "По цифре десятков округляем до ближайшей сотни."
        return f"Сколько полных десятков в числе {n}?", n // 10, "Делим на 10 и берём целую часть."
    if slug == "add-sub":
        c = rng.randint(10, 70)
        if variant == 0:
            return f"{a} + {c}", a + c, "Складываем слагаемые."
        if variant == 1:
            return f"{a + c} − {c}", a, "Из уменьшаемого вычитаем вычитаемое."
        return f"{a + c} − ({b} + {c})", a - b, f"Сначала скобки: {b} + {c} = {b+c}, затем вычитание."
    if slug == "mul-div":
        if variant == 0:
            return f"{a} × {b}", a * b, "Умножаем первый множитель на второй."
        if variant == 1:
            return f"{a * b} : {b}", a, "Деление — действие, обратное умножению."
        c = rng.randint(3, 9)
        return f"{a} + {b} × {c}", a + b * c, f"Сначала умножение: {b} × {c} = {b*c}, потом сложение."
    if slug == "fractions":
        d = rng.randint(5, 15)
        x, y = sorted(rng.sample(range(1, d), 2))
        if variant == 0:
            return f"{x}/{d} + {y}/{d}", Fraction(x + y, d), f"Складываем числители: {x} + {y} = {x+y}; знаменатель {d}."
        if variant == 1:
            return f"{y}/{d} − {x}/{d}", Fraction(y - x, d), f"Вычитаем числители: {y} − {x} = {y-x}; знаменатель {d}."
        return f"{x}/{d} + {y}/{2*d}", Fraction(2*x + y, 2*d), f"Приводим к общему знаменателю {2*d}: {2*x}/{2*d} + {y}/{2*d}."
    if slug == "decimals":
        x, y = sorted(rng.sample(range(11, 999), 2))
        p, q = number(Fraction(y, 100), True), number(Fraction(x, 100), True)
        if variant == 0:
            return f"{p} + {q}", Fraction(x+y, 100), "Складываем десятичные дроби, запятая под запятой."
        if variant == 1:
            return f"{p} − {q}", Fraction(y-x, 100), "Вычитаем десятичные дроби, запятая под запятой."
        return f"{p} × 10", Fraction(y, 10), "При умножении на 10 переносим запятую на один знак вправо."
    if slug == "word-problems":
        if variant == 0:
            return f"Было {a} книг, добавили {b}. Сколько стало?", a+b, f"Складываем: {a} + {b}."
        if variant == 1:
            return f"Было {a} яблок, съели {b}. Сколько осталось?", a-b, f"Вычитаем: {a} − {b}."
        return f"В {b} коробках по {a} карандашей. Сколько всего?", a*b, f"Умножаем: {b} × {a}."
    if slug == "geometry":
        if variant == 0:
            return f"Периметр квадрата со стороной {a} см (в см)", 4*a, f"Периметр квадрата P = 4 × {a}."
        if variant == 1:
            return f"Периметр прямоугольника со сторонами {a} и {b} см (в см)", 2*(a+b), f"P = 2 × ({a} + {b})."
        c, d = rng.randint(25, 75), rng.randint(25, 75)
        return f"Третий угол треугольника, если два угла {c}° и {d}° (в градусах)", 180-c-d, f"Сумма углов 180°; вычитаем {c}° и {d}°."
    if slug == "area-volume":
        a, b = rng.randint(3, 25), rng.randint(2, 15)
        if variant == 0:
            return f"Площадь квадрата со стороной {a} см (в см²)", a*a, f"S = {a} × {a}."
        if variant == 1:
            return f"Площадь прямоугольника со сторонами {a} и {b} см (в см²)", a*b, f"S = {a} × {b}."
        c = rng.randint(2, 9)
        return f"Объём параллелепипеда с рёбрами {a}, {b}, {c} см (в см³)", a*b*c, f"V = {a} × {b} × {c}."
    raise ValueError(f"Неизвестная тема: {slug}")


def candidate(slug, kind, rng, index):
    variant = index % 3
    # Для всех элементов одного задания используем одну формулу и единицы.
    decimal = slug == "decimals"
    fmt = lambda x: number(x, decimal)
    prompt, answer, explanation = exercise(slug, variant, rng)
    correct = fmt(answer)
    detail = explanation + f" Ответ: {correct}."
    payload = None

    if kind == "input":
        condition = f"Найдите значение. {prompt}"
    elif kind == "choice":
        condition = f"Выберите правильный числовой ответ. {prompt}"
        step = Fraction(1, 100) if decimal else Fraction(1, 12) if slug == "fractions" else 1
        values = [Fraction(answer) + k * step for k in (-3, -2, -1, 1, 2, 3)
                  if Fraction(answer) + k * step >= 0]
        opts = [correct] + [fmt(v) for v in rng.sample(values, 3)]
        rng.shuffle(opts)
        payload = {"options": opts}
    elif kind == "boolean":
        step = Fraction(1, 100) if decimal else Fraction(1, 12) if slug == "fractions" else 1
        truth = bool(index % 2)
        claim = correct if truth else fmt(Fraction(answer) + step)
        condition = f"Верно ли, что числовой ответ на задание «{prompt}» равен {claim}?"
        correct = "true" if truth else "false"
    elif kind in ("matching", "ordering"):
        items = [(prompt, Fraction(answer), explanation)]
        for _ in range(200):
            p, v, e = exercise(slug, variant, rng)
            if p not in {x[0] for x in items} and Fraction(v) not in {x[1] for x in items}:
                items.append((p, Fraction(v), e))
            if len(items) == 4:
                break
        if len(items) != 4:
            raise ValueError("Не удалось подобрать четыре различных значения.")
        detail = "\n".join(f"{p}: {e} Ответ: {fmt(v)}." for p, v, e in items)
        if kind == "matching":
            condition = "Сопоставьте каждое задание с его числовым ответом."
            left = [p for p, _, _ in items]
            right = [fmt(v) for _, v, _ in items]
            correct = json.dumps(dict(zip(left, right)), ensure_ascii=False)
            rng.shuffle(right)
            payload = {"left": left, "right": right}
        else:
            condition = "Расположите задания по возрастанию их числовых ответов."
            ordered = [p for p, _, _ in sorted(items, key=lambda x: x[1])]
            shuffled = ordered.copy()
            while shuffled == ordered:
                rng.shuffle(shuffled)
            correct = json.dumps(ordered, ensure_ascii=False)
            payload = {"items": shuffled}
            detail += "\nПорядок числовых ответов: " + " < ".join(fmt(v) for _, v, _ in sorted(items, key=lambda x: x[1])) + "."
    else:
        raise ValueError(kind)

    return dict(task_type=kind, condition=condition, content_payload=payload,
                correct_answer=correct, explanation=detail,
                difficulty_level=1 if variant == 0 else 2 if variant == 1 else 3,
                is_ai_generated=False)


def signature(condition, payload):
    """Одинаковый вопрос с переставленными вариантами считается повтором."""
    payload = payload or {}
    relevant = {k: sorted(str(v) for v in payload[k])
                for k in ("options", "items", "left", "right")
                if isinstance(payload.get(k), list)}
    return condition.strip(), json.dumps(relevant, sort_keys=True, ensure_ascii=False)


class Command(BaseCommand):
    help = "Добавить недостающие задания: минимум 10 на каждую тему и формат."

    def add_arguments(self, parser):
        parser.add_argument("--dry-run", action="store_true", help="Показать изменения, не записывая в БД.")

    @transaction.atomic
    def handle(self, *args, **options):
        topics = list(Topic.objects.all().order_by("id"))
        if not topics:
            raise CommandError("Сначала загрузите темы: python manage.py loaddata initial_data")
        unknown = [t.slug for t in topics if t.slug not in TOPICS]
        if unknown:
            raise CommandError("Неизвестные темы: " + ", ".join(unknown))
        total_new = 0
        for topic in topics:
            for kind in FORMATS:
                existing = Task.objects.filter(topic=topic, task_type=kind)
                seen = {signature(c, p) for c, p in existing.values_list("condition", "content_payload")}
                before = len(seen)
                rng = random.Random(f"matemagia-a14-v1:{topic.slug}:{kind}")
                new = []
                index = 0
                while len(seen) < MINIMUM:
                    index += 1
                    if index > 10000:
                        raise CommandError(f"Не удалось дополнить банк: {topic.slug}/{kind}")
                    fields = candidate(topic.slug, kind, rng, index)
                    key = signature(fields["condition"], fields["content_payload"])
                    if key in seen:
                        continue
                    task = Task(topic=topic, **fields)
                    if not AnswerChecker.check(task, task.correct_answer):
                        raise CommandError(f"Некорректный эталон: {task.condition}")
                    seen.add(key)
                    new.append(task)
                if new and not options["dry_run"]:
                    Task.objects.bulk_create(new)
                total_new += len(new)
                self.stdout.write(f"{topic.title} | {kind}: {before} -> {len(seen)} (+{len(new)})")
        if options["dry_run"]:
            self.stdout.write(self.style.SUCCESS(f"Предпросмотр: будет добавлено {total_new} задач. БД не изменена."))
        else:
            self.stdout.write(self.style.SUCCESS(f"Готово: добавлено {total_new} задач. Теперь на каждую тему и формат минимум 10."))
