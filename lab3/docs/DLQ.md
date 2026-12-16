# Черга недоставлених повідомлень

Основна SQS має `redrive_policy` із цільовою DLQ та `maxReceiveCount=3`. Після трьох невдалих отримань SQS переносить повідомлення в окрему чергу. За часу видимості 155 с демонстрація зазвичай потребує близько восьми хвилин. Час видимості перевищує шість тайм-аутів Lambda по 25 с плюс вікно формування пакета 1 с. Часткова відповідь Lambda дозволяє решті пакета завершитися успішно.

## Демонстрація

Підготуйте `API_URL`, `API_KEY` і `AWS_PROFILE` за кореневим README. Перший запит структурно валідний, але містить одиницю, яку обробник температури не підтримує. Другий містить коректну одиницю.

```sh
RUN_ID="$(date -u +%Y%m%d%H%M%S)"
MEASURED_AT="$(date -u '+%Y-%m-%dT%H:%M:%SZ')"
for unit in INVALID C; do
  curl -fsS "$API_URL/measurements" \
    -H "x-api-key: $API_KEY" -H 'Content-Type: application/json' \
    --data-binary "{\"sensor_id\":\"dlq-$RUN_ID-$unit\",\"sensor_type\":\"temperature\",\"value\":21.5,\"unit\":\"$unit\",\"location\":{\"lat\":49.84,\"lon\":24.03},\"measured_at\":\"$MEASURED_AT\"}"
  printf '\n'
done
```

Обидва запити мають повернути `202`. Звірте ідентифікатор першого повідомлення з журналами обробника. Повторіть GET до появи коректного запису. Після вичерпання спроб перегляньте видиму DLQ.

```sh
curl -fsS "$API_URL/sensors/dlq-$RUN_ID-C/history?limit=1" -H "x-api-key: $API_KEY"
aws logs tail "/aws/lambda/$(terraform -chdir=terraform output -raw processor_function_name)" --since 20m
aws sqs receive-message \
  --queue-url "$(terraform -chdir=terraform output -raw dlq_url)" \
  --max-number-of-messages 10 --wait-time-seconds 10
```

В тілі повідомлення DLQ знайдіть `dlq-<RUN_ID>-INVALID`, а в історії — тільки коректну телеметрію для `dlq-<RUN_ID>-C`. Команда `receive-message` тимчасово приховує запис і залишає його в DLQ.

DLQ розбирає оператор застосунку. Він зіставляє сире тіло з журналами, перевіряє, чи причиною була помилка даних або тимчасова відмова, і виправляє джерело проблеми. Після усунення відмови можна повернути придатні події в основну чергу через SQS redrive. Некоректне тіло можна повторно надіслати через API після виправлення, а початковий запис видалити з DLQ після перевірки.

## Результат перевірки в AWS

2 грудня 2026 року повідомлення `17401644-f5ff-4687-8d3e-a7d8c1bb4b6f` з одиницею `INVALID` тричі відхилила Lambda. Потім те саме повідомлення отримано з DLQ через `receive-message`. Історія цього датчика залишилася порожньою, а коректні повідомлення були доступні в PostgreSQL під час повторних спроб.

Під час повторної перевірки 17 грудня повідомлення `0814cffc-2570-4f45-b305-0815b9eeb447` також з’явилося в DLQ. У його тілі видно `unit: INVALID`. CloudWatch зафіксував три відхилення цього ID о 00:54:07, 00:56:27 та 00:59:17 за київським часом.

`Receive count` у консолі SQS враховує отримання повідомлення з усіх черг, зокрема під час перегляду в DLQ. Кількість спроб Lambda видно в CloudWatch. [Опис лічильника в документації SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_ReceiveMessage.html)

![Тестове повідомлення з unit INVALID у черзі cloudlab3-measurements-dlq](img/dlq-message.png)
