# What docs/hosted.md promises, checked against a pretend Amazon: no account, no keys, no cost. terraform -chdir=infra test

mock_provider "aws" {
  mock_data "aws_availability_zones" {
    defaults = { names = ["us-east-1a", "us-east-1b", "us-east-1c"] }
  }
  mock_data "aws_caller_identity" {
    defaults = { account_id = "111122223333" }
  }
  mock_data "aws_iam_policy_document" {
    defaults = { json = "{}" }
  }
  mock_ephemeral "aws_secretsmanager_secret_version" {
    defaults = { secret_string = "only-for-this-test-0123456789" }
  }
  mock_resource "aws_kms_key" {
    defaults = { arn = "arn:aws:kms:us-east-1:111122223333:key/a" }
  }
  mock_resource "aws_iam_role" {
    defaults = { arn = "arn:aws:iam::111122223333:role/a" }
  }
  mock_resource "aws_cloudwatch_log_group" {
    defaults = { arn = "arn:aws:logs:us-east-1:111122223333:log-group:a" }
  }
  mock_resource "aws_lb" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-1:111122223333:loadbalancer/app/a/1", dns_name = "a.elb.amazonaws.com", zone_id = "Z1", arn_suffix = "app/a/1" }
  }
  mock_resource "aws_lb_target_group" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-1:111122223333:targetgroup/a/1", arn_suffix = "targetgroup/a/1" }
  }
  mock_resource "aws_lb_listener" {
    defaults = { arn = "arn:aws:elasticloadbalancing:us-east-1:111122223333:listener/app/a/1/1" }
  }
  mock_resource "aws_acm_certificate" {
    defaults = { arn = "arn:aws:acm:us-east-1:111122223333:certificate/a" }
  }
  mock_resource "aws_acm_certificate_validation" {
    defaults = { certificate_arn = "arn:aws:acm:us-east-1:111122223333:certificate/a" }
  }
  mock_resource "aws_wafv2_web_acl" {
    defaults = { arn = "arn:aws:wafv2:us-east-1:111122223333:global/webacl/a/1" }
  }
  mock_resource "aws_cloudfront_function" {
    defaults = { arn = "arn:aws:cloudfront::111122223333:function/a" }
  }
  mock_resource "aws_secretsmanager_secret" {
    defaults = { arn = "arn:aws:secretsmanager:us-east-1:111122223333:secret:deepcut/a-AbCdEf", id = "arn:aws:secretsmanager:us-east-1:111122223333:secret:deepcut/a-AbCdEf" }
  }
  mock_resource "aws_ce_anomaly_monitor" {
    defaults = { arn = "arn:aws:ce::111122223333:anomalymonitor/a" }
  }
  mock_resource "aws_sns_topic" {
    defaults = { arn = "arn:aws:sns:us-east-1:111122223333:a" }
  }
  mock_resource "aws_ecs_task_definition" {
    defaults = { arn = "arn:aws:ecs:us-east-1:111122223333:task-definition/a:1" }
  }
  mock_resource "aws_ecs_cluster" {
    defaults = { id = "arn:aws:ecs:us-east-1:111122223333:cluster/deepcut" }
  }
}
mock_provider "random" {}

override_resource {
  target = aws_acm_certificate.balancer
  values = {
    arn = "arn:aws:acm:us-east-1:111122223333:certificate/b"
    domain_validation_options = [
      { domain_name = "deepcut.example", resource_record_name = "_a.deepcut.example", resource_record_type = "CNAME", resource_record_value = "a.acm-validations.aws" },
      { domain_name = "origin.deepcut.example", resource_record_name = "_b.origin.deepcut.example", resource_record_type = "CNAME", resource_record_value = "b.acm-validations.aws" },
    ]
  }
}
override_resource {
  target = aws_sesv2_email_identity.main
  values = { arn = "arn:aws:ses:us-east-1:111122223333:identity/a", dkim_signing_attributes = { tokens = ["a", "b", "c"] } }
}
override_resource {
  target = aws_db_instance.main
  values = { address = "db.internal", endpoint = "db.internal:5432", identifier = "deepcut", master_user_secret = [{ secret_arn = "arn:aws:secretsmanager:us-east-1:111122223333:secret:rds!db-a-AbCdEf" }] }
}

variables {
  domain = "deepcut.example"
  zone   = "deepcut.example"
  email  = "someone@example.com"
  release = {
    commit = "0123456789ab"
    app    = "sha256:aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"
    pooler = "sha256:bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb"
  }
}

