"""Create the reviewed physics EGE catalog and its single expanded demo."""
import hashlib
import json
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from subjects.models import Subject
from apps.recsys.models import (
    AnswerSchema, ExamVersion, ExamBlueprint, ExamBlueprintItem, ExamScoreScale,
    Skill, SkillGroup, SkillGroupItem, Source, SourceVariant, Task, TaskTag,
    TaskType, TaskTypeTransition, TaskPlacement, TaskAttachment, VariantTemplate,
    VariantTask,
)
from apps.recsys.paper_schemas import PAPER_CONFIG, FREE_CONFIG
from apps.recsys.exam_instructions import PHYSICS_EGE_START_INFO
from apps.recsys.service_utils.grading import grade_answer
from apps.recsys.service_utils.variants import ensure_variant_page


def matching(model, lookup, defaults):
    obj, created = model.objects.get_or_create(**lookup, defaults=defaults)
    if not created:
        for field, expected in defaults.items():
            if getattr(obj, field) != expected:
                raise CommandError(f'{model.__name__} #{obj.pk}: existing {field} differs; not overwritten.')
    return obj


def exact_relation(manager, objects, *, allow_fill):
    expected = {obj.pk for obj in objects}
    actual = set(manager.values_list('pk', flat=True))
    if allow_fill and not actual:
        manager.set(expected)
    elif actual != expected:
        raise CommandError('Existing topic/skill selection differs; not overwritten.')


def verify_assets(assets, media_root):
    for asset in assets:
        path = Path(media_root)/asset['path']
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != asset['sha256']:
            raise CommandError(f'Missing or changed source asset: {asset["path"]}')


