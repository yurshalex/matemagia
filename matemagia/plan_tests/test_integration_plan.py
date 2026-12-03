"""Интеграционные тесты из плана тестирования.

Запуск: python manage.py test plan_tests.test_integration_plan
"""

from unittest.mock import patch

from django.test import TestCase, override_settings

from adaptive.gigachat import GigaChatClient
from core.results import ResultCode, ServiceResult
from game.models import Achievement, UserAchievement
from progress.models import SolutionAttempt, UserProgress
from progress.services import ProgressService
from tests.models import Task

from .base import (
    PASSWORD, User, make_attempt, make_lesson, make_progress, make_task, make_topic, make_user,
)

AJAX = {"HTTP_X_REQUESTED_WITH": "XMLHttpRequest"}


@override_settings(GIGACHAT_AUTH_KEY="")
class PlanIntegrationBase(TestCase):
    fixtures = ["achievements.json"]

    def login(self, username="alisa5", **extra):
        user = make_user(username, **extra)
        self.client.force_login(user)
        return user

    def check(self, task, answer):
        task_id = getattr(task, "pk", task)
        return self.client.post(f"/tasks/{task_id}/check/", {"answer": answer}, **AJAX)

    def issue(self, topic, kind):
        """GET /tasks/?topic=..&type=.. и определение выданного задания.

        По плану ответ — HTTP 302 с Location: /tasks/<id>/. Если редиректа нет,
        id берётся из /tasks/next/, чтобы остальные проверки теста выполнились.
        """
        response = self.client.get(f"/tasks/?topic={topic.pk}&type={kind}")
        if response.status_code == 302:
            task_id = int(response["Location"].strip("/").split("/")[-1])
        else:
            task_id = self.client.get("/tasks/next/").json().get("id")
        return response, task_id


# ---------------- 1. Регистрация и вход ----------------

