# What runs. Every container has a read-only disk, no rights of the system, and only its own secrets. None may call Amazon's services.

locals {
  running = var.release != null
  # Before the first release this name leads nowhere
  images = { deepcut = try(var.release.app, "sha256:${sha256("none")}"), deepcut-pooler = try(var.release.pooler, "sha256:${sha256("none")}") }
  secret = { for name, s in aws_secretsmanager_secret.all : name => s.arn }
  pool   = "pooler.deepcut.internal:6432/deepcut?sslmode=verify-full&sslrootcert=/run/deepcut/ca.crt"
  owner  = one(aws_db_instance.main.master_user_secret).secret_arn
  put_ca = "umask 077; printf '%s\\n' \"$CA\" > /run/deepcut/ca.crt; unset CA"

  tasks = {
    api = {
      image   = "deepcut", cpu = 1024, memory = 2048, port = 8000, stop = 30
      subnets = "private"
      # The image's own command, after its files are in place. The balancer doesn't check who made this certificate, only security groups say who may connect.
      start = "${local.put_ca}; openssl req -x509 -newkey ec -pkeyopt ec_paramgen_curve:P-256 -nodes -days 365 -subj /CN=api -keyout /run/deepcut/tls.key -out /run/deepcut/tls.crt 2>/dev/null; exec ${join(" ", local.api_command)}"
      environment = {
        PUBLIC_ORIGIN       = "https://${var.domain}"
        SIGN_UP             = var.sign_up
        EARLY_A_DAY         = tostring(var.early_a_day)
        LIBRARY_FINGERPRINT = var.library_fingerprint
        DATABASE_URL        = "postgresql://deepcut_api@${local.pool}"
        REDIS_URL           = "rediss://${aws_elasticache_replication_group.limits.primary_endpoint_address}:6379/0"
      }
      secrets = { CA = local.secret.pooler_ca, DATABASE_URL_PASSWORD = local.secret.api_password, REDIS_URL_PASSWORD = local.secret.redis_password }
      check   = null # the balancer asks /readyz
    }
    worker = {
      image   = "deepcut", cpu = 256, memory = 1024, port = null, stop = 45
      subnets = "outside"
      start   = "${local.put_ca}; exec python -m hosted.worker"
      environment = {
        PUBLIC_ORIGIN = "https://${var.domain}"
        DATABASE_URL  = "postgresql://deepcut_worker@${local.pool}"
        COLLECT       = var.collect
        EARLY_A_DAY   = tostring(var.early_a_day)
        MAIL_FROM     = "Deepcut <no-reply@${var.domain}>"
      }
      secrets = { CA = local.secret.pooler_ca, DATABASE_URL_PASSWORD = local.secret.worker_password, SMTP_URL = "${local.secret.mail}:url::", SMTP_URL_PASSWORD = "${local.secret.mail}:password::" }
      check   = ["CMD", "python", "-m", "hosted.worker", "check"]
    }
    pooler = {
      image       = "deepcut-pooler", cpu = 256, memory = 512, port = 6432, stop = 30
      subnets     = "data"
      start       = "exec /start.sh"
      environment = { DATABASE_HOST = aws_db_instance.main.address }
      secrets     = { CA = local.secret.database_ca, CERTIFICATE = "${local.secret.pooler_tls}:crt::", KEY = "${local.secret.pooler_tls}:key::", API_PASSWORD = local.secret.api_password, WORKER_PASSWORD = local.secret.worker_password }
      check       = null # the balancer opens a connection
    }
    migrate = {
      image       = "deepcut", cpu = 512, memory = 1024, port = null, stop = 120
      subnets     = "data"
      start       = "${local.put_ca}; exec python -m hosted.migrate"
      environment = { OWNER_DATABASE_URL = "postgresql://deepcut_owner@${aws_db_instance.main.endpoint}/deepcut?sslmode=verify-full&sslrootcert=/run/deepcut/ca.crt" }
      secrets     = { CA = local.secret.database_ca, OWNER_DATABASE_URL_PASSWORD = "${local.owner}:password::", API_DB_PASSWORD = local.secret.api_password, WORKER_DB_PASSWORD = local.secret.worker_password }
      check       = null
    }
  }

  # Read from the Dockerfile, so the limits of a copy are written down once
  api_command = jsondecode(regex("(?m)^CMD (\\[.*\\])$", file("${path.module}/../hosted/Dockerfile"))[0])
}

resource "aws_ecr_repository" "all" {
  for_each             = toset(["deepcut", "deepcut-pooler"])
  name                 = each.key
  image_tag_mutability = "IMMUTABLE" # a release stays what it was
  image_scanning_configuration { scan_on_push = true }
  encryption_configuration {
    encryption_type = "KMS"
    kms_key         = aws_kms_key.main.arn
  }
}

