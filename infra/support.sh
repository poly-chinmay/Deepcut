#!/bin/sh
# The support commands of docs/operations.md, in the cloud. They run as a container inside the network, because nobody outside reaches the database.
#   infra/support.sh us-east-1 invite ann@example.com
#   infra/support.sh us-east-1 erase-again 0f8fad5b-d9cb-469f-a165-70867728950e ...
set -eu
[ $# -ge 3 ] || { echo "usage: infra/support.sh REGION remove|allow|delete-account|invite|uninvite|erase-again|sign-out WHOM ..." >&2; exit 2; }
region=$1; shift
cd "$(dirname "$0")"
out() { terraform output -json "$1" | python3 -c 'import json, sys; print(json.load(sys.stdin)[sys.argv[1]])' "$2"; }
# The words go in as a value and never as part of the command
overrides=$(python3 - "$@" <<'PY'
import json, sys
if any(c.isspace() for word in sys.argv[1:] for c in word): raise SystemExit("No spaces within a word.")
start = "umask 077; printf '%s\\n' \"$CA\" > /run/deepcut/ca.crt; unset CA; set -f; exec python -m hosted.support $WORDS"
print(json.dumps({"containerOverrides": [{"name": "migrate", "command": [start], "environment": [{"name": "WORDS", "value": " ".join(sys.argv[1:])}]}]}))
PY
)
cluster=$(out migrate cluster)
task=$(aws ecs run-task --region "$region" --launch-type FARGATE --cluster "$cluster" --task-definition "$(out tasks migrate)" --network-configuration "$(out migrate network)" --overrides "$overrides" --query 'tasks[0].taskArn' --output text)
aws ecs wait tasks-stopped --region "$region" --cluster "$cluster" --tasks "$task"
aws logs get-log-events --region "$region" --log-group-name /deepcut/migrate --log-stream-name "migrate/migrate/${task##*/}" --query 'events[].message' --output text
code=$(aws ecs describe-tasks --region "$region" --cluster "$cluster" --tasks "$task" --query 'tasks[0].containers[0].exitCode' --output text)
[ "$code" = 0 ] || { echo "That did not work ($code)." >&2; exit 1; }
