# The edge: CloudFront answers near the person, keeps the app's files, and lets AWS WAF look at every request first.
# Both are ruled from us-east-1, wherever the rest runs. The numbers are those of edge/ on one machine.

data "aws_route53_zone" "main" { name = var.zone }

locals {
  origin_name = "origin.${var.domain}" # only a name for the certificate. No DNS record leads to it

  # "union select explained" is a fine search, and a video title may hold almost anything. So these rules of Amazon's only put a label on a
  # request, and our rules below refuse what has one, except where people write words. Same exceptions as in edge/waf.conf. SQL never holds
  # what people write (docs/hosted.md), and the page shows it as text, so this is the second wall and not the first.
  words = {
    query = { path = "^/api/(find|ask)$", rules = {
      core-rule-set = { for r in ["EC2MetaDataSSRF", "GenericLFI", "GenericRFI", "RestrictedExtensions", "CrossSiteScripting"] : "${r}_QUERYARGUMENTS" => "${r}_QueryArguments" }
      sql-database  = { for r in ["SQLi", "SQLiExtendedPatterns"] : "${r}_QUERYARGUMENTS" => "${r}_QueryArguments" }
    } }
    body = { path = "^/api/(topics|tonight|path|library|early)$", rules = {
      core-rule-set = { for r in ["EC2MetaDataSSRF", "GenericLFI", "GenericRFI", "CrossSiteScripting"] : "${r}_BODY" => "${r}_Body" }
      sql-database  = { for r in ["SQLi", "SQLiExtendedPatterns"] : "${r}_BODY" => "${r}_Body" }
    } }
  }
  labelled = { for group in ["core-rule-set", "sql-database"] : group => flatten([for w in local.words : keys(w.rules[group])]) }

  managed = { for name, labelled in {
    AWSManagedRulesAmazonIpReputationList = []
    # Our own rule on size is stricter for bodies. Searches in other scripts grow three times as long in an address.
    AWSManagedRulesCommonRuleSet         = concat(["SizeRestrictions_BODY", "SizeRestrictions_QUERYSTRING"], local.labelled.core-rule-set)
    AWSManagedRulesKnownBadInputsRuleSet = []
    AWSManagedRulesSQLiRuleSet           = local.labelled.sql-database
    AWSManagedRulesBotControlRuleSet     = []
  } : name => labelled if name != "AWSManagedRulesBotControlRuleSet" || var.bot_control }

  # Requests a minute from one address
  rates = {
    sign-in = { limit = 20, path = "^/api/(account/(code|session)|early)/?$" }
    api     = { limit = 1200, path = "^/api/" }
    all     = { limit = 3000, path = "^/" }
  }
}

resource "aws_cloudfront_distribution" "main" {
  enabled         = true
  comment         = "Deepcut"
  aliases         = [var.domain]
  http_version    = "http2and3"
  is_ipv6_enabled = true
  price_class     = "PriceClass_All"
  web_acl_id      = aws_wafv2_web_acl.edge.arn

  origin {
    origin_id   = "balancer"
    domain_name = local.origin_name
    vpc_origin_config {
      vpc_origin_id            = aws_cloudfront_vpc_origin.balancer.id
      origin_keepalive_timeout = 60 # seconds a connection stays open for the next request. The balancer closes later, the api last
      origin_read_timeout      = 30
    }
  }

  # The app's own files. The api says how long each may be kept.
  default_cache_behavior {
    target_origin_id       = "balancer"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = data.aws_cloudfront_cache_policy.files.id # without cookies, so an answer for one person can't be kept for another
    compress               = true
  }

  # For the alarm that watches from outside. Never from the cache, which would hide that everything behind it is gone.
  ordered_cache_behavior {
    path_pattern           = "/up"
    target_origin_id       = "balancer"
    viewer_protocol_policy = "https-only"
    allowed_methods        = ["GET", "HEAD"]
    cached_methods         = ["GET", "HEAD"]
    cache_policy_id        = data.aws_cloudfront_cache_policy.nothing.id
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.up.arn
    }
  }

  ordered_cache_behavior {
    path_pattern             = "/api/*"
    target_origin_id         = "balancer"
    viewer_protocol_policy   = "https-only"
    allowed_methods          = ["GET", "HEAD", "OPTIONS", "PUT", "POST", "PATCH", "DELETE"] # CloudFront offers DELETE only with all of them
    cached_methods           = ["GET", "HEAD"]
    cache_policy_id          = data.aws_cloudfront_cache_policy.nothing.id
    origin_request_policy_id = data.aws_cloudfront_origin_request_policy.everything.id
    compress                 = true
    function_association {
      event_type   = "viewer-request"
      function_arn = aws_cloudfront_function.address.arn
    }
  }

  viewer_certificate {
    acm_certificate_arn      = aws_acm_certificate_validation.edge.certificate_arn
    minimum_protocol_version = "TLSv1.2_2021"
    ssl_support_method       = "sni-only"
  }

  restrictions {
    geo_restriction { restriction_type = "none" }
  }
}

