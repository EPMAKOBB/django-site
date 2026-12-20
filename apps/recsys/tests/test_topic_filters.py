from django.test import TestCase
from subjects.models import Subject
from apps.recsys.models import ExamVersion, TaskType, Task, TaskTag, TaskPlacement
from apps.recsys.service_utils.topic_filters import available_tags_by_type


class TopicFiltersTests(TestCase):
    def setUp(self):
        self.subject = Subject.objects.create(name='Math')
        self.exam = ExamVersion.objects.create(name='Exam', subject=self.subject)
        self.kind = TaskType.objects.create(name='Type', subject=self.subject, exam_version=self.exam)
        self.topic = TaskTag.objects.create(name='Current topic', subject=self.subject)
        self.required = TaskTag.objects.create(name='Required topic', subject=self.subject)
        self.kind.required_tags.add(self.required)

    def task(self, title, status='published'):
        return Task.objects.create(title=title, slug=title, subject=self.subject,
                                   type=self.kind, exam_version=self.exam, status=status)

    def test_current_topics_do_not_change_requirements(self):
        task = self.task('live')
        task.tags.add(self.topic)
        self.assertEqual(available_tags_by_type([self.kind.pk])[self.kind.pk], [self.topic])
        self.assertEqual(list(self.kind.required_tags.all()), [self.required])
        task.tags.clear()
        self.assertEqual(available_tags_by_type([self.kind.pk])[self.kind.pk], [])

    def test_drafts_and_retired_placements_are_hidden(self):
        self.task('draft', 'draft').tags.add(self.topic)
        retired = self.task('retired')
        retired.tags.add(self.topic)
        TaskPlacement.objects.create(task=retired, task_type=self.kind, status='retired')
        self.assertEqual(available_tags_by_type([self.kind.pk])[self.kind.pk], [])

    def test_active_placement_is_included_once(self):
        task = self.task('active')
        task.tags.add(self.topic)
        TaskPlacement.objects.create(task=task, task_type=self.kind)
        self.assertEqual(available_tags_by_type([self.kind.pk])[self.kind.pk], [self.topic])

    def test_landing_uses_current_topics_without_changing_cached_requirements(self):
        from django.test import RequestFactory
        from django.contrib.auth.models import AnonymousUser
        from apps.recsys.service_utils.exam_catalog import get_exam_catalog, invalidate_exam_catalog
        from apps.recsys.views import _exam_public_context
        task = self.task('landing')
        task.tags.add(self.topic)
        invalidate_exam_catalog()
        catalog = get_exam_catalog()
        request = RequestFactory().get('/')
        request.user = AnonymousUser()
        context = _exam_public_context(catalog, catalog['exams'][self.exam.pk], request)
        self.assertEqual(context['type_rows'][0]['available_tags'], [self.topic])
        self.assertEqual([t['id'] for t in catalog['types'][self.kind.pk]['required_tags']], [self.required.pk])
