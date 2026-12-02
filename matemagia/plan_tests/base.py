"""Общие фабрики данных для тестов из плана тестирования."""

from django.contrib.auth import get_user_model

from learning.models import Lesson, Topic
from progress.models import SolutionAttempt, UserProgress
from tests.models import Task

User = get_user_model()
PASSWORD = "Magic123!"

CHOICE_PAYLOAD = {"options": ["1/4", "3/4", "1", "2/4"]}


def make_user(username="alisa5", password=PASSWORD, **extra):
    extra.setdefault("first_name", "Алиса")
    return User.objects.create_user(username=username, password=password, **extra)


def make_topic(number=1, title=None):
    return Topic.objects.create(
        title=title or f"Тема {number}", slug=f"plan-topic-{number}",
        description="Описание темы", order=number,
    )


def make_lesson(topic, order):
    return Lesson.objects.create(
        topic=topic, title=f"Урок {order}", content=f"<p>Текст урока {order}</p>", order=order,
    )


def make_task(topic, kind="choice", difficulty=1, condition=None, payload=None,
              answer="3/4", explanation="Разбор: числитель 3, знаменатель 4.", ai=False, pk=None):
    defaults = {
        "choice": CHOICE_PAYLOAD,
        "input": {},
        "boolean": {},
        "ordering": {"items": ["1", "2", "3"]},
        "matching": {"left": ["1", "2"], "right": ["A", "B"]},
    }
    kwargs = dict(
        topic=topic, task_type=kind, difficulty_level=difficulty,
        condition=condition or f"Условие задания ({kind}, уровень {difficulty}).",
        content_payload=defaults[kind] if payload is None else payload,
        correct_answer=answer, explanation=explanation, is_ai_generated=ai,
    )
    if pk is not None:
        kwargs["pk"] = pk
    return Task.objects.create(**kwargs)


def make_progress(user, topic, solved, correct):
    error_rate = round((solved - correct) * 100 / solved, 1) if solved else 0
    return UserProgress.objects.create(
        user=user, topic=topic, tasks_solved=solved, tasks_correct=correct, error_rate=error_rate,
    )


def make_attempt(user, task, is_correct=True, answer="3/4", xp=0):
    return SolutionAttempt.objects.create(
        user=user, task=task, user_answer=answer, is_correct=is_correct, xp_earned=xp,
    )
