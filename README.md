# BrowserApiSnapshot

Еженедельная копия каталога интернет-радио [Radio Browser](https://www.radio-browser.info) в сжатых файлах.

Данные Radio Browser — общественное достояние. Здесь только станции, без кода приложений и без секретов.

## Что в выгрузке

Только рабочие станции (последняя проверка Radio Browser — успешная), без HLS, с адресом потока http(s).
Поля и коды станций (`stationuuid`) — как в ответах API Radio Browser, клиент разбирает их тем же кодом.

| Файл | Что внутри |
|---|---|
| `index.json` | время выгрузки (UTC), число станций, станций по странам, размер и sha256 каждого файла |
| `all.json.gz` | все станции, массив, самые популярные (голоса, затем прослушивания) первыми |
| `stations/<CC>.json.gz` | станции одной страны (ISO 3166-1, `RU`, `KZ`, …), тот же порядок |
| `countries.json.gz` | страны: `name`, `iso_3166_1`, `stationcount` (как `/json/countries`) |
| `languages.json.gz` | языки: `name`, `iso_639`, `stationcount` (как `/json/languages`) |
| `tags.json.gz` | 500 самых частых тегов: `name`, `stationcount` (как `/json/tags`) |

Поля станции: `stationuuid`, `name`, `url_resolved`, `homepage`, `favicon`, `tags`, `country`, `countrycode`,
`state`, `language`, `languagecodes`, `codec`, `bitrate`, `hls`, `lastcheckok`, `votes`, `clickcount`,
`clicktrend`, `clicktimestamp_iso8601`, `lastchangetime_iso8601`, `geo_lat`, `geo_long` (пустые поля опущены).

Размер на 2026-11-27: около 50 тыс. станций, 224 страны; `all.json.gz` ≈ 6,7 МБ, `RU` ≈ 240 КБ, `KZ` ≈ 5 КБ.

## Как обновляется

`.github/workflows/snapshot.yml` — раз в неделю (понедельник, 03:17 UTC) и по кнопке: `snapshot.py` выгружает каталог и
публикует результат в ветку **`data`** одним коммитом без истории (force push), так репозиторий не растёт.
Неполная выгрузка (меньше 10 000 станций или каталог не ответил) не публикуется — остаётся прошлая.

Адреса для клиентов (сначала CDN, при отказе — GitHub):

```
https://cdn.jsdelivr.net/gh/<owner>/BrowserApiSnapshot@data/index.json
https://raw.githubusercontent.com/<owner>/BrowserApiSnapshot/data/index.json
```

jsDelivr держит файлы ветки до 12 ч; после выгрузки сценарий сбрасывает кэш общих файлов, файлы стран
могут отставать до 12 ч — клиенту не стоит отвергать файл только из-за несовпадения sha256 с `index.json`.

## Локально

```sh
python3 -I snapshot.py --out data   # ~20 с, ~12 МБ; только стандартная библиотека Python 3.9+
```

`data/` в `.gitignore`: в основной ветке — только скрипт и сценарий.
