# Черга недоставлених повідомлень

Основна SQS має `redrive_policy` із цільовою DLQ та `maxReceiveCount=3`. Після трьох невдалих отримань SQS переносить повідомлення в окрему чергу. За часу видимості 155 с демонстрація зазвичай потребує близько восьми хвилин. Час видимості перевищує шість тайм-аутів Lambda по 25 с плюс вікно формування пакета 1 с. Часткова відповідь Lambda дозволяє решті пакета завершитися успішно.

## Демонстрація

Для тесту потрібні `API_URL`, `API_KEY` і `AWS_PROFILE` із кореневого README. Надсилаються два вимірювання температури. У першому `unit` дорівнює `INVALID`, у другому — `C`. Поле `unit` в обох запитах є рядком, тому приймач пропускає обидва повідомлення.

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

Обидва запити повертають `202` і `message_id`. За ID першого повідомлення в CloudWatch видно, як Lambda відхиляє його. Друге вимірювання з’являється в історії. Якщо GET ще повертає порожній масив, можна повторити його через кілька секунд. Приблизно через вісім хвилин перше повідомлення можна прочитати з DLQ.

```sh
curl -fsS "$API_URL/sensors/dlq-$RUN_ID-C/history?limit=1" -H "x-api-key: $API_KEY"
aws logs tail "/aws/lambda/$(terraform -chdir=terraform output -raw processor_function_name)" --since 20m
aws sqs receive-message \
  --queue-url "$(terraform -chdir=terraform output -raw dlq_url)" \
  --max-number-of-messages 10 --wait-time-seconds 10
```

У тілі повідомлення з DLQ видно `dlq-<RUN_ID>-INVALID`. В історії є коректне вимірювання для `dlq-<RUN_ID>-C`. Команда `receive-message` тимчасово приховує повідомлення в черзі, щоб його не отримав інший споживач.

DLQ розбирає оператор застосунку. Він зіставляє сире тіло з журналами, перевіряє, чи причиною була помилка даних або тимчасова відмова, і виправляє джерело проблеми. Після усунення відмови можна повернути придатні події в основну чергу через SQS redrive. Некоректне тіло можна повторно надіслати через API після виправлення, а початковий запис видалити з DLQ після перевірки.

## Результат перевірки в AWS

2 грудня 2026 року повідомлення `17401644-f5ff-4687-8d3e-a7d8c1bb4b6f` з одиницею `INVALID` тричі відхилила Lambda. Потім те саме повідомлення отримано з DLQ через `receive-message`. Історія цього датчика залишилася порожньою, а коректні повідомлення були доступні в PostgreSQL під час повторних спроб.

Під час повторної перевірки 17 грудня повідомлення `0814cffc-2570-4f45-b305-0815b9eeb447` також з’явилося в DLQ. У його тілі видно `unit: INVALID`. CloudWatch зафіксував три відхилення цього ID о 00:54:07, 00:56:27 та 00:59:17 за київським часом.

`Receive count` у консолі SQS враховує отримання повідомлення з усіх черг, зокрема під час перегляду в DLQ. Кількість спроб Lambda видно в CloudWatch. [Опис лічильника в документації SQS](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/APIReference/API_ReceiveMessage.html)

![Тестове повідомлення з unit INVALID у черзі cloudlab3-measurements-dlq](img/dlq-message.png)
