output "api_url" {
  description = "Base URL of the public HTTPS API."
  value       = aws_apigatewayv2_api.telemetry.api_endpoint
  depends_on  = [aws_apigatewayv2_stage.default]
}

output "ingest_url" {
  description = "Public POST endpoint for accepting telemetry."
  value       = "${aws_apigatewayv2_api.telemetry.api_endpoint}/measurements"
  depends_on  = [aws_apigatewayv2_stage.default]
}

output "api_key_secret_name" {
  description = "Name of the Secrets Manager secret containing the shared API key."
  value       = aws_secretsmanager_secret.api_key.name
  depends_on  = [aws_secretsmanager_secret_version.api_key]
}

output "queue_url" {
  value = aws_sqs_queue.measurements.url
}

output "dlq_url" {
  value = aws_sqs_queue.dead_letter.url
}

output "processor_function_name" {
  value = aws_lambda_function.telemetry["processor"].function_name
}

output "database_cluster_arn" {
  value = aws_rds_cluster.measurements.arn
}

output "database_secret_arn" {
  value = local.database_env.DB_SECRET_ARN
}

output "database_name" {
  value = aws_rds_cluster.measurements.database_name
}

output "raw_table_name" {
  value = aws_dynamodb_table.raw.name
}

output "camera_bucket_name" {
  value = aws_s3_bucket.camera.bucket
}