run "network" {
  assert {
    condition     = alltrue([for s in aws_subnet.all : !s.map_public_ip_on_launch]) && !aws_ecs_service.api[0].network_configuration[0].assign_public_ip && !aws_ecs_service.worker[0].network_configuration[0].assign_public_ip && !aws_ecs_service.pooler[0].network_configuration[0].assign_public_ip
    error_message = "Something of ours would get a public address."
  }
  assert {
    condition     = aws_lb.api.internal && aws_lb.pooler.internal && !aws_db_instance.main.publicly_accessible
    error_message = "Only CloudFront may be reached from the internet."
  }
  assert {
    condition     = toset([for r in [aws_route.public, aws_route.outside] : r.route_table_id]) == toset([aws_route_table.kind["public"].id, aws_route_table.kind["outside"].id])
    error_message = "Only the outside network may have a way out."
  }
  assert {
    condition     = length(aws_vpc_security_group_ingress_rule.cloudfront[*]) == 1 && alltrue([for r in aws_vpc_security_group_ingress_rule.flow : r.cidr_ipv4 == null && r.referenced_security_group_id != null])
    error_message = "A door is open to addresses instead of to a part."
  }
  assert {
    condition     = toset([for k, f in local.flow : f.from if f.to == "database"]) == toset(["pooler", "migrate"]) && toset([for k, f in local.flow : f.from if f.to == "redis"]) == toset(["api"])
    error_message = "The database is for pooler and migrate, Redis for the api."
  }
  assert {
    condition     = alltrue([for k, r in aws_vpc_security_group_egress_rule.worker : r.security_group_id == aws_security_group.part["worker"].id]) && length(aws_vpc_security_group_egress_rule.worker) == 2
    error_message = "Only the worker may reach the internet."
  }
}

run "encryption" {
  assert {
    condition     = aws_db_instance.main.storage_encrypted && anytrue([for p in aws_db_parameter_group.main.parameter : p.name == "rds.force_ssl" && p.value == "1"])
    error_message = "The database must be encrypted, and speak only TLS."
  }
  assert {
    condition     = aws_elasticache_replication_group.limits.at_rest_encryption_enabled == "true" && aws_elasticache_replication_group.limits.transit_encryption_mode == "required"
    error_message = "Redis must be encrypted."
  }
  assert {
    condition     = aws_lb_listener.api.protocol == "HTTPS" && aws_lb_target_group.api.protocol == "HTTPS" && one(aws_cloudfront_vpc_origin.balancer.vpc_origin_endpoint_config).origin_protocol_policy == "https-only"
    error_message = "A part of the way from CloudFront to the api isn't encrypted."
  }
  assert {
    condition     = alltrue([for t in ["api", "worker", "migrate"] : strcontains(jsonencode(local.tasks[t].environment), "sslmode=verify-full")]) && startswith(local.tasks.api.environment.REDIS_URL, "rediss://")
    error_message = "A part doesn't check whom it talks to."
  }
  assert {
    condition     = alltrue([for g in aws_cloudwatch_log_group.part : g.retention_in_days == 365 && g.kms_key_id != null])
    error_message = "Logs are kept for a year, encrypted."
  }
}

run "secrets" {
  # Every setting of a container that is a secret comes from Secrets Manager, and each part has only its own.
  # LIBRARY_KEY_SHA256 is no secret: nobody gets from it to the key, which is 32 random bytes and stays on the owner's computer.
  assert {
    condition     = alltrue([for t in local.tasks : alltrue([for name, value in t.environment : name == "LIBRARY_KEY_SHA256" || !can(regex("PASSWORD|KEY|SECRET", name))])])
    error_message = "A secret is in the plain settings."
  }
  assert {
    condition     = !contains(keys(local.tasks.api.secrets), "OWNER_DATABASE_URL_PASSWORD") && !contains(keys(local.tasks.worker.secrets), "OWNER_DATABASE_URL_PASSWORD")
    error_message = "Only migrate may have the owner's password."
  }
  assert {
    condition     = alltrue([for t in aws_ecs_task_definition.part : t.task_role_arn == null])
    error_message = "A container may call Amazon's services."
  }
  assert {
    condition     = alltrue([for t in aws_ecs_task_definition.part : alltrue([for c in jsondecode(t.container_definitions) : c.readonlyRootFilesystem && c.linuxParameters.capabilities.drop == ["ALL"]])])
    error_message = "A container could change its own program."
  }
}