data "aws_cloudfront_cache_policy" "files" { name = "Managed-CachingOptimized" }
data "aws_cloudfront_cache_policy" "nothing" { name = "Managed-CachingDisabled" }
data "aws_cloudfront_origin_request_policy" "everything" { name = "Managed-AllViewer" }

# The balancer has no public address. CloudFront reaches it from inside the network.
resource "aws_cloudfront_vpc_origin" "balancer" {
  vpc_origin_endpoint_config {
    name                   = "deepcut"
    arn                    = aws_lb.api.arn
    http_port              = 80
    https_port             = 443
    origin_protocol_policy = "https-only"
    origin_ssl_protocols {
      items    = ["TLSv1.2"]
      quantity = 1
    }
  }
  depends_on = [aws_internet_gateway.main, aws_lb_listener.api]
}

# hosted/limits.py counts by this header. Whatever the browser sent in it is overwritten.
# X-Real-IP, the usual name, is one that CloudFront doesn't let functions set.
resource "aws_cloudfront_function" "address" {
  name    = "deepcut-address"
  comment = "Tells the api which address a request comes from"
  runtime = "cloudfront-js-2.0"
  code    = <<-JS
    function handler(event) {
      event.request.headers['x-deepcut-address'] = { value: event.viewer.ip }
      return event.request
    }
  JS
}

# /up asks the api whether it is ready. It says yes or no and nothing else.
resource "aws_cloudfront_function" "up" {
  name    = "deepcut-up"
  comment = "Sends /up to /readyz"
  runtime = "cloudfront-js-2.0"
  code    = <<-JS
    function handler(event) {
      event.request.uri = '/readyz'
      return event.request
    }
  JS
}

# WAF. It keeps no log and no samples, because those would hold people's addresses and what they look for. Counts stay.

