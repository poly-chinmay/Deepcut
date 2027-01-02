# One network in two data centers, with a subnet of each kind in both. What may talk to what is the table `flows`; everything else is closed.

data "aws_availability_zones" "here" {
  state            = "available"
  exclude_zone_ids = ["use1-az3", "usw1-az2", "apne1-az3", "cac1-az3"] # CloudFront can't reach into these
  filter {
    name   = "opt-in-status"
    values = ["opt-in-not-required"]
  }
}

data "aws_ec2_managed_prefix_list" "cloudfront" {
  name = "com.amazonaws.global.cloudfront.origin-facing"
}

locals {
  zones = slice(data.aws_availability_zones.here.names, 0, 2)
  kinds = {
    public  = 0 # only the way out for the worker. Nothing of ours is in it
    private = 1 # load balancer and api. No way out
    data    = 2 # pooler, database, redis, migrate. No way out
    outside = 3 # worker. A way out, none in
  }
  subnets = { for pair in setproduct(keys(local.kinds), range(2)) : "${pair[0]}-${pair[1]}" => { kind = pair[0], at = pair[1] } }

  parts = {
    balancer  = "The load balancer. Only CloudFront reaches it"
    api       = "The copies of the api"
    pool_door = "The balancer in front of the poolers"
    pooler    = "pgbouncer"
    database  = "Postgres"
    redis     = "Counters for limits"
    worker    = "Jobs and mail"
    migrate   = "Runs once per release"
    endpoints = "Amazon's own services, reached without the internet"
  }

  # from, to, port
  flows = [
    ["balancer", "api", 8000],
    ["api", "pool_door", 6432],
    ["api", "redis", 6379],
    ["worker", "pool_door", 6432],
    ["pool_door", "pooler", 6432],
    ["pooler", "database", 5432],
    ["migrate", "database", 5432],
    ["api", "endpoints", 443],
    ["pooler", "endpoints", 443],
    ["worker", "endpoints", 443],
    ["migrate", "endpoints", 443],
  ]
  flow = { for f in local.flows : "${f[0]}-${f[1]}" => { from = f[0], to = f[1], port = f[2] } }
}

resource "aws_vpc" "main" {
  cidr_block           = "10.20.0.0/16"
  enable_dns_support   = true
  enable_dns_hostnames = true
  tags                 = { Name = "deepcut" }
}

# A new network comes with a group that lets everything through. This closes it.
resource "aws_default_security_group" "closed" {
  vpc_id = aws_vpc.main.id
}

resource "aws_subnet" "all" {
  for_each                = local.subnets
  vpc_id                  = aws_vpc.main.id
  cidr_block              = cidrsubnet(aws_vpc.main.cidr_block, 8, local.kinds[each.value.kind] * 10 + each.value.at)
  availability_zone       = local.zones[each.value.at]
  map_public_ip_on_launch = false
  tags                    = { Name = "deepcut-${each.key}" }
}

# Ways out. CloudFront also needs the gateway to exist before it can reach into the network, though its traffic doesn't pass it.

resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags   = { Name = "deepcut" }
}

resource "aws_eip" "out" {
  domain = "vpc"
  tags   = { Name = "deepcut-out" }
}

# One is enough: there is one worker, and while it has no way out its jobs wait.
resource "aws_nat_gateway" "out" {
  allocation_id = aws_eip.out.id
  subnet_id     = aws_subnet.all["public-0"].id
  tags          = { Name = "deepcut-out" }
  depends_on    = [aws_internet_gateway.main]
}

resource "aws_route_table" "kind" {
  for_each = local.kinds
  vpc_id   = aws_vpc.main.id
  tags     = { Name = "deepcut-${each.key}" }
}

resource "aws_route" "public" {
  route_table_id         = aws_route_table.kind["public"].id
  destination_cidr_block = "0.0.0.0/0"
  gateway_id             = aws_internet_gateway.main.id
}

resource "aws_route" "outside" {
  route_table_id         = aws_route_table.kind["outside"].id
  destination_cidr_block = "0.0.0.0/0"
  nat_gateway_id         = aws_nat_gateway.out.id
}

resource "aws_route_table_association" "all" {
  for_each       = local.subnets
  subnet_id      = aws_subnet.all[each.key].id
  route_table_id = aws_route_table.kind[each.value.kind].id
}

# Who may talk to whom

resource "aws_security_group" "part" {
  for_each    = local.parts
  name        = "deepcut-${each.key}"
  description = each.value
  vpc_id      = aws_vpc.main.id
  tags        = { Name = "deepcut-${each.key}" }
}

