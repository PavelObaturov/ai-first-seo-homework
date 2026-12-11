> Рабочая копия 24.11.2026: 14 тестов без сети, DR3 указан явно; реальный ключ пока отсутствует.
> CLI/probe без --execute только строят план. Синхронизация топ-1М отложена.
> Текущий порядок: [LOCAL_ADAPTATIONS.md](LOCAL_ADAPTATIONS.md); авторский текст ниже сохранён.

# Коннектор `ahrefs-free` — бесплатный Domain Rating

Скелет к уроку 17 Модуля 2. Domain Rating от Ahrefs по любому домену
через бесплатные public-эндпоинты APIv3: пачками до 1000 за запрос, с
кэшем на месяц и локальной копией топ-1М доменов.

📖 Подробности, ловушки API и что именно отдаёт бесплатный доступ —
[SKILL.md](SKILL.md).

## Установка

```bash
pip install -r requirements.txt
cp ahrefs.env.example ../configs/ahrefs/.env   # и вписать ключ
python probe.py
```

Ключ бесплатный: аккаунт на ahrefs.com → Account settings → API keys.
Юниты не тратятся, платёжных данных не нужно.

## Команды

```bash
python probe.py                                        прогон по всем эндпоинтам
python run.py --domains site.ru https://other.ru/page  DR нескольких целей
python run.py --file donors.txt --min-dr 30 --xlsx     список с порогом и таблицей
python run.py --sync-top                               выкачать топ-1М (4 запроса)
python run.py --stats                                  что накоплено
python run.py --domains site.ru --refresh              заново, минуя кэш
```

## Файлы

```
client.py   клиент: батч-POST, одиночный GET, топ-1М, троттлинг, 429
cache.py    SQLite: кэш DR на 30 дней + таблица топ-1М
run.py      CLI, порог, xlsx, resolve() для других скиллов
probe.py    прогон по всем пяти public-эндпоинтам, проверка ключа
paths.py    пути и .env
```

## Главное, что даёт коннектор

Одно число по любому домену — и его хватает, чтобы отсеять донора до
оплаты:

```
gippokrat-m.ru       1.4   API  -
kayumov-clinic.ru    18    API  -
embrycare.ru         29    API  +
ochenkrepko.ru       32    кэш  +
```

Три вещи, о которых молчит документация: DR поддомена равен DR платформы,
ноль не отличим от «не знаю», топ-1М обрывается на DR 45. Все три —
в [SKILL.md](SKILL.md).