resource "aws_ecr_lifecycle_policy" "all" {
  for_each   = aws_ecr_repository.all
  repository = each.value.name
  policy = jsonencode({ rules = [{
    rulePriority = 1, description = "Keep the last 10 releases"
    selection    = { tagStatus = "any", countType = "imageCountMoreThan", countNumber = 10 }, action = { type = "expire" }
  }] })
}

resource "aws_ecs_cluster" "main" {
  name = "deepcut"
  setting {
    name  = "containerInsights"
    value = "disabled" # Costs more than it tells here. The usual numbers are free
  }
}

resource "aws_ecs_task_definition" "part" {
  for_each                 = local.tasks
  family                   = "deepcut-${each.key}"
  requires_compatibilities = ["FARGATE"]
  network_mode             = "awsvpc"
  cpu                      = each.value.cpu
  memory                   = each.value.memory
  execution_role_arn       = aws_iam_role.start[each.key].arn # fetches image and secrets before the start. The container itself has no role
  runtime_platform {
    operating_system_family = "LINUX"
    cpu_architecture        = "X86_64"
  }

  container_definitions = jsonencode([{
    name                   = each.key
    image                  = "${aws_ecr_repository.all[each.value.image].repository_url}@${local.images[each.value.image]}"
    essential              = true
    entryPoint             = ["sh", "-c"]
    command                = [each.value.start]
    portMappings           = each.value.port == null ? [] : [{ containerPort = each.value.port, hostPort = each.value.port, protocol = "tcp" }]
    environment            = [for name, value in each.value.environment : { name = name, value = value }]
    secrets                = [for name, arn in each.value.secrets : { name = name, valueFrom = arn }]
    readonlyRootFilesystem = true
    linuxParameters = {
      initProcessEnabled = true
      capabilities       = { drop = ["ALL"] }
      tmpfs              = [for folder in ["/tmp", "/run/deepcut"] : { containerPath = folder, size = 64 }]
    }
    stopTimeout = each.value.stop
    healthCheck = each.value.check == null ? null : { command = each.value.check, interval = 30, timeout = 10, retries = 3, startPeriod = 60 }
    logConfiguration = {
      logDriver = "awslogs"
      options = {
        awslogs-group = aws_cloudwatch_log_group.part[each.key].name, awslogs-region = var.region, awslogs-stream-prefix = each.key
        mode          = "non-blocking", max-buffer-size = "4m" # logs that can't be written must not stop the service
      }
    }
  }])

  depends_on = [aws_secretsmanager_secret_version.made]
}