resource "aws_vpc_security_group_egress_rule" "flow" {
  for_each                     = local.flow
  description                  = "to ${each.value.to}"
  security_group_id            = aws_security_group.part[each.value.from].id
  referenced_security_group_id = aws_security_group.part[each.value.to].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

resource "aws_vpc_security_group_ingress_rule" "flow" {
  for_each                     = local.flow
  description                  = "from ${each.value.from}"
  security_group_id            = aws_security_group.part[each.value.to].id
  referenced_security_group_id = aws_security_group.part[each.value.from].id
  ip_protocol                  = "tcp"
  from_port                    = each.value.port
  to_port                      = each.value.port
}

# The list holds every CloudFront server, but the balancer has no public address, so only our own distribution finds a way to it.
resource "aws_vpc_security_group_ingress_rule" "cloudfront" {
  description       = "from CloudFront"
  security_group_id = aws_security_group.part["balancer"].id
  prefix_list_id    = data.aws_ec2_managed_prefix_list.cloudfront.id
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

resource "aws_vpc_security_group_egress_rule" "worker" {
  for_each          = { youtube = 443, mail = 465 }
  description       = "to the internet: ${each.key}"
  security_group_id = aws_security_group.part["worker"].id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

# Container images are kept in S3
resource "aws_vpc_security_group_egress_rule" "images" {
  for_each          = toset(["api", "pooler", "worker", "migrate"])
  description       = "to S3, for images"
  security_group_id = aws_security_group.part[each.key].id
  prefix_list_id    = aws_vpc_endpoint.s3.prefix_list_id
  ip_protocol       = "tcp"
  from_port         = 443
  to_port           = 443
}

# Images, secrets and logs, for parts that have no way to the internet

resource "aws_vpc_endpoint" "service" {
  for_each            = toset(["ecr.api", "ecr.dkr", "logs", "secretsmanager"])
  vpc_id              = aws_vpc.main.id
  service_name        = "com.amazonaws.${var.region}.${each.key}"
  vpc_endpoint_type   = "Interface"
  private_dns_enabled = true
  subnet_ids          = [for i in range(var.highly_available ? 2 : 1) : aws_subnet.all["data-${i}"].id]
  security_group_ids  = [aws_security_group.part["endpoints"].id]
  policy              = data.aws_iam_policy_document.own_account.json
  tags                = { Name = "deepcut-${each.key}" }
}

# A stolen key of another account can't be used to carry data out through these.
data "aws_iam_policy_document" "own_account" {
  statement {
    actions   = ["*"]
    resources = ["*"]
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
    condition {
      test     = "StringEquals"
      variable = "aws:PrincipalAccount"
      values   = [local.account]
    }
  }
}

resource "aws_vpc_endpoint" "s3" {
  vpc_id            = aws_vpc.main.id
  service_name      = "com.amazonaws.${var.region}.s3"
  vpc_endpoint_type = "Gateway"
  route_table_ids   = [for k in ["private", "data", "outside"] : aws_route_table.kind[k].id]
  policy            = data.aws_iam_policy_document.images.json
  tags              = { Name = "deepcut-s3" }
}

data "aws_iam_policy_document" "images" {
  statement {
    actions   = ["s3:GetObject"]
    resources = ["arn:aws:s3:::prod-${var.region}-starport-layer-bucket/*"]
    principals {
      type        = "AWS"
      identifiers = ["*"]
    }
  }
}

# What was refused, to notice when something tries doors. Addresses here are those of our own parts, not of people.

resource "aws_flow_log" "refused" {
  vpc_id          = aws_vpc.main.id
  traffic_type    = "REJECT"
  iam_role_arn    = aws_iam_role.flow_log.arn
  log_destination = aws_cloudwatch_log_group.part["network"].arn
}

resource "aws_iam_role" "flow_log" {
  name               = "deepcut-flow-log"
  assume_role_policy = data.aws_iam_policy_document.assume["vpc-flow-logs"].json
}

resource "aws_iam_role_policy" "flow_log" {
  role   = aws_iam_role.flow_log.id
  policy = data.aws_iam_policy_document.flow_log.json
}

data "aws_iam_policy_document" "flow_log" {
  statement {
    actions   = ["logs:CreateLogStream", "logs:PutLogEvents", "logs:DescribeLogStreams"]
    resources = ["${aws_cloudwatch_log_group.part["network"].arn}:*"]
  }
}
