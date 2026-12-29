# Машины Бишкека: сбор и анализ данных mashina.kg

Парсер собирает объявления о продаже машин в Бишкеке с [mashina.kg](https://mashina.kg),
а ноутбук открывает собранные данные для анализа.

## Что внутри

| Путь | Назначение |
|---|---|
| `mashina-bishkek-parser/` | парсер: легковые, коммерческие и спецтехника, только Бишкек |
| `bishkek.ipynb` | загрузка датасета и анализ |
| `requirements.txt` | библиотеки для ноутбука |

Самих данных в репозитории нет: они большие и содержат телефоны и имена продавцов.
Соберите их парсером.

## Как запустить

Нужны Linux или macOS, `make`, [uv](https://docs.astral.sh/uv/) и Python 3.12.

```bash
# 1. Собрать данные
cd mashina-bishkek-parser
make setup
make parsing_run LIMIT=100     # проба на 100 объявлений; без LIMIT собирается всё
venv/bin/python -m mashina_parser.cli build --no-images
cd ..

# 2. Подготовить окружение для ноутбука
uv venv .venv
uv pip install -r requirements.txt
```

Затем откройте `bishkek.ipynb` и выберите ядро `.venv`.

Полный сбор скачивает до 5 фото на объявление, это около 19 ГБ. Без фото:
`venv/bin/python -m mashina_parser.cli crawl --no-images`.

## Использование данных

В `robots.txt` сайта mashina.kg указано `ai-train=no`. Проект учебный. Не публикуйте
собранные данные, а для коммерческого использования получите разрешение владельца сайта.

## Происхождение кода

`mashina-bishkek-parser` – изменённая версия
[mashina-kg-parser](https://github.com/ai-academy-bish/mashina-kg-parser)
(AI Academy Bishkek, Apache License 2.0). Лицензия: `mashina-bishkek-parser/LICENSE`.
Изменения: сбор ограничен Бишкеком, город проверяется перед сохранением объявления.
