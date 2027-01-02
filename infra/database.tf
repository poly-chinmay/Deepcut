resource "aws_db_instance" "main" {
  identifier     = var.database_name
  engine         = "postgres"
  engine_version = "17"
  instance_class = var.database_class
  multi_az       = var.highly_available

  db_name                       = "deepcut"
  username                      = "deepcut_owner" # only migrate signs in as this one
  manage_master_user_password   = true            # Amazon makes the password, keeps it in Secrets Manager and changes it every week
  master_user_secret_kms_key_id = aws_kms_key.main.arn

  storage_type          = "gp3"
  allocated_storage     = 20
  max_allocated_storage = 100
  storage_encrypted     = true
  kms_key_id            = aws_kms_key.main.arn

  db_subnet_group_name   = aws_db_subnet_group.data.name
  vpc_security_group_ids = [aws_security_group.part["database"].id]
  publicly_accessible    = false
  parameter_group_name   = aws_db_parameter_group.main.name
  ca_cert_identifier     = "rds-ca-rsa2048-g1"

  # With backups on, Amazon also keeps every change, so any moment of the 7 days can be restored, up to about 5 minutes ago.
  backup_retention_period   = 7 # docs/hosted.md promises that a deleted account is gone from backups after 7 days
  backup_window             = "03:00-04:00"
  maintenance_window        = "sun:04:30-sun:05:30"
  copy_tags_to_snapshot     = true
  delete_automated_backups  = true
  deletion_protection       = true
  final_snapshot_identifier = "${var.database_name}-last"

  auto_minor_version_upgrade            = true
  performance_insights_enabled          = true
  performance_insights_retention_period = 7
  performance_insights_kms_key_id       = aws_kms_key.main.arn
}

resource "aws_db_parameter_group" "main" {
  name_prefix = "deepcut-"
  family      = "postgres17"
  parameter {
    name  = "rds.force_ssl"
    value = "1"
  }
  parameter {
    name  = "idle_in_transaction_session_timeout" # a copy that died in the middle holds no locks for long
    value = "30000"
  }
  parameter {
    name  = "log_error_verbosity" # without DETAIL, which can hold an email
    value = "terse"
  }
  lifecycle { create_before_destroy = true }
}

resource "aws_db_subnet_group" "data" {
  name       = "deepcut"
  subnet_ids = [for i in range(2) : aws_subnet.all["data-${i}"].id]
}

# Counters for limits. Losing them loses no data, so there are no backups.
resource "aws_elasticache_replication_group" "limits" {
  replication_group_id       = "deepcut"
  description                = "Counters for limits"
  engine                     = "valkey"
  engine_version             = "8.0"
  node_type                  = "cache.t4g.micro"
  num_cache_clusters         = var.highly_available ? 2 : 1
  automatic_failover_enabled = var.highly_available
  multi_az_enabled           = var.highly_available
  port                       = 6379
  parameter_group_name       = aws_elasticache_parameter_group.limits.name
  subnet_group_name          = aws_elasticache_subnet_group.data.name
  security_group_ids         = [aws_security_group.part["redis"].id]
  at_rest_encryption_enabled = true
  kms_key_id                 = aws_kms_key.main.arn
  transit_encryption_enabled = true
  transit_encryption_mode    = "required"
  auth_token_wo              = ephemeral.aws_secretsmanager_secret_version.redis.secret_string
  auth_token_wo_version      = local.password_version
  auth_token_update_strategy = "SET"
  snapshot_retention_limit   = 0
  apply_immediately          = true
}

resource "aws_elasticache_parameter_group" "limits" {
  name   = "deepcut"
  family = "valkey8"
  parameter {
    name  = "maxmemory-policy"
    value = "volatile-ttl"
  }
}

resource "aws_elasticache_subnet_group" "data" {
  name       = "deepcut"
  subnet_ids = [for i in range(2) : aws_subnet.all["data-${i}"].id]
}
