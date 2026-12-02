data "aws_caller_identity" "current" {}

data "aws_availability_zones" "standard" {
  state = "available"

  filter {
    name   = "zone-type"
    values = ["availability-zone"]
  }
}

resource "aws_vpc" "database" {
  cidr_block           = "10.73.0.0/24"
  enable_dns_support   = true
  enable_dns_hostnames = true
}

resource "aws_subnet" "database" {
  for_each = toset(slice(sort(data.aws_availability_zones.standard.names), 0, 2))

  vpc_id                  = aws_vpc.database.id
  availability_zone       = each.key
  cidr_block              = cidrsubnet(aws_vpc.database.cidr_block, 2, index(sort(data.aws_availability_zones.standard.names), each.key))
  map_public_ip_on_launch = false
}

resource "aws_db_subnet_group" "database" {
  name       = "${var.name_prefix}-private"
  subnet_ids = [for subnet in aws_subnet.database : subnet.id]
}

resource "aws_security_group" "database" {
  name        = "${var.name_prefix}-aurora"
  description = "Aurora has no direct application ingress; functions use Data API."
  vpc_id      = aws_vpc.database.id
}

resource "aws_rds_cluster" "measurements" {
  cluster_identifier          = "${var.name_prefix}-measurements"
  engine                      = "aurora-postgresql"
  engine_mode                 = "provisioned"
  engine_version              = var.aurora_engine_version
  database_name               = "telemetry"
  master_username             = "telemetryadmin"
  manage_master_user_password = true
  enable_http_endpoint        = true
  db_subnet_group_name        = aws_db_subnet_group.database.name
  vpc_security_group_ids      = [aws_security_group.database.id]
  storage_encrypted           = true
  backup_retention_period     = 1
  skip_final_snapshot         = true
  delete_automated_backups    = true

  serverlessv2_scaling_configuration {
    min_capacity             = 0
    max_capacity             = 2
    seconds_until_auto_pause = 300
  }
}

resource "aws_rds_cluster_instance" "writer" {
  identifier                 = "${var.name_prefix}-writer"
  cluster_identifier         = aws_rds_cluster.measurements.id
  instance_class             = "db.serverless"
  engine                     = aws_rds_cluster.measurements.engine
  engine_version             = aws_rds_cluster.measurements.engine_version
  db_subnet_group_name       = aws_db_subnet_group.database.name
  publicly_accessible        = false
  auto_minor_version_upgrade = true
}

resource "aws_dynamodb_table" "raw" {
  name         = "${var.name_prefix}-raw"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "sensor_id"
  range_key    = "measured_at"

  attribute {
    name = "sensor_id"
    type = "S"
  }

  attribute {
    name = "measured_at"
    type = "S"
  }
}

resource "aws_s3_bucket" "camera" {
  bucket        = "${var.name_prefix}-${data.aws_caller_identity.current.account_id}-${var.aws_region}-camera"
  force_destroy = true
}

resource "aws_s3_bucket_public_access_block" "camera" {
  bucket                  = aws_s3_bucket.camera.id
  block_public_acls       = true
  block_public_policy     = true
  ignore_public_acls      = true
  restrict_public_buckets = true
}

resource "aws_s3_bucket_server_side_encryption_configuration" "camera" {
  bucket = aws_s3_bucket.camera.id

  rule {
    apply_server_side_encryption_by_default {
      sse_algorithm = "AES256"
    }
  }
}

resource "aws_s3_bucket_policy" "camera" {
  bucket = aws_s3_bucket.camera.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Sid       = "DenyInsecureTransport"
      Effect    = "Deny"
      Principal = "*"
      Action    = "s3:*"
      Resource  = [aws_s3_bucket.camera.arn, "${aws_s3_bucket.camera.arn}/*"]
      Condition = { Bool = { "aws:SecureTransport" = "false" } }
    }]
  })
  depends_on = [aws_s3_bucket_public_access_block.camera]
}
