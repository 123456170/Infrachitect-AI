"""
InfraArchitect AI — Autonomous Cloud Infrastructure Design Agent
Supports AWS · Azure · GCP  |  No hardcoded API key required
"""

import streamlit as st
import json, re, textwrap
from dataclasses import dataclass, field
from typing import Optional

# ── optional LLM client (graceful fallback to rule-based engine) ──────────────
try:
    import openai as _openai
    OPENAI_AVAILABLE = True
except ImportError:
    OPENAI_AVAILABLE = False

try:
    import anthropic as _anthropic
    ANTHROPIC_AVAILABLE = True
except ImportError:
    ANTHROPIC_AVAILABLE = False

# ── page config ───────────────────────────────────────────────────────────────
st.set_page_config(
    page_title="InfraArchitect AI",
    page_icon="🏗️",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ── custom CSS ────────────────────────────────────────────────────────────────
st.markdown("""
<style>
    [data-testid="stAppViewContainer"] { background: #0f1117; color: #e2e8f0; }
    .hero { background: linear-gradient(135deg,#1e3a5f,#0d2137);
            border-radius:16px; padding:2rem 2.5rem; margin-bottom:1.5rem;
            border:1px solid #2d4a6e; }
    .hero h1 { font-size:2.4rem; font-weight:800; color:#60a5fa; margin:0; }
    .hero p  { color:#94a3b8; margin:.5rem 0 0; font-size:1.05rem; }
    .card    { background:#1e293b; border:1px solid #334155;
               border-radius:12px; padding:1.2rem 1.5rem; margin-bottom:1rem; }
    .card h3 { color:#38bdf8; margin-top:0; font-size:1.1rem; }
    .pill    { display:inline-block; background:#0f3460; color:#60a5fa;
               border-radius:20px; padding:.15rem .75rem; font-size:.8rem;
               margin:.2rem .2rem 0 0; }
    .score-bar-wrap { background:#1e293b; border-radius:8px; overflow:hidden;
                      height:18px; margin-bottom:.3rem; }
    .score-bar      { height:18px; border-radius:8px;
                      background:linear-gradient(90deg,#3b82f6,#06b6d4); }
    .cost-row { display:flex; justify-content:space-between;
                border-bottom:1px solid #334155; padding:.4rem 0; }
    code { background:#0f1117; border-radius:6px; }
    .stCodeBlock > div { background:#0d1117 !important; }
</style>
""", unsafe_allow_html=True)

# ─────────────────────────────────────────────────────────────────────────────
# DATA MODELS
# ─────────────────────────────────────────────────────────────────────────────
@dataclass
class Requirements:
    rps: int = 500
    users: int = 1_000
    storage_gb: int = 100
    growth_rate: str = "moderate"
    compliance: list = field(default_factory=list)
    rto_minutes: int = 60
    rpo_minutes: int = 30
    budget_usd: int = 2_000
    cloud: str = "AWS"
    description: str = ""

@dataclass
class ArchitectureDecision:
    pattern: str = ""
    reason: str = ""
    components: dict = field(default_factory=dict)
    terraform: str = ""
    cost_breakdown: dict = field(default_factory=dict)
    waf_scores: dict = field(default_factory=dict)
    recommendations: list = field(default_factory=list)

# ─────────────────────────────────────────────────────────────────────────────
# RULE-BASED REQUIREMENT EXTRACTOR
# ─────────────────────────────────────────────────────────────────────────────
def extract_requirements(text: str) -> Requirements:
    r = Requirements(description=text)
    t = text.lower()

    # RPS
    m = re.search(r'(\d[\d,]*)\s*(?:req|request|rps|r/s)', t)
    if m:   r.rps = int(m.group(1).replace(",", ""))
    elif "million" in t:  r.rps = 10_000
    elif "thousand" in t: r.rps = 1_000

    # Concurrent users
    m = re.search(r'(\d[\d,]*)\s*(?:concurrent|active)?\s*user', t)
    if m:   r.users = int(m.group(1).replace(",", ""))

    # Storage
    m = re.search(r'(\d[\d,]*)\s*(?:tb|terabyte)', t)
    if m:   r.storage_gb = int(m.group(1).replace(",", "")) * 1024
    else:
        m = re.search(r'(\d[\d,]*)\s*(?:gb|gigabyte)', t)
        if m: r.storage_gb = int(m.group(1).replace(",", ""))

    # Budget
    m = re.search(r'\$\s*(\d[\d,]*)', t)
    if m:   r.budget_usd = int(m.group(1).replace(",", ""))

    # Compliance
    for c in ["gdpr", "hipaa", "pci", "soc2", "iso27001", "fedramp"]:
        if c in t: r.compliance.append(c.upper())

    # RTO/RPO
    m = re.search(r'rto[:\s]*(\d+)\s*(min|hour|hr)', t)
    if m:
        n = int(m.group(1))
        r.rto_minutes = n if "min" in m.group(2) else n * 60

    # Cloud
    if "azure" in t:  r.cloud = "Azure"
    elif "gcp" in t or "google" in t: r.cloud = "GCP"
    else:             r.cloud = "AWS"

    # Growth
    if any(w in t for w in ["rapid","fast","aggressive","hyper"]):
        r.growth_rate = "rapid"
    elif any(w in t for w in ["slow","minimal","steady"]):
        r.growth_rate = "slow"

    return r

# ─────────────────────────────────────────────────────────────────────────────
# ARCHITECTURE SELECTOR
# ─────────────────────────────────────────────────────────────────────────────
AWS_COMPONENTS = {
    "Monolith":      dict(Compute="ECS Fargate (single AZ)", DB="RDS PostgreSQL Multi-AZ",
                          Cache="ElastiCache Redis", Queue="SQS Standard",
                          CDN="CloudFront", LB="ALB", Security="WAF + Shield Standard",
                          IAM="IAM Roles + Policies", Monitoring="CloudWatch + X-Ray"),
    "Microservices": dict(Compute="EKS (3-AZ node groups)", DB="Aurora PostgreSQL Global",
                          Cache="ElastiCache Redis Cluster", Queue="SQS FIFO + SNS",
                          CDN="CloudFront", LB="ALB + NLB", Security="WAF + Shield Advanced + GuardDuty",
                          IAM="IRSA + AWS SSO", Monitoring="CloudWatch + X-Ray + Prometheus/Grafana"),
    "Serverless":    dict(Compute="Lambda + API Gateway", DB="DynamoDB On-Demand",
                          Cache="DAX", Queue="EventBridge + SQS",
                          CDN="CloudFront", LB="API Gateway", Security="WAF + Cognito",
                          IAM="Lambda Execution Roles", Monitoring="CloudWatch Insights + X-Ray"),
    "Hybrid":        dict(Compute="EC2 Auto Scaling + On-Prem VMs", DB="RDS + On-Prem Oracle",
                          Cache="ElastiCache Redis", Queue="SQS + MQ",
                          CDN="CloudFront", LB="ALB", Security="Direct Connect + WAF",
                          IAM="IAM + AD Connector", Monitoring="CloudWatch + Prometheus"),
}

AZURE_COMPONENTS = {
    "Monolith":      dict(Compute="App Service (Standard)", DB="Azure SQL Managed Instance",
                          Cache="Azure Cache for Redis", Queue="Service Bus Standard",
                          CDN="Azure CDN", LB="Application Gateway", Security="WAF + DDoS Basic",
                          IAM="Managed Identities + RBAC", Monitoring="Azure Monitor + App Insights"),
    "Microservices": dict(Compute="AKS (3-zone node pools)", DB="Cosmos DB (multi-region)",
                          Cache="Azure Cache for Redis Enterprise", Queue="Service Bus Premium",
                          CDN="Azure Front Door Premium", LB="Application Gateway + Internal LB",
                          Security="WAF + DDoS Standard + Defender", IAM="AAD Workload Identity",
                          Monitoring="Azure Monitor + Prometheus + Grafana"),
    "Serverless":    dict(Compute="Azure Functions (Consumption)", DB="Cosmos DB Serverless",
                          Cache="Azure Cache for Redis", Queue="Event Grid + Service Bus",
                          CDN="Azure Front Door", LB="API Management", Security="WAF + AAD B2C",
                          IAM="Managed Identities", Monitoring="Application Insights"),
    "Hybrid":        dict(Compute="Azure Arc + Azure VMs", DB="Azure SQL + On-Prem SQL",
                          Cache="Azure Cache for Redis", Queue="Service Bus",
                          CDN="Azure CDN", LB="Application Gateway",
                          Security="ExpressRoute + WAF", IAM="AAD + AD Connect",
                          Monitoring="Azure Monitor + Log Analytics"),
}

GCP_COMPONENTS = {
    "Monolith":      dict(Compute="Cloud Run (single region)", DB="Cloud SQL PostgreSQL",
                          Cache="Memorystore Redis", Queue="Cloud Tasks",
                          CDN="Cloud CDN", LB="HTTP(S) LB", Security="Cloud Armor + IAP",
                          IAM="Service Accounts + IAM", Monitoring="Cloud Monitoring + Trace"),
    "Microservices": dict(Compute="GKE Autopilot (multi-region)", DB="Cloud Spanner",
                          Cache="Memorystore Redis Cluster", Queue="Pub/Sub",
                          CDN="Cloud CDN + Media CDN", LB="Global HTTP(S) LB",
                          Security="Cloud Armor + Security Command Center",
                          IAM="Workload Identity Federation", Monitoring="Cloud Operations Suite"),
    "Serverless":    dict(Compute="Cloud Functions v2 + Cloud Run", DB="Firestore",
                          Cache="Memorystore", Queue="Pub/Sub + Eventarc",
                          CDN="Cloud CDN", LB="HTTP(S) LB", Security="Cloud Armor + Identity Platform",
                          IAM="Service Accounts", Monitoring="Cloud Monitoring + Error Reporting"),
    "Hybrid":        dict(Compute="Anthos + GCE", DB="AlloyDB + On-Prem",
                          Cache="Memorystore", Queue="Pub/Sub",
                          CDN="Cloud CDN", LB="HTTP(S) LB",
                          Security="Cloud Interconnect + Cloud Armor",
                          IAM="Workload Identity + BeyondCorp",
                          Monitoring="Cloud Operations Suite"),
}

COMPONENT_MAP = {"AWS": AWS_COMPONENTS, "Azure": AZURE_COMPONENTS, "GCP": GCP_COMPONENTS}

def select_pattern(r: Requirements) -> tuple[str, str]:
    if r.rps >= 10_000:
        return "Microservices", f"Traffic ≥ 10k req/s requires horizontal scaling across multiple AZs with service mesh."
    elif r.rps < 1_000 and r.users < 5_000:
        return "Monolith", f"Low traffic ({r.rps} req/s) & small user base suits a single-tier deployment."
    elif any(w in r.description.lower() for w in ["event","queue","async","function","trigger","serverless"]):
        return "Serverless", f"Event-driven workload detected — serverless eliminates idle compute cost."
    elif any(w in r.description.lower() for w in ["on-prem","hybrid","existing datacenter","vpn","direct"]):
        return "Hybrid", f"On-premises integration signals a hybrid connectivity model."
    else:
        return "Microservices", f"Moderate traffic ({r.rps} req/s) with growth rate '{r.growth_rate}' — microservices for future scale."

# ─────────────────────────────────────────────────────────────────────────────
# TERRAFORM GENERATOR
# ─────────────────────────────────────────────────────────────────────────────
def generate_terraform(r: Requirements, pattern: str) -> str:
    env_block = """
terraform {
  required_version = ">= 1.7"
  required_providers {
    aws = { source = "hashicorp/aws", version = "~> 5.0" }
  }
  backend "s3" {
    bucket         = "tfstate-infraarchitect"
    key            = "${var.environment}/terraform.tfstate"
    region         = "us-east-1"
    encrypt        = true
    dynamodb_table = "tfstate-lock"
  }
}

variable "environment" {
  description = "Deployment environment"
  type        = string
  validation {
    condition     = contains(["dev","staging","prod"], var.environment)
    error_message = "Must be dev, staging, or prod."
  }
}

locals {
  tags = {
    Project     = "infraarchitect"
    Environment = var.environment
    ManagedBy   = "terraform"
    Owner       = "platform-team"
    CostCenter  = "engineering"
  }
}
"""
    if pattern == "Monolith":
        return env_block + textwrap.dedent("""
# ── VPC ──────────────────────────────────────────────────────────────────────
module "vpc" {
  source  = "terraform-aws-modules/vpc/aws"
  version = "~> 5.0"

  name = "infraarchitect-vpc-${var.environment}"
  cidr = "10.0.0.0/16"

  azs             = ["us-east-1a", "us-east-1b"]
  private_subnets = ["10.0.1.0/24", "10.0.2.0/24"]
  public_subnets  = ["10.0.101.0/24", "10.0.102.0/24"]

  enable_nat_gateway = true
  single_nat_gateway = var.environment != "prod"
  tags               = local.tags
}

# ── ECS Fargate ───────────────────────────────────────────────────────────────
resource "aws_ecs_cluster" "main" {
  name = "app-cluster-${var.environment}"
  setting { name = "containerInsights"; value = "enabled" }
  tags = local.tags
}

resource "aws_ecs_task_definition" "app" {
  family                   = "app-${var.environment}"
  requires_compatibilities = ["FARGATE"]
  cpu                      = "512"
  memory                   = "1024"
  network_mode             = "awsvpc"
  execution_role_arn       = aws_iam_role.ecs_exec.arn

  container_definitions = jsonencode([{
    name      = "app"
    image     = "app:latest"
    essential = true
    portMappings = [{ containerPort = 8080, protocol = "tcp" }]
    logConfiguration = {
      logDriver = "awslogs"
      options   = {
        awslogs-group         = "/ecs/app-${var.environment}"
        awslogs-region        = "us-east-1"
        awslogs-stream-prefix = "app"
      }
    }
  }])
  tags = local.tags
}

# ── RDS PostgreSQL ────────────────────────────────────────────────────────────
resource "aws_db_instance" "postgres" {
  identifier              = "app-db-${var.environment}"
  engine                  = "postgres"
  engine_version          = "16.2"
  instance_class          = "db.t3.medium"
  allocated_storage       = 20
  max_allocated_storage   = 100
  storage_encrypted       = true
  multi_az                = var.environment == "prod"
  deletion_protection     = var.environment == "prod"
  backup_retention_period = 7
  skip_final_snapshot     = var.environment != "prod"
  db_subnet_group_name    = aws_db_subnet_group.main.name
  vpc_security_group_ids  = [aws_security_group.db.id]
  tags                    = local.tags
}

# ── ElastiCache Redis ─────────────────────────────────────────────────────────
resource "aws_elasticache_cluster" "redis" {
  cluster_id           = "app-redis-${var.environment}"
  engine               = "redis"
  node_type            = "cache.t3.micro"
  num_cache_nodes      = 1
  parameter_group_name = "default.redis7"
  port                 = 6379
  security_group_ids   = [aws_security_group.redis.id]
  subnet_group_name    = aws_elasticache_subnet_group.main.name
  tags                 = local.tags
}

# ── ALB ───────────────────────────────────────────────────────────────────────
resource "aws_lb" "main" {
  name               = "app-alb-${var.environment}"
  internal           = false
  load_balancer_type = "application"
  security_groups    = [aws_security_group.alb.id]
  subnets            = module.vpc.public_subnets
  tags               = local.tags
}

# ── IAM Role ──────────────────────────────────────────────────────────────────
resource "aws_iam_role" "ecs_exec" {
  name = "ecs-exec-role-${var.environment}"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Principal = { Service = "ecs-tasks.amazonaws.com" }
      Action    = "sts:AssumeRole"
    }]
  })
  tags = local.tags
}
""")

    elif pattern == "Microservices":
        return env_block + textwrap.dedent("""
# ── EKS Cluster ───────────────────────────────────────────────────────────────
module "eks" {
  source  = "terraform-aws-modules/eks/aws"
  version = "~> 20.0"

  cluster_name    = "infraarchitect-${var.environment}"
  cluster_version = "1.30"

  vpc_id                         = module.vpc.vpc_id
  subnet_ids                     = module.vpc.private_subnets
  cluster_endpoint_public_access = false

  eks_managed_node_groups = {
    system = {
      instance_types = ["m5.large"]
      min_size       = 2
      max_size       = 5
      desired_size   = 3
      labels         = { role = "system" }
      taints         = []
    }
    workload = {
      instance_types = ["m5.xlarge"]
      min_size       = 1
      max_size       = 20
      desired_size   = 3
      labels         = { role = "workload" }
    }
  }

  enable_cluster_creator_admin_permissions = true
  tags = local.tags
}

# ── Aurora PostgreSQL Global ──────────────────────────────────────────────────
resource "aws_rds_global_cluster" "main" {
  global_cluster_identifier = "app-global-${var.environment}"
  engine                    = "aurora-postgresql"
  engine_version            = "16.2"
  database_name             = "appdb"
  storage_encrypted         = true
}

resource "aws_rds_cluster" "primary" {
  cluster_identifier        = "app-primary-${var.environment}"
  engine                    = "aurora-postgresql"
  engine_version            = "16.2"
  global_cluster_identifier = aws_rds_global_cluster.main.id
  database_name             = "appdb"
  master_username           = "dbadmin"
  master_password           = random_password.db.result
  skip_final_snapshot       = var.environment != "prod"
  deletion_protection       = var.environment == "prod"
  backup_retention_period   = 14
  db_subnet_group_name      = aws_db_subnet_group.main.name
  vpc_security_group_ids    = [aws_security_group.db.id]
  tags                      = local.tags
}

# ── ElastiCache Redis Cluster ─────────────────────────────────────────────────
resource "aws_elasticache_replication_group" "redis" {
  replication_group_id = "app-redis-${var.environment}"
  description          = "Redis cluster for ${var.environment}"
  node_type            = "cache.r6g.large"
  num_cache_clusters   = 3
  automatic_failover_enabled = true
  multi_az_enabled     = true
  at_rest_encryption_enabled  = true
  transit_encryption_enabled  = true
  subnet_group_name    = aws_elasticache_subnet_group.main.name
  security_group_ids   = [aws_security_group.redis.id]
  tags                 = local.tags
}

# ── SQS FIFO Queue ────────────────────────────────────────────────────────────
resource "aws_sqs_queue" "main" {
  name                        = "app-events-${var.environment}.fifo"
  fifo_queue                  = true
  content_based_deduplication = true
  kms_master_key_id           = "alias/aws/sqs"
  message_retention_seconds   = 86400
  tags                        = local.tags
}

# ── WAF Web ACL ───────────────────────────────────────────────────────────────
resource "aws_wafv2_web_acl" "main" {
  name  = "app-waf-${var.environment}"
  scope = "REGIONAL"

  default_action { allow {} }

  rule {
    name     = "AWSManagedRulesCommonRuleSet"
    priority = 1
    override_action { none {} }
    statement {
      managed_rule_group_statement {
        vendor_name = "AWS"
        name        = "AWSManagedRulesCommonRuleSet"
      }
    }
    visibility_config {
      cloudwatch_metrics_enabled = true
      metric_name                = "CommonRuleSet"
      sampled_requests_enabled   = true
    }
  }

  visibility_config {
    cloudwatch_metrics_enabled = true
    metric_name                = "AppWAF"
    sampled_requests_enabled   = true
  }
  tags = local.tags
}

# ── CloudFront Distribution ───────────────────────────────────────────────────
resource "aws_cloudfront_distribution" "main" {
  enabled = true

  origin {
    origin_id   = "alb"
    domain_name = aws_lb.main.dns_name
    custom_origin_config {
      http_port              = 80
      https_port             = 443
      origin_protocol_policy = "https-only"
      origin_ssl_protocols   = ["TLSv1.2"]
    }
  }

  default_cache_behavior {
    target_origin_id       = "alb"
    viewer_protocol_policy = "redirect-to-https"
    allowed_methods        = ["GET","HEAD","OPTIONS","PUT","POST","PATCH","DELETE"]
    cached_methods         = ["GET","HEAD"]
    compress               = true

    forwarded_values {
      query_string = true
      cookies { forward = "none" }
    }
  }

  restrictions { geo_restriction { restriction_type = "none" } }
  viewer_certificate { cloudfront_default_certificate = true }
  web_acl_id = aws_wafv2_web_acl.main.arn
  tags = local.tags
}
""")

    elif pattern == "Serverless":
        return env_block + textwrap.dedent("""
# ── Lambda Function ───────────────────────────────────────────────────────────
resource "aws_lambda_function" "api" {
  function_name = "app-api-${var.environment}"
  role          = aws_iam_role.lambda_exec.arn
  runtime       = "python3.12"
  handler       = "handler.main"
  filename      = "lambda.zip"
  timeout       = 30
  memory_size   = 512

  environment {
    variables = {
      ENVIRONMENT = var.environment
      TABLE_NAME  = aws_dynamodb_table.main.name
    }
  }

  tracing_config { mode = "Active" }
  tags = local.tags
}

# ── API Gateway ───────────────────────────────────────────────────────────────
resource "aws_apigatewayv2_api" "main" {
  name          = "app-api-${var.environment}"
  protocol_type = "HTTP"
  cors_configuration {
    allow_origins = ["https://*.yourdomain.com"]
    allow_methods = ["GET","POST","PUT","DELETE","OPTIONS"]
    allow_headers = ["Content-Type","Authorization"]
    max_age       = 3600
  }
  tags = local.tags
}

# ── DynamoDB Table ────────────────────────────────────────────────────────────
resource "aws_dynamodb_table" "main" {
  name         = "app-data-${var.environment}"
  billing_mode = "PAY_PER_REQUEST"
  hash_key     = "PK"
  range_key    = "SK"

  attribute { name = "PK"; type = "S" }
  attribute { name = "SK"; type = "S" }

  server_side_encryption { enabled = true }
  point_in_time_recovery { enabled = true }

  global_secondary_index {
    name            = "GSI1"
    hash_key        = "SK"
    range_key       = "PK"
    projection_type = "ALL"
  }
  tags = local.tags
}

# ── EventBridge Rule ──────────────────────────────────────────────────────────
resource "aws_cloudwatch_event_rule" "scheduler" {
  name                = "app-schedule-${var.environment}"
  description         = "Trigger scheduled tasks"
  schedule_expression = "rate(5 minutes)"
  tags                = local.tags
}

resource "aws_cloudwatch_event_target" "lambda" {
  rule      = aws_cloudwatch_event_rule.scheduler.name
  target_id = "lambda"
  arn       = aws_lambda_function.api.arn
}
""")

    return env_block + "# Hybrid template — customize Direct Connect / ExpressRoute blocks below\n"

# ─────────────────────────────────────────────────────────────────────────────
# COST ESTIMATOR
# ─────────────────────────────────────────────────────────────────────────────
COST_TABLE = {
    "AWS": {
        "Monolith":      {"ECS Fargate": 45, "RDS PostgreSQL": 120, "ElastiCache": 25,
                          "ALB": 18, "CloudFront": 10, "WAF": 12, "CloudWatch": 15, "Data Transfer": 20},
        "Microservices": {"EKS Control Plane": 73, "EC2 Node Groups": 380, "Aurora Global": 280,
                          "ElastiCache Cluster": 180, "ALB+NLB": 55, "CloudFront": 35,
                          "WAF+Shield Adv": 3000, "GuardDuty": 45, "CloudWatch+Prometheus": 80},
        "Serverless":    {"Lambda": 12, "API Gateway": 18, "DynamoDB": 35,
                          "EventBridge": 5, "CloudFront": 10, "Cognito": 8, "CloudWatch": 10},
        "Hybrid":        {"EC2 Auto Scaling": 280, "Direct Connect": 220, "RDS": 140,
                          "ALB": 18, "CloudFront": 20, "WAF": 12, "CloudWatch": 25},
    },
    "Azure": {
        "Monolith":      {"App Service": 55, "Azure SQL MI": 165, "Azure Cache Redis": 30,
                          "Application Gateway": 28, "Azure CDN": 12, "Azure Monitor": 20},
        "Microservices": {"AKS": 85, "VM Node Pools": 420, "Cosmos DB": 250,
                          "Redis Enterprise": 200, "Front Door Premium": 75,
                          "Defender for Cloud": 65, "Azure Monitor": 90},
        "Serverless":    {"Azure Functions": 8, "API Management": 45, "Cosmos DB Serverless": 25,
                          "Event Grid": 6, "Azure CDN": 8, "App Insights": 15},
        "Hybrid":        {"Azure Arc": 60, "ExpressRoute": 280, "Azure SQL": 150,
                          "App Gateway": 30, "Azure Monitor": 35},
    },
    "GCP": {
        "Monolith":      {"Cloud Run": 35, "Cloud SQL": 110, "Memorystore": 28,
                          "HTTP LB": 18, "Cloud CDN": 10, "Cloud Monitoring": 15},
        "Microservices": {"GKE Autopilot": 95, "Cloud Spanner": 300, "Memorystore Cluster": 170,
                          "Global LB": 45, "Cloud Armor": 35, "Security Command Center": 50,
                          "Cloud Operations": 75},
        "Serverless":    {"Cloud Functions": 10, "Cloud Run": 20, "Firestore": 30,
                          "Pub/Sub": 8, "Cloud CDN": 8, "Cloud Monitoring": 12},
        "Hybrid":        {"Anthos": 300, "Cloud Interconnect": 250, "AlloyDB": 180,
                          "HTTP LB": 20, "Cloud Monitoring": 30},
    },
}

def estimate_costs(r: Requirements, pattern: str) -> dict:
    base = COST_TABLE.get(r.cloud, COST_TABLE["AWS"]).get(pattern, {})
    # Scale by RPS factor
    factor = max(1.0, r.rps / 1_000)
    return {svc: round(cost * (factor if i < 3 else 1), 0)
            for i, (svc, cost) in enumerate(base.items())}

# ─────────────────────────────────────────────────────────────────────────────
# WELL-ARCHITECTED REVIEW
# ─────────────────────────────────────────────────────────────────────────────
def waf_review(r: Requirements, pattern: str) -> dict:
    compliance_bonus = 5 if r.compliance else 0
    scores = {
        "Operational Excellence": 78 + (5 if pattern == "Microservices" else 0),
        "Security":               72 + compliance_bonus + (8 if pattern != "Monolith" else 0),
        "Reliability":            80 + (10 if pattern == "Microservices" else 0) + (-5 if r.rto_minutes > 120 else 5),
        "Performance Efficiency": 82 + (8 if pattern == "Serverless" else 0),
        "Cost Optimization":      70 + (10 if pattern == "Serverless" else 0) + (-5 if r.growth_rate == "rapid" else 0),
        "Sustainability":         65 + (8 if pattern == "Serverless" else 0),
    }
    return {k: min(100, v) for k, v in scores.items()}

# ─────────────────────────────────────────────────────────────────────────────
# LLM ENRICHMENT (optional)
# ─────────────────────────────────────────────────────────────────────────────
def enrich_with_llm(prompt: str, api_key: str, provider: str) -> Optional[str]:
    try:
        if provider == "OpenAI" and OPENAI_AVAILABLE and api_key:
            client = _openai.OpenAI(api_key=api_key)
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                messages=[
                    {"role": "system", "content": "You are InfraArchitect AI. Provide concise cloud architecture recommendations."},
                    {"role": "user", "content": prompt},
                ],
                max_tokens=800,
                temperature=0.3,
            )
            return resp.choices[0].message.content

        elif provider == "Anthropic" and ANTHROPIC_AVAILABLE and api_key:
            client = _anthropic.Anthropic(api_key=api_key)
            msg = client.messages.create(
                model="claude-3-haiku-20240307",
                max_tokens=800,
                messages=[{"role": "user", "content": prompt}],
            )
            return msg.content[0].text
    except Exception as e:
        return f"⚠️ LLM enrichment unavailable: {e}"
    return None

