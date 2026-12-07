# Keys.so API — карта эндпоинтов

Извлечено из https://apidoc.keys.so/ (OpenAPI-спека рядом: keysso_openapi.json).
База: `https://api.keys.so`, заголовок `X-Keyso-TOKEN`. Лимит 10 запросов/10 сек.
Стандартные параметры: `page`, `per_page`, `sort=field|asc`, `filter` (DSL: `=`, `!=`, `LIKE`, `STARTSWITH`, `ONE OF..DELIM..`, `>`, `<`).

## Анализ robots.txt
- `GET /robots/data` —  | domain*, date
- `GET /robots/dates` —  | domain*

## Групповые отчеты
- `GET /report/group/context/ads/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/context/ads/facts/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/context/ads/links/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/context/concurents/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/context/keywords/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/domains/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/list` —  | defaultP, defaultPP, defaultSort
- `GET /report/group/organic/concurents/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/organic/keywords/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/organic/sitepages/<rid>` —  | groupRid, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/group/state/<rid>` —  |
- `POST /report/group` —  |

## Дашборд
- `GET /report/simple/ai-comps/state` —  | domain*, base
- `GET /report/simple/domain_dashboard` —  | defaultBase, domain*
- `GET /report/simple/domain_dashboard/ai-answers` —  | defaultBase, domain*, limit
- `GET /report/simple/domain_dashboard/ai-concurents` —  | defaultBase, domain*, limit
- `GET /report/simple/keyword_dashboard` —  | defaultBase, keyword*

## Дзен
- `GET /zen/channel/new/top/publications` —  | forDay, defaultP, defaultPP, defaultSort
- `GET /zen/channel/publications` —  | channel*, defaultP, defaultPP, defaultSort
- `GET /zen/dashboard` —  | channel*
- `GET /zen/top/channels` —  | defaultP, defaultPP, defaultSort

## Запросы
- `GET /report/simple/similarkeys` —  | defaultBase, defaultKeywords, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /tools/extended_keywords/<uid>` —  | uid*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /tools/extended_keywords/state/<uid>` —  | uid*
- `GET /tools/keywords_by_list/<uid>` —  | uid*, defaultP, defaultPP, defaultSort, defaultFilter
- `POST /report/system_keywords` —  | strict*, hideadult*, page, defaultSort
- `POST /tools/check-top` —  | defaultBase
- `POST /tools/check-top-concurents-domains` —  | defaultBase
- `POST /tools/check-top-concurents-urls` —  | defaultBase
- `POST /tools/combine` —  |
- `POST /tools/compare` —  |
- `POST /tools/delete_double` —  |
- `POST /tools/extended_keywords` —  |
- `POST /tools/history-serp?base=msk` —  | defaultBase
- `POST /tools/keywords_by_list` —  |
- `POST /tools/suggest` —  |
- `POST /tools/unique` —  |

## Кластеризатор
- `DELETE /clustering/<uid>` —  | clusterUid
- `GET /clustering/list` —  | isMain, defaultP, defaultPP, defaultSort
- `GET /clustering/node/<uid>` —  | clusterUid
- `GET /clustering/node/<uid>/<id>/keywords` —  | clusterUid, clusterId, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /clustering/state/<uid>` —  | clusterUid
- `POST /clustering` —  |
- `POST /clustering/<uid>/build` —  | clusterUid
- `POST /clustering/<uid>/import/list` —  | clusterUid
- `POST /clustering/node/<uid>/<id>/keywords` —  | clusterUid, clusterId

## Контекстная реклама
- `GET /report/simple/context/ads/` —  | defaultBase, defaultDomain, full, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/context/ads/facts` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/context/ads/links` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/context/concurents` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/context/keywords` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/context/keywords/byads` —  | defaultBase, defaultDomain, defaultAdsId, defaultP, defaultPP, defaultSort, defaultFilter

## Лимиты
- `GET /limits/all` —  |

## Мои проекты
- `GET /projects` —  |
- `GET /projects/competitors` —  | projectId
- `GET /projects/recommended-competitors` —  | defaultDomain
- `POST /projects` —  |
- `POST /projects/competitors/compare` —  |
- `POST /projects/delete` —  |

## Мониторинг позиций
- `DELETE /monitoring/<id>` —  |
- `GET /monitoring` —  | search, defaultP, defaultPP, defaultSort
- `GET /monitoring/<id>/dates` —  | searchSettingsQuery
- `GET /monitoring/<id>/entity` —  |
- `GET /monitoring/<id>/limits` —  | aids[], searchSettingsQuery, scrape_ai_answers
- `GET /monitoring/<id>/report` —  | dateFrom*, dateTo*, searchSettingsQuery, aids, search, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /monitoring/<id>/report-chart` —  | dateFrom*, dateTo*, searchSettingsQuery, aids, search, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /monitoring/<id>/report-compare` —  | searchSettingsQuery, aids, dateFrom*, dateTo*, search, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /monitoring/state` —  | ids[]*
- `PATCH /monitoring/<id>` —  |
- `POST /monitoring` —  |
- `POST /monitoring/<id>/link-words` —  |
- `POST /monitoring/<id>/start` —  |

## Онлайн парсер Wordstat
- `DELETE /wordstat/delete-project` —  |
- `DELETE /wordstat/delete-words` —  |
- `GET /wordstat/get-project-status` —  | id
- `GET /wordstat/get-projects-completed` —  | ids
- `GET /wordstat/list` —  | isMain, defaultP, defaultPP, defaultSort
- `GET /wordstat/report` —  | projectId*, full, defaultP, defaultPP, defaultSort
- `POST /wordstat/<id>/update-project` —  |
- `POST /wordstat/<id>/update-words` —  |
- `POST /wordstat/create-project` —  |

