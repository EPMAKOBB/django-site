"""Render reviewed FIPI fragments without changing their text or formula layout.

Requires PyMuPDF (the same offline dependency as the OGE preparation script).
Assets remain outside Git; the import command checks every asset hash.
"""
import argparse
import hashlib
import json
import io
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageChops


def prepare(source, output):
    catalog_path = Path(__file__).resolve().parent / 'data/physics_ege_2027.json'
    catalog = json.loads(catalog_path.read_text(encoding='utf-8'))
    digest = hashlib.sha256(source.read_bytes()).hexdigest()
    if digest != catalog['document_sha256']['demo']:
        raise ValueError('The PDF does not match the reviewed approved demo.')
    output.mkdir(parents=True, exist_ok=True)
    assets = output / 'assets'
    assets.mkdir(exist_ok=True)
    pdf = fitz.open(source)
    base = 'tasks/phys-ege-2027/demo-2027/'
    manifest = []

    def render(name, number, y0=47, y1=550, x0=56, x1=392):
        page = pdf[(number - 1) // 2]
        offset = ((number - 1) % 2) * (page.rect.width / 2)
        box = fitz.Rect(offset+x0, y0, offset+x1, y1)
        pix = page.get_pixmap(matrix=fitz.Matrix(3, 3), clip=box)
        image = Image.frombytes('RGB', [pix.width,pix.height], pix.samples)
        bounds = ImageChops.difference(image,Image.new('RGB',image.size,'white')).getbbox()
        if bounds:
            image = image.crop((max(0,bounds[0]-6),max(0,bounds[1]-6),
                                min(image.width,bounds[2]+6),min(image.height,bounds[3]+6)))
        stream=io.BytesIO(); image.save(stream,format='PNG');content=stream.getvalue()
        (assets / name).write_bytes(content)
        manifest.append(dict(file=name, path=base+name, bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(), source_page=number,
            crop=[x0,y0,x1,y1]))
        return f'![Материал ФИПИ](/media/{base}{name})'

    # Printed-page coordinates after rotation. Conditions contain no answer keys.
    conditions = [
        (1,6,156,355), (2,6,360,438), (3,6,454,530),
        (4,7,50,157), (5,7,168,365), (6,7,375,545),
        (7,8,63,148), (8,8,159,225), (9,8,235,545),
        (10,9,53,275), (11,9,285,545),
        (12,10,55,152), (13,10,161,255), (14,10,260,555),
        (15,11,52,389), (16,11,398,485),
        (17,12,61,309), (18,12,318,545),
        (19,13,62,380), (20,14,54,335),
        (21,15,115,330), (22,15,425,515),
        (23,16,58,197), (24,16,205,297), (25,16,295,545),
        (26,17,58,167), (26,17,185,343), (26,17,365,495),
    ]
    reference_segments = {
        21:[(20,287,470.5)], 22:[(22,146,334)], 23:[(23,399,550)],
        24:[(25,137,550)], 25:[(28,254,550),(29,30,146)],
        26:[(31,157,550),(32,30,155)],
        27:[(34,220,550),(35,30,340)],
        28:[(38,197,550),(39,47,550),(40,30,147)],
    }
    criteria_segments = {
        21:[(20,470.5,550),(21,47,535)],
        22:[(22,334,550),(23,30,266)], 23:[(24,47,500)],
        24:[(26,57,550),(27,47,350)],
        25:[(29,146,550),(30,30,260)],
        26:[(32,155,550),(33,47,535)],
        27:[(35,340,550),(36,47,550),(37,47,435)],
        28:[(40,147,550),(41,47,475)],
    }
    keys = ['-5','16','20','6','124','32','3','240','13','32',
            '1,6','2','50','245','31','0,2','21','35','0,40,1','24']
    # Specific content tags only; broad per-type possibilities are not task tags.
    task_topics = [
        ['1.1.6'],['1.2.4'],['1.4.6','1.4.7','1.4.8'],['1.3.1','1.3.3'],
        ['1.1.6','1.2.4','1.4.4','1.4.6'],['1.3.6'],['2.1.8','2.1.9'],['2.2.5'],
        ['2.1.10','2.1.11','2.1.12'],['2.1.10','2.1.12'],['3.2.3','3.2.9'],
        ['3.3.4'],['3.6.2'],['3.1.9','3.1.11'],['3.5.1','3.5.2'],
        ['4.3.1','4.3.2'],['4.2.2'],['1.4.7','2.1.12','3.1.1','3.5.1','4.3.1'],
        ['3.2.2'],['3.2.5','3.2.6'],['3.2.3','3.2.6','3.2.10'],
        ['1.2.4','1.2.6','1.3.6'],['2.1.9','2.1.10'],['2.1.10','2.1.13','2.1.14'],
        ['3.2.4','3.2.6','3.2.7','3.3.3'],['1.1.7','1.4.3'],
        ['1.2.4','1.2.7','1.2.8'],['1.3.1','1.3.3','1.3.6'],
    ]
    tasks = []
    for order, (number,page,y0,y1) in enumerate(conditions, 1):
        example = order-25 if number==26 else None
        slug = f'fipi-phys-ege-2027-demo-{number}' + (f'-{example}' if example else '')
        description = render(f'condition-{order}.png',page,y0,y1)
        refs = reference_segments.get(order, [])
        criteria = criteria_segments.get(order, [])
        reference = '\n\n'.join(render(f'solution-{order}-{i}.png',p,a,b,x0=56 if order<=25 else 58)
                                for i,(p,a,b) in enumerate(refs,1))
        rubric = '\n\n'.join(render(f'criteria-{order}-{i}.png',p,a,b,x0=56 if order<=25 else 58)
                             for i,(p,a,b) in enumerate(criteria,1))
        answer = list(keys[order-1])+['']*(17-len(keys[order-1])) if order<=20 else ''
        tasks.append(dict(number=number,order=order,example=example,slug=slug,
            title=f'Демоверсия ЕГЭ 2027. Задание {number}'+(f' ({example})' if example else ''),
            description=description,correct_answer=answer,topic_codes=task_topics[order-1],
            reference_solution=reference,assessment_criteria=rubric,
            source_pages=sorted({page,*[p for p,_,_ in refs],*[p for p,_,_ in criteria]})))
    for page in [4,5]:
        render(f'reference-{page}.png',page,y0=30,y1=550)
    data=dict(version=1,exam_slug=catalog['exam_slug'],source_slug=catalog['source']['slug'],
        source_variant_slug='demo-2027',name='Демоверсия ЕГЭ 2027',
        source_demo_sha256=digest,source_representation='reviewed_pdf_fragments',
        task_count=28,max_primary=53,time_minutes=None,tasks=tasks,assets=manifest)
    dest=output/'physics_ege_2027_demo.json'
    dest.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'{dest}: {len(tasks)} tasks, {len(manifest)} assets')


if __name__ == '__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('source',type=Path)
    parser.add_argument('output',type=Path)
    args=parser.parse_args()
    prepare(args.source,args.output)
