#!/bin/sh
# Puts the commit that is checked out online: builds the images, brings the database up to date, then replaces the copies.
# A release whose copies aren't healthy, or that answers with errors, goes back by itself.
#   infra/release.sh us-east-1                 the commit that is checked out
#   infra/release.sh us-east-1 back COMMIT     back to an earlier release: no build, no migration, a few minutes
# Needs docker, aws (signed in) and terraform (infra/ initialised, settings in infra/terraform.tfvars).
set -eu
usage() { echo "usage: infra/release.sh REGION [back COMMIT]" >&2; exit 2; }
region=${1:-} how=${2:-forward}
[ -n "$region" ] || usage
cd "$(dirname "$0")/.."
tf() { terraform -chdir=infra "$@"; }
out() { tf output -json "$1" | python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$2"; }
digest() { aws ecr describe-images --region "$region" --repository-name "$1" --image-ids "imageTag=$commit" --query 'imageDetails[0].imageDigest' --output text 2> /dev/null; }
services="api pooler worker"

case $how in
  forward)
    [ $# = 1 ] || usage
    [ -z "$(git status --porcelain)" ] || { echo "There are changes that aren't committed. A release is a commit." >&2; exit 1; }
    commit=$(git rev-parse --short=12 HEAD)
    app=$(out images deepcut) pooler=$(out images deepcut-pooler)
    aws ecr get-login-password --region "$region" | docker login --username AWS --password-stdin "${app%%/*}"
    digest deepcut > /dev/null || { docker build --platform linux/amd64 -f hosted/Dockerfile -t "$app:$commit" . && docker push "$app:$commit"; }
    digest deepcut-pooler > /dev/null || { docker build --platform linux/amd64 --build-context hosted=hosted -t "$pooler:$commit" infra/pooler && docker push "$pooler:$commit"; } ;;
  back)
    [ $# = 3 ] || usage
    commit=$3 ;;
  *) usage ;;
esac

if ! app=$(digest deepcut) || ! pooler=$(digest deepcut-pooler); then echo "There are no images of $commit. The last 10 releases are kept." >&2; exit 1; fi
release="{commit=\"$commit\",app=\"$app\",pooler=\"$pooler\"}"

if [ "$how" = forward ]; then
  # The database first. Migrations only add, so the copies that still run, and the release before, go on working.
  tf apply -var "release=$release" -target='aws_ecs_task_definition.part["migrate"]'
  cluster=$(out migrate cluster)
  task=$(aws ecs run-task --region "$region" --launch-type FARGATE --cluster "$cluster" --task-definition "$(out tasks migrate)" --network-configuration "$(out migrate network)" --query 'tasks[0].taskArn' --output text)
  aws ecs wait tasks-stopped --region "$region" --cluster "$cluster" --tasks "$task"
  code=$(aws ecs describe-tasks --region "$region" --cluster "$cluster" --tasks "$task" --query 'tasks[0].containers[0].exitCode' --output text)
  [ "$code" = 0 ] || { echo "The migration failed ($code), and the copies weren't touched. Its log is /deepcut/migrate." >&2; exit 1; }
fi

tf apply -var "release=$release"
cluster=$(out migrate cluster)
# shellcheck disable=SC2086  # three names
aws ecs wait services-stable --region "$region" --cluster "$cluster" --services $services || echo "It takes longer than 10 minutes. Looking at what runs."
for s in $services; do
  runs=$(aws ecs describe-services --region "$region" --cluster "$cluster" --services "$s" --query "services[0].deployments[?status=='PRIMARY'] | [0].[taskDefinition, rolloutState]" --output text)
  # shellcheck disable=SC2086  # two words
  set -- $runs
  if [ "$1" != "$(out tasks "$s")" ] || [ "${2:-}" != COMPLETED ]; then
    echo "$s didn't take $commit (${2:-unknown}). If its copies weren't healthy, it went back by itself. Bring the rest back too: infra/release.sh $region back COMMIT. Its log is /deepcut/$s." >&2
    exit 1
  fi
done
# A terraform apply by hand must know what runs, or it would take everything offline.
echo "release = $release" > infra/release.auto.tfvars
echo "$(date -u +%Y-%m-%dT%H:%MZ) $commit" >> infra/releases.log
echo "Release $commit is online."
