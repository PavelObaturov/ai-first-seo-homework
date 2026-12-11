"""Report observed evidence separately from index status and uncertainty."""
from sources import index_status

def analyze_engine(engine,urls,known,source_meta,sitemap_set=None,sitemap_complete=False,
                   inspection=None,robots=None):
    rows=[]; inspection=inspection or {}
    for url in urls:
        present=url in known; row={'url':url}
        if engine=='google':
            row['был_показ_в_периоде']='да' if present else 'не найден в выборке'
            row['период_статистики']=source_meta['start_date']+' — '+source_meta['end_date']
            result=inspection.get(url)
            row['статус_индексации']=index_status(result) if result else 'Не установлено'
            status=(result or {}).get('response',{}).get('inspectionResult',{}).get('indexStatusResult',{})
            for key in ('coverageState','verdict','lastCrawlTime','googleCanonical','userCanonical'):
                row[key]=status.get(key,'')
            row['источник_статуса']='Google URL Inspection' if result else 'Нет проверки индекса'
            if result and result.get('http_status')!=200: row['ошибка']=result.get('error','Inspection unavailable')
        else:
            row['есть_в_списке_поиска']='да' if present else 'не найден в выборке'
            row['статус_индексации']='В списке Яндекса «в поиске»' if present else 'Не установлено'
            row['источник_статуса']='Сохранённая таблица Яндекс.Вебмастера'
        if sitemap_set is None: row['в_sitemap']='не проверено'
        elif url in sitemap_set: row['в_sitemap']='да'
        else: row['в_sitemap']='нет' if sitemap_complete else 'не найден в неполной карте'
        allowed=robots.allowed(url) if robots else None
        row['robots']='разрешён обход' if allowed is True else 'запрещён обход' if allowed is False else 'не установлено'
        if row['статус_индексации']=='Не установлено':
            row['следующее_действие']='Нужна отдельная проверка индексации'
        elif row['в_sitemap']=='нет':
            row['следующее_действие']='Проверить необходимость включения в sitemap'
        elif allowed is False:
            row['следующее_действие']='Проверить соответствие запрета обхода назначению URL'
        else: row['следующее_действие']='Оценить остальные условия страницы отдельно'
        rows.append(row)
    return rows