## Онлайн парсер выдачи
- `DELETE /serp/<id>` —  |
- `GET /serp` —  | isMain, defaultP, defaultPP, defaultSort
- `GET /serp/<id>` —  | searchEngine, organic, context, wizard, word, limit
- `GET /serp/<id>/competitor-domains` —  | defaultP, defaultPP, organic, context
- `GET /serp/<id>/competitor-pages` —  | defaultP, defaultPP, organic, context, paramsGET
- `GET /serp/<id>/csv` —  | searchEngine, organic, context, wizard, word
- `GET /serp/<id>/status` —  |
- `POST /serp` —  |
- `POST /serp/<id>/update` —  |

## Органическая выдача
- `GET /report/simple/ai-answers/state` —  | defaultBase, defaultDomain
- `GET /report/simple/organic/ai-answers` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/ai-concurents` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/concurent_pages` —  | defaultBase, defaultDomain, defaultPageUrl, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/concurents` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter, topPositions
- `GET /report/simple/organic/keywords` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter, url, includeSubLevels
- `GET /report/simple/organic/keywords/bypage` —  | defaultBase, defaultDomain, defaultPageUrl, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/lost_keywords` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/lost_pages` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/sitepages` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/organic/sitepages/withkeys` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter

## Реклама
- `GET /report/ads/rsya` —  | groupingBy, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/ads/rsya/domains/<domain>` —  | domain*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/direct/ads` —  | defaultBase, kid*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/direct/domain` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/domain_ad_history` —  | defaultBase, domain*

## Сайты
- `GET /report/compare?view=backlinks` —  | defaultBase, view, incl*, excl*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/compare?view=context` —  | defaultBase, view, incl*, excl*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/compare?view=organic` —  | defaultBase, view, incl*, excl*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/owner/subdomains` —  | defaultBase, id*, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/top_domain_visibility` —  | defaultBase, defaultDomain, defaultP, defaultPP, defaultSort
- `GET /tools/concurents_by_keywords/<uid>` —  | view, defaultUid, defaultBase, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /tools/concurents_by_keywords/state/<uid>` —  | clusterUid
- `GET /tools/dictionary-by-pages/<uid>` —  | defaultBase
- `GET /tools/dictionary-by-pages/state/<uid>` —  | clusterUid
- `GET /tools/dictionary-ext-by-page/<uid>` —  | defaultBase
- `GET /tools/dictionary-ext-by-page/state/<uid>` —  | clusterUid
- `GET /tools/keywords_by_pages/pages/<uid>` —  | defaultUid, defaultBase, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /tools/keywords_by_pages/weight/<uid>` —  | defaultUid, defaultBase, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /tools/site-themes` —  | site*, minWs, maxWs, minWsk, maxWsk, minPos, maxPos, qbyUrl, words, like, notLike, defaultBase, defaultP, defaultPP, defaultSort, defaultFilter
- `POST /report/simple/links/domains-batch` —  | defaultBase
- `POST /tools/concurents_by_keywords` —  |
- `POST /tools/dictionary-by-pages` —  |
- `POST /tools/dictionary-ext-by-page` —  |
- `POST /tools/domains-batch` —  | defaultBase
- `POST /tools/keywords_by_pages` —  |

## Ссылки
- `GET /report/simple/links/backlinks` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/backlinks-anchor` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/backlinks-domains` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/backlinks-domains?view=domain` —  | view*, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/backlinks-ip` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/backlinks-ip/subnet` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/outlinks` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/outlinks-domains` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/outlinks-domains?view=domain` —  | view*, defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter
- `GET /report/simple/links/pages` —  | defaultDomain, defaultP, defaultPP, defaultSort, defaultFilter

## Трекер ИИ
- `DELETE /ai_tracker/<id>` —  |
- `DELETE /ai_tracker/<id>/competitors` —  |
- `DELETE /ai_tracker/<id>/prompts` —  |
- `DELETE /ai_tracker/<id>/prompts/group` —  |
- `GET /ai_tracker` —  | search, defaultP, defaultPP
- `GET /ai_tracker/<id>/chart` —  | date_from, date_to, systems, groups
- `GET /ai_tracker/<id>/competitors` —  | search, date_main, date_prev, defaultP, defaultPP, filter, type, encoding
- `GET /ai_tracker/<id>/dates` —  | systems, groups
- `GET /ai_tracker/<id>/entity` —  |
- `GET /ai_tracker/<id>/mentions` —  | search, last, systems, groups, defaultP, defaultPP, defaultFilter
- `GET /ai_tracker/<id>/prompt` —  | prompt_id*, date*
- `GET /ai_tracker/<id>/report` —  | date_from, date_to, systems, groups, search, defaultP, defaultPP, defaultFilter
- `GET /ai_tracker/<id>/sources` —  | date_from, date_to, systems, groups, view, search, defaultP, defaultPP, defaultFilter, defaultSort
- `GET /ai_tracker/<id>/sources/chart` —  | date_from, date_to, systems, groups, view, hashes, domains
- `GET /ai_tracker/state` —  | ids[]*
- `PATCH /ai_tracker/<id>` —  |
- `POST /ai_tracker` —  |
- `POST /ai_tracker/<id>/competitors` —  |
- `POST /ai_tracker/<id>/prompts` —  |
- `POST /ai_tracker/<id>/prompts/group` —  |
- `POST /ai_tracker/<id>/start` —  |
- `POST /ai_tracker/competitors` —  |
- `POST /ai_tracker/prompts` —  |
