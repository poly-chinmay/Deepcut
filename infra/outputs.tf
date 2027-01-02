output "address" {
  value = "https://${var.domain}"
}

output "images" {
  description = "Where infra/release.sh puts the images."
  value       = { for name, r in aws_ecr_repository.all : name => r.repository_url }
}

output "tasks" {
  description = "What infra/release.sh expects to run afterwards."
  value       = { for name, t in aws_ecs_task_definition.part : name => t.arn }
}

output "migrate" {
  description = "How infra/release.sh runs the migration."
  value = {
    cluster = aws_ecs_cluster.main.name
    task    = aws_ecs_task_definition.part["migrate"].family
    network = "awsvpcConfiguration={subnets=[${join(",", [for i in range(2) : aws_subnet.all["data-${i}"].id])}],securityGroups=[${aws_security_group.part["migrate"].id}],assignPublicIp=DISABLED}"
  }
}

output "database" {
  description = "How infra/restore.sh makes a second database like the first."
  value = {
    name       = aws_db_instance.main.identifier
    subnets    = aws_db_subnet_group.data.name
    group      = aws_security_group.part["database"].id
    parameters = aws_db_parameter_group.main.name
    key        = aws_kms_key.main.arn
  }
}
