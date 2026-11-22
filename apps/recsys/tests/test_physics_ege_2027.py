from django.test import SimpleTestCase
from django.test import TestCase
from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from unittest.mock import patch
import io
import tempfile
import hashlib
from pathlib import Path

from apps.recsys.answer_rules import validate_digit_reference
from apps.recsys.service_utils.grading import grade_answer
from apps.recsys.exam_instructions import PHYSICS_EGE_START_INFO
from apps.recsys.models import Subject, ExamVersion, VariantTemplate
from apps.recsys.management.commands.import_physics_ege_2027_demo import verify_assets


def paper(text):
    return list(text) + [''] * (17 - len(text))


class PhysicsEgeGradingTests(SimpleTestCase):
    def test_multiple_choice_official_error_cases_and_symbol_counts(self):
        for key, answer, score in [
            ('124', '421', 2), ('124', '12', 1), ('124', '125', 1),
            ('124', '1234', 1), ('124', '12345', 0), ('124', '1', 0),
            ('124', '35', 0), ('124', '', 0), ('124', '1124', 1),
            ('124', '11124', 0), ('124', '1244', 1), ('13', '31', 2),
            ('13', '1', 1), ('13', '15', 1), ('13', '135', 1),
            ('13', '1235', 0), ('13', '3 1', 0), ('13', '３１', 0),
        ]:
            for expected, actual in [(key, answer), (paper(key), paper(answer))]:
                with self.subTest(key=key, answer=answer):
                    self.assertEqual(grade_answer('ege_multiple_choice', expected, actual, max_score=2), (score, score == 2))

    def test_experiment_pair_has_no_partial_credit(self):
        for answer, score in [('24', 1), ('42', 1), ('2', 0), ('25', 0),
                              ('224', 0), ('245', 0), ('22', 0), ('', 0)]:
            self.assertEqual(grade_answer('unordered_exact', paper('24'), paper(answer), max_score=1), (score, score == 1))

    def test_measurement_is_a_paper_string_not_a_single_decimal(self):
        for answer, score in [('0,40,1', 1), ('0,10,4', 0), ('0,4', 0),
                              ('0,4 0,1', 0), ('0,4±0,1', 0)]:
            self.assertEqual(grade_answer('binary', paper('0,40,1'), paper(answer), max_score=1), (score, score == 1))

    def test_invalid_catalog_configuration_is_not_a_student_error(self):
        for rule, key, maximum in [('ege_multiple_choice', '1', 2),
                ('ege_multiple_choice', '1234', 2), ('ege_multiple_choice', '11', 2),
                ('ege_multiple_choice', '12', 1), ('unordered_exact', '12', 2),
                ('unordered_exact', '1', 1), ('unordered_exact', '11', 1)]:
            with self.assertRaises(ValueError):
                validate_digit_reference(rule, key, maximum)

    def test_new_rules_do_not_change_oge_or_positional_grading(self):
        self.assertEqual(grade_answer('unordered_two_partial', '13', '135', max_score=2), (0, False))
        self.assertEqual(grade_answer('ordered_one_error', '32', '23', max_score=2), (0, False))

    def test_asset_validation_refuses_missing_or_changed_source(self):
        with tempfile.TemporaryDirectory() as directory:
            asset={'path':'image.png','sha256':hashlib.sha256(b'approved').hexdigest()}
            with self.assertRaises(CommandError):
                verify_assets([asset],directory)
            Path(directory,'image.png').write_bytes(b'changed')
            with self.assertRaises(CommandError):
                verify_assets([asset],directory)
            Path(directory,'image.png').write_bytes(b'approved')
            verify_assets([asset],directory)


class PhysicsEgeImportTests(TestCase):
    def setUp(self):
        Subject.objects.get_or_create(slug='phys',defaults={'name':'Физика'})
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), current_user')
            database,role=cursor.fetchone()
        self.options={'expect_database':database,'expect_user':role,'stdout':io.StringIO()}

    @patch('apps.recsys.management.commands.import_physics_ege_2027_demo.verify_assets')
    def test_preview_apply_repeat_and_author_content_protection(self, verify):
        call_command('import_physics_ege_2027_demo',**self.options)
        self.assertFalse(ExamVersion.objects.filter(slug='phys-ege-2027').exists())
        call_command('import_physics_ege_2027_demo',apply=True,**self.options)
        exam=ExamVersion.objects.get(slug='phys-ege-2027')
        template=VariantTemplate.objects.get(exam_version=exam)
        self.assertEqual(exam.task_types.count(),26)
        self.assertEqual(exam.tasks.count(),28)
        self.assertEqual(template.template_tasks.count(),28)
        self.assertIsNone(template.time_limit)
        self.assertEqual(sum(t.get_max_score() for t in exam.tasks.all()),53)
        self.assertEqual(exam.blueprint.time_limit.total_seconds(),235*60)
        self.assertEqual(exam.score_scale.to_secondary(45),(100,False))
        self.assertEqual(exam.score_scale.to_secondary(46),(None,True))
        self.assertTrue(exam.score_scale.is_provisional)
        self.assertFalse(exam.is_default)
        self.assertEqual(exam.start_info,PHYSICS_EGE_START_INFO)
        ids=list(exam.tasks.order_by('pk').values_list('pk',flat=True))
        call_command('import_physics_ege_2027_demo',apply=True,**self.options)
        self.assertEqual(ids,list(exam.tasks.order_by('pk').values_list('pk',flat=True)))
        task=exam.tasks.order_by('pk').first()
        task.title='Авторское изменение';task.save(update_fields=['title'])
        with self.assertRaises(CommandError):
            with transaction.atomic():
                call_command('import_physics_ege_2027_demo',apply=True,**self.options)
        task.refresh_from_db();self.assertEqual(task.title,'Авторское изменение')

    def test_apply_requires_matching_database_and_role(self):
        with self.assertRaises(CommandError):
            call_command('import_physics_ege_2027_demo',apply=True,expect_database='other',expect_user='other',stdout=io.StringIO())