# ─────────────────────────────────────────────────────────────────────────────
# MAIN ORCHESTRATOR
# ─────────────────────────────────────────────────────────────────────────────
def design_architecture(user_input: str, api_key: str = "", provider: str = "None") -> ArchitectureDecision:
    r        = extract_requirements(user_input)
    pattern, reason = select_pattern(r)
    cloud_map = COMPONENT_MAP.get(r.cloud, COMPONENT_MAP["AWS"])
    components = cloud_map.get(pattern, cloud_map["Monolith"])
    terraform  = generate_terraform(r, pattern)
    costs      = estimate_costs(r, pattern)
    waf        = waf_review(r, pattern)

    recs = []
    if r.rpo_minutes < 15:
        recs.append("Enable cross-region replication for RPO < 15 min.")
    if r.storage_gb > 1_000:
        recs.append("Consider S3 Intelligent-Tiering for large storage to cut costs 30–40%.")
    if r.compliance:
        recs.append(f"Enable audit logging & encryption at rest (required for {', '.join(r.compliance)}).")
    if sum(costs.values()) > r.budget_usd:
        recs.append(f"Estimated cost ${sum(costs.values()):,.0f}/mo exceeds budget ${r.budget_usd:,}/mo — consider Reserved Instances / Savings Plans.")
    if pattern == "Microservices":
        recs.append("Deploy Istio/Linkerd service mesh for mTLS between microservices.")

    # Optional LLM enrichment
    llm_insight = None
    if api_key and provider != "None":
        llm_insight = enrich_with_llm(
            f"Given a {pattern} architecture on {r.cloud} for {r.rps} req/s with {r.compliance} compliance, "
            f"provide 3 additional specific optimization recommendations.",
            api_key, provider
        )

    if llm_insight:
        recs.append(f"🤖 AI Insight: {llm_insight}")

    return ArchitectureDecision(
        pattern=pattern,
        reason=reason,
        components=components,
        terraform=terraform,
        cost_breakdown=costs,
        waf_scores=waf,
        recommendations=recs,
    )

