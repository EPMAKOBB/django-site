"""Browsing topics derived from published tasks, not exam requirements."""
from apps.recsys.models import Task
from .exam_context import task_filter
from .publication import public_tasks_queryset


def available_tags_by_type(type_ids):
    ids = set(type_ids)
    grouped = {pk: {} for pk in ids}
    tasks = public_tasks_queryset(Task.objects.filter(
        task_filter(task_type_ids=ids, for_issuance=True)
    )).distinct().prefetch_related('tags', 'placements')
    for task in tasks:
        placements = list(task.placements.all())
        targets = [p.task_type_id for p in placements if p.status == 'active' and p.task_type_id in ids]
        if not placements and task.type_id in ids:
            targets = [task.type_id]
        for pk in targets:
            for tag in task.tags.all():
                grouped[pk][tag.pk] = tag
    return {pk: sorted(tags.values(), key=lambda t: (t.name, t.pk)) for pk, tags in grouped.items()}
