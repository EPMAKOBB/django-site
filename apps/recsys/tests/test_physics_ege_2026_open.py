import io
from unittest.mock import patch

from django.core.management import call_command
from django.core.management.base import CommandError
from django.db import connection, transaction
from django.test import TestCase

from apps.recsys.models import Subject, ExamVersion, Task, TaskPlacement, VariantTemplate
from apps.recsys.service_utils.variants import template_matches_blueprint


class PhysicsOpenImportTests(TestCase):
    def setUp(self):
        subject,_=Subject.objects.get_or_create(slug='phys',defaults={'name':'Физика'})
        self.exam,_=ExamVersion.objects.get_or_create(slug='phys-ege-2026',defaults={
            'subject':subject,'name':'ЕГЭ 2026','status':'draft'})
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(),current_user')
            database,role=cursor.fetchone()
        self.options={'expect_database':database,'expect_user':role,'stdout':io.StringIO()}
        with patch('apps.recsys.management.commands.import_physics_ege_2027_demo.verify_assets'):
            call_command('import_physics_ege_2027_demo',apply=True,**self.options)

    @patch('apps.recsys.management.commands.import_physics_ege_2026_open.verify_assets')
    def test_import_preserves_2027_reuses_tasks_and_is_repeatable(self,verify):
        before=list(Task.objects.order_by('pk').values())
        call_command('import_physics_ege_2026_open',**self.options)
        self.assertFalse(self.exam.task_types.exists())
        call_command('import_physics_ege_2026_open',apply=True,**self.options)
        template=VariantTemplate.objects.get(slug='physics-ege-2026-open-var')
        self.assertEqual(template.template_tasks.count(),26)
        self.assertEqual(template.time_limit.total_seconds(),235*60)
        self.assertTrue(template_matches_blueprint(template)[0])
        self.assertEqual(self.exam.tasks.count(),20)
        self.assertEqual(TaskPlacement.objects.filter(task_type__exam_version=self.exam).count(),26)
        self.assertEqual(list(Task.objects.filter(pk__in=[r['id'] for r in before]).order_by('pk').values()),before)
        self.assertEqual(self.exam.task_types.get(display_order=21).required_tags.get().slug,'phys-ege-section-2')
        self.assertEqual(set(self.exam.task_types.get(display_order=23).required_tags.values_list('slug',flat=True)),
                         {'phys-ege-section-1','phys-ege-section-3'})
        self.assertEqual(template.template_tasks.get(order=26).task.slug,'fipi-phys-ege-2027-demo-26-2')
        self.exam.refresh_from_db()
        self.assertEqual(self.exam.year,2026)
        self.assertFalse(self.exam.score_scale.is_provisional)
        self.assertEqual(self.exam.score_scale.to_secondary(45),(100,False))
        count=Task.objects.count()
        call_command('import_physics_ege_2026_open',apply=True,**self.options)
        self.assertEqual(Task.objects.count(),count)
        task=self.exam.tasks.order_by('pk').first()
        task.title='Сохранённое авторское изменение';task.save(update_fields=['title'])
        with self.assertRaises(CommandError):
            with transaction.atomic():
                call_command('import_physics_ege_2026_open',apply=True,**self.options)
        task.refresh_from_db();self.assertEqual(task.title,'Сохранённое авторское изменение')
