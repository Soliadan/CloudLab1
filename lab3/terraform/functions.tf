locals {
  database_env = {
    DB_CLUSTER_ARN = aws_rds_cluster.measurements.arn
    DB_NAME        = aws_rds_cluster.measurements.database_name
    DB_SECRET_ARN  = aws_rds_cluster.measurements.master_user_secret[0].secret_arn
  }
  api_key_env = { API_KEY_SECRET_ARN = aws_secretsmanager_secret.api_key.arn }
  raw_env     = { RAW_TABLE = aws_dynamodb_table.raw.name }
  camera_env  = { BLOB_BUCKET = aws_s3_bucket.camera.bucket }
  camera_arn  = "${aws_s3_bucket.camera.arn}/cameras/*"

  api_key_read = {
    Effect   = "Allow"
    Action   = ["secretsmanager:GetSecretValue"]
    Resource = [aws_secretsmanager_secret.api_key.arn]
  }
  db_secret_read = {
    Effect   = "Allow"
    Action   = ["secretsmanager:GetSecretValue"]
    Resource = [local.database_env.DB_SECRET_ARN]
  }
  db_execute = {
    Effect   = "Allow"
    Action   = ["rds-data:ExecuteStatement"]
    Resource = [aws_rds_cluster.measurements.arn]
  }
  camera_read = {
    Effect   = "Allow"
    Action   = ["s3:GetObject"]
    Resource = [local.camera_arn]
  }

  functions = {
    ingest = {
      memory  = 128
      timeout = 10
      env     = merge(local.api_key_env, { QUEUE_URL = aws_sqs_queue.measurements.url })
      access = [
        local.api_key_read,
        {
          Effect   = "Allow"
          Action   = ["sqs:SendMessage"]
          Resource = [aws_sqs_queue.measurements.arn]
        }
      ]
    }
    processor = {
      memory  = 256
      timeout = 25
      env     = merge(local.database_env, local.raw_env, local.camera_env)
      access = [
        local.db_secret_read,
        local.camera_read,
        {
          Effect   = "Allow"
          Action   = ["rds-data:BatchExecuteStatement"]
          Resource = [aws_rds_cluster.measurements.arn]
        },
        {
          Effect   = "Allow"
          Action   = ["dynamodb:PutItem", "dynamodb:GetItem"]
          Resource = [aws_dynamodb_table.raw.arn]
        },
        {
          Effect   = "Allow"
          Action   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
          Resource = [aws_sqs_queue.measurements.arn]
        }
      ]
    }
    history = {
      memory  = 256
      timeout = 29
      env     = merge(local.api_key_env, local.database_env, local.raw_env, local.camera_env)
      access = [
        local.api_key_read,
        local.db_secret_read,
        local.db_execute,
        local.camera_read,
        {
          Effect   = "Allow"
          Action   = ["dynamodb:Query"]
          Resource = [aws_dynamodb_table.raw.arn]
        }
      ]
    }
    camera = {
      memory  = 128
      timeout = 10
      env     = merge(local.api_key_env, local.camera_env)
      access = [
        local.api_key_read,
        {
          Effect   = "Allow"
          Action   = ["s3:PutObject"]
          Resource = [local.camera_arn]
        }
      ]
    }
    schema = {
      memory  = 128
      timeout = 90
      env     = local.database_env
      access  = [local.db_secret_read, local.db_execute]
    }
  }
}

data "archive_file" "functions" {
  type        = "zip"
  source_dir  = "${path.module}/../functions"
  output_path = "${path.module}/functions.zip"
  excludes    = ["__pycache__", "**/__pycache__/**", "**/*.pyc"]
}

resource "aws_cloudwatch_log_group" "telemetry" {
  for_each = local.functions

  name              = "/aws/lambda/${var.name_prefix}-${each.key}"
  retention_in_days = 7
}

resource "aws_iam_role" "telemetry" {
  for_each = local.functions

  name = "${var.name_prefix}-${each.key}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "lambda.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy" "telemetry" {
  for_each = local.functions

  name = "${var.name_prefix}-${each.key}"
  role = aws_iam_role.telemetry[each.key].name
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = concat(each.value.access, [{
      Effect   = "Allow"
      Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
      Resource = ["${aws_cloudwatch_log_group.telemetry[each.key].arn}:log-stream:*"]
    }])
  })
}

resource "aws_lambda_function" "telemetry" {
  for_each = local.functions

  function_name    = "${var.name_prefix}-${each.key}"
  description      = "Lab 3 telemetry ${each.key}"
  role             = aws_iam_role.telemetry[each.key].arn
  filename         = data.archive_file.functions.output_path
  source_code_hash = data.archive_file.functions.output_base64sha256
  handler          = "${each.key}.handler"
  runtime          = "python3.13"
  memory_size      = each.value.memory
  timeout          = each.value.timeout

  environment {
    variables = each.value.env
  }

  depends_on = [aws_iam_role_policy.telemetry]
}

resource "aws_lambda_invocation" "schema" {
  function_name   = aws_lambda_function.telemetry["schema"].function_name
  input           = jsonencode({})
  lifecycle_scope = "CREATE_ONLY"
  triggers = {
    package_sha = data.archive_file.functions.output_base64sha256
    writer_id   = aws_rds_cluster_instance.writer.dbi_resource_id
  }

  lifecycle {
    postcondition {
      condition     = try(jsondecode(self.result).initialized == true, false)
      error_message = "The schema function did not confirm successful initialization."
    }
  }
}
