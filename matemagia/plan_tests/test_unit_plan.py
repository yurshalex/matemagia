"""Блочные тесты из плана тестирования.

Запуск: python manage.py test plan_tests.test_unit_plan
"""

import json
from unittest.mock import Mock

from django.test import TestCase, override_settings

from adaptive.services import AdaptiveService
from core.results import ResultCode
from game.models import ChallengeResult, UserAchievement
from game.services import ChallengeService, RewardService
from progress.models import SolutionAttempt, UserProgress
from progress.services import ProgressService
from tests.checker import AnswerChecker
from tests.services import TaskService
from users.services import AuthService

from .base import (
    PASSWORD, User, make_attempt, make_progress, make_task, make_topic, make_user,
)


class AuthServiceTests(TestCase):
    def test_M1_1_1_1_register_with_taken_login(self):
        make_user("alisa5")
        before = User.objects.count()
        result = AuthService().register(
            {"username": "alisa5", "password": PASSWORD, "first_name": "Алиса", "grade": "5 класс"})
        self.assertEqual(result.code, ResultCode.USER_EXISTS)
        self.assertEqual(User.objects.count(), before)

    def test_M1_1_1_2_register_with_new_login(self):
        before = User.objects.count()
        result = AuthService().register(
            {"username": "masha7", "password": PASSWORD, "first_name": "Маша", "grade": "5 класс"})
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(User.objects.count(), before + 1)
        user = User.objects.get(username="masha7")
        self.assertNotEqual(user.password, PASSWORD)
        self.assertTrue(user.check_password(PASSWORD))
        self.assertEqual(user.current_xp, 0)
        self.assertEqual(user.current_rank, "Янтарный маг")

    def test_M1_1_2_1_login_of_blocked_user(self):
        make_user("blocked1", is_active=False)
        result = AuthService().login({"username": "blocked1", "password": PASSWORD})
        self.assertEqual(result.code, ResultCode.USER_INACTIVE)

    def test_M1_1_2_2_login_of_active_user(self):
        make_user("alisa5")
        result = AuthService().login({"username": "alisa5", "password": PASSWORD})
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(result.data.username, "alisa5")


class AnswerCheckerTests(TestCase):
    def setUp(self):
        self.topic = make_topic(1)

    def test_M1_2_1_1_decimal_equals_common_fraction(self):
        task = make_task(self.topic, "input", answer="1/2")
        result = AnswerChecker.check(task, "0,5")
        self.assertIs(result, True)

    def test_M1_2_1_2_swapped_matching_pairs(self):
        task = make_task(
            self.topic, "matching",
            payload={"left": ["1/2", "1/4"], "right": ["0,5", "0,25"]},
            answer=json.dumps({"1/2": "0,5", "1/4": "0,25"}, ensure_ascii=False))
        result = AnswerChecker.check(task, {"1/2": "0,25", "1/4": "0,5"})
        self.assertIs(result, False)

    def test_M1_2_2_1_explanation_for_wrong_answer(self):
        task = make_task(self.topic, "choice", answer="3/4", explanation="Числитель 3, знаменатель 4.")
        result = AnswerChecker.build_explanation(task, False)
        self.assertEqual(result, "Числитель 3, знаменатель 4.")

    def test_M1_2_2_2_explanation_for_correct_answer(self):
        task = make_task(self.topic, "choice", answer="3/4", explanation="Числитель 3, знаменатель 4.")
        result = AnswerChecker.build_explanation(task, True)
        self.assertEqual(result, "Числитель 3, знаменатель 4.")


