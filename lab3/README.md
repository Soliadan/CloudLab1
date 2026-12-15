# Лабораторна робота 3. Serverless-обробка вимірювань

Емулятор надсилає дані датчиків температури, вологості, освітленості й камери через API Gateway. Lambda приймання перевіряє ключ і поля JSON та передає повідомлення в SQS. Lambda обробки зберігає оброблені вимірювання в Aurora PostgreSQL Serverless v2, а сирі — у DynamoDB. Знімки завантажуються безпосередньо в приватний S3 за підписаними URL. Окрема Lambda повертає історію датчика через той самий шлюз. Після трьох невдалих спроб SQS переносить проблемні повідомлення в DLQ.

## Публічна адреса приймача

```
POST https://fpk3wmfz7e.execute-api.eu-north-1.amazonaws.com/measurements
```

Запити до API потребують заголовка `x-api-key`.

## Структура

| Каталог | Вміст |
| --- | --- |
| [emulator/](emulator/) | Емулятор, Dockerfile та інструкція запуску |
| [functions/](functions/) | Lambda-функції та SQL-схема |
| [terraform/](terraform/) | Інфраструктура AWS |
| [docs/](docs/) | [Архітектура](docs/ARCHITECTURE.md), [приймання](docs/INGEST.md), [обробка](docs/PROCESSING.md), [SQL та історія](docs/DATA.md), [DLQ](docs/DLQ.md), [DynamoDB](docs/NOSQL.md), [S3](docs/BLOB.md) |

## Розгортання

Використовується акаунт і бюджет зі сповіщенням із лабораторної 1. Потрібні Terraform 1.11 або новіший і AWS CLI. Виконайте команди з кореня лабораторної в робочій копії, де зберігається її локальний стан Terraform.

```sh
export AWS_PROFILE=cloudlab AWS_DEFAULT_REGION=eu-north-1
terraform -chdir=terraform init
terraform -chdir=terraform apply
export API_URL="$(terraform -chdir=terraform output -raw api_url)"
export INGEST_URL="$(terraform -chdir=terraform output -raw ingest_url)"
export API_KEY="$(aws secretsmanager get-secret-value \
  --secret-id "$(terraform -chdir=terraform output -raw api_key_secret_name)" \
  --query SecretString --output text)"
```

## Демонстрація

1. Для чинного розгортання отримайте адресу й ключ командами `export` із розділу вище та запустіть `python3 emulator/emulator.py`. Емулятор за замовчуванням працює 5 хвилин і зупиняється автоматично. [Параметри та запуск у Docker](emulator/README.md).
2. В іншому терміналі з профілем `cloudlab` відкрийте журнал обробки командою `aws logs tail "/aws/lambda/$(terraform -chdir=terraform output -raw processor_function_name)" --follow`.
3. Перевірте історію через `GET /sensors/temperature-01/history?limit=3` і повторіть запит із `source=nosql`. Для камери відкрийте `download_url` із відповіді. [Приклади запитів](docs/DATA.md), [перевірка кадрів](docs/BLOB.md), [перевірка DLQ](docs/DLQ.md).

2 грудня 2026 року за 5 хвилин AWS прийняв 9 912 вимірювань, з них 13 від камери. Кількість рядків у PostgreSQL збіглася з кількістю прийнятих вимірювань для кожного датчика. Емулятор зафіксував 69 помилок і пропущених тактів.

Орієнтовна вартість Lambda для 1 млн повідомлень без безкоштовного рівня становить **0,40 USD** за 1,1 млн викликів і 10 625 ГБ·с. Розрахунок враховує 25 мс на приймання з 128 МБ пам’яті та 300 мс на обробку пакета з 10 повідомлень із 256 МБ. [Тарифи Lambda для Стокгольма](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-north-1/index.json).

## Видалення після захисту

```sh
terraform -chdir=terraform destroy
unset API_KEY
```
