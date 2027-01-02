# Two kinds of balancing. In front of the api it reads each request (layer 7), to send it to the copy with the least to do and only to
# copies that answer /readyz. In front of the poolers it only passes connections on (layer 4), because Postgres speaks no HTTP.

resource "aws_lb" "api" {
  name                       = "deepcut-api"
  load_balancer_type         = "application"
  internal                   = true
  subnets                    = [for i in range(2) : aws_subnet.all["private-${i}"].id]
  security_groups            = [aws_security_group.part["balancer"].id]
  idle_timeout               = 65 # longer than CloudFront's 60 and shorter than the api's 75, so nobody uses a connection that is just closing
  drop_invalid_header_fields = true
  desync_mitigation_mode     = "strictest"
  enable_deletion_protection = true
}

resource "aws_lb_listener" "api" {
  load_balancer_arn = aws_lb.api.arn
  port              = 443
  protocol          = "HTTPS"
  ssl_policy        = "ELBSecurityPolicy-TLS13-1-2-2021-06"
  certificate_arn   = aws_acm_certificate_validation.balancer.certificate_arn
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.api.arn
  }
}

resource "aws_lb_target_group" "api" {
  name                          = "deepcut-api"
  vpc_id                        = aws_vpc.main.id
  target_type                   = "ip"
  port                          = 8000
  protocol                      = "HTTPS"
  load_balancing_algorithm_type = "least_outstanding_requests" # a ranking takes 50 times as long as a rating, so taking turns would be unfair
  deregistration_delay          = 25                           # a copy that stops finishes what it began
  health_check {
    path                = "/readyz"
    protocol            = "HTTPS"
    interval            = 10
    timeout             = 5
    healthy_threshold   = 2
    unhealthy_threshold = 6 # a minute, so a short pause of the database doesn't restart every copy
  }
}

resource "aws_lb" "pooler" {
  name                             = "deepcut-pooler"
  load_balancer_type               = "network"
  internal                         = true
  subnets                          = [for i in range(2) : aws_subnet.all["data-${i}"].id]
  security_groups                  = [aws_security_group.part["pool_door"].id]
  enable_cross_zone_load_balancing = true
  enable_deletion_protection       = true
}

resource "aws_lb_listener" "pooler" {
  load_balancer_arn        = aws_lb.pooler.arn
  port                     = 6432
  protocol                 = "TCP" # pgbouncer does the encryption itself, so it holds from the api to the pooler
  tcp_idle_timeout_seconds = 3600
  default_action {
    type             = "forward"
    target_group_arn = aws_lb_target_group.pooler.arn
  }
}

resource "aws_lb_target_group" "pooler" {
  name                   = "deepcut-pooler"
  vpc_id                 = aws_vpc.main.id
  target_type            = "ip"
  port                   = 6432
  protocol               = "TCP"
  preserve_client_ip     = false
  deregistration_delay   = 30
  connection_termination = true
  health_check {
    protocol            = "TCP"
    interval            = 10
    healthy_threshold   = 2
    unhealthy_threshold = 2
  }
}

# The name in the pooler's certificate
resource "aws_route53_zone" "inside" {
  name = "deepcut.internal"
  vpc { vpc_id = aws_vpc.main.id }
}

resource "aws_route53_record" "pooler" {
  zone_id = aws_route53_zone.inside.zone_id
  name    = "pooler.deepcut.internal"
  type    = "A"
  alias {
    name                   = aws_lb.pooler.dns_name
    zone_id                = aws_lb.pooler.zone_id
    evaluate_target_health = true
  }
}
