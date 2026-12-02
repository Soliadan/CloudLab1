# Реляційне зберігання та історія

Aurora PostgreSQL Serverless v2 містить таблицю `measurements`.

| Колонка | Призначення |
| --- | --- |
| `sensor_id`, `sensor_type` | Ідентифікатор і тип датчика |
| `measured_at` | Час вимірювання, `timestamptz` |
| `value`, `unit` | Оброблене значення й одиниця |
| `latitude`, `longitude` | Координати |
| `is_anomaly` | Результат перевірки діапазону |
| `object_key` | Ключ кадру S3, допускає `NULL` |

Усі типи мають спільні атрибути й однаковий запит історії, тому достатньо однієї таблиці. Окремі таблиці дали б змогу задати власну схему та політику зберігання для кожного типу, але для загальних запитів знадобилися б окремі запити або `UNION ALL`. B-tree первинного ключа `(sensor_id, measured_at)` одночасно забезпечує унікальність і підтримує запит діапазону за датчиком. PostgreSQL може читати індекс у зворотному напрямі для `ORDER BY measured_at DESC`.

```sh
curl -fsS --get "$API_URL/sensors/temp-demo/history" \
  -H "x-api-key: $API_KEY" \
  --data-urlencode "from=$MEASURED_AT" \
  --data-urlencode "to=$(date -u '+%Y-%m-%dT%H:%M:%SZ')" \
  --data-urlencode 'limit=10'
```

Межі `from` і `to` необов’язкові й включні. `limit` має бути від 1 до 200, типове значення — 100. За замовчуванням використовується PostgreSQL. Приклад масиву відповіді у зворотному хронологічному порядку:

```json
[
  {
    "sensor_id": "temp-demo",
    "sensor_type": "temperature",
    "measured_at": "2026-12-02T12:30:00.000000Z",
    "value": 21.5,
    "unit": "C",
    "location": {"lat": 49.84, "lon": 24.03},
    "is_anomaly": false
  }
]
```

Функції виконують параметризовані SQL-запити через HTTPS RDS Data API. У середовищі Lambda є ARN кластера, ARN секрету Secrets Manager та назва бази. Пароль керується RDS. Інстанс Aurora приватний. Data API дає змогу викликати базу через керований HTTPS-інтерфейс і залишає Lambda поза VPC.

При прямих TCP-з'єднаннях десятки паралельних середовищ Lambda могли б створити десятки окремих підключень. Кожне підключення споживає ресурси PostgreSQL, тому перевищення `max_connections` блокує нові сесії. Пул або RDS Proxy повторно використовує з'єднання, а обмеження конкурентності зменшує піковий попит. Тут Data API керує з'єднаннями, а обмеження конкурентності обробника додатково стримує навантаження. Після автопаузи Aurora перший запит може чекати на відновлення. [RDS Data API](https://docs.aws.amazon.com/AmazonRDS/latest/AuroraUserGuide/data-api.html)
