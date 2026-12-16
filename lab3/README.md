# Лабораторна №3 · Serverless-конвеєр вимірювань

У цій роботі емулятор імітує три датчики й камеру. Вимірювання надходять у чергу SQS, звідки їх забирає Lambda. Історію можна переглянути через API, а знімки камера завантажує окремо в S3.

[Архітектура](#архітектура) · [Демонстрація](#демонстрація) · [Документація](#документація) · [Розгортання](#розгортання)

## Архітектура

```mermaid
flowchart LR
    E["Емулятор"] -->|"POST вимірювання"| A["API Gateway"]
    A --> I["Lambda приймання"]
    I --> Q["SQS"]
    Q --> P["Lambda обробки"]
    Q -->|"3 невдалі спроби"| D["DLQ"]
    P -->|"оброблені"| R["Aurora PostgreSQL"]
    P -->|"сирі"| N["DynamoDB"]
    C["Клієнт"] -->|"GET історії"| A
    A --> H["Lambda історії"]
    H --> R
    H --> N
    A -->|"Запит URL"| U["Lambda підписання"]
    U -.->|"Підписаний PUT"| E
    E -->|"Кадр напряму"| S["Приватний S3"]
    H -.->|"Підписаний GET у відповіді API"| C
    C -->|"Отримання кадру"| S
```

**Публічний приймач у Стокгольмі**

```http
POST https://fpk3wmfz7e.execute-api.eu-north-1.amazonaws.com/measurements
```

Запити до API використовують заголовок `x-api-key`. Ключ зберігається в AWS Secrets Manager. [Схема й ролі компонентів](docs/ARCHITECTURE.md)

## Демонстрація

2 грудня 2026 року за 5 хвилин AWS прийняв **9 912 вимірювань**, зокрема **13 кадрів**. Кількість записів у PostgreSQL збіглася з кількістю прийнятих вимірювань для кожного датчика. Журнал емулятора зафіксував 67 пропущених тактів і 2 помилки завантаження. Контрольне повідомлення з некоректною одиницею потрапило в DLQ після трьох спроб. [Результат перевірки DLQ](docs/DLQ.md#результат-перевірки-в-aws)

Запуск починається з кореня лабораторної. Спочатку потрібні адреса та ключ API, далі можна запустити емулятор. Через 5 хвилин він сам зупиниться.

```sh
export AWS_PROFILE=cloudlab AWS_DEFAULT_REGION=eu-north-1
API_URL="$(terraform -chdir=terraform output -raw api_url)"
INGEST_URL="$(terraform -chdir=terraform output -raw ingest_url)"
SECRET_NAME="$(terraform -chdir=terraform output -raw api_key_secret_name)"
API_KEY="$(aws secretsmanager get-secret-value \
  --secret-id "$SECRET_NAME" --query SecretString --output text)"
export API_URL INGEST_URL API_KEY
python3 emulator/emulator.py
```

Журнал обробника зручно відкрити в другому терміналі, теж із кореня лабораторної.

```sh
AWS_PROFILE=cloudlab AWS_DEFAULT_REGION=eu-north-1 \
  aws logs tail "/aws/lambda/$(terraform -chdir=terraform output -raw processor_function_name)" --follow
```

У першому терміналі після запуску можна перевірити історію з обох баз. Для камери результат містить `object_key` і `download_url`, який діє 5 хвилин.

```sh
curl -fsS "$API_URL/sensors/temperature-01/history?limit=3" -H "x-api-key: $API_KEY"
curl -fsS "$API_URL/sensors/temperature-01/history?limit=3&source=nosql" -H "x-api-key: $API_KEY"
curl -fsS "$API_URL/sensors/camera-01/history?limit=1" -H "x-api-key: $API_KEY"
```

## Документація

| Завдання | Де дивитися |
| --- | --- |
| 1. Емулятор і Docker | [Інструкція запуску](emulator/README.md) |
| 2. REST-приймання | [JSON, приклад POST і коди відповіді](docs/INGEST.md) |
| 3. Обробка | [Правила датчиків і захист від дублів](docs/PROCESSING.md) |
| 4. PostgreSQL | [Схема, індекс і запит історії](docs/DATA.md) |
| 5. DLQ | [Тест некоректного повідомлення](docs/DLQ.md) |
| 6. DynamoDB | [Ключі таблиці й читання сирих даних](docs/NOSQL.md) |
| 7. Камера та S3 | [Як завантажуються кадри](docs/BLOB.md) · [Скрин із S3](docs/BLOB.md#кадри-в-s3) |

Код емулятора лежить у [emulator/](emulator/), код Lambda й SQL-схема — у [functions/](functions/), ресурси AWS — у [terraform/](terraform/).

## Розгортання

Потрібні Terraform 1.11 або новіший, AWS CLI та Python 3.10 або новіший для локального емулятора. Використовується акаунт AWS і бюджет зі сповіщенням із лабораторної №1.

```sh
export AWS_PROFILE=cloudlab AWS_DEFAULT_REGION=eu-north-1
terraform -chdir=terraform init
terraform -chdir=terraform apply
```

Для прикладу з 1 млн вимірювань вартість Lambda без безкоштовного рівня становить близько **0,40 USD**. Оцінка враховує 1,1 млн викликів і 10 625 ГБ·с за припущення, що приймання займає 25 мс із 128 МБ, а обробка пакета з 10 повідомлень — 300 мс із 256 МБ. [Тарифи Lambda для Стокгольма](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-north-1/index.json)

Після захисту ресурси потрібно видалити з тієї копії проєкту, де збережено стан Terraform.

```sh
terraform -chdir=terraform destroy
unset API_KEY
```
