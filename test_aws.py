import boto3

ec2 = boto3.client("ec2", region_name="us-east-1")
response = ec2.describe_instances()
print("Connected to AWS successfully!")
print("Number of reservations:", len(response["Reservations"]))