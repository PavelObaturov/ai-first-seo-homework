"""Render measured facts and bounded suggestions. No invented TOP or company facts."""
import html
import json

STATUS={'pass':'Формально выполнено','fail':'Формальный критерий не выполнен',
        'review':'Нужна смысловая проверка','unknown':'Недостаточно данных','not_applicable':'Не требуется по имеющемуся ядру'}


def number(value):
    return 'недостаточно данных' if value is None else f'{value:.2f}'


def candidate_titles(audit):
    # Only already confirmed words of the actual title. No price, city, promise or feature is added.
    current=audit['zones']['title'].strip()
    candidates=[]
    for title in (current,current.rstrip('.! ')):
        if title and title not in [item['text'] for item in candidates]:
            candidates.append(dict(text=title,chars=len(title),basis='Текущий сохранённый Title; это не рекомендация ТОПа',
                                   author_submission_60_65=60<=len(title)<=65))
    return candidates


def markdown_report(result):
    lines=[f"# Title и H1: рекомендации — {result['url']}",
           f"Разбор: {result['created_at']}. HTML: {result['page']['captured_at']}.",
           f"Ядро: {len(result['core']['queries'])} запросов. Показатели источников и периоды сохранены раздельно.",
           '', 'Баллы ниже относятся к формальной шкале курса. Это не оценка вероятности роста позиций.', '']
    if any(data['serp'].get('dataset_kind')=='test_fixture' for data in result['engines'].values()):
        lines += ['УЧЕБНЫЙ ПРИМЕР: выдача синтетическая, это не измерение сайта или поисковиков.', '']
    for source,status in result['core']['source_status'].items():
        lines.append(f"Источник {source}: {status['state']}; строк {len(status.get('rows',[]))}.")
        if status.get('message'):
            lines.append(status['message'])
    for engine,data in result['engines'].items():
        audit,context,scores=data['audit'],data['serp'],data['score']
        lines += ['',f"# {'Google' if engine=='google' else 'Яндекс'}",'',
            f"Метатеги: {number(scores['A']['score'])}. Вхождения: {number(scores['B']['score'])}. Snippet-ready: {number(scores['C']['score'])}. Общий: {number(scores['overall'])}.",
            '', '## Текущее состояние страницы',
            f"Title ({len(audit['zones']['title'])} знаков): {audit['zones']['title']}",
            f"H1: {audit['zones']['h1']}",
            f"Description ({len(audit['zones']['description'])} знаков): {audit['zones']['description']}",
            '', '## Что говорит ТОП']
        if context['complete_for_core']:
            lines += [f"Прочитано конкурентных документов: {len(context['rows'])}. Исключено своих: {context['own_domain_excluded']}.",
                      'Леммы title: '+', '.join(context.get('top_title_lemmas') or []),
                      'Наблюдённые подсветки: '+', '.join(context.get('top_highlights') or [])]
        else:
            lines += ['Недостаточно данных: нет полного сопоставимого набора сохранённой выдачи. Платные запросы не выполнялись.']
        lines += ['', '## Разрыв: частотное в ТОПе, отсутствующее у нас']
        lines += ['Недостаточно данных для рекомендаций по конкурентному словарю.'] if not context['complete_for_core'] else [json.dumps([row for row in audit['checks'][4]['evidence'] if not row['found']],ensure_ascii=False)]
        lines += ['', '## Чек-лист snippet-ready / AEO / GEO', '', '| № | Проверка | Статус | Что установлено |','|---|---|---|---|']
        for check in audit['checks']:
            fact=check.get('missing') or ('Формальная доля: '+str(round(check['formal_fraction'],3)) if check['formal_fraction'] is not None else 'Нет данных')
            lines.append(f"| {check['id']} | {check['name']} | {STATUS[check['status']]} | {fact.replace('|','/')} |")
        lines += ['', '## Рекомендации',
            'Ниже — предложения по доступным фактам. Нужные слова и коммерческие обещания не добавляются без подтверждения.',
            'Проверить содержательный ответ для запросов ядра, которые не обнаружены формальным счётчиком:']
        missing=[row['keyword'] for row in audit['core_phrase_rows'] if not row['found']]
        lines += ['- '+query for query in missing] or ['Формальный счётчик обнаружил все фразы; смысловое покрытие этим не доказано.']
        lines += ['Варианты на основе текущего Title (не расширять до60–65знаков ради самого счётчика):']
        lines += [f"- {item['text']} ({item['chars']} знаков)." for item in candidate_titles(audit)]
        lines += [f"H1 для проверки по текущей странице: {audit['zones']['h1']}",
                  'Черновики FAQ не сформированы: без вопросов PAA и подтверждённых ответов они были бы домыслом.'] if not context.get('paa_questions') else ['PAA сохранены в данных. Ответы требуют подтверждённых фактов компании; автоматических утверждений о компании нет.']
    lines += ['', '## Прогресс',json.dumps(result.get('progress') or {'state':'Первый сохранённый разбор; сравнение ещё не выполнялось'},ensure_ascii=False,indent=2),
              '', '## Ограничения',
              'Чтение сохранённого HTML не проверяет текущую страницу, JavaScript или попадание в индекс. Пороги и веса — из курса; наши трактовки перечислены в LOCAL_ADAPTATIONS.md.']
    return '\n'.join(lines)+'\n'


