"""Prepare the supplied open variant, preserving source layout and provenance."""
import argparse
import hashlib
import io
import json
from pathlib import Path

import pymupdf as fitz
from PIL import Image, ImageChops, ImageDraw, ImageFont


def prepare(folder, output):
    source=folder/'Fizika_EGE-2026_Otkrytyj_variant_FIPI.pdf'
    answers=folder/'Fizika_EGE-2026_Otkrytyj_variant_FIPI_otvety.pdf'
    expected={'variant':'f4a2f6f769fc230c8bbfa2766f0a800f571ec6e22d71fef7551137c9949d3a62',
              'answers':'1ed357125106ef33109e38c1e631571e87a628ece1c87bd93859ccba5136aea2'}
    for key,path in [('variant',source),('answers',answers)]:
        if hashlib.sha256(path.read_bytes()).hexdigest()!=expected[key]:
            raise ValueError(f'Unreviewed {key} PDF')
    output.mkdir(parents=True,exist_ok=True);assets=output/'assets';assets.mkdir(exist_ok=True)
    base='tasks/phys-ege-2026/open-var-2026/'
    pdf=fitz.open(source);manifest=[]

    def save(name,content,**metadata):
        (assets/name).write_bytes(content)
        manifest.append(dict(file=name,path=base+name,bytes=len(content),
            sha256=hashlib.sha256(content).hexdigest(),**metadata))
        return f'![Материал задания](/media/{base}{name})'

    def crop(name,page,side,y0,y1,x0=25,x1=398):
        sheet=pdf[page-1];off=side*sheet.rect.width/2
        pix=sheet.get_pixmap(matrix=fitz.Matrix(3,3),clip=fitz.Rect(off+x0,y0,off+x1,y1))
        im=Image.frombytes('RGB',[pix.width,pix.height],pix.samples)
        bounds=ImageChops.difference(im,Image.new('RGB',im.size,'white')).getbbox()
        if bounds:im=im.crop((max(0,bounds[0]-6),max(0,bounds[1]-6),min(im.width,bounds[2]+6),min(im.height,bounds[3]+6)))
        stream=io.BytesIO();im.save(stream,format='PNG')
        return save(name,stream.getvalue(),source_pdf_page=page,side=side,crop=[x0,y0,x1,y1])

    # Source conditions; the separate supplied answer sheet is never attached publicly.
    regions=[(2,1,165,330),(2,1,342,535),
        (3,0,65,165),(3,0,180,270),(3,0,284,530),(3,1,65,380),(3,1,394,485),
        (4,0,65,165),(4,0,180,515),(4,1,65,300),(4,1,313,395),(4,1,406,535),
        (5,0,65,228),(5,0,235,535),(5,1,53,230),(5,1,240,308),(5,1,317,540),
        (6,0,55,229),(6,0,230,535),(6,1,68,370),
        (7,0,134,270),(7,0,354,430),(7,0,440,530),
        (7,1,65,165),(7,1,183,285),(7,1,301,450)]
    descriptions=[crop(f'condition-{n}.png',*region) for n,region in enumerate(regions,1)]
    for name,region in [('reference-1.png',(1,1,50,535)),('reference-2.png',(2,0,65,260))]:
        crop(name,*region,x0=40)
    save('open-var-2026.pdf',source.read_bytes(),kind='original_pdf')

    # Code-native explanatory diagrams, available only with the written solutions.
    def diagram(name,draw):
        im=Image.new('RGB',(900,550),'white');painter=ImageDraw.Draw(im)
        try:painter.font=ImageFont.truetype('arial.ttf',22)
        except OSError:painter.font=ImageFont.truetype('DejaVuSans.ttf',22)
        draw(painter);stream=io.BytesIO();im.save(stream,format='PNG')
        return save(name,stream.getvalue(),kind='site_solution_diagram')
    def pv(draw):
        origin=(110,450);scale=110
        def point(v,p):return (origin[0]+v*scale,origin[1]-p*scale)
        draw.line([(80,450),(820,450)],fill='black',width=3);draw.line([(110,490),(110,45)],fill='black',width=3)
        draw.text((805,462),'V',fill='black');draw.text((80,35),'p',fill='black')
        curve=[point(1+i/100,3/(1+i/100)) for i in range(201)]
        draw.line(curve,fill='#255ca6',width=4)
        draw.line([point(1,1),point(1,3)],fill='#255ca6',width=4)
        draw.line([point(3,1),point(1,1)],fill='#255ca6',width=4)
        for n,v,p in [(1,1,1),(2,1,3),(3,3,1)]:
            x,y=point(v,p);draw.ellipse((x-5,y-5,x+5,y+5),fill='black');draw.text((x+10,y-20),str(n),fill='black')
        for n in [1,3]:
            x,y=point(n,0);draw.text((x-5,y+10),f'{n} V0',fill='black')
            x,y=point(0,n);draw.text((x-55,y-6),f'{n} p0',fill='black')
        draw.polygon([(220,210),(210,228),(230,228)],fill='#255ca6')
        x,y=point(1.8,3/1.8);draw.polygon([(x+10,y+10),(x-9,y+7),(x+3,y-9)],fill='#255ca6')
        draw.polygon([(310,340),(329,330),(329,350)],fill='#255ca6')
    pv_image=diagram('solution-21-pv.png',pv)
    def rays(draw):
        draw.line([(65,275),(850,275)],fill='black',width=2)
        lens=430;screen=630;virtual=310;source_x=130
        draw.line([(lens,105),(lens,445)],fill='#255ca6',width=4)
        draw.line([(screen,55),(screen,495)],fill='black',width=3)
        draw.text((lens-35,470),'линза',fill='black');draw.text((screen-25,510),'экран',fill='black')
        draw.text((virtual-45,305),'изображение',fill='black');draw.text((source_x-65,245),'источник',fill='black')
        draw.ellipse((source_x-5,270,source_x+5,280),fill='black')
        for sign in [-1,1]:
            at_lens=275+sign*80;at_screen=275+sign*80*(1+10/6)
            draw.line([(source_x,275),(lens,at_lens),(screen,at_screen)],fill='#b54332',width=3)
            # Backward extension of each refracted ray to the virtual image.
            for i in range(0,100,10):
                x1=virtual+(lens-virtual)*i/100;x2=virtual+(lens-virtual)*(i+5)/100
                y1=275+(at_lens-275)*i/100;y2=275+(at_lens-275)*(i+5)/100
                draw.line([(x1,y1),(x2,y2)],fill='#888888',width=2)
    ray_image=diagram('solution-25-rays.png',rays)

    solutions={
      21:r'''По графику: $1=(T_0,V_0)$, $2=(3T_0,V_0)$, $3=(3T_0,3V_0)$. Обозначим $p_0=RT_0/V_0$.
Из $pV=RT$ получаем $p_1=p_3=p_0$, $p_2=3p_0$. На диаграмме $p$–$V$: 1→2 — вертикальный отрезок при $V=V_0$; 2→3 — изотерма $pV=3RT_0$; 3→1 — горизонтальный отрезок при $p=p_0$.
Работа газа при изотермическом расширении $A_{23}=3RT_0\ln3$. Работа внешних сил при изобарном сжатии $A_{\mathrm{вн},31}=p_0(3V_0-V_0)=2RT_0$.
Следовательно, $A_{23}>A_{\mathrm{вн},31}$. Это видно и по площадям: изотерма на всём интервале $V_0<V<3V_0$ выше горизонтальной прямой $p=p_0$.
''' + '\n\n'+pv_image,
      22:r'''В горизонтальном направлении внешним импульсом за короткое время выстрела пренебрегаем: лёд очень гладкий. До выстрела импульс системы равен нулю.
По закону сохранения импульса $MV+mv=0$. Поэтому $|V|=mv/M=0{,}03\cdot360/120=0{,}09$ м/с.
Сани движутся в сторону, противоположную направлению выстрела.''',
      23:r'''До включения тока сумма натяжений нитей равна $mg$. Чтобы натяжение каждой нити уменьшилось вдвое, сила Ампера должна быть направлена вверх и равна $mg/2$.
При перпендикулярности проводника магнитному полю $F_A=BIl$. Условие равновесия: $mg/2+BIl=mg$.
Отсюда $I=(m/l)g/(2B)=0{,}01\cdot10/(2\cdot0{,}010)=5$ А. Направление тока выбирается по правилу левой руки так, чтобы сила Ампера была направлена вверх.''',
      24:r'''У поверхности Земли зонд удерживают направленной вниз силой $F=1000$ Н. Поэтому сила Архимеда $F_{A0}=mg+F=20\cdot10+1000=1200$ Н.
На высоте установившегося равновесия $F_{A1}=mg=200$ Н. По закону Архимеда и условию $V_1=2V_0$:
$\rho_1/\rho_0=(F_{A1}/F_{A0})(V_0/V_1)=1/12$.
Для окружающего воздуха $\rho=p\mu/(RT)$. Температуры в кельвинах: $T_0=290$ К, $T_1=230$ К. Следовательно,
$p_1=p_0(\rho_1/\rho_0)(T_1/T_0)=10^5\cdot230/(12\cdot290)\approx6{,}61\cdot10^3$ Па.
Ответ: приблизительно 6,6 кПа. Использована модель идеального газа для окружающего воздуха с неизменной молярной массой.''',
      25:r'''Фокусное расстояние $f=1/D=-0{,}10$ м. Источник находится на расстоянии $a=1{,}5|f|=0{,}15$ м.
Из формулы тонкой линзы $1/f=1/a+1/b$ получаем $b=-0{,}06$ м: изображение мнимое и расположено в 6 см перед линзой.
Крайние лучи проходят через края открытой части линзы радиусом $r=5$ см; их обратные продолжения пересекаются в мнимом изображении. По подобию треугольников радиус пятна на экране $R/r=(|b|+L)/|b|$, где $L=10$ см.
Диаметр $d=2R=2\cdot5\cdot(6+10)/6\approx26{,}7$ см.
'''+'\n\n'+ray_image,
    }
    solutions={number:text.replace(chr(92)*2,chr(92)) for number,text in solutions.items()}
    criteria={
      21:'''3 балла: верно определены процессы и давления, построен правильный p–V-график с направлением обхода и обосновано сравнение работ.
2 балла: сравнение работ обосновано верно, но есть отдельный недочёт в графике/обозначениях; либо график верен, а обоснование сравнения неполно.
1 балл: верно определены процессы или получены существенные правильные элементы графика/сравнения, но полного обоснования нет.
0 баллов: отсутствуют содержательно правильные элементы решения.''',
      22:'''2 балла: обоснован закон сохранения импульса, записано уравнение и получен ответ 0,09 м/с с единицами измерения.
1 балл: закон и уравнение записаны верно, но есть ошибка вычисления/единиц или решение не завершено.
0 баллов: нет верного физического уравнения; один числовой ответ без решения не оценивается.''',
      23:'''2 балла: обосновано уменьшение суммарного натяжения до mg/2, сила Ампера направлена вверх, записаны F_A=BIl и условие равновесия; получен ответ 5 А.
1 балл: присутствует верная физическая основа решения, но допущен один существенный недочёт или ошибка расчёта/единиц.
0 баллов: физическая основа решения отсутствует либо ошибочна; один ответ без решения не оценивается.''',
      24:'''3 балла: записаны оба условия равновесия и закон Архимеда, получено отношение плотностей 1/12, использовано уравнение идеального газа для воздуха и найдено давление около 6,6 кПа.
2 балла: все необходимые физические соотношения верны, но есть вычислительная ошибка, ошибка единиц или неполнота обозначений.
1 балл: есть существенная верная часть решения (например, силы Архимеда и отношение плотностей), но не хватает одного необходимого соотношения или завершения.
0 баллов: существенных верных элементов нет; один ответ без решения не оценивается.''',
      25:'''3 балла: найдено мнимое изображение в 6 см перед линзой, показаны крайние лучи и их обратные продолжения, применено подобие треугольников и получен диаметр около 26,7 см.
2 балла: физический способ решения верен, но есть ошибка расчёта/единиц или отдельный недочёт в рисунке.
1 балл: правильно применена формула линзы или верно построены крайние лучи, но решение существенно не завершено.
0 баллов: существенных верных элементов нет; один ответ без решения не оценивается.''',
    }
    reuse={5:'fipi-phys-ege-2027-demo-5',7:'fipi-phys-ege-2027-demo-7',
           14:'fipi-phys-ege-2027-demo-14',16:'fipi-phys-ege-2027-demo-16',
           17:'fipi-phys-ege-2027-demo-17',26:'fipi-phys-ege-2027-demo-26-2'}
    keys=['-16','250','48','0,01','124','12','3','2200','245','11','3','4','1','245','31','0,2','21','35','0,180,02','15']
    topics=[['1.1.6'],['1.2.7'],['1.4.3'],['1.3.6'],['1.1.6','1.2.4','1.4.4','1.4.6'],
       ['1.5.1'],['2.1.8','2.1.9'],['2.2.7'],['2.1.16','2.2.4','2.2.5'],['2.1.9','2.1.12'],
       ['3.1.2'],['3.4.6'],['3.6.7','3.6.8'],['3.1.9','3.1.11'],['3.3.4'],['4.3.1','4.3.2'],
       ['4.2.2'],['1.4.6','2.2.5','3.1.2','3.5.5','4.3.2'],['3.2.1'],['2.1.9'],
       ['2.1.10','2.1.12','2.2.6'],['1.4.3'],['1.2.4','3.3.3'],
       ['1.3.6','2.1.10'],['3.6.6','3.6.7','3.6.8'],['1.2.4','1.2.7','1.2.8']]
    rows=[]
    for n,description in enumerate(descriptions,1):
        rows.append(dict(number=n,slug=f'fipi-phys-ege-2026-open-{n}',reuse_slug=reuse.get(n),
           title=f'Открытый вариант ФИПИ 2026. Задание {n}',description=description,
           correct_answer=list(keys[n-1])+['']*(17-len(keys[n-1])) if n<=20 else {},
           topic_codes=topics[n-1],source_pdf_page=regions[n-1][0],
           reference_solution=solutions.get(n,''),
           assessment_criteria=('Учебные критерии самооценки сайта; не официальные критерии ФИПИ.\n\n'+criteria[n]) if n in criteria else ''))
    data=dict(version=1,exam_slug='phys-ege-2026',name='Открытый вариант ФИПИ 2026',
        variant_slug='physics-ege-2026-open-var',source_slug='fipi-phys-ege-2026-open',source_variant_slug='open-var-2026',
        source_document='Открытый вариант ФИПИ 2026, предоставленный PDF; классификация позиций по фактическому содержанию этого варианта.',
        source_sha256=expected,answer_sheet_publisher_verified=False,task_count=26,max_primary=45,time_minutes=235,
        tasks=rows,assets=manifest)
    path=output/'physics_ege_2026_open.json';path.write_text(json.dumps(data,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(f'{path}: 26 tasks ({len(reuse)} reused), {len(manifest)} assets')


if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('folder',type=Path);parser.add_argument('output',type=Path)
    args=parser.parse_args();prepare(args.folder,args.output)
