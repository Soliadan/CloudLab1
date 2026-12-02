locals {
  routes = {
    ingest  = { method = "POST", path = "/measurements" }
    history = { method = "GET", path = "/sensors/{sensor_id}/history" }
    camera  = { method = "POST", path = "/camera/upload-url" }
  }
}

resource "aws_apigatewayv2_api" "telemetry" {
  name          = "${var.name_prefix}-telemetry"
  protocol_type = "HTTP"
}

resource "aws_apigatewayv2_integration" "telemetry" {
  for_each = local.routes

  api_id                 = aws_apigatewayv2_api.telemetry.id
  integration_type       = "AWS_PROXY"
  integration_uri        = aws_lambda_function.telemetry[each.key].invoke_arn
  integration_method     = "POST"
  payload_format_version = "2.0"
  timeout_milliseconds   = 30000
}

resource "aws_apigatewayv2_route" "telemetry" {
  for_each = local.routes

  api_id    = aws_apigatewayv2_api.telemetry.id
  route_key = "${each.value.method} ${each.value.path}"
  target    = "integrations/${aws_apigatewayv2_integration.telemetry[each.key].id}"
}

resource "aws_lambda_permission" "gateway" {
  for_each = local.routes

  statement_id  = "InvokeFromTelemetryGateway"
  action        = "lambda:InvokeFunction"
  function_name = aws_lambda_function.telemetry[each.key].function_name
  principal     = "apigateway.amazonaws.com"
  source_arn    = "${aws_apigatewayv2_api.telemetry.execution_arn}/$default/${each.value.method}${replace(each.value.path, "{sensor_id}", "*")}"
}

resource "aws_apigatewayv2_stage" "default" {
  api_id      = aws_apigatewayv2_api.telemetry.id
  name        = "$default"
  auto_deploy = true

  default_route_settings {
    throttling_burst_limit = 250
    throttling_rate_limit  = 180
  }

  depends_on = [
    aws_apigatewayv2_route.telemetry,
    aws_lambda_permission.gateway,
    aws_lambda_event_source_mapping.measurements,
    aws_secretsmanager_secret_version.api_key,
  ]
}
