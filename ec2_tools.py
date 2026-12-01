import os
import re
from datetime import datetime, timezone

import boto3
from botocore.exceptions import ClientError, NoCredentialsError, WaiterError

REGION = os.getenv("AWS_REGION", "us-east-1")

# Guardrail 1: micro/small instance types only
ALLOWED_INSTANCE_TYPES = {"t2.micro", "t2.small", "t3.micro", "t3.small"}
DEFAULT_INSTANCE_TYPE = "t2.micro"

# Guardrail 4: every instance gets this tag (we also use it to protect other instances)
MANAGED_TAG_KEY = "ManagedBy"
MANAGED_TAG_VALUE = "ec2-ai-agent"
OWNER_TAG = os.getenv("OWNER_TAG", "student")

INSTANCE_ID_PATTERN = re.compile(r"^i-[0-9a-f]{8,17}$")


class GuardrailError(Exception):
    """Raised when a request breaks one of our rules."""


def _ec2():
    # Guardrail 5: no keys here - boto3 reads them from C:\Users\<you>\.aws\credentials
    return boto3.client("ec2", region_name=REGION)


def _friendly_error(e):
    if isinstance(e, NoCredentialsError):
        return "AWS credentials not found. Copy them from AWS Academy into ~/.aws/credentials."
    if isinstance(e, ClientError):
        code = e.response["Error"]["Code"]
        if code in ("ExpiredToken", "RequestExpired", "AuthFailure"):
            return "AWS session expired. Start the lab again and copy the new credentials."
        return f"AWS error ({code}): {e.response['Error']['Message']}"
    return f"Error: {e}"

def validate_create(instance_type, name):
    itype = (instance_type or DEFAULT_INSTANCE_TYPE).strip().lower()
    if itype not in ALLOWED_INSTANCE_TYPES:
        raise GuardrailError(
            f"'{itype}' is not allowed. Allowed: {', '.join(sorted(ALLOWED_INSTANCE_TYPES))}"
        )
    clean_name = re.sub(r"[^A-Za-z0-9 _\-]", "", (name or "")).strip()[:50]
    return itype, clean_name or "ai-agent-instance"


def validate_terminate(instance_id):
    iid = (instance_id or "").strip()
    if not INSTANCE_ID_PATTERN.match(iid):
        raise GuardrailError(f"'{iid}' is not a valid instance ID.")
    try:
        res = _ec2().describe_instances(InstanceIds=[iid])
    except Exception as e:
        raise GuardrailError(_friendly_error(e))

    inst = res["Reservations"][0]["Instances"][0]
    tags = {t["Key"]: t["Value"] for t in inst.get("Tags", [])}
    if tags.get(MANAGED_TAG_KEY) != MANAGED_TAG_VALUE:
        raise GuardrailError(f"{iid} was not created by this agent, I won't terminate it.")
    state = inst["State"]["Name"]
    if state in ("shutting-down", "terminated"):
        raise GuardrailError(f"{iid} is already {state}.")
    return {
        "instance_id": iid,
        "name": tags.get("Name", "-"),
        "instance_type": inst["InstanceType"],
        "state": state,
        "public_ip": inst.get("PublicIpAddress", "N/A"),
    }

def _latest_amazon_linux_ami(ec2):
    images = ec2.describe_images(
        Owners=["amazon"],
        Filters=[
            {"Name": "name", "Values": ["al2023-ami-2023.*-x86_64"]},
            {"Name": "state", "Values": ["available"]},
        ],
    )["Images"]
    images.sort(key=lambda img: img["CreationDate"])
    return images[-1]["ImageId"]


def create_instance(instance_type, name):
    itype, clean_name = validate_create(instance_type, name)  # check again (defense in depth)
    tags = [
        {"Key": "Name", "Value": clean_name},
        {"Key": MANAGED_TAG_KEY, "Value": MANAGED_TAG_VALUE},
        {"Key": "Owner", "Value": OWNER_TAG},
        {"Key": "Project", "Value": "CloudComputing-Bonus"},
        {"Key": "CreatedAt", "Value": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")},
    ]
    try:
        ec2 = _ec2()
        ami = _latest_amazon_linux_ami(ec2)
        resp = ec2.run_instances(
            ImageId=ami,
            InstanceType=itype,
            MinCount=1,  # Guardrail 2: exactly one instance
            MaxCount=1,
            TagSpecifications=[
                {"ResourceType": "instance", "Tags": tags},
                {"ResourceType": "volume", "Tags": tags},
            ],
        )
        iid = resp["Instances"][0]["InstanceId"]
        try:
            ec2.get_waiter("instance_running").wait(
                InstanceIds=[iid], WaiterConfig={"Delay": 5, "MaxAttempts": 40}
            )
        except WaiterError:
            pass
        inst = ec2.describe_instances(InstanceIds=[iid])["Reservations"][0]["Instances"][0]
        return {
            "ok": True,
            "instance_id": iid,
            "public_ip": inst.get("PublicIpAddress", "N/A"),
            "state": inst["State"]["Name"],
            "instance_type": itype,
            "name": clean_name,
            "tags": {t["Key"]: t["Value"] for t in tags},
        }
    except Exception as e:
        return {"ok": False, "error": _friendly_error(e)}


def terminate_instance(instance_id):
    try:
        validate_terminate(instance_id)  # check again
        resp = _ec2().terminate_instances(InstanceIds=[instance_id])
        change = resp["TerminatingInstances"][0]
        return {
            "ok": True,
            "instance_id": instance_id,
            "previous_state": change["PreviousState"]["Name"],
            "current_state": change["CurrentState"]["Name"],
        }
    except GuardrailError as e:
        return {"ok": False, "error": str(e)}
    except Exception as e:
        return {"ok": False, "error": _friendly_error(e)}


def list_instances():
    try:
        res = _ec2().describe_instances(Filters=[
            {"Name": f"tag:{MANAGED_TAG_KEY}", "Values": [MANAGED_TAG_VALUE]},
            {"Name": "instance-state-name", "Values": ["pending", "running", "stopping", "stopped"]},
        ])
        instances = []
        for r in res["Reservations"]:
            for i in r["Instances"]:
                tags = {t["Key"]: t["Value"] for t in i.get("Tags", [])}
                instances.append({
                    "instance_id": i["InstanceId"],
                    "name": tags.get("Name", "-"),
                    "instance_type": i["InstanceType"],
                    "state": i["State"]["Name"],
                    "public_ip": i.get("PublicIpAddress", "N/A"),
                })
        return {"ok": True, "instances": instances}
    except Exception as e:
        return {"ok": False, "error": _friendly_error(e)}