# Logs, alarms by mail, and a warning about cost.

resource "aws_cloudwatch_log_group" "part" {
  for_each          = toset([for name in concat(keys(local.tasks), ["network"]) : name])
  name              = "/deepcut/${each.key}"
  retention_in_days = 365 # the privacy page says so, and India's rules ask for a year
  kms_key_id        = aws_kms_key.main.arn
}

resource "aws_sns_topic" "alarms" {
  name              = "deepcut-alarms"
  kms_master_key_id = aws_kms_key.main.arn
}

resource "aws_sns_topic_subscription" "alarms" {
  topic_arn = aws_sns_topic.alarms.arn
  protocol  = "email"
  endpoint  = var.email
}

# The worker writes a line a minute: {"jobs_waiting": 3, "oldest_job_s": 12}
resource "aws_cloudwatch_log_metric_filter" "jobs" {
  name           = "deepcut-oldest-job"
  log_group_name = aws_cloudwatch_log_group.part["worker"].name
  pattern        = "{ $.oldest_job_s = * }"
  metric_transformation {
    namespace = "Deepcut"
    name      = "OldestJobSeconds"
    value     = "$.oldest_job_s"
  }
}

# hosted/limits.py writes it when all people together asked for more codes than an hour allows
resource "aws_cloudwatch_log_metric_filter" "codes" {
  name           = "deepcut-too-many-codes"
  log_group_name = aws_cloudwatch_log_group.part["api"].name
  pattern        = "{ $.too_many_codes = * }"
  metric_transformation {
    namespace = "Deepcut"
    name      = "TooManyCodes"
    value     = "1"
  }
}

locals {
  balancer = { LoadBalancer = aws_lb.api.arn_suffix }
  copies   = merge(local.balancer, { TargetGroup = aws_lb_target_group.api.arn_suffix })
  database = { DBInstanceIdentifier = aws_db_instance.main.identifier }

  # what it means, where, which number, over how many periods of 5 minutes, and when it is too much
  alarms = {
    no-copy-works  = { text = "No copy of the api is healthy.", space = "AWS/ApplicationELB", metric = "HealthyHostCount", by = local.copies, statistic = "Maximum", is = "LessThanThreshold", than = 1, times = 1, silence = "breaching" }
    errors         = { text = "Many answers were errors. 503 counts too: it says that Deepcut is too busy.", space = "AWS/ApplicationELB", metric = "HTTPCode_Target_5XX_Count", by = local.balancer, statistic = "Sum", is = "GreaterThanThreshold", than = 50, times = 2, silence = "notBreaching" }
    slow           = { text = "One answer in twenty takes longer than 2 seconds.", space = "AWS/ApplicationELB", metric = "TargetResponseTime", by = local.balancer, statistic = "p95", is = "GreaterThanThreshold", than = 2, times = 3, silence = "notBreaching" }
    database-busy  = { text = "The database has been busy for 15 minutes.", space = "AWS/RDS", metric = "CPUUtilization", by = local.database, statistic = "Average", is = "GreaterThanThreshold", than = 80, times = 3, silence = "missing" }
    database-full  = { text = "The database has less than 3 GB left.", space = "AWS/RDS", metric = "FreeStorageSpace", by = local.database, statistic = "Minimum", is = "LessThanThreshold", than = 3000000000, times = 1, silence = "missing" }
    jobs-are-stuck = { text = "A job is overdue by 10 minutes, or the worker is gone. Nobody gets a code to sign in.", space = "Deepcut", metric = "OldestJobSeconds", by = {}, statistic = "Maximum", is = "GreaterThanThreshold", than = 600, times = 2, silence = "breaching" }
    code-flood     = { text = "More sign-in codes were asked for than an hour allows. Someone may be flooding, and new people can't sign in.", space = "Deepcut", metric = "TooManyCodes", by = {}, statistic = "Sum", is = "GreaterThanThreshold", than = 0, times = 1, silence = "notBreaching" }
  }
}

resource "aws_cloudwatch_metric_alarm" "all" {
  for_each            = local.running ? local.alarms : {}
  alarm_name          = "deepcut-${each.key}"
  alarm_description   = each.value.text
  namespace           = each.value.space
  metric_name         = each.value.metric
  dimensions          = each.value.by
  statistic           = startswith(each.value.statistic, "p") ? null : each.value.statistic
  extended_statistic  = startswith(each.value.statistic, "p") ? each.value.statistic : null
  comparison_operator = each.value.is
  threshold           = each.value.than
  period              = 300
  evaluation_periods  = each.value.times
  treat_missing_data  = each.value.silence
  alarm_actions       = [aws_sns_topic.alarms.arn]
  ok_actions          = [aws_sns_topic.alarms.arn]
}

resource "aws_budgets_budget" "monthly" {
  name         = "deepcut"
  budget_type  = "COST"
  limit_amount = var.monthly_budget
  limit_unit   = "USD"
  time_unit    = "MONTHLY"
  dynamic "notification" {
    for_each = { nearly = ["ACTUAL", 80], reached = ["ACTUAL", 100], heading_there = ["FORECASTED", 100] }
    content {
      notification_type          = notification.value[0]
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value[1]
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.email]
    }
  }
}

# A jump in what something costs, also while the month is still below the budget. Amazon looks about three times a day.

resource "aws_ce_anomaly_monitor" "jumps" {
  name              = "deepcut"
  monitor_type      = "DIMENSIONAL"
  monitor_dimension = "SERVICE"
}

resource "aws_ce_anomaly_subscription" "jumps" {
  name             = "deepcut"
  frequency        = "DAILY"
  monitor_arn_list = [aws_ce_anomaly_monitor.jumps.arn]
  subscriber {
    type    = "EMAIL"
    address = var.email
  }
  threshold_expression {
    dimension {
      key           = "ANOMALY_TOTAL_IMPACT_ABSOLUTE"
      match_options = ["GREATER_THAN_OR_EQUAL"]
      values        = ["10"] # dollars
    }
  }
}

# Is Deepcut there, seen from outside? Amazon asks https://<domain>/up from several continents, which passes the edge, the balancer,
# a copy of the api, the pooler and the database. These numbers are kept in us-east-1 only, and so is their alarm.

resource "aws_route53_health_check" "outside" {
  count             = local.running ? 1 : 0
  type              = "HTTPS"
  fqdn              = var.domain
  port              = 443
  resource_path     = "/up"
  request_interval  = 30
  failure_threshold = 3
  tags              = { Name = "deepcut" }
}

resource "aws_cloudwatch_metric_alarm" "down" {
  count               = local.running ? 1 : 0
  region              = "us-east-1"
  alarm_name          = "deepcut-is-down"
  alarm_description   = "Deepcut can't be opened from outside."
  namespace           = "AWS/Route53"
  metric_name         = "HealthCheckStatus"
  dimensions          = { HealthCheckId = aws_route53_health_check.outside[0].id }
  statistic           = "Minimum"
  comparison_operator = "LessThanThreshold"
  threshold           = 1
  period              = 60
  evaluation_periods  = 2
  treat_missing_data  = "breaching"
  alarm_actions       = [aws_sns_topic.outside.arn]
  ok_actions          = [aws_sns_topic.outside.arn]
}

resource "aws_sns_topic" "outside" {
  # checkov:skip=CKV_AWS_26: our key is in another region, and all this says is that a public website is down
  region = "us-east-1"
  name   = "deepcut-is-down"
}

resource "aws_sns_topic_subscription" "outside" {
  region    = "us-east-1"
  topic_arn = aws_sns_topic.outside.arn
  protocol  = "email"
  endpoint  = var.email
}
