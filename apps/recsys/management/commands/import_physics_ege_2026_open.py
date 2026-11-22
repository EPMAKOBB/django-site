"""Import a fixed historical variant without misclassifying it as a 2027 exam."""
import hashlib
import json
from datetime import timedelta
from pathlib import Path

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import connection, transaction

from apps.recsys.models import (ExamVersion, TaskType, TaskTag, Source, SourceVariant,
    Task, TaskPlacement, TaskAttachment, ExamBlueprint, ExamBlueprintItem,
    ExamScoreScale, VariantTemplate, VariantTask)
from apps.recsys.service_utils.variants import ensure_variant_page
from apps.recsys.service_utils.grading import grade_answer
from apps.recsys.exam_instructions import PHYSICS_EGE_START_INFO
from .import_physics_ege_2027_demo import matching, exact_relation, verify_assets


class Command(BaseCommand):
    help='Import 26 open-variant tasks into the unused 2026 catalog; preview with rollback by default.'

    def add_arguments(self,parser):
        parser.add_argument('--apply',action='store_true')
        parser.add_argument('--expect-database')
        parser.add_argument('--expect-user')

    @transaction.atomic
    def handle(self,*args,**options):
        with connection.cursor() as cursor:
            cursor.execute('SELECT current_database(),current_user')
            database,role=cursor.fetchone()
            if options['apply'] and (options['expect_database'],options['expect_user'])!=(database,role):
                raise CommandError('Apply requires the exact expected database and role.')
            cursor.execute("SELECT pg_advisory_xact_lock(hashtext('physics-ege-2026-open'))")
        root=Path(settings.BASE_DIR)/'scripts/data'
        data=json.loads((root/'physics_ege_2026_open.json').read_text(encoding='utf-8'))
        catalog=json.loads((root/'physics_ege_2027.json').read_text(encoding='utf-8'))
        fingerprint=hashlib.sha256(json.dumps(data,ensure_ascii=False,sort_keys=True).encode()).hexdigest()
        if [r['number'] for r in data['tasks']]!=list(range(1,27)):
            raise CommandError('Expected all 26 original source positions.')
        verify_assets(data['assets'],settings.MEDIA_ROOT)
        target=ExamVersion.objects.select_for_update().get(slug=data['exam_slug'])
        demo_exam=ExamVersion.objects.select_for_update().get(slug='phys-ege-2027',subject=target.subject)
        marker=target.publication_info.get('physics_open_2026_import')
        if target.published_at or target.status!='draft' or target.is_default or target.recorded_attempts.exists():
            raise CommandError('Only an unpublished, non-default catalog without history is supported.')
        if marker and marker!=fingerprint:
            raise CommandError('Source manifest changed; existing author content is protected.')
        if not marker:
            if target.publication_info or target.task_types.exists() or target.tasks.exists() or target.variant_templates.exists() or hasattr(target,'blueprint') or hasattr(target,'score_scale'):
                raise CommandError('The existing 2026 catalog is not empty; not overwritten.')
            if target.exam_kind not in ('','ege') or target.year not in (None,2026):
                raise CommandError('Unexpected historical exam identity.')
            target.exam_kind='ege';target.year=2026
            target.start_info=PHYSICS_EGE_START_INFO
            target.publication_info={'physics_open_2026_import':fingerprint,
                'source_document':data['source_document'],'source_sha256':data['source_sha256'],
                'source_task_occurrences':{str(r['number']):r['reuse_slug'] or r['slug'] for r in data['tasks']},
                'answer_sheet_publisher_verified':data['answer_sheet_publisher_verified'],
                'catalog_scope':'fixed_open_variant_2026','requirements_checked':False,'scale_checked':True}
            target.save()
        elif target.variant_templates.filter(assignments__attempts__isnull=False).exists():
            raise CommandError('The variant has issued work; changes require separate review.')
        topics={r['code']:TaskTag.objects.get(subject=target.subject,slug='phys-ege-topic-'+r['code'].replace('.','-')) for r in catalog['topics']}
        sections={r['code']:TaskTag.objects.get(subject=target.subject,slug='phys-ege-section-'+r['code']) for r in catalog['sections']}
        source=matching(Source,{'slug':data['source_slug']},dict(name='ФИПИ — Физика ЕГЭ 2026, открытый вариант',
            exam_version=target,description=data['source_document']))
        source_variant=matching(SourceVariant,{'source':source,'slug':data['source_variant_slug']},{'label':data['name']})
        blueprint=matching(ExamBlueprint,{'exam_version':target},dict(subject=target.subject,
            title='Открытый вариант ФИПИ 2026 — физика',time_limit=timedelta(minutes=235),is_active=True))
        tasks=[];reused=[];created=[]
        for row in data['tasks']:
            n=row['number'];reference_type=demo_exam.task_types.get(display_order=n)
            title={21:'Качественная задача по молекулярной физике и термодинамике',
                   22:'Расчётная задача по механике',23:'Расчётная задача по электродинамике'}.get(n,catalog['types'][n-1]['title'])
            typ=matching(TaskType,{'exam_version':target,'display_order':n},dict(subject=target.subject,
                name=f'{n}. {title}',slug=str(n),description='',answer_schema=reference_type.answer_schema,
                max_score=reference_type.max_score,scoring_scheme=reference_type.scoring_scheme))
            typ.full_clean()
            exact_relation(typ.required_tags,[sections[c] for c in {v.split('.')[0] for v in row['topic_codes']}],allow_fill=not marker)
            exact_relation(typ.allowed_tags,[topics[c] for c in row['topic_codes']],allow_fill=not marker)
            matching(ExamBlueprintItem,{'blueprint':blueprint,'order':n},{'task_type':typ,'count':1,'section':'Часть 1' if n<=20 else 'Часть 2'})
            if row['reuse_slug']:
                task=Task.objects.get(slug=row['reuse_slug'],subject=target.subject,status='published')
                if task.get_scoring_scheme()!=typ.scoring_scheme or task.get_max_score()!=typ.max_score:
                    raise CommandError(f'Reused task {n}: grading differs.')
                if n<=20 and task.correct_answer!=row['correct_answer']:
                    raise CommandError(f'Reused task {n}: source key differs.')
                if n>20 and (not task.reference_solution or not task.assessment_criteria):
                    raise CommandError('The reused written task lacks official references.')
                reused.append(task.pk)
            else:
                task=matching(Task,{'slug':row['slug']},dict(subject=target.subject,exam_version=target,type=typ,
                    source=source,source_variant=source_variant,title=row['title'],description=row['description'],
                    correct_answer=row['correct_answer'],reference_solution=row['reference_solution'],
                    assessment_criteria=row['assessment_criteria'],status='published',rendering_strategy='markdown',
                    default_payload={'source_pdf_page':row['source_pdf_page'],'source_pdf_sha256':data['source_sha256']['variant'],
                        'criteria_provenance':'site_educational' if n>20 else None}))
                exact_relation(task.tags,[topics[c] for c in row['topic_codes']]+[sections[c] for c in {v.split('.')[0] for v in row['topic_codes']}],allow_fill=not marker)
                created.append(task.pk)
                for i in [1,2]:
                    asset=next(a for a in data['assets'] if a['file']==f'reference-{i}.png')
                    matching(TaskAttachment,{'task':task,'label':f'Справочные данные открытого варианта 2026 (лист {i})'},
                        {'kind':'file','file':asset['path'],'order':i-1})
            task.full_clean()
            if n<=20:
                if grade_answer(typ.scoring_scheme,task.correct_answer,row['correct_answer'],max_score=typ.max_score)!=(typ.max_score,True):
                    raise CommandError(f'Key {n} does not receive full credit.')
            elif not task.reference_solution or not task.assessment_criteria:
                raise CommandError(f'Written task {n} lacks a solution or criteria.')
            placement=matching(TaskPlacement,{'task':task,'task_type':typ},{'status':'active'})
            placement.full_clean()
            tasks.append((task,placement))
        scale=catalog['score_scale']
        matching(ExamScoreScale,{'exam_version':target},dict(mapping=scale['mapping'],max_primary=45,
            is_active=True,is_provisional=False,source_year=2026,source_url=scale['source_url'])).full_clean()
        template=matching(VariantTemplate,{'exam_version':target,'slug':data['variant_slug']},dict(
            name=data['name'],kind='official',is_public=True,time_limit=timedelta(minutes=235),display_order=2,
            description='26 заданий исходного открытого варианта ФИПИ 2026 года.'))
        for n,(task,placement) in enumerate(tasks,1):
            matching(VariantTask,{'template':template,'order':n},{'task':task,'placement':placement})
        if template.template_tasks.count()!=26 or target.task_types.count()!=26:
            raise CommandError('Unexpected extra tasks or types.')
        original=next(a for a in data['assets'] if a.get('kind')=='original_pdf')
        matching(TaskAttachment,{'task':tasks[0][0],'label':'Оригинал открытого варианта ФИПИ 2026 (PDF)'},
            {'kind':'file','file':original['path'],'order':2,'download_name_override':'Физика — открытый вариант ФИПИ 2026.pdf'})
        page=ensure_variant_page(template,is_public=True)
        related=demo_exam.publication_info.get('additional_variant_slugs',[])
        if data['variant_slug'] not in related:
            demo_exam.publication_info={**demo_exam.publication_info,
                'additional_variant_slugs':[*related,data['variant_slug']]}
            demo_exam.save(update_fields=['publication_info','updated_at'])
        self.stdout.write(json.dumps({'applied':options['apply'],'exam_id':target.pk,'template_id':template.pk,
            'path':f'/variants/{page.slug}/','tasks':26,'new_tasks':created,'reused_tasks':reused,
            'max_primary':45,'time_minutes':235,'source_variant_id':source_variant.pk},ensure_ascii=False,indent=2))
        if not options['apply']:transaction.set_rollback(True)
