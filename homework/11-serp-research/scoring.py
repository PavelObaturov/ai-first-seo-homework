"""Deterministic author weights. Missing evidence remains unknown, not zero."""
from semantic import _lemmas

A_WEIGHTS=[5,10,25,10,5,10,15,10,10]
B_WEIGHTS=[40,25,20,15]
C_WEIGHTS={1:10,2:10,3:10,6:15,7:10,8:10,9:10,10:5,12:10,13:5,14:5}


def category(parts):
    total=sum(part['weight'] for part in parts)
    assert total==100
    known=sum(part['weight']*part['fraction'] for part in parts if part['fraction'] is not None)
    unknown=sum(part['weight'] for part in parts if part['fraction'] is None)
    return dict(score=round(known,6) if not unknown else None,
                known_points=round(known,6),unknown_weight=unknown,
                possible_range=[round(known,6),round(known+unknown,6)],parts=parts)


def score(audit):
    zones=audit['zones']; fractions=audit['fractions']; lemma=audit['main_lemma']
    first3=_lemmas(zones['title'],False)[:3]
    h1=_lemmas(zones['h1'],False)
    a_values=[float(audit['title_count']==1 and bool(zones['title'])),float(35<=len(zones['title'])<=65),
              fractions['title_top5'],float(lemma in first3) if lemma else None,
              float(bool(zones['description'])),float(140<=len(zones['description'])<=160),fractions['description_top3'],
              float(audit['h1_count']==1 and bool(zones['h1'])),
              float(lemma in h1 and zones['h1'].casefold()!=zones['title'].casefold()) if lemma else None]
    a_names=['Title есть и один','Title35–65','Леммы title ТОПа','Главная лемма в первых3словах',
             'Description есть','Description140–160','Подсветки в Description','H1 есть и один','Главная лемма в H1 и не дубль Title']
    b_values=[fractions['core'],fractions['highlights'],fractions['bigrams'],fractions['headings']]
    b_names=['Покрытие ядра','Подсветки ТОПа','Биграммы ТОПа','Леммы ядра в H2/H3']
    def parts(names,weights,values):
        return [dict(name=name,weight=weight,fraction=value,points=round(weight*value,6) if value is not None else None) for name,weight,value in zip(names,weights,values)]
    a=category(parts(a_names,A_WEIGHTS,a_values))
    b=category(parts(b_names,B_WEIGHTS,b_values))
    checks={check['id']:check for check in audit['checks']}
    c=category([dict(name=checks[number]['name'],check_id=number,weight=weight,
                     fraction=checks[number]['formal_fraction'],
                     points=round(weight*checks[number]['formal_fraction'],6) if checks[number]['formal_fraction'] is not None else None)
                for number,weight in C_WEIGHTS.items()])
    complete=all(item['score'] is not None for item in (a,b,c))
    return dict(rule_version=audit['rule_version'],A=a,B=b,C=c,
                overall=round(sum(item['score'] for item in (a,b,c))/3,6) if complete else None,
                overall_possible_range=[round(sum(item['possible_range'][index] for item in (a,b,c))/3,6) for index in (0,1)],
                interpretation='Формальная учебная шкала автора. Не оценка вероятности попадания в поиск/ИИ-ответ.',
                semantic_review_pending=any(check['semantic_review_required'] for check in audit['checks']))
