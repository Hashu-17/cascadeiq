"""What the campaign injects, where, and what a correct diagnosis looks like.

chaos:  services the fault is switched on in
root:   the service a correct diagnosis names
expect: diagnosis labels that count as correct (catalogue ids or model classes)
change: change event posted to CascadeIQ when the fault starts, as CI/CD would
"""
LAB_SERVICES = ["gateway", "auth", "orders", "payment", "bank"]
ENTRYPOINT = "gateway"

LAB_FAULTS = {
    # Resource faults: the RCAEval-trained model's territory
    "cpu": {"chaos": ["orders"], "root": "orders", "expect": {"cpu"}},
    "mem": {"chaos": ["payment"], "root": "payment", "expect": {"mem"}},
    # Code
    "bad_deploy": {"chaos": ["orders"], "root": "orders", "expect": {"bad_deploy", "unhandled_null"},
                   "change": ("deploy", "orders v2.0.0: coupon handling")},
    "deadlock": {"chaos": ["orders"], "root": "orders", "expect": {"deadlock"}},
    "retry_storm": {"chaos": ["payment", "bank"], "root": "payment", "expect": {"retry_storm"}},
    # Config
    "bad_config": {"chaos": ["orders"], "root": "orders", "expect": {"bad_config"},
                   "change": ("config", "PRICE_MULTIPLIER=1,15")},
    "missing_env_var": {"chaos": ["orders"], "root": "orders", "expect": {"missing_env_var"},
                        "change": ("config", "remove PAYMENT_URL")},
    "feature_flag": {"chaos": ["orders"], "root": "orders", "expect": {"feature_flag"},
                     "change": ("flag", "new_pricing on")},
    # Dependencies
    "dependency_down": {"chaos": ["bank"], "root": "bank", "expect": {"dependency_down"}},
    "slow_db_query": {"chaos": ["orders"], "root": "orders", "expect": {"slow_db_query"}},
    "connection_pool_exhausted": {"chaos": ["payment"], "root": "payment", "expect": {"connection_pool_exhausted"}},
    # Infrastructure
    "cert_expired": {"chaos": ["payment"], "root": "bank", "expect": {"cert_expired"}},
    "dns_failure": {"chaos": ["payment"], "root": "payment", "expect": {"dns_failure"}},
    "disk_full": {"chaos": ["payment"], "root": "payment", "expect": {"disk_full"}},
    "clock_skew": {"chaos": ["auth"], "root": "auth", "expect": {"clock_skew"}},
    # Data
    "bad_migration": {"chaos": ["orders"], "root": "orders", "expect": {"bad_migration"},
                      "change": ("migration", "0042 rename orders.total to total_cents")},
    "bad_input": {"chaos": ["orders"], "root": "orders", "expect": {"bad_input"}},
    # Limits
    "rate_limited": {"chaos": ["bank"], "root": "bank", "expect": {"rate_limited"}},
    "quota_exceeded": {"chaos": ["bank"], "root": "bank", "expect": {"quota_exceeded"}},
}
# Not injected: node eviction and autoscaling need Kubernetes; corrupt data has no telemetry signal.