resource "aws_wafv2_web_acl" "edge" {
  region      = "us-east-1"
  name        = "deepcut"
  description = "What may reach Deepcut"
  scope       = "CLOUDFRONT"

  default_action {
    allow {}
  }

  custom_response_body {
    key          = "slower"
    content_type = "APPLICATION_JSON"
    content      = jsonencode({ error = "That was a lot at once. Deepcut goes on in a moment." })
  }
  custom_response_body {
    key          = "large"
    content_type = "APPLICATION_JSON"
    content      = jsonencode({ error = "The request is too large." })
  }
  custom_response_body {
    key          = "nothing"
    content_type = "APPLICATION_JSON"
    content      = jsonencode({ error = "There is nothing at this address." })
  }

  # Look at more of a body than we allow, or the size rule couldn't tell 16 kB from 20 kB
  association_config {
    request_body {
      cloudfront { default_size_inspection_limit = "KB_32" }
    }
  }

  dynamic "rule" {
    for_each = { for i, name in keys(local.rates) : name => i }
    content {
      name     = "rate-${rule.key}"
      priority = rule.value
      action {
        block {
          custom_response {
            response_code            = 429
            custom_response_body_key = "slower"
            response_header {
              name  = "Retry-After"
              value = "60"
            }
          }
        }
      }
      statement {
        rate_based_statement {
          limit                 = local.rates[rule.key].limit
          evaluation_window_sec = 60
          aggregate_key_type    = "IP"
          scope_down_statement {
            regex_match_statement {
              regex_string = local.rates[rule.key].path
              field_to_match {
                uri_path {}
              }
              text_transformation {
                priority = 0
                type     = "URL_DECODE"
              }
              text_transformation {
                priority = 1
                type     = "NORMALIZE_PATH"
              }
              text_transformation {
                priority = 2
                type     = "LOWERCASE"
              }
            }
          }
        }
      }
      visibility_config {
        cloudwatch_metrics_enabled = true
        sampled_requests_enabled   = false
        metric_name                = "rate-${rule.key}"
      }
    }
  }

  # The api's health is for the balancer only
  rule {
    name     = "health"
    priority = 10
    action {
      block {
        custom_response {
          response_code            = 404
          custom_response_body_key = "nothing"
        }
      }
    }
    statement {
      regex_match_statement {
        regex_string = "^/(healthz|readyz)"
        field_to_match {
          uri_path {}
        }
        text_transformation {
          priority = 0
          type     = "URL_DECODE"
        }
        text_transformation {
          priority = 1
          type     = "NORMALIZE_PATH"
        }
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      sampled_requests_enabled   = false
      metric_name                = "health"
    }
  }

  rule {
    name     = "methods"
    priority = 12
    action {
      block {
        custom_response { response_code = 405 }
      }
    }
    statement {
      not_statement {
        statement {
          regex_match_statement {
            regex_string = "^(GET|HEAD|POST|DELETE)$"
            field_to_match {
              method {}
            }
            text_transformation {
              priority = 0
              type     = "NONE"
            }
          }
        }
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      sampled_requests_enabled   = false
      metric_name                = "methods"
    }
  }

  rule {
    name     = "size"
    priority = 11
    action {
      block {
        custom_response {
          response_code            = 413
          custom_response_body_key = "large"
        }
      }
    }
    statement {
      size_constraint_statement {
        comparison_operator = "GT"
        size                = 20000
        field_to_match {
          body { oversize_handling = "MATCH" }
        }
        text_transformation {
          priority = 0
          type     = "NONE"
        }
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      sampled_requests_enabled   = false
      metric_name                = "size"
    }
  }

  dynamic "rule" {
    for_each = { for i, name in keys(local.managed) : name => 20 + i }
    content {
      name     = rule.key
      priority = rule.value
      override_action {
        none {}
      }
      statement {
        managed_rule_group_statement {
          vendor_name = "AWS"
          name        = rule.key
          dynamic "rule_action_override" {
            for_each = local.managed[rule.key]
            content {
              name = rule_action_override.value
              action_to_use {
                count {}
              }
            }
          }
        }
      }
      visibility_config {
        cloudwatch_metrics_enabled = true
        sampled_requests_enabled   = false
        metric_name                = rule.key
      }
    }
  }

  dynamic "rule" {
    for_each = { for i, name in keys(local.words) : name => 40 + i }
    content {
      name     = "words-in-${rule.key}"
      priority = rule.value
      action {
        block {}
      }
      statement {
        and_statement {
          statement {
            or_statement {
              dynamic "statement" {
                for_each = flatten([for group, rules in local.words[rule.key].rules : [for label in values(rules) : "awswaf:managed:aws:${group}:${label}"]])
                content {
                  label_match_statement {
                    scope = "LABEL"
                    key   = statement.value
                  }
                }
              }
            }
          }
          statement {
            not_statement {
              statement {
                regex_match_statement {
                  regex_string = local.words[rule.key].path
                  field_to_match {
                    uri_path {}
                  }
                  text_transformation {
                    priority = 0
                    type     = "NONE"
                  }
                }
              }
            }
          }
        }
      }
      visibility_config {
        cloudwatch_metrics_enabled = true
        sampled_requests_enabled   = false
        metric_name                = "words-in-${rule.key}"
      }
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    sampled_requests_enabled   = false
    metric_name                = "deepcut"
  }
}

# Names and certificates

resource "aws_route53_record" "main" {
  for_each = toset(["A", "AAAA"])
  zone_id  = data.aws_route53_zone.main.zone_id
  name     = var.domain
  type     = each.key
  alias {
    name                   = aws_cloudfront_distribution.main.domain_name
    zone_id                = aws_cloudfront_distribution.main.hosted_zone_id
    evaluate_target_health = false
  }
}

# Only Amazon may make certificates for this name
resource "aws_route53_record" "certificates" {
  zone_id = data.aws_route53_zone.main.zone_id
  name    = var.domain
  type    = "CAA"
  ttl     = 3600
  records = ["0 issue \"amazon.com\""]
}

resource "aws_acm_certificate" "edge" {
  region            = "us-east-1"
  domain_name       = var.domain
  validation_method = "DNS"
  lifecycle { create_before_destroy = true }
}

resource "aws_acm_certificate" "balancer" {
  domain_name               = var.domain
  subject_alternative_names = [local.origin_name]
  validation_method         = "DNS"
  lifecycle { create_before_destroy = true }
}

# Amazon asks for the same record for the same name in every region, so these prove both certificates
resource "aws_route53_record" "proof" {
  for_each = toset([var.domain, local.origin_name])
  zone_id  = data.aws_route53_zone.main.zone_id
  name     = one([for o in aws_acm_certificate.balancer.domain_validation_options : o.resource_record_name if o.domain_name == each.key])
  type     = one([for o in aws_acm_certificate.balancer.domain_validation_options : o.resource_record_type if o.domain_name == each.key])
  records  = [one([for o in aws_acm_certificate.balancer.domain_validation_options : o.resource_record_value if o.domain_name == each.key])]
  ttl      = 300
}

resource "aws_acm_certificate_validation" "edge" {
  region                  = "us-east-1"
  certificate_arn         = aws_acm_certificate.edge.arn
  validation_record_fqdns = [aws_route53_record.proof[var.domain].fqdn]
}

resource "aws_acm_certificate_validation" "balancer" {
  certificate_arn         = aws_acm_certificate.balancer.arn
  validation_record_fqdns = [for r in aws_route53_record.proof : r.fqdn]
}