class AuthIntegrationTests(PlanIntegrationBase):
    def test_I1_1_1_register_success(self):
        response = self.client.post("/register/", {
            "username": "alisa5", "password": PASSWORD, "first_name": "Алиса", "grade": "5 класс"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/profile/")
        user = User.objects.get(username="alisa5")
        self.assertEqual((user.current_xp, user.current_rank, user.is_staff), (0, "Янтарный маг", False))
        self.assertNotEqual(user.password, PASSWORD)
        self.assertEqual(int(self.client.session["_auth_user_id"]), user.pk)
        self.assertEqual(self.client.get("/profile/").status_code, 200)

    def test_I1_1_2_register_taken_login(self):
        make_user("alisa5")
        before = User.objects.count()
        response = self.client.post("/register/", {
            "username": "alisa5", "password": PASSWORD, "first_name": "Алиса", "grade": "5 класс"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Пользователь с такими данными уже зарегистрирован")
        self.assertEqual(User.objects.count(), before)
        self.assertNotIn("_auth_user_id", self.client.session)

    def test_I1_2_1_login_success(self):
        make_user("alisa5")
        response = self.client.post("/login/", {"username": "alisa5", "password": PASSWORD})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/")
        self.assertIn("sessionid", self.client.cookies)
        self.assertEqual(self.client.get("/profile/").status_code, 200)

    def test_I1_2_2_login_wrong_password(self):
        make_user("alisa5")
        response = self.client.post("/login/", {"username": "alisa5", "password": "WrongPass456!"})
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Неверные данные")
        self.assertNotIn("sessionid", self.client.cookies)


# ---------------- 2. Профиль, темы, теория ----------------

class LearningIntegrationTests(PlanIntegrationBase):
    def test_I1_3_1_profile(self):
        user = self.login()
        topic1, topic2 = make_topic(1), make_topic(2)
        make_progress(user, topic1, 6, 4)
        make_progress(user, topic2, 4, 3)
        UserAchievement.objects.create(user=user, achievement=Achievement.objects.get(code="first_task"))
        response = self.client.get("/profile/")
        self.assertEqual(response.status_code, 200)
        stats = response.context["stats"]
        self.assertEqual((stats["total"], stats["correct"], stats["percent_correct"]), (10, 7, 70))
        self.assertEqual(response.context["rank_info"]["rank"], user.current_rank)
        self.assertEqual(response.context["achievements"]["unlocked_count"], 1)

    def test_I1_4_1_topic_catalog(self):
        user = self.login()
        topics = [make_topic(n) for n in (1, 2, 3)]
        make_progress(user, topics[1], 2, 1)
        response = self.client.get("/topics/")
        self.assertEqual(response.status_code, 200)
        ours = [row for row in response.context["topics"] if row["topic"].pk in {t.pk for t in topics}]
        self.assertEqual([row["topic"].pk for row in ours], [t.pk for t in topics])
        self.assertEqual([row["status"] for row in ours], ["Новая", "В процессе", "Новая"])

    def test_I1_4_2_lesson_page(self):
        self.login()
        topic = make_topic(1)
        lessons = [make_lesson(topic, n) for n in range(1, 6)]
        response = self.client.get(f"/theory/{lessons[1].pk}/")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context["number"], 2)
        self.assertEqual(response.context["total"], 5)
        self.assertEqual(response.context["prev_id"], lessons[0].pk)
        self.assertEqual(response.context["next_id"], lessons[2].pk)
        self.assertContains(response, "Урок 2 из 5")
        self.assertContains(response, "Текст урока 2")

    def _repeat_practice_setup(self):
        user = self.login()
        topic = make_topic(1)
        old_tasks = [make_task(topic, "boolean", answer="true") for _ in range(3)]
        old_attempts = [make_attempt(user, old_tasks[0], True), make_attempt(user, old_tasks[1], True),
                        make_attempt(user, old_tasks[2], False)]
        make_progress(user, topic, 3, 2)
        fresh = make_task(topic, "input", answer="5")
        return user, topic, fresh, [a.pk for a in old_attempts]

    def test_I1_4_3_repeat_practice_keeps_history(self):
        user, topic, fresh, old_ids = self._repeat_practice_setup()
        response, task_id = self.issue(topic, "input")
        with self.subTest("выдача задания: HTTP 302"):
            self.assertEqual(response.status_code, 302)
        check = self.check(task_id, "5")
        with self.subTest("проверка ответа: HTTP 200"):
            self.assertEqual(check.status_code, 200)
        with self.subTest("в progress_solutionattempt 4 записи, прежние 3 не изменены"):
            self.assertEqual(SolutionAttempt.objects.filter(user=user).count(), 4)
            self.assertEqual(
                sorted(SolutionAttempt.objects.filter(pk__in=old_ids).values_list("pk", flat=True)),
                sorted(old_ids))
        with self.subTest("UserProgress: tasks_solved=4, tasks_correct=3"):
            progress = UserProgress.objects.get(user=user, topic=topic)
            self.assertEqual((progress.tasks_solved, progress.tasks_correct), (4, 3))


# ---------------- 3. Выдача и проверка заданий ----------------

GENERATED_TASK = {
    "task_type": "choice", "difficulty_level": 1,
    "condition": "Выберите наименьшее число из списка.",
    "content_payload": {"options": ["3", "4", "5"]},
    "correct_answer": "3", "explanation": "Наименьшее число — 3.",
}


class TaskIssueIntegrationTests(PlanIntegrationBase):
    @override_settings(GIGACHAT_AUTH_KEY="test-key")
    def test_I1_5_1_generated_task_is_issued(self):
        self.login()
        topic = make_topic(1)
        with patch.object(GigaChatClient, "request_generation",
                          return_value=ServiceResult.success(dict(GENERATED_TASK))):
            response, task_id = self.issue(topic, "choice")
        with self.subTest("HTTP 302, Location: /tasks/<id>/"):
            self.assertEqual(response.status_code, 302)
            self.assertEqual(response["Location"], f"/tasks/{task_id}/")
        with self.subTest("в tasks_task новая запись с is_ai_generated=TRUE"):
            self.assertTrue(Task.objects.get(pk=task_id).is_ai_generated)
            self.assertEqual(Task.objects.filter(is_ai_generated=True).count(), 1)

    @override_settings(GIGACHAT_AUTH_KEY="test-key")
    def test_I1_5_2_fallback_when_gigachat_unavailable(self):
        self.login()
        topic = make_topic(1)
        prepared = make_task(topic, "choice", ai=False)
        before = Task.objects.count()
        with patch.object(GigaChatClient, "request_generation",
                          return_value=ServiceResult.fail(ResultCode.AI_UNAVAILABLE, {"gigachat": "недоступен"})):
            response, task_id = self.issue(topic, "choice")
        with self.subTest("HTTP 302, код 5001 пользователю не показывается"):
            self.assertEqual(response.status_code, 302)
            self.assertNotIn("5001", response.content.decode())
        with self.subTest("новые записи не созданы, выдано подготовленное задание"):
            self.assertEqual(Task.objects.count(), before)
            self.assertEqual(task_id, prepared.pk)
            self.assertFalse(Task.objects.get(pk=task_id).is_ai_generated)

    def test_I1_5_3_answer_is_not_sent_to_client(self):
        self.login()
        task = make_task(make_topic(1), answer="3/4", explanation="Секретное объяснение")
        response = self.client.get(f"/tasks/{task.pk}/")
        self.assertEqual(response.status_code, 200)
        context_task = response.context["task"]
        self.assertNotIn("correct_answer", context_task)
        self.assertNotIn("explanation", context_task)
        self.assertNotContains(response, "Секретное объяснение")

    def test_I1_6_1_correct_answer(self):
        user = self.login()
        topic = make_topic(1)
        task = make_task(topic, answer="3/4")
        response = self.check(task, "3/4")
        with self.subTest("HTTP 200, JSON: is_correct, xp_earned=10, rank_changed=false"):
            self.assertEqual(response.status_code, 200)
            data = response.json()
            self.assertTrue(data["is_correct"])
            self.assertEqual(data["xp_earned"], 10)
            self.assertFalse(data["rank_changed"])
        with self.subTest("создана попытка, обновлён UserProgress"):
            self.assertEqual(SolutionAttempt.objects.filter(user=user, task=task, is_correct=True).count(), 1)
            progress = UserProgress.objects.get(user=user, topic=topic)
            self.assertEqual((progress.tasks_solved, progress.tasks_correct), (1, 1))
        with self.subTest("users_user.current_xp = 10"):
            user.refresh_from_db()
            self.assertEqual(user.current_xp, 10)
        with self.subTest("выдано достижение first_task"):
            self.assertTrue(UserAchievement.objects.filter(user=user, achievement__code="first_task").exists())

    def test_I1_6_2_wrong_answer(self):
        user = self.login()
        topic = make_topic(1)
        task = make_task(topic, answer="3/4", explanation="Разбор решения.")
        response = self.check(task, "1/4")
        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertFalse(data["is_correct"])
        self.assertEqual(data["xp_earned"], 0)
        self.assertTrue(data["explanation"])
        self.assertTrue(SolutionAttempt.objects.filter(user=user, task=task, is_correct=False).exists())
        self.assertEqual(UserProgress.objects.get(user=user, topic=topic).error_rate, 100)
        user.refresh_from_db()
        self.assertEqual(user.current_xp, 0)
        self.assertIn(task.pk, [t.pk for t in ProgressService().get_error_tasks(user).data])

    def test_I1_6_3_rank_up(self):
        """Данные плана («Ранг 1», порог 100 XP) заданы через RANK_THRESHOLDS.
        Достижение first_task выдано заранее, чтобы его бонус не менял сумму опыта.
        Ошибка №14: с настройками проекта по умолчанию данные плана неприменимы."""
        user = self.login(current_xp=95, current_rank="Ранг 1")
        UserAchievement.objects.create(user=user, achievement=Achievement.objects.get(code="first_task"))
        task = make_task(make_topic(1), difficulty=1, answer="3/4")
        thresholds = [(0, "Ранг 1"), (100, "Ранг 2"), (300, "Ранг 3")]
        with override_settings(RANK_THRESHOLDS=thresholds):
            response = self.check(task, "3/4")
        data = response.json()
        self.assertEqual(response.status_code, 200)
        self.assertEqual((data["xp_earned"], data["rank"], data["rank_changed"]), (10, "Ранг 2", True))
        user.refresh_from_db()
        self.assertEqual((user.current_xp, user.current_rank), (105, "Ранг 2"))


# ---------------- 4. Игровой режим ----------------

class ChallengeIntegrationTests(PlanIntegrationBase):
    def test_I1_7_1_start_challenge(self):
        self.login()
        topic = make_topic(1)
        for _ in range(3):
            make_task(topic, "choice", difficulty=1)
        response = self.client.post("/game/start/", {"topic_id": topic.pk})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/game/")
        state = self.client.session["challenge"]
        self.assertEqual((state["position"], state["total"]), (1, 10))

    def test_I1_7_2_finish_challenge(self):
        user = self.login()
        topic = make_topic(1)
        task = make_task(topic, answer="3/4")
        session = self.client.session
        session["challenge"] = {"topic_id": topic.pk, "position": 10, "total": 10, "task_id": task.pk,
                                "issued": [task.pk], "answered": 9, "correct": 7, "score": 7}
        session.save()
        with override_settings(CHALLENGE_SUCCESS_PERCENT=60, CHALLENGE_BONUS_XP=30):
            response = self.client.post("/game/", {"answer": "3/4"})
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response["Location"], "/game/result/")
        result = self.client.session["challenge_result"]
        self.assertEqual((result["correct"], result["total"]), (8, 10))
        self.assertTrue(result["success"])
        self.assertEqual(result["bonus_xp"], 30)
        self.assertNotIn("challenge", self.client.session)
        user.refresh_from_db()
        self.assertGreaterEqual(user.current_xp, 30)


# ---------------- 5. Анализ ошибок и прогресс ----------------

class ProgressIntegrationTests(PlanIntegrationBase):
    def test_I1_8_1_error_analysis(self):
        user = self.login()
        topic1, topic2 = make_topic(1), make_topic(2)
        make_progress(user, topic1, 10, 9)
        make_progress(user, topic2, 5, 2)
        wrong_task = make_task(topic2)
        make_attempt(user, wrong_task, is_correct=False, answer="1/4")
        response = self.client.get("/progress/errors/")
        self.assertEqual(response.status_code, 200)
        weak = response.context["weak_topics"]
        self.assertEqual([row["topic"].pk for row in weak], [topic2.pk])
        self.assertEqual(weak[0]["percent_correct"], 40)
        self.assertIn(wrong_task.pk, [t.pk for t in response.context["error_tasks"]])

    def _progress_setup(self):
        user = self.login()
        topic1, topic2 = make_topic(1), make_topic(2)
        make_progress(user, topic1, 10, 8)
        make_progress(user, topic2, 5, 2)
        return topic1

    def test_I1_8_2_progress_overall_and_by_topic(self):
        user = self.login()
        topic1, topic2 = make_topic(1), make_topic(2)
        make_progress(user, topic1, 10, 8)
        make_progress(user, topic2, 2 + 3, 2)
        response = self.client.get("/progress/")
        with self.subTest("без параметра: решено 15, верных 10, неверных 5, ≈66,7 %"):
            self.assertEqual(response.status_code, 200)
            stats = response.context["stats"]
            self.assertEqual((stats["total"], stats["correct"], stats["wrong"]), (15, 10, 5))
            self.assertAlmostEqual(stats["percent_correct"], 66.7, places=1)
        # В плане адрес /progress/?topic=1; в проекте прогресс по теме — /progress/topic/<id>/.
        response = self.client.get(f"/progress/topic/{topic1.pk}/")
        with self.subTest("topic=1: решено 10, верных 8, 80 %"):
            self.assertEqual(response.status_code, 200)
            stats = response.context["stats"]
            self.assertEqual((stats["total"], stats["correct"], stats["percent_correct"]), (10, 8, 80))
            self.assertEqual([row["topic"].pk for row in response.context["topic_progress"]], [topic1.pk])