def html_report(result):
    e=html.escape
    parts=['<!doctype html><html lang="ru"><meta charset="utf-8"><title>Анализ страницы</title><style>body{font:17px/1.5 Arial,sans-serif;color:#1b2534;max-width:1150px;margin:35px auto;padding:0 24px;background:#f7f8fa}h1{font-size:29px}h2{font-size:23px}section{background:white;padding:24px;margin:20px 0;border:1px solid #dce1e8;border-radius:12px}table{width:100%;border-collapse:collapse}th,td{text-align:left;vertical-align:top;padding:10px;border-bottom:1px solid #e2e6ec}th{background:#edf1f5}.unknown,.review{color:#875000}.fail{color:#ad2430}summary{cursor:pointer;font-weight:bold}pre{white-space:pre-wrap;word-break:break-word;font-size:14px}small{color:#596579}a{color:#1760a0}.meta{overflow-wrap:anywhere}</style><body>',
           '<h1>Анализ страницы</h1><p class="meta">'+e(result['url'])+'</p>',
           '<p>HTML-снимок: '+e(str(result['page']['captured_at']))+'. Ядро: '+str(len(result['core']['queries']))+' запроса.</p>',
           '<p><a href="report.xlsx">Таблицы Excel</a> · <a href="recommendations.md">Текстовый отчёт</a> · <a href="analysis.json">Все факты и расчёты</a></p>']
    if any(data['serp'].get('dataset_kind')=='test_fixture' for data in result['engines'].values()):
        parts += ['<section><b>Учебный пример. Выдача синтетическая; это не измерение сайта или поисковиков.</b></section>']
    for engine,data in result['engines'].items():
        audit,scores=data['audit'],data['score']
        parts += ['<section><h2>'+('Google' if engine=='google' else 'Яндекс')+'</h2>',
                  '<p>Формальная шкала курса. Общий балл: <b>'+e(number(scores['overall']))+'</b>.</p>',
                  '<p>Title: '+e(audit['zones']['title'])+'<br>H1: '+e(audit['zones']['h1'])+'</p>',
                  '<p>Выдача: '+('сохранённый пакет' if data['serp']['complete_for_core'] else 'недостаточно данных; платных запросов нет')+'</p>',
                  '<table><thead><tr><th>№</th><th>Проверка</th><th>Статус и факты</th></tr></thead><tbody>']
        for check in audit['checks']:
            evidence=e(json.dumps(check['evidence'],ensure_ascii=False,indent=2))
            parts += [f'<tr><td>{check["id"]}</td><td>{e(check["name"])}</td><td class="{check["status"]}">{e(STATUS[check["status"]])}',
                      '<div>'+e(check.get('missing') or '')+'</div><details><summary>Посмотреть факты</summary><pre>'+evidence+'</pre></details></td></tr>']
        parts += ['</tbody></table><details><summary>Расчёт и неизвестные показатели</summary><pre>'+e(json.dumps(scores,ensure_ascii=False,indent=2))+'</pre></details></section>']
    progress=result.get('progress')
    if progress:
        parts += ['<section><h2>Сравнение с предыдущим запуском</h2>']
        if progress['basis_changed']:
            parts += ['<p>Изменилась основа сравнения: '+e(', '.join(progress['basis_changed']))+'. Изменение баллов не объявляется результатом правки сайта.</p>']
        else:
            parts += ['<p>Ядро, выдача и правила совпадают с предыдущим запуском. Сравнение относится к сохранённым входам.</p>']
        parts += ['<p>HTML изменился: '+('да' if progress['page_changed'] else 'нет')+'.</p></section>']
    parts += ['<section><h2>Источники и ограничения</h2><p>Совпадения лемм не доказывают полезность текста. Нужные смысловые проверки выделены отдельно. Источники Google и Яндекса не подменяют друг друга.</p><pre>',
              e(json.dumps({key:{'state':value['state'],'rows':len(value.get('rows',[])),'message':value.get('message')} for key,value in result['core']['source_status'].items()},ensure_ascii=False,indent=2)),
              '</pre></section></body></html>']
    return ''.join(parts)
