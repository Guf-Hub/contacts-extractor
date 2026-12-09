# contacts-extractor

[![CI](https://github.com/Guf-Hub/contacts-extractor/actions/workflows/ci.yml/badge.svg)](https://github.com/Guf-Hub/contacts-extractor/actions/workflows/ci.yml)

Собирает контакты из папки с файлами: телефоны любых стран, email и профили в мессенджерах. Пригодится, когда нужно вытащить контакты из выгрузки резюме, переписки, экспорта CRM или сохранённых страниц. Весь код в одном файле [`contacts.py`](contacts.py), его можно скопировать в свой проект.

Телефоны приводятся к международному виду E.164. `+7 (900) 000-00-01`, `8 900 000 00 01`, `8.900.000.00.01` и `9000000001` превращаются в `+79000000001`, а `+44 20 7946 0958` в `+442079460958`. Номера проверяются по плану нумерации страны через [phonenumbers](https://github.com/daviddrysdale/python-phonenumbers), порт библиотеки Google libphonenumber. Поэтому ИНН, номера счетов и несуществующие номера отбрасываются. Номер без `+` считается российским, другую страну задаёт `--region`.

## Из консоли

Нужен [uv](https://docs.astral.sh/uv/). Установка команды `contacts`:

```bash
uv tool install git+https://github.com/Guf-Hub/contacts-extractor
```

```bash
contacts phones resumes/                         # все номера из папки и подпапок
contacts mobiles resumes/ > phones.txt           # только мобильные
contacts phones --source resumes/ > phones.csv   # CSV: номер и файл, где он найден
contacts emails resumes/
contacts socials resumes/                        # Telegram, WhatsApp, Viber и другие
contacts phones --region KZ clients.xlsx         # номера без + считать казахстанскими
cat page.html | contacts urls                    # без файлов читает stdin
```

Команды: `phones`, `mobiles`, `emails`, `socials`, `urls`, `dates`. Справка по каждой: `contacts phones --help`.

Без установки файл можно запустить как скрипт, зависимости uv поставит сам: `uv run contacts.py phones resumes/`.

Читаются `.txt`, `.csv`, `.tsv`, `.md`, `.html`, `.json`, `.xml`, `.vcf`, `.log`, Word (`.docx`), Excel (`.xlsx`) и PDF. Остальные файлы в папке пропускаются. Кодировка текста определяется сама: UTF-8 или windows-1251. Битый или зашифрованный файл пропускается с предупреждением, обход папки продолжается. Старые `.doc` и `.xls` не читаются, их нужно пересохранить в новом формате. В PDF-сканах нет текста, для них нужно распознавание (OCR).

### Мессенджеры и соцсети

`socials` выдаёт строки вида `сеть:имя`:

| Что в тексте | Результат |
|---|---|
| `t.me/ivan_petrov` | `telegram:ivan_petrov` |
| `wa.me/79000000001`, `api.whatsapp.com/send?phone=...` | `whatsapp:+79000000001` |
| `viber://chat?number=%2B79000000001` | `viber:+79000000001` |
| `instagram.com/ivan.photo` | `instagram:ivan.photo` |
| `vk.com/id123` | `vk:id123` |
| `max.ru/...` | `max:...` |
| `Телеграм: @ivan_petrov` | `telegram:ivan_petrov` |
| `@someone` без названия сети рядом | `handle:someone` |

Голое `@имя` подписывается сетью, если перед ним написано telegram, tg, телеграм, instagram или инстаграм. Иначе по одному имени сеть не определить.

## Как библиотека

```python
from contacts import extract_emails, extract_phones, extract_socials, read_file

text = read_file("examples/sample.txt")
extract_phones(text)  # ['+79000000001', '+79000000002', '+74950000003', '+442079460958']
extract_phones(text, mobile_only=True)  # ['+79000000001', '+79000000002']
extract_emails(text)  # ['ivan@example.com', 'maria.petrova@example.ru']
extract_socials(text)  # ['telegram:ivan_petrov', 'whatsapp:+79000000002', 'instagram:maria.photo']
```

| Функция | Что делает |
|---|---|
| `extract_phones(text, region="RU", mobile_only=False)` | Номера в виде E.164 |
| `normalize_phone(phone, region="RU")` | Один номер в E.164; на несуществующий номер бросает `ValueError` |
| `extract_emails(text)` | Адреса в нижнем регистре, включая домены `.рф` |
| `extract_socials(text)` | Профили в мессенджерах и соцсетях |
| `extract_urls(text)` | Ссылки с `https://`, с `www.` и домены вида `example.ru/path` |
| `extract_dates(text, style="ru")` | Даты `31.12.2026`, `12/31/2026` (`us`) или ISO (`iso`) |
| `read_file(path)` | Текст файла любого поддерживаемого формата |
| `scan(paths, extract)` | Пары «значение, файл» по папкам и файлам |
| `dedupe_lines(path)` | Убирает повторяющиеся строки в файле, порядок сохраняется |

Все функции возвращают значения без повторов, в порядке появления в тексте.

## Разработка

```bash
uv sync
uv run pytest
uv run ruff check .
```

Тесты используют только выдуманные номера, адреса и имена.

## Лицензия

[MIT](LICENSE)
