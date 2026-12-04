> Локальная версия24.11.2026: этот текст описывает оригинал курса. Фактический ограниченный режим — LOCAL_ADAPTATIONS.md и run.py --help; платный сбор/браузер из этих примеров не включены.

# Скилл: Краулер (Selenium)

## Назначение
Обход сайтов, где контент строится JavaScript'ом. Многопоточно: пул из 4 браузеров (по умолчанию), обход по внутренним ссылкам, HTML-кэш, манифест.

## Архитектура
- `run.py` — CLI; обход «волнами»: фронтир раздаётся `ThreadPoolExecutor`, ссылки со страниц образуют следующую волну; манифест в CSV.
- `crawler.py`:
  - `DriverPool` — один драйвер на поток-воркер (`threading.local`); браузер не потокобезопасен, делить один драйвер между потоками нельзя. С `--rotate-browsers` воркеры получают Chrome/Firefox по счётчику. `quit_all()` гасит все браузеры в `finally`.
  - `init_driver(browser, headless, user_agent, proxy)` — Chrome (headless=new, anti-detection: excludeSwitches + CDP navigator.webdriver) или Firefox (prefs). Прокси: `--proxy-server=` для Chrome, `network.proxy.*` для Firefox, поддержка http и socks5.
  - `crawl_page` / `crawl_with_scroll` — загрузка + ожидание JS; таймаут рендерера не валит воркера — DOM забирается как есть.
- `cache.py` — кэш `data/html/<домен>/<md5(url)>.html`, единый формат с requests-краулером.
- `parser.py` — внутренние ссылки + пример извлечения динамического контента.

## Ротация браузеров (`--rotate-browsers`)
Воркеры получают Chrome и Firefox по очереди: у страниц чередуются движки (Blink/Gecko) и отпечатки. Требует установленного Firefox. По умолчанию — все воркеры Chrome.

## Прокси
`--proxy` → `PROXY` из `config.env`. Браузеры не поддерживают `user:pass@` в флаге:
- ssh-туннель: `ssh -N -D 1080 root@<vps>` → `socks5://127.0.0.1:1080`
- или IP-whitelist на прокси-сервере → `http://<vps>:3128`

## Ретраи
`--retries` (по умолчанию 3): повтор `driver.get` на таймаут/сбой рендерера с паузой 2с, 4с, 6с. Если после всех попыток страница открылась частично — забираем DOM как есть, воркер не падает.

## Отличие от requests-краулера
| | requests (07) | Selenium (08) |
|---|---|---|
| JS | нет | да |
| Скорость | ~10-16 стр/сек | ~1 стр/3-5 сек на браузер |
| Ресурсы | копейки | ~300-500 МБ RAM на браузер |
| Потоки по умолчанию | 8 | 4 |

## Зависимости
selenium, webdriver-manager, beautifulsoup4, python-dotenv (+ установленные Chrome/Firefox)