class TaskServiceTests(TestCase):
    def setUp(self):
        self.topic = make_topic(1)
        self.task = make_task(
            self.topic, "matching",
            payload={"left": ["1", "2", "3"], "right": ["A", "B", "C"]},
            answer=json.dumps({"1": "A", "2": "B", "3": "C"}))

    def test_M1_3_1_1_incomplete_matching(self):
        result = TaskService().validate_answer_format(self.task, {"1": "A", "2": "B"})
        self.assertEqual(result.code, ResultCode.INVALID_ANSWER_FORMAT)

    def test_M1_3_1_2_complete_matching(self):
        result = TaskService().validate_answer_format(self.task, {"1": "A", "2": "B", "3": "C"})
        self.assertEqual(result.code, ResultCode.OK)


class RewardServiceTests(TestCase):
    fixtures = ["achievements.json"]

    def test_M1_4_1_1_xp_with_streak_bonus(self):
        # Параметры плана: BASE_XP=10, коэффициент сложности 2 = 1,5, STREAK_MIN=3, бонус 5.
        with override_settings(BASE_XP=10, DIFFICULTY_COEF={1: 1, 2: 1.5, 3: 2},
                               STREAK_MIN=3, STREAK_BONUS_XP=5):
            result = RewardService().calculate_xp(2, 3)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(result.data, 20)

    def test_M1_4_2_1_rank_up_on_threshold(self):
        user = make_user("alisa5", current_xp=100, current_rank="Ранг 1")
        service = RewardService()
        service.rank_thresholds = [(0, "Ранг 1"), (100, "Ранг 2"), (300, "Ранг 3")]
        result = service.update_rank(user)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(result.data, {"rank": "Ранг 2", "changed": True})

    def test_M1_4_3_1_first_task_achievement(self):
        user = make_user("alisa5")
        task = make_task(make_topic(1))
        make_attempt(user, task, is_correct=True)
        self.assertFalse(UserAchievement.objects.filter(user=user, achievement__code="first_task").exists())
        result = RewardService().check_achievements(user)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertIn("first_task", result.data)
        self.assertTrue(UserAchievement.objects.filter(user=user, achievement__code="first_task").exists())


class ProgressServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("alisa5")
        self.topic1, self.topic2, self.topic3 = make_topic(1), make_topic(2), make_topic(3)

    def test_M1_5_1_1_wrong_attempt_recalculates_error_rate(self):
        make_progress(self.user, self.topic1, solved=1, correct=1)
        task = make_task(self.topic1)
        result = ProgressService().record_attempt(
            user=self.user, task=task, user_answer="1/4", is_correct=False, xp_earned=0)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(SolutionAttempt.objects.filter(user=self.user).count(), 1)
        progress = UserProgress.objects.get(user=self.user, topic=self.topic1)
        self.assertEqual((progress.tasks_solved, progress.tasks_correct), (2, 1))
        self.assertEqual(progress.error_rate, 50)

    def test_M1_5_1_2_first_correct_attempt_creates_progress(self):
        task = make_task(self.topic1, "input", answer="232")
        self.assertFalse(UserProgress.objects.filter(user=self.user, topic=self.topic1).exists())
        result = ProgressService().record_attempt(
            user=self.user, task=task, user_answer="232", is_correct=True, xp_earned=0)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(SolutionAttempt.objects.filter(user=self.user, task=task).count(), 1)
        progress = UserProgress.objects.get(user=self.user, topic=self.topic1)
        self.assertEqual((progress.tasks_solved, progress.tasks_correct, progress.error_rate), (1, 1, 0))

    def test_M1_5_2_1_weak_topics_boundaries(self):
        make_progress(self.user, self.topic1, 5, 2)   # 40 %
        make_progress(self.user, self.topic2, 5, 3)   # ровно 60 %
        make_progress(self.user, self.topic3, 2, 0)   # меньше 3 попыток
        result = ProgressService().get_weak_topics(self.user)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual([row["topic"].pk for row in result.data], [self.topic1.pk])

    def test_M1_5_2_2_weak_topic_with_low_percent(self):
        make_progress(self.user, self.topic1, 5, 1)   # 20 %
        make_progress(self.user, self.topic2, 4, 4)   # 100 %
        result = ProgressService().get_weak_topics(self.user)
        self.assertEqual(result.code, ResultCode.OK)
        ids = [row["topic"].pk for row in result.data]
        self.assertIn(self.topic1.pk, ids)
        self.assertNotIn(self.topic2.pk, ids)
        self.assertEqual(result.data[0]["percent_correct"], 20)


class AdaptiveServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("alisa5")
        self.topic = make_topic(1)
        self.service = AdaptiveService(gigachat_client=Mock())
        self.params = {"topic_id": self.topic.pk, "topic_title": self.topic.title, "grade": 5,
                       "difficulty_level": 1, "task_type": "choice"}

    def _raw_task(self, answer):
        return {"task_type": "choice", "difficulty_level": 1,
                "condition": "Выберите наименьшее число из списка.",
                "content_payload": {"options": ["1", "2", "3"]},
                "correct_answer": answer, "explanation": "Наименьшее число — 1."}

    def test_M1_6_1_1_difficulty_up_after_four_of_five(self):
        task = make_task(self.topic)
        for correct in (True, True, False, True, True):
            make_attempt(self.user, task, is_correct=correct)
        result = self.service.determine_difficulty(self.user, self.topic.pk)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertEqual(result.data, 2)

    def test_M1_6_2_1_reference_answer_not_in_options(self):
        result = self.service.validate_generated_task(self._raw_task("4"), self.params)
        self.assertEqual(result.code, ResultCode.AI_INVALID_RESPONSE)

    def test_M1_6_2_2_reference_answer_in_options(self):
        """В плане 3 варианта. Если команда введёт правило «ровно 4 варианта»,
        данные теста нужно обновить."""
        result = self.service.validate_generated_task(self._raw_task("2"), self.params)
        self.assertEqual(result.code, ResultCode.OK)

    def test_M1_6_3_1_no_prepared_tasks(self):
        empty = make_topic(5)
        result = self.service.get_fallback_task(empty.pk, None, 1, [])
        self.assertEqual(result.code, ResultCode.NO_TASKS_AVAILABLE)

    def test_M1_6_3_2_prepared_task_found(self):
        task = make_task(self.topic, "choice", difficulty=1)
        result = self.service.get_fallback_task(self.topic.pk, "choice", 1, [])
        self.assertEqual(result.code, ResultCode.OK)
        found = result.data
        self.assertEqual((found.pk, found.topic_id, found.task_type, found.difficulty_level),
                         (task.pk, self.topic.pk, "choice", 1))


class ChallengeServiceTests(TestCase):
    def setUp(self):
        self.user = make_user("alisa5")
        self.topic = make_topic(1)

    def _session(self, answered, correct):
        return {"challenge": {"topic_id": self.topic.pk, "position": answered, "total": 10,
                              "task_id": None, "issued": [], "answered": answered,
                              "correct": correct, "score": correct}}

    def test_M1_8_1_1_finish_before_all_answered(self):
        session = self._session(answered=4, correct=3)
        result = ChallengeService().finish_challenge(session, self.user)
        self.assertEqual(result.code, ResultCode.CHALLENGE_NOT_FINISHED)
        self.user.refresh_from_db()
        self.assertEqual(self.user.current_xp, 0)
        self.assertFalse(ChallengeResult.objects.filter(user=self.user).exists())

    def test_M1_8_1_2_successful_challenge(self):
        # Параметры плана: CHALLENGE_SUCCESS_PERCENT=60, CHALLENGE_BONUS_XP=30.
        session = self._session(answered=10, correct=6)
        with override_settings(CHALLENGE_SUCCESS_PERCENT=60, CHALLENGE_BONUS_XP=30):
            result = ChallengeService().finish_challenge(session, self.user)
        self.assertEqual(result.code, ResultCode.OK)
        self.assertTrue(result.data["success"])
        self.assertEqual(result.data["bonus_xp"], 30)
        self.user.refresh_from_db()
        self.assertEqual(self.user.current_xp, 30)
