# One key for everything that is stored, and a secret for each thing that only some parts may know.
# Terraform writes the passwords, but doesn't keep them in its state. To change them all, raise password_version, apply, and run infra/release.sh.

data "aws_caller_identity" "me" {}

locals {
  account          = data.aws_caller_identity.me.account_id
  password_version = 1

  made = ["api_password", "worker_password", "redis_password"] # made here
  given = {                                                    # put in by infra/secrets.sh
    database_ca = "Amazon's certificate for the database, to recognise it by"
    pooler_ca   = "Our certificate for the pooler, to recognise it by"
    pooler_tls  = "The pooler's certificate and its key: {crt, key}"
    mail        = "The way to send mail: {url, password}"
  }
}

resource "aws_kms_key" "main" {
  description             = "Deepcut: database, secrets, logs, images"
  enable_key_rotation     = true
  deletion_window_in_days = 30
  policy                  = data.aws_iam_policy_document.key.json
}

resource "aws_kms_alias" "main" {
  name          = "alias/deepcut"
  target_key_id = aws_kms_key.main.key_id
}

data "aws_iam_policy_document" "key" {
  statement {
    sid       = "TheAccount"
    actions   = ["kms:*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["arn:aws:iam::${local.account}:root"]
    }
  }
  statement {
    sid       = "Logs"
    actions   = ["kms:Encrypt", "kms:Decrypt", "kms:ReEncrypt*", "kms:GenerateDataKey*", "kms:DescribeKey"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["logs.${var.region}.amazonaws.com"]
    }
    condition {
      test     = "ArnLike"
      variable = "kms:EncryptionContext:aws:logs:arn"
      values   = ["arn:aws:logs:${var.region}:${local.account}:log-group:/deepcut/*"]
    }
  }
  statement {
    sid       = "Alarms"
    actions   = ["kms:Decrypt", "kms:GenerateDataKey*"]
    resources = ["*"]
    principals {
      type        = "Service"
      identifiers = ["cloudwatch.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }
}

resource "aws_secretsmanager_secret" "all" {
  for_each                = merge({ for s in local.made : s => "Made by Terraform" }, local.given)
  name                    = "deepcut/${each.key}"
  description             = each.value
  kms_key_id              = aws_kms_key.main.arn
  recovery_window_in_days = 7
}

ephemeral "random_password" "made" {
  for_each = toset(local.made)
  length   = 48
  special  = false
}

resource "aws_secretsmanager_secret_version" "made" {
  for_each                 = toset(local.made)
  secret_id                = aws_secretsmanager_secret.all[each.key].id
  secret_string_wo         = ephemeral.random_password.made[each.key].result
  secret_string_wo_version = local.password_version
}

# Read back, so that Redis gets the password that was really saved, also after an apply that stopped half way
ephemeral "aws_secretsmanager_secret_version" "redis" {
  secret_id = aws_secretsmanager_secret_version.made["redis_password"].secret_id
}