resource "aws_ecs_service" "api" {
  count                             = local.running ? 1 : 0
  name                              = "api"
  cluster                           = aws_ecs_cluster.main.id
  task_definition                   = aws_ecs_task_definition.part["api"].arn
  launch_type                       = "FARGATE"
  desired_count                     = var.copies.least
  health_check_grace_period_seconds = 60
  network_configuration {
    subnets          = [for i in range(2) : aws_subnet.all["${local.tasks.api.subnets}-${i}"].id]
    security_groups  = [aws_security_group.part["api"].id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.api.arn
    container_name   = "api"
    container_port   = 8000
  }
  deployment_minimum_healthy_percent = 100 # new copies first, then the old ones go
  deployment_maximum_percent         = 200
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  # Copies can be healthy and still answer with errors. Then the old release comes back too.
  alarms {
    enable      = true
    rollback    = true
    alarm_names = [aws_cloudwatch_metric_alarm.all["errors"].alarm_name]
  }
  depends_on = [aws_lb_listener.api]
  lifecycle { ignore_changes = [desired_count] } # scaling decides
}

resource "aws_ecs_service" "pooler" {
  count           = local.running ? 1 : 0
  name            = "pooler"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.part["pooler"].arn
  launch_type     = "FARGATE"
  desired_count   = var.highly_available ? 2 : 1
  network_configuration {
    subnets          = [for i in range(2) : aws_subnet.all["${local.tasks.pooler.subnets}-${i}"].id]
    security_groups  = [aws_security_group.part["pooler"].id]
    assign_public_ip = false
  }
  load_balancer {
    target_group_arn = aws_lb_target_group.pooler.arn
    container_name   = "pooler"
    container_port   = 6432
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
  depends_on = [aws_lb_listener.pooler]
}

# One, because more people must never mean more requests to YouTube. During a release two overlap, and only one of them collects.
resource "aws_ecs_service" "worker" {
  count           = local.running ? 1 : 0
  name            = "worker"
  cluster         = aws_ecs_cluster.main.id
  task_definition = aws_ecs_task_definition.part["worker"].arn
  launch_type     = "FARGATE"
  desired_count   = 1
  network_configuration {
    subnets          = [for i in range(2) : aws_subnet.all["${local.tasks.worker.subnets}-${i}"].id]
    security_groups  = [aws_security_group.part["worker"].id]
    assign_public_ip = false
  }
  deployment_circuit_breaker {
    enable   = true
    rollback = true
  }
}

# More copies when the processors are busy. It takes about three minutes to notice and one to start; until then the api itself
# says "try again" rather than let everybody wait (docs/hosted.md, sizes).
resource "aws_appautoscaling_target" "api" {
  count              = local.running ? 1 : 0
  service_namespace  = "ecs"
  resource_id        = "service/${aws_ecs_cluster.main.name}/${aws_ecs_service.api[0].name}"
  scalable_dimension = "ecs:service:DesiredCount"
  min_capacity       = var.copies.least
  max_capacity       = var.copies.most
}

resource "aws_appautoscaling_policy" "api" {
  count              = local.running ? 1 : 0
  name               = "processor"
  policy_type        = "TargetTrackingScaling"
  service_namespace  = aws_appautoscaling_target.api[0].service_namespace
  resource_id        = aws_appautoscaling_target.api[0].resource_id
  scalable_dimension = aws_appautoscaling_target.api[0].scalable_dimension
  target_tracking_scaling_policy_configuration {
    target_value       = 60
    scale_out_cooldown = 30
    scale_in_cooldown  = 300
    predefined_metric_specification { predefined_metric_type = "ECSServiceAverageCPUUtilization" }
  }
}

# What may be fetched to start each part: its image, its log, its own secrets

data "aws_iam_policy_document" "assume" {
  for_each = toset(["ecs-tasks", "vpc-flow-logs"])
  statement {
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["${each.key}.amazonaws.com"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:SourceAccount"
      values   = [local.account]
    }
  }
}

resource "aws_iam_role" "start" {
  for_each           = local.tasks
  name               = "deepcut-start-${each.key}"
  assume_role_policy = data.aws_iam_policy_document.assume["ecs-tasks"].json
}

resource "aws_iam_role_policy" "start" {
  for_each = local.tasks
  role     = aws_iam_role.start[each.key].id
  policy   = data.aws_iam_policy_document.start[each.key].json
}

data "aws_iam_policy_document" "start" {
  for_each = local.tasks
  statement {
    sid       = "SignInToImages" # Amazon offers this one only for everything
    actions   = ["ecr:GetAuthorizationToken"]
    resources = ["*"]
  }
  statement {
    sid       = "Image"
    actions   = ["ecr:BatchCheckLayerAvailability", "ecr:BatchGetImage", "ecr:GetDownloadUrlForLayer"]
    resources = [aws_ecr_repository.all[each.value.image].arn]
  }
  statement {
    sid       = "Log"
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents"]
    resources = ["${aws_cloudwatch_log_group.part[each.key].arn}:*"]
  }
  statement {
    sid       = "Secrets"
    actions   = ["secretsmanager:GetSecretValue"]
    resources = distinct([for arn in values(each.value.secrets) : join(":", slice(split(":", arn), 0, 7))]) # without the :name:: that picks one value
  }
  statement {
    sid       = "ReadThem"
    actions   = ["kms:Decrypt"]
    resources = [aws_kms_key.main.arn]
    condition {
      test     = "StringEquals"
      variable = "kms:ViaService"
      values   = ["secretsmanager.${var.region}.amazonaws.com"]
    }
  }
}

# Mail leaves through Amazon SES, signed for the domain

resource "aws_sesv2_email_identity" "main" {
  email_identity = var.domain
  dkim_signing_attributes { next_signing_key_length = "RSA_2048_BIT" }
}

resource "aws_route53_record" "dkim" {
  count   = 3
  zone_id = data.aws_route53_zone.main.zone_id
  name    = "${aws_sesv2_email_identity.main.dkim_signing_attributes[0].tokens[count.index]}._domainkey.${var.domain}"
  type    = "CNAME"
  ttl     = 3600
  records = ["${aws_sesv2_email_identity.main.dkim_signing_attributes[0].tokens[count.index]}.dkim.amazonses.com"]
}

resource "aws_route53_record" "dmarc" {
  zone_id = data.aws_route53_zone.main.zone_id
  name    = "_dmarc.${var.domain}"
  type    = "TXT"
  ttl     = 3600
  records = ["v=DMARC1; p=reject; adkim=s"]
}

# May send mail from our name and nothing else. infra/secrets.sh makes its key.
resource "aws_iam_user" "mail" {
  name = "deepcut-mail"
}

resource "aws_iam_user_policy" "mail" {
  user   = aws_iam_user.mail.name
  policy = data.aws_iam_policy_document.mail.json
}

data "aws_iam_policy_document" "mail" {
  statement {
    actions   = ["ses:SendRawEmail"]
    resources = [aws_sesv2_email_identity.main.arn]
    condition {
      test     = "StringEquals"
      variable = "ses:FromAddress"
      values   = ["no-reply@${var.domain}"]
    }
  }
}
