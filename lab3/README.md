# Лабораторна 3. Serverless-конвеєр вимірювань

Емулятор надсилає вимірювання температури, вологості й освітленості через HTTPS. API Gateway викликає Lambda приймання, яка валідує JSON і передає його в SQS. SQS запускає Lambda обробки. Вона записує первинний JSON у DynamoDB, а оброблені значення — в Aurora PostgreSQL Serverless v2 через RDS Data API. Окрема Lambda повертає історію з обраної бази через той самий шлюз. Камера завантажує кадри безпосередньо в приватний S3 за підписаними URL. SQS переміщує проблемні повідомлення в DLQ після трьох невдалих отримань.

Публічна адреса приймача: `POST https://fpk3wmfz7e.execute-api.eu-north-1.amazonaws.com/measurements`. Для запиту потрібен заголовок `x-api-key`.

## Структура

| Каталог | Вміст |
| --- | --- |
| [emulator/](emulator/) | Емулятор, Dockerfile та інструкція запуску |
| [functions/](functions/) | Lambda для приймання, обробки, історії, підписання URL і створення SQL-схеми |
| [terraform/](terraform/) | Уся інфраструктура лабораторної |
| [docs/](docs/) | [Архітектура](docs/ARCHITECTURE.md), [приймання](docs/INGEST.md), [обробка](docs/PROCESSING.md), [SQL та історія](docs/DATA.md), [DLQ](docs/DLQ.md), [NoSQL](docs/NOSQL.md), [кадри](docs/BLOB.md) |

## Розгортання

Використовується акаунт AWS і бюджет зі сповіщенням з лабораторної 1. Регіон за замовчуванням — `eu-north-1` (Стокгольм). Потрібні Terraform 1.11 або новіший, AWS CLI та доступ до ресурсів, описаних у `terraform/`. Стан Terraform локальний у каталозі `terraform/`. Збережіть його до видалення ресурсів.

З кореня каталогу лабораторної виконайте:

```sh
export AWS_PROFILE=cloudlab AWS_DEFAULT_REGION=eu-north-1
aws sts get-caller-identity
terraform -chdir=terraform init
terraform -chdir=terraform apply
export API_URL="$(terraform -chdir=terraform output -raw api_url)"
export INGEST_URL="$(terraform -chdir=terraform output -raw ingest_url)"
export API_KEY="$(aws secretsmanager get-secret-value \
  --secret-id "$(terraform -chdir=terraform output -raw api_key_secret_name)" \
  --query SecretString --output text)"
```

API-ключ генерується Terraform і зберігається в Secrets Manager. RDS керує паролем Aurora окремо.

## Демонстрація

2 грудня 2026 року за п’ятихвилинний запуск у AWS прийнято 9 912 вимірювань, з них 13 від камери. Кількість рядків у PostgreSQL збіглася з журналом емулятора для кожного датчика. Емулятор зафіксував 67 пропущених тактів через незавершені запити та 2 помилки завантаження кадру.

1. Запустіть `python3 emulator/emulator.py` у терміналі зі змінними вище. Типовий запуск триває 5 хвилин і зупиняється автоматично. Для перевірки DLQ надішліть також контрольну пару з [docs/DLQ.md](docs/DLQ.md), щоб перенесення в DLQ відбувалося паралельно.
2. В іншому терміналі з налаштованим AWS CLI перегляньте журнал обробника й переконайтеся, що лічильник успішної обробки зростає.

   ```sh
   aws logs tail "/aws/lambda/$(terraform -chdir=terraform output -raw processor_function_name)" --follow
   ```

3. У терміналі зі змінними `API_URL` і `API_KEY` перевірте обидві бази та історію камери. З відповіді для камери відкрийте `download_url` протягом 5 хвилин.

   ```sh
   curl -fsS "$API_URL/sensors/temperature-01/history?limit=3" -H "x-api-key: $API_KEY"
   curl -fsS "$API_URL/sensors/temperature-01/history?source=nosql&limit=3" -H "x-api-key: $API_KEY"
   curl -fsS "$API_URL/sensors/camera-01/history?limit=1" -H "x-api-key: $API_KEY"
   ```

4. Для перевірки безпосередньо в PostgreSQL виконайте агрегування через Data API.

   ```sh
   aws rds-data execute-statement \
     --resource-arn "$(terraform -chdir=terraform output -raw database_cluster_arn)" \
     --secret-arn "$(terraform -chdir=terraform output -raw database_secret_arn)" \
     --database "$(terraform -chdir=terraform output -raw database_name)" \
     --sql 'SELECT sensor_type, count(*) FROM measurements GROUP BY sensor_type ORDER BY sensor_type' \
     --format-records-as JSON --query formattedRecords --output text
   ```

## Вартість функцій на 1 000 000 повідомлень

Оцінка Lambda x86 у Стокгольмі без безкоштовного рівня. Припускаємо середні 25 мс для приймання (128 МБ) і 300 мс для обробки пакета з 10 повідомлень (256 МБ).

| Величина | Розрахунок |
| --- | --- |
| Виклики | 1 000 000 приймань + 100 000 обробок = 1 100 000 |
| Обчислення | 1 000 000 × 0,025 с × 0,125 ГБ + 100 000 × 0,3 с × 0,25 ГБ = 10 625 ГБ·с |
| Сума | 1,1 × 0,20 USD + 10 625 × 0,0000166667 USD ≈ **0,40 USD** |

Тривалість і наповненість пакетів у розрахунку умовні. Окремо оплачуються послуги API Gateway, SQS, Aurora, DynamoDB, Secrets Manager, CloudWatch і S3, а також виклики історії та підписання. [Тарифи AWS Lambda для eu-north-1](https://pricing.us-east-1.amazonaws.com/offers/v1.0/aws/AWSLambda/current/eu-north-1/index.json)

## Видалення після захисту

Зі збереженим локальним станом виконайте:

```sh
terraform -chdir=terraform destroy
unset API_KEY
```

Команда видаляє ресурси лабораторної разом із вимірюваннями і кадрами. Бюджет лабораторної 1 має власну конфігурацію і стан.
