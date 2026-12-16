# Кадри камери в Amazon S3

```mermaid
sequenceDiagram
    participant E as Емулятор камери
    participant A as API Gateway
    participant U as Lambda підписання
    participant S as Приватний S3
    participant Q as SQS
    participant P as Lambda обробки
    participant D as Бази даних
    participant H as Lambda історії
    E->>A: POST /camera/upload-url та x-api-key
    A->>U: Ідентифікатор, MIME-тип і розмір
    U-->>E: Підписаний PUT, заголовки, ключ
    E->>S: PUT зображення до 1 000 000 байт
    S-->>E: 2xx
    E->>A: POST /measurements з object_key
    A->>Q: JSON через Lambda приймання
    Q->>P: Подія camera
    P->>S: HEAD об'єкта
    P->>D: Вимірювання з ключем
    E->>A: GET /sensors/camera-01/history
    A->>H: Запит історії
    H->>D: Читання вимірювання
    H-->>E: Вимірювання з підписаним download_url
    E->>S: GET кадру
```

Тіло запиту підписання містить `sensor_id`, `content_type` (`image/png` або `image/jpeg`) і `size_bytes`. Результат містить `upload_url`, `object_key` і `headers`. Емулятор використовує повернені заголовки для прямого `PUT` в S3. Лише після успішного завантаження він надсилає метадані `sensor_type=camera`, `value=<розмір>`, `unit=B` і `object_key` у звичайний `POST /measurements`.

Підписаний URL делегує конкретну операцію над конкретним ключем тому, хто має адресу, на 5 хвилин. Підписаний заголовок `If-None-Match: *` дозволяє успішно створити об'єкт лише один раз. Для історії підписується окремий GET з обмеженим терміном. S3 зберігає кадр як об'єкт, а черга і бази передають та зберігають тільки невеликі метадані. Завдяки цьому завантаження кадру використовує пропускну здатність S3, а повторна доставка SQS не передає зображення повторно. [Умовний запис в Amazon S3](https://docs.aws.amazon.com/AmazonS3/latest/userguide/conditional-writes.html)

## Кадри в S3

На скриншоті видно 25 об’єктів у папці камери. У таблиці є назви PNG-файлів, час їх збереження та розмір.

![Список PNG-файлів камери в бакеті Amazon S3](img/s3-objects.png)