run "edge" {
  assert {
    condition     = one(aws_cloudfront_distribution.main.viewer_certificate).minimum_protocol_version == "TLSv1.2_2021"
    error_message = "TLS 1.2 or newer."
  }
  assert {
    condition     = length(aws_cloudfront_distribution.main.logging_config) == 0 && alltrue([for r in aws_wafv2_web_acl.edge.rule : !one(r.visibility_config).sampled_requests_enabled]) && length(aws_lb.api.access_logs) == 0
    error_message = "A log would hold people's addresses. docs/hosted.md and the privacy page say none does."
  }
  assert {
    condition     = length(aws_wafv2_web_acl.edge.rule) == 12 && length(distinct([for r in aws_wafv2_web_acl.edge.rule : r.priority])) == 12
    error_message = "A rule is missing, or two have the same place in the order."
  }
  assert {
    condition     = strcontains(aws_cloudfront_function.address.code, "x-deepcut-address") && alltrue([for b in aws_cloudfront_distribution.main.ordered_cache_behavior : length(b.function_association) == 1])
    error_message = "The api wouldn't know whom it counts."
  }
}

run "scaling" {
  assert {
    condition     = aws_appautoscaling_target.api[0].min_capacity == 2 && aws_appautoscaling_target.api[0].max_capacity == 10 && one(aws_appautoscaling_policy.api[0].target_tracking_scaling_policy_configuration).target_value == 60
    error_message = "2 to 10 copies, aiming at 60% of the processor."
  }
  assert {
    condition     = aws_ecs_service.worker[0].desired_count == 1
    error_message = "More workers would ask YouTube for more."
  }
  # Each side of a kept connection waits longer than the one that uses it: CloudFront, then the balancer, then the api.
  assert {
    condition = (
      one(one(aws_cloudfront_distribution.main.origin).vpc_origin_config).origin_keepalive_timeout < aws_lb.api.idle_timeout &&
      aws_lb.api.idle_timeout < tonumber(local.api_command[index(local.api_command, "--timeout-keep-alive") + 1])
    )
    error_message = "Somebody would use a connection that is just closing."
  }
  assert {
    condition     = aws_db_instance.main.backup_retention_period == 7
    error_message = "Backups go after 7 days."
  }
}

run "releases_and_alarms" {
  assert {
    condition     = alltrue([for t in aws_ecs_task_definition.part : can(regex("@sha256:[0-9a-f]{64}$", jsondecode(t.container_definitions)[0].image))]) && alltrue([for r in aws_ecr_repository.all : r.image_tag_mutability == "IMMUTABLE"])
    error_message = "A release must be named by what is in it."
  }
  assert {
    condition     = alltrue([for s in [aws_ecs_service.api[0], aws_ecs_service.pooler[0], aws_ecs_service.worker[0]] : one(s.deployment_circuit_breaker).rollback]) && one(aws_ecs_service.api[0].alarms).rollback
    error_message = "A bad release must go back by itself."
  }
  assert {
    condition     = toset(keys(aws_cloudwatch_metric_alarm.all)) == toset(["no-copy-works", "errors", "slow", "database-busy", "database-full", "jobs-are-stuck"]) && alltrue([for a in aws_cloudwatch_metric_alarm.all : length(a.alarm_actions) == 1]) && aws_cloudwatch_metric_alarm.all["jobs-are-stuck"].treat_missing_data == "breaching" && aws_cloudwatch_metric_alarm.down[0].treat_missing_data == "breaching"
    error_message = "An alarm is missing, tells nobody, or takes silence for good news."
  }
  assert {
    condition     = alltrue([for s in [aws_sns_topic_subscription.alarms, aws_sns_topic_subscription.outside] : s.endpoint == var.email]) && one(aws_ce_anomaly_subscription.jumps.subscriber).address == var.email && length(aws_budgets_budget.monthly.notification) == 3
    error_message = "Every alarm and every warning about cost goes to one address."
  }
}

run "small" {
  variables {
    highly_available = false
    copies           = { least = 1, most = 4 }
  }
  assert {
    condition     = !aws_db_instance.main.multi_az && aws_elasticache_replication_group.limits.num_cache_clusters == 1 && aws_ecs_service.pooler[0].desired_count == 1 && alltrue([for e in aws_vpc_endpoint.service : length(e.subnet_ids) == 1])
    error_message = "Something is still there twice."
  }
}

run "before_the_first_release" {
  variables { release = null }
  assert {
    condition     = length(aws_ecs_service.api) + length(aws_ecs_service.worker) + length(aws_ecs_service.pooler) + length(aws_cloudwatch_metric_alarm.all) + length(aws_cloudwatch_metric_alarm.down) == 0
    error_message = "Nothing may run before there is something to run."
  }
}

run "wrong_settings" {
  command = plan
  variables {
    release = { commit = "x", app = "latest", pooler = "latest" }
    domain  = "https://deepcut.example"
    collect = "yes"
    copies  = { least = 3, most = 50 }
  }
  expect_failures = [var.release, var.domain, var.collect, var.copies]
}