class Command(BaseCommand):
    help = 'Import physics EGE 2027 and all 28 approved demo examples. Default: preview with rollback.'

    def add_arguments(self, parser):
        parser.add_argument('--apply', action='store_true')
        parser.add_argument('--expect-database')
        parser.add_argument('--expect-user')

    @transaction.atomic
    def handle(self, *args, **options):
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(), current_user')
            database, role = cursor.fetchone()
            if options['apply'] and (options['expect_database'], options['expect_user']) != (database, role):
                raise CommandError('Apply requires the exact expected database and role.')
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('physics-ege-2027-demo'))")
        root = Path(settings.BASE_DIR) / 'scripts/data'
        catalog = json.loads((root/'physics_ege_2027.json').read_text(encoding='utf-8'))
        demo = json.loads((root/'physics_ege_2027_demo.json').read_text(encoding='utf-8'))
        fingerprint = hashlib.sha256(json.dumps([catalog,demo],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
        if catalog['manifest_status'] != 'implementation_ready' or demo['source_demo_sha256'] != catalog['document_sha256']['demo']:
            raise CommandError('Unreviewed catalog or mismatching source PDF.')
        if [t['number'] for t in demo['tasks']] != list(range(1,27))+[26,26]:
            raise CommandError('Expected positions 1–25 and three examples of position 26.')
        if sum(t['max_score'] for t in catalog['types']) != 45 or sum(catalog['types'][t['number']-1]['max_score'] for t in demo['tasks']) != 53:
            raise CommandError('Unexpected official or expanded-demo score.')
        # Read-only verification: never overwrite or silently accept missing assets.
        verify_assets(demo['assets'], settings.MEDIA_ROOT)
        subject = Subject.objects.get(slug__in=catalog['subject_slug_candidates'])
        existing = ExamVersion.objects.select_for_update().filter(slug=catalog['exam_slug']).first()
        if existing and (existing.subject_id != subject.pk or existing.publication_info.get('physics_ege_import') != fingerprint):
            raise CommandError('An existing authored exam differs; not overwritten.')
        exam = matching(ExamVersion, {'slug':catalog['exam_slug']}, dict(
            subject=subject,name=catalog['exam_name'],year=2027,exam_kind='ege',revision=1,
            status='draft',is_default=False,start_info=PHYSICS_EGE_START_INFO,
            publication_info={'physics_ege_import':fingerprint,'source_document':catalog['source_document'],
                'document_sha256':catalog['document_sha256'],'requirements_checked':False,'scale_checked':True,
                **({'additional_variant_slugs':existing.publication_info['additional_variant_slugs']}
                   if existing and 'additional_variant_slugs' in existing.publication_info else {})}))
        if exam.published_at or exam.recorded_attempts.exists() or exam.variant_templates.filter(assignments__attempts__isnull=False).exists():
            raise CommandError('The catalog is published or has issued work; review a new revision.')
        schemas = {}
        for key,name,config in [('paper','test_part_17_chars',PAPER_CONFIG),('written','free_form_long',FREE_CONFIG)]:
            schemas[key]=matching(AnswerSchema,{'name':name},{'config':config,'is_active':True})
        sections = {row['code']:matching(TaskTag,{'subject':subject,'slug':'phys-ege-section-'+row['code']},
            {'name':'ЕГЭ · '+row['name']}) for row in catalog['sections']}
        topics = {row['code']:matching(TaskTag,{'subject':subject,'slug':'phys-ege-topic-'+row['code'].replace('.','-')},
            {'name':f'ЕГЭ · {row["code"]} · {row["name"]}'}) for row in catalog['topics']}
        group=matching(SkillGroup,{'exam_version':exam,'title':'Физика ЕГЭ: проверяемые требования'}, {})
        skills={}
        for row in catalog['skills']:
            skill=matching(Skill,{'subject':subject,'name':'ЕГЭ · '+row['name']},{})
            matching(SkillGroupItem,{'group':group,'skill':skill},{'label':row['name'],'order':row['code']})
            skills[row['code']]=skill
        blueprint=matching(ExamBlueprint,{'exam_version':exam},dict(subject=subject,title='Физика ЕГЭ 2027',
            is_active=True,time_limit=timedelta(minutes=235)))
        types={}
        for row in catalog['types']:
            rule=catalog['grading_rules'][row['grading_rule']]['scoring_scheme']
            typ=matching(TaskType,{'exam_version':exam,'display_order':row['number']},dict(
                subject=subject,name=f'{row["number"]}. {row["title"]}',slug=str(row['number']),
                description='',answer_schema=schemas[row['schema']],scoring_scheme=rule,max_score=row['max_score']))
            typ.full_clean()
            exact_relation(typ.required_tags,[sections[str(n)] for n in row['sections']],allow_fill=not existing)
            exact_relation(typ.allowed_tags,[topics[c] for c in row['allowed_topic_codes']],allow_fill=not existing)
            matching(TaskTypeTransition,{'target_exam':exam,'target_type':typ,'source_type':None},
                {'relation':'added','approved':True,'notes':'Новая позиция по утверждённой спецификации ЕГЭ 2027.'})
            matching(ExamBlueprintItem,{'blueprint':blueprint,'order':row['number']},
                {'task_type':typ,'count':1,'section':'Часть 1' if row['number']<=20 else 'Часть 2'})
            types[row['number']]=typ
        source=matching(Source,{'slug':catalog['source']['slug']},dict(name=catalog['source']['name'],
            exam_version=exam,description=catalog['source_document']))
        variant=matching(SourceVariant,{'source':source,'slug':'demo-2027'},{'label':demo['name']})
        task_rows=[]
        for row in demo['tasks']:
            typ=types[row['number']]
            if not set(row['topic_codes']) <= set(catalog['types'][row['number']-1]['allowed_topic_codes']):
                raise CommandError(f'Task {row["order"]} has topics outside its specification.')
            task=matching(Task,{'slug':row['slug']},dict(subject=subject,exam_version=exam,type=typ,
                source=source,source_variant=variant,title=row['title'],description=row['description'],
                correct_answer=row['correct_answer'] if row['number']<=20 else {},
                reference_solution=row['reference_solution'],assessment_criteria=row['assessment_criteria'],
                rendering_strategy='markdown',status='published',
                default_payload={'source_pages':row['source_pages'],'source_demo_sha256':demo['source_demo_sha256']}))
            task.full_clean()
            if row['number']<=20:
                if grade_answer(typ.scoring_scheme,task.correct_answer,task.correct_answer,max_score=typ.max_score)!=(typ.max_score,True):
                    raise CommandError('The source key does not receive full credit.')
            elif not task.reference_solution or not task.assessment_criteria:
                raise CommandError('Written task lacks a solution or criteria.')
            tags=[topics[c] for c in row['topic_codes']]+[sections[c] for c in {c.split('.')[0] for c in row['topic_codes']}]
            exact_relation(task.tags,tags,allow_fill=not existing)
            exact_relation(task.skills,[skills[c] for c in catalog['types'][row['number']-1]['requirement_codes']],allow_fill=not existing)
            placement=matching(TaskPlacement,{'task':task,'task_type':typ},{'status':'active'})
            for page in [4,5]:
                asset=next(a for a in demo['assets'] if a['file']==f'reference-{page}.png')
                matching(TaskAttachment,{'task':task,'label':f'Справочные данные (лист {page-3})'},
                    {'kind':'file','file':asset['path'],'order':page-4,
                     'download_name_override':f'Справочные данные ЕГЭ 2027 — лист {page-3}.png'})
            task_rows.append((task,placement))
        scale=catalog['score_scale']
        matching(ExamScoreScale,{'exam_version':exam},dict(max_primary=45,mapping=scale['mapping'],
            is_active=True,is_provisional=True,source_year=2026,source_url=scale['source_url'])).full_clean()
        template=matching(VariantTemplate,{'exam_version':exam,'slug':'physics-ege-2027-demo'},dict(
            name=demo['name'],kind='demo',is_public=True,display_order=1,time_limit=None,
            description='Все задания утверждённой демоверсии ФИПИ, включая три примера №26.'))
        for order,(task,placement) in enumerate(task_rows,1):
            matching(VariantTask,{'template':template,'order':order},{'task':task,'placement':placement})
        if exam.task_types.count()!=26 or template.template_tasks.count()!=28:
            raise CommandError('Unexpected extra types or variant tasks.')
        page=ensure_variant_page(template,is_public=True)
        report=dict(applied=options['apply'],exam=exam.slug,exam_status=exam.status,template_id=template.pk,
            page_id=page.pk,path=f'/variants/{page.slug}/',task_count=28,max_primary=53,time_limit=None,
            official_max_primary=45,scale_source_year=2026,scale_is_provisional=True)
        self.stdout.write(json.dumps(report,ensure_ascii=False,indent=2))
        if not options['apply']:
            transaction.set_rollback(True)
