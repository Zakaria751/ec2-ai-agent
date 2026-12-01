import ec2_tools as ec2

# 1) guardrail test - this must be refused
try:
    ec2.validate_create("t2.large", "bad")
except ec2.GuardrailError as e:
    print("Guardrail works:", e)

# 2) create a real instance
print("Creating... wait about a minute")
result = ec2.create_instance("t2.micro", "test-from-script")
print(result)

# 3) terminate it
if result["ok"]:
    print(ec2.terminate_instance(result["instance_id"]))