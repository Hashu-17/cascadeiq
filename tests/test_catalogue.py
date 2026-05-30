from datetime import datetime, timedelta

from orchestration.fault_catalogue import CATALOGUE, match_signatures, parse_log_lines

AT = datetime(2026, 2, 14, 9, 0)


def top(raw_logs, changes=None, service="gateway"):
    matches = match_signatures(raw_logs, service, changes, AT)
    return matches[0] if matches else None


def test_every_catalogue_id_is_unique():
    assert len({s.id for s in CATALOGUE}) == len(CATALOGUE)


def test_log_level_is_not_mistaken_for_a_service():
    assert parse_log_lines("[t] ERROR: boom\n[t] payment: ok", "auth") == [("auth", "[t] ERROR: boom"), ("payment", "ok")]


def test_explicit_log_signatures():
    cases = {
        "cert_expired": "[t] auth: x509: certificate has expired or is not yet valid",
        "dns_failure": "[t] orders: dial tcp: lookup bank-api: no such host",
        "disk_full": "[t] payment: OSError: [Errno 28] No space left on device",
        "rate_limited": "[t] payment: bank-api returned 429 Too Many Requests",
        "unhandled_null": "[t] orders: AttributeError: 'NoneType' object has no attribute 'id'",
        "connection_pool_exhausted": "[t] payment: QueuePool limit of size 5 overflow 0 reached",
    }
    for expected, logs in cases.items():
        assert top(logs)["id"] == expected, expected


def test_signature_names_the_service_printing_the_evidence():
    match = top("[t] gateway: upstream timeout\n[t] auth: x509: certificate has expired\n[t] auth: x509: certificate has expired")
    assert (match["id"], match["service"], match["evidence_lines"]) == ("cert_expired", "auth", 2)


def test_change_signatures_need_a_recent_change_and_errors():
    deploy = {"service": "orders", "kind": "deploy", "description": "v2.3.1", "created_at": AT - timedelta(minutes=5)}
    logs = "[t] orders: ERROR handling request /checkout"
    assert top(logs) is None
    assert top("[t] orders: request ok", [deploy]) is None
    match = top(logs, [deploy])
    assert (match["id"], match["service"]) == ("bad_deploy", "orders")
    stale = {**deploy, "created_at": AT - timedelta(hours=3)}
    assert top(logs, [stale]) is None


def test_migration_plus_schema_error_beats_schema_error_alone():
    logs = '[t] orders: psycopg2.errors.UndefinedColumn: column "total_cents" does not exist'
    assert top(logs)["id"] == "schema_mismatch"
    migration = {"service": "orders", "kind": "migration", "description": "0042", "created_at": AT - timedelta(minutes=2)}
    match = top(logs, [migration])
    assert match["id"] == "bad_migration" and match["confidence"] > top(logs)["confidence"]


def test_specific_text_beats_generic_deploy_signature():
    deploy = {"service": "orders", "kind": "deploy", "description": "v2", "created_at": AT - timedelta(minutes=1)}
    logs = "[t] orders: ERROR TypeError: Cannot read properties of undefined (reading 'id')"
    assert top(logs, [deploy])["id"] == "unhandled_null"


def test_evidence_naming_another_service_blames_that_service():
    logs = "[t] bank: maintenance mode\n[t] payment: call to bank failed: 503 from bank\n[t] payment: 503 from bank"
    match = top(logs)
    assert (match["id"], match["service"]) == ("dependency_down", "bank")


def test_postgres_column_error_after_rename():
    assert top('[t] orders: ERROR POST /orders: ProgrammingError: column "total" of relation "orders" does not exist')["id"] == "schema_mismatch"
