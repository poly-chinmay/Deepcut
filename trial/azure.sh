#!/bin/sh
# Makes the server for docs/trial.md in your Azure account, so that nobody has to click it together. Needs Azure's program `az`, signed in.
#   trial/azure.sh server DOMAIN               the server, its address, and the domain's records. Run again, it goes on where it stopped
#   trial/azure.sh record DOMAIN TYPE NAME VALUE    one more record of the domain: TXT, CNAME, or MX such as "10 mail.example.com"
#   trial/azure.sh backup                      a copy of the disk outside the server every night, kept for 7 days
#   trial/azure.sh show                        what there is
# Everything is in the group "deepcut". To end it all: az group delete --name deepcut
set -eu
group=deepcut vm=deepcut
SIZE=${SIZE:-Standard_B2ats_v2}                          # free for 12 months with a student account, as is a disk P6 of 64 GB
get() { az "$@" --only-show-errors --output tsv; }
quiet() { az "$@" --only-show-errors --output none; }

[ "$(get account show --query state)" = Enabled ] || { echo "Sign in first: az login" >&2; exit 2; }

case ${1:-} in
server)
    domain=${2:?DOMAIN}
    echo "$domain" | grep -Eqx '[a-z0-9-]+(\.[a-z0-9-]+)+' || { echo "DOMAIN must be a name such as deepcut.example." >&2; exit 2; }
    key=${KEY:-$HOME/.ssh/deepcut}
    [ -e "$key" ] || { mkdir -p "$(dirname "$key")"; ssh-keygen -q -t ed25519 -N '' -C deepcut -f "$key"; }
    for service in Microsoft.Compute Microsoft.Network; do quiet provider register --namespace "$service" --wait; done
    if [ "$(get group exists --name $group)" != true ]; then
        # A student account may only use a few regions. Of those, the nearest to India that has this size
        allowed=$(get policy assignment list --disable-scope-strict-match --query '[].parameters.listOfAllowedLocations.value[]' || true)
        place=
        echo "Ask Azure where there is room, which takes a few minutes"
        # Once for all regions, as each question takes as long as this one. Being closed in one zone of a region doesn't matter: the server asks for no zone
        rooms=$(get vm list-skus --size "$SIZE" --resource-type virtualMachines --query "[?name=='$SIZE' && length(restrictions[?type=='Location'])==\`0\`].locations[]" | tr '[:upper:]' '[:lower:]')
        for region in centralindia southindia southeastasia uaenorth eastasia polandcentral germanywestcentral italynorth francecentral swedencentral westeurope northeurope koreacentral japaneast $allowed; do
            [ -z "$allowed" ] || echo "$allowed" | grep -qx "$region" || continue
            if echo "$rooms" | grep -qx "$region"; then place=$region; break; fi
        done
        [ -n "$place" ] || { echo "No region of this account has the size $SIZE." >&2; exit 1; }
        quiet group create --name $group --location "$place"
    fi
    place=$(get group show --name $group --query location)
    quiet network public-ip create --resource-group $group --name $vm-ip --sku Standard --version IPv4 --allocation-method Static --location "$place"
    quiet network nsg create --resource-group $group --name $vm-nsg --location "$place"
    quiet network nsg rule create --resource-group $group --nsg-name $vm-nsg --name web-and-ssh --priority 100 --access Allow --protocol Tcp --direction Inbound --destination-port-ranges 22 80 443
    if [ -z "$(get vm list --resource-group $group --query '[].name')" ]; then
        echo "Make the server in $place"
        quiet vm create --resource-group $group --name $vm --location "$place" --image Ubuntu2404 --size "$SIZE" --storage-sku Premium_LRS --os-disk-size-gb 64 \
            --admin-username azureuser --authentication-type ssh --ssh-key-values "$key.pub" --public-ip-address $vm-ip --nsg $vm-nsg
    fi
    address=$(get network public-ip show --resource-group $group --name $vm-ip --query ipAddress)
    quiet network dns zone create --resource-group $group --name "$domain"
    [ "$(get network dns record-set a list --resource-group $group --zone-name "$domain" --query '[].ARecords[].ipv4Address')" = "$address" ] ||
        quiet network dns record-set a add-record --resource-group $group --zone-name "$domain" --record-set-name @ --ipv4-address "$address" --ttl 300
    echo "Server:  azureuser@$address in $place, with the key $key"
    echo "At the company of the domain, set these name servers:"
    get network dns zone show --resource-group $group --name "$domain" --query nameServers | tr '\t' '\n' | sed 's/\.$//; s/^/  /';;
record)
    domain=${2:?DOMAIN} type=${3:?TYPE} name=${4:?NAME} value=${5:?VALUE}
    case $type in
        TXT) quiet network dns record-set txt add-record --resource-group $group --zone-name "$domain" --record-set-name "$name" --value "$value";;
        MX) quiet network dns record-set mx add-record --resource-group $group --zone-name "$domain" --record-set-name "$name" --preference "${value%% *}" --exchange "${value#* }";;
        CNAME) quiet network dns record-set cname set-record --resource-group $group --zone-name "$domain" --record-set-name "$name" --cname "$value";;
        *) echo "TYPE must be TXT, CNAME or MX." >&2; exit 2;;
    esac;;
backup)
    place=$(get group show --name $group --query location)
    quiet provider register --namespace Microsoft.RecoveryServices --wait
    quiet backup vault create --resource-group $group --name $vm-vault --location "$place"
    quiet backup vault backup-properties set --resource-group $group --name $vm-vault --backup-storage-redundancy LocallyRedundant
    policy=$(mktemp); trap 'rm -f "$policy"' EXIT
    # The newer kind of policy, which the newer kind of server needs. Only the days are changed: the privacy page promises 7
    az backup policy show --resource-group $group --vault-name $vm-vault --name EnhancedPolicy --only-show-errors --output json | python3 -c '
import json, sys
p = json.load(sys.stdin)
keep, when = p["properties"]["retentionPolicy"], ["2027-01-01T21:00:00+00:00"]
p["properties"].update(instantRpRetentionRangeInDays=2, timeZone="UTC", schedulePolicy={"schedulePolicyType": "SimpleSchedulePolicyV2", "scheduleRunFrequency": "Daily", "dailySchedule": {"scheduleRunTimes": when}})
p["properties"]["retentionPolicy"] = {"retentionPolicyType": keep["retentionPolicyType"], "dailySchedule": {"retentionTimes": when, "retentionDuration": {"count": 7, "durationType": "Days"}}}
p["name"] = "seven-days"
for k in ("id", "eTag"): p.pop(k, None)
json.dump(p, sys.stdout)' > "$policy"
    quiet backup policy create --resource-group $group --vault-name $vm-vault --name seven-days --backup-management-type AzureIaasVM --policy "$policy"
    quiet backup protection enable-for-vm --resource-group $group --vault-name $vm-vault --vm $vm --policy-name seven-days
    echo "A copy every night at 21:00 UTC, kept for 7 days.";;
show) az resource list --resource-group $group --only-show-errors --output table;;
*) sed -n '2,7p' "$0" >&2; exit 2;;
esac