# ─────────────────────────────────────────────────────────────────────────────
# STREAMLIT UI
# ─────────────────────────────────────────────────────────────────────────────
def pill(text: str) -> str:
    return f'<span class="pill">{text}</span>'

def score_color(v: int) -> str:
    if v >= 85: return "#22c55e"
    if v >= 70: return "#f59e0b"
    return "#ef4444"

def render_score_bar(label: str, value: int):
    color = score_color(value)
    st.markdown(f"""
    <div style="margin-bottom:.6rem">
      <div style="display:flex;justify-content:space-between;font-size:.85rem;margin-bottom:.2rem">
        <span style="color:#e2e8f0">{label}</span>
        <span style="color:{color};font-weight:700">{value}/100</span>
      </div>
      <div class="score-bar-wrap">
        <div class="score-bar" style="width:{value}%;background:linear-gradient(90deg,{color},{color}aa)"></div>
      </div>
    </div>""", unsafe_allow_html=True)

def main():
    # ── Header ─────────────────────────────────────────────────────────────
    st.markdown("""
    <div class="hero">
      <h1>🏗️ InfraArchitect AI</h1>
      <p>Autonomous Cloud Infrastructure Design · AWS · Azure · GCP</p>
    </div>
    """, unsafe_allow_html=True)

    # ── Sidebar ────────────────────────────────────────────────────────────
    with st.sidebar:
        st.markdown("### ⚙️ Configuration")
        cloud = st.selectbox("Cloud Provider", ["AWS", "Azure", "GCP"], index=0)
        st.divider()
        st.markdown("### 🤖 Optional LLM Enrichment")
        provider = st.selectbox("AI Provider", ["None", "OpenAI", "Anthropic"])
        api_key  = ""
        if provider != "None":
            api_key = st.text_input(f"{provider} API Key", type="password",
                                    placeholder="sk-... / ant-...")
            st.caption("Key is used only for this session and never stored.")
        st.divider()
        st.markdown("### 📌 Quick Examples")
        examples = {
            "🚀 SaaS Startup":         "Build a SaaS app for 500 req/s, 5000 users, 50GB storage, $2000/month budget",
            "🏥 Healthcare Platform":   "HIPAA-compliant healthcare app, 2000 req/s, 10000 users, RTO 15min, RPO 5min",
            "🛒 E-Commerce Black Friday":"Handle 50000 req/s during peak, 1M users, PCI compliance, $15000/month",
            "📊 Event-Driven Analytics": "Async event processing pipeline, serverless, 200GB data, GDPR required",
            "🏦 Banking Hybrid":         "Hybrid on-premises + cloud banking, existing datacenter, 5000 req/s",
        }
        for label, ex in examples.items():
            if st.button(label, use_container_width=True):
                st.session_state["user_input"] = ex

    # ── Input Area ─────────────────────────────────────────────────────────
    default_input = st.session_state.get("user_input", "")
    user_input = st.text_area(
        "📝 Describe your infrastructure requirements",
        value=default_input,
        height=120,
        placeholder="e.g. Build a real-time analytics platform for 10,000 req/s, 100TB storage, GDPR compliance, RPO 10min, $8,000/month budget on Azure...",
    )
    # Sync cloud from sidebar
    if user_input and "azure" not in user_input.lower() and "gcp" not in user_input.lower():
        user_input = user_input + f" on {cloud}"

    col1, col2 = st.columns([1, 5])
    with col1:
        generate = st.button("⚡ Design Architecture", type="primary", use_container_width=True)
    with col2:
        if st.button("🔄 Clear", use_container_width=False):
            st.session_state.pop("user_input", None)
            st.rerun()

    # ── Results ────────────────────────────────────────────────────────────
    if generate and user_input.strip():
        with st.spinner("Analyzing requirements and designing architecture…"):
            decision = design_architecture(user_input, api_key, provider)
            r        = extract_requirements(user_input)

        # ── Extracted Requirements ─────────────────────────────────────
        st.markdown("---")
        st.markdown("## 📋 Extracted Requirements")
        c1, c2, c3, c4, c5 = st.columns(5)
        c1.metric("Traffic", f"{r.rps:,} req/s")
        c2.metric("Users",   f"{r.users:,}")
        c3.metric("Storage", f"{r.storage_gb:,} GB")
        c4.metric("Budget",  f"${r.budget_usd:,}/mo")
        c5.metric("Cloud",   r.cloud)

        if r.compliance:
            st.markdown(" ".join(pill(c) for c in r.compliance), unsafe_allow_html=True)

        # ── Pattern Decision ───────────────────────────────────────────
        st.markdown("## 🧠 Architecture Pattern")
        pattern_emoji = {"Monolith": "🧱", "Microservices": "🔬", "Serverless": "⚡", "Hybrid": "🔀"}
        st.markdown(f"""
        <div class="card">
          <h3>{pattern_emoji.get(decision.pattern,'🏗️')} {decision.pattern}</h3>
          <p style="color:#94a3b8;margin:0">{decision.reason}</p>
        </div>""", unsafe_allow_html=True)

        # ── Components ─────────────────────────────────────────────────
        st.markdown("## 🔧 Selected Components")
        cols = st.columns(3)
        for i, (svc, component) in enumerate(decision.components.items()):
            with cols[i % 3]:
                st.markdown(f"""
                <div class="card" style="min-height:80px">
                  <h3 style="font-size:.85rem;color:#94a3b8;text-transform:uppercase;letter-spacing:.05em">{svc}</h3>
                  <p style="color:#e2e8f0;margin:0;font-weight:600">{component}</p>
                </div>""", unsafe_allow_html=True)

        # ── Cost Estimate ──────────────────────────────────────────────
        st.markdown("## 💰 Monthly Cost Estimate")
        total = sum(decision.cost_breakdown.values())
        budget_pct = min(100, int(total / max(r.budget_usd, 1) * 100))
        bar_color  = "#22c55e" if budget_pct <= 80 else "#ef4444"

        st.markdown(f"""
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:center;margin-bottom:1rem">
            <span style="font-size:1.4rem;font-weight:800;color:#60a5fa">${total:,.0f} / month</span>
            <span style="color:{'#22c55e' if budget_pct<=80 else '#ef4444'};font-size:.9rem">
              {"✅ Within budget" if budget_pct<=100 else "⚠️ Over budget"} ({budget_pct}%)
            </span>
          </div>
          <div class="score-bar-wrap">
            <div style="width:{budget_pct}%;height:18px;border-radius:8px;background:{bar_color}"></div>
          </div>
        </div>""", unsafe_allow_html=True)

        cost_cols = st.columns(2)
        for i, (svc, cost) in enumerate(decision.cost_breakdown.items()):
            with cost_cols[i % 2]:
                st.markdown(f"""
                <div class="cost-row">
                  <span style="color:#94a3b8">{svc}</span>
                  <span style="color:#e2e8f0;font-weight:600">${cost:,.0f}</span>
                </div>""", unsafe_allow_html=True)

        # ── Well-Architected Review ────────────────────────────────────
        st.markdown("## 🏛️ Well-Architected Review")
        avg_score = int(sum(decision.waf_scores.values()) / len(decision.waf_scores))
        st.markdown(f"""
        <div class="card">
          <div style="text-align:center;margin-bottom:1rem">
            <span style="font-size:2.5rem;font-weight:900;color:{score_color(avg_score)}">{avg_score}</span>
            <span style="color:#94a3b8;font-size:1rem"> / 100  overall</span>
          </div>
        </div>""", unsafe_allow_html=True)

        waf_cols = st.columns(2)
        for i, (pillar, score) in enumerate(decision.waf_scores.items()):
            with waf_cols[i % 2]:
                render_score_bar(pillar, score)

        # ── Recommendations ────────────────────────────────────────────
        if decision.recommendations:
            st.markdown("## 💡 Recommendations")
            for rec in decision.recommendations:
                st.markdown(f"""
                <div class="card" style="border-left:3px solid #3b82f6;padding-left:1rem">
                  <p style="margin:0;color:#e2e8f0">{rec}</p>
                </div>""", unsafe_allow_html=True)

        # ── Terraform ─────────────────────────────────────────────────
        st.markdown("## 🛠️ Generated Terraform (IaC)")
        st.code(decision.terraform, language="hcl")
        st.download_button(
            "⬇️ Download main.tf",
            data=decision.terraform,
            file_name=f"main_{decision.pattern.lower()}.tf",
            mime="text/plain",
        )

    elif generate:
        st.warning("Please describe your requirements above.")

    # ── Footer ─────────────────────────────────────────────────────────────
    st.markdown("---")
    st.markdown(
        "<p style='text-align:center;color:#475569;font-size:.8rem'>"
        "InfraArchitect AI · Built with Streamlit · No API key required for rule-based mode"
        "</p>",
        unsafe_allow_html=True,
    )

if __name__ == "__main__":
    main()
