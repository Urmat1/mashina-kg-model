# Машины Бишкека: анализ данных mashina.kg

Анализ объявлений о продаже машин в Бишкеке с сайта [mashina.kg](https://mashina.kg).

## Что внутри

| Путь | Назначение |
|---|---|
| `bishkek.ipynb` | загрузка датасета и анализ |
| `requirements.txt` | библиотеки для ноутбука |

## Данные

Данных и парсера в репозитории нет. Данные содержат телефоны и имена продавцов,
поэтому не публикуются. Ноутбук ожидает файлы `.parquet` в папке
`mashina-bishkek-parser/hf_dataset/data/`.

Данные собраны изменённой версией парсера
[mashina-kg-parser](https://github.com/ai-academy-bish/mashina-kg-parser) (AI Academy Bishkek).

## Как запустить

Нужны [uv](https://docs.astral.sh/uv/) и Python 3.12.

```bash
uv venv .venv
uv pip install -r requirements.txt
```

Затем откройте `bishkek.ipynb` и выберите ядро `.venv`.

## Использование данных

В `robots.txt` сайта mashina.kg указано `ai-train=no`. Проект учебный. Для коммерческого
использования данных нужно разрешение владельца сайта.
