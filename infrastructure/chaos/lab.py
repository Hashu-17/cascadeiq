"""A small shop for fault injection. One app, five roles picked by SERVICE:

    client --token--> auth
    client -> gateway -> orders -> payment -> bank (third-party API mock)
                           \\-> shop-db (postgres) <-/

Every fault below runs through real code paths: a real expired certificate, a real full
tmpfs, a real postgres deadlock, a real exhausted SQLAlchemy pool. Each service exposes:
  GET  /metrics       per-scrape snapshot in RCAEval metric kinds (cpu, mem, diskio, ...)
  GET  /logs?since=   recent log lines
  POST /chaos         {"fault": name, "on": bool}
  POST /chaos/reset
"""
import base64
import datetime as dt
import hashlib
import hmac
import json
import logging
import os
import random
import threading
import time
from collections import deque

import httpx
import psutil
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

SERVICE = os.environ["SERVICE"]
SECRET = b"lab-secret"
CERT_DIR = os.getenv("CERT_DIR", "/certs")
RECEIPTS = os.getenv("RECEIPTS_DIR", "/receipts")
# statement_timeout makes slow queries fail the way they do in production
DB_URL = os.getenv("SHOP_DB_URL", "postgresql://shop:shop@shop-db:5432/shop?options=-c%20statement_timeout%3D1000")

# --- logs, metrics, chaos state -------------------------------------------------------

LOG_BUFFER: deque = deque(maxlen=20000)


class BufferHandler(logging.Handler):
    def emit(self, record):
        LOG_BUFFER.append((time.time(), record.getMessage()))


log = logging.getLogger(SERVICE)
log.setLevel(logging.INFO)
log.addHandler(BufferHandler())
log.addHandler(logging.StreamHandler())

CHAOS: set[str] = set()
STATE = {"requests": 0, "errors": 0, "latencies": [], "io": None}
LOCK = threading.Lock()
PROC = psutil.Process()
PROC.cpu_percent()
LEAK: list[bytes] = []
HOGS: list[threading.Event] = []

app = FastAPI()


@app.middleware("http")
async def track(request: Request, call_next):
    if request.url.path in ("/metrics", "/logs") or request.url.path.startswith("/chaos"):
        return await call_next(request)
    start = time.time()
    try:
        response = await call_next(request)
        failed = response.status_code >= 500
    except Exception as exc:  # noqa: BLE001 - every failure is logged like a real service would
        log.error("ERROR %s %s: %s: %s", request.method, request.url.path, type(exc).__name__, exc)
        response, failed = JSONResponse({"error": type(exc).__name__}, status_code=500), True
    with LOCK:
        STATE["requests"] += 1
        STATE["errors"] += failed
        STATE["latencies"].append((time.time() - start) * 1000)
    return response


@app.get("/metrics")
def metrics():
    """Snapshot since the previous scrape, named like RCAEval's metric kinds."""
    with LOCK:
        lat = sorted(STATE["latencies"]) or [0.0]
        snap = {"workload": STATE["requests"], "error": STATE["errors"],
                "latency-50": lat[len(lat) // 2], "latency-90": lat[int(len(lat) * 0.9)]}
        STATE.update(requests=0, errors=0, latencies=[])
    try:
        io = PROC.io_counters().write_bytes
    except (AttributeError, psutil.Error):
        io = 0
    snap["diskio"] = io - (STATE["io"] or io)
    STATE["io"] = io
    snap.update(cpu=PROC.cpu_percent(), mem=PROC.memory_info().rss / 2**20, socket=PROC.num_fds())
    return snap


@app.get("/logs")
def logs(since: float = 0.0):
    return [(t, m) for t, m in list(LOG_BUFFER) if t > since]


@app.post("/chaos")
def chaos(body: dict):
    fault, on = body["fault"], body.get("on", True)
    if fault not in FAULTS.get(SERVICE, {}):
        raise HTTPException(400, f"{SERVICE} has no fault {fault}")
    setup, teardown = FAULTS[SERVICE][fault]
    if on and fault not in CHAOS:
        CHAOS.add(fault)
        setup()
    elif not on and fault in CHAOS:
        CHAOS.discard(fault)
        teardown()
    return {"service": SERVICE, "active": sorted(CHAOS)}


@app.post("/chaos/reset")
def reset():
    for fault in list(CHAOS):
        chaos({"fault": fault, "on": False})
    return {"service": SERVICE, "active": []}


def _noop():
    pass


def _hog_cpu():
    stop = threading.Event()
    HOGS.append(stop)

    def spin():
        while not stop.is_set():
            sum(i * i for i in range(10000))
    for _ in range(2):
        threading.Thread(target=spin, daemon=True).start()


def _stop_hogs():
    while HOGS:
        HOGS.pop().set()


def _hog_mem():
    LEAK.extend(bytes(2**20) for _ in range(400))


def _free_mem():
    LEAK.clear()


# --- database (orders, payment) -------------------------------------------------------

engine = None
if SERVICE in ("orders", "payment"):
    from sqlalchemy import create_engine, text

    pool = {"pool_size": 2, "max_overflow": 0, "pool_timeout": 1} if SERVICE == "payment" else {"pool_size": 5}
    engine = create_engine(DB_URL, **pool)


def _sql(statement: str, **params):
    with engine.begin() as conn:
        return conn.execute(text(statement), params).fetchall() if statement.lstrip().upper().startswith("SELECT") \
            else conn.execute(text(statement), params)


# --- auth -----------------------------------------------------------------------------

def _now() -> float:
    return time.time() + (300 if "clock_skew" in CHAOS else 0)


if SERVICE == "auth":
    @app.get("/token")
    def token():
        claims = json.dumps({"sub": f"user-{random.randint(1, 50)}", "iat": int(_now())}).encode()
        sig = hmac.new(SECRET, claims, hashlib.sha256).hexdigest()
        return {"token": f"{base64.urlsafe_b64encode(claims).decode()}.{sig}"}


def verify_token(token: str) -> dict:
    body, _, sig = token.partition(".")
    claims = base64.urlsafe_b64decode(body)
    if not hmac.compare_digest(sig, hmac.new(SECRET, claims, hashlib.sha256).hexdigest()):
        raise HTTPException(401, "bad signature")
    data = json.loads(claims)
    if data["iat"] > time.time() + 5:
        log.warning("token from auth rejected: token used before issued (iat %ss in the future)", int(data["iat"] - time.time()))
        raise HTTPException(401, "token used before issued")
    return data


# --- gateway --------------------------------------------------------------------------

if SERVICE == "gateway":
    client = httpx.Client(timeout=5)

    @app.post("/checkout")
    async def checkout(request: Request):
        verify_token(request.headers.get("authorization", "").removeprefix("Bearer "))
        r = client.post("http://orders:8000/orders", content=await request.body(),
                        headers={"content-type": "application/json"})
        if r.status_code >= 500:
            log.error("ERROR checkout: %s from orders", r.status_code)
            raise HTTPException(502, f"{r.status_code} from orders")
        return r.json()


# --- orders ---------------------------------------------------------------------------

if SERVICE == "orders":
    client = httpx.Client(timeout=5)

    @app.on_event("startup")
    def schema():
        for _ in range(30):
            try:
                _sql("CREATE TABLE IF NOT EXISTS orders (id SERIAL PRIMARY KEY, sku TEXT, total NUMERIC, coupon TEXT)")
                _sql("CREATE TABLE IF NOT EXISTS stock (sku TEXT PRIMARY KEY, qty INT)")
                _sql("INSERT INTO stock VALUES ('a', 1000000), ('b', 1000000) ON CONFLICT DO NOTHING")
                return
            except Exception as exc:  # noqa: BLE001 - db may still be starting
                log.warning("waiting for shop-db: %s", exc)
                time.sleep(2)

    def price(sku: str) -> float:
        multiplier = os.environ.get("PRICE_MULTIPLIER", "1.0")
        if "bad_config" in CHAOS:
            multiplier = "1,15"
        base = 20.0 if sku == "a" else 35.0
        if "feature_flag" in CHAOS:
            # new_pricing flag: divides by an unset discount tier
            tiers = {}
            return base / tiers.get("gold", 0)
        return base * float(multiplier)

    @app.post("/orders")
    def create_order(body: dict):
        metadata = body.get("metadata", "{}")
        json.loads(metadata)  # malformed input surfaces here as JSONDecodeError
        sku, coupon = body.get("sku", "a"), body.get("coupon")
        if "bad_deploy" in CHAOS:  # v2 assumes every order has a coupon
            coupon = coupon.upper()
        payment_url = os.environ["PAYMENT_URL"]
        total = price(sku)
        if "slow_db_query" in CHAOS:
            _sql("SELECT pg_sleep(1.5)")
        if "deadlock" in CHAOS:
            first, second = random.sample(["a", "b"], 2)
            with engine.begin() as conn:
                conn.execute(text("UPDATE stock SET qty = qty - 1 WHERE sku = :s"), {"s": first})
                time.sleep(0.2)
                conn.execute(text("UPDATE stock SET qty = qty - 1 WHERE sku = :s"), {"s": second})
        _sql("INSERT INTO orders (sku, total, coupon) VALUES (:sku, :total, :coupon)", sku=sku, total=total, coupon=coupon)
        r = client.post(f"{payment_url}/pay", json={"amount": total})
        if r.status_code >= 500:
            log.error("ERROR create_order: %s from payment", r.status_code)
            raise HTTPException(502, f"{r.status_code} from payment")
        return {"ok": True, "total": total}

    def _rename_column():
        _sql("ALTER TABLE orders RENAME COLUMN total TO total_cents")

    def _restore_column():
        _sql("ALTER TABLE orders RENAME COLUMN total_cents TO total")

    def _unset_env():
        os.environ.pop("PAYMENT_URL", None)

    def _restore_env():
        os.environ["PAYMENT_URL"] = "http://payment:8000"

    FAULTS = {"orders": {
        "bad_deploy": (_noop, _noop), "bad_config": (_noop, _noop), "feature_flag": (_noop, _noop),
        "slow_db_query": (_noop, _noop), "deadlock": (_noop, _noop), "bad_input": (_noop, _noop),
        "bad_migration": (_rename_column, _restore_column), "missing_env_var": (_unset_env, _restore_env),
        "cpu": (_hog_cpu, _stop_hogs),
    }}


# --- payment --------------------------------------------------------------------------

if SERVICE == "payment":
    os.makedirs(RECEIPTS, exist_ok=True)

    @app.on_event("startup")
    def schema():
        for _ in range(30):
            try:
                _sql("CREATE TABLE IF NOT EXISTS payments (id SERIAL PRIMARY KEY, amount NUMERIC)")
                return
            except Exception as exc:  # noqa: BLE001
                log.warning("waiting for shop-db: %s", exc)
                time.sleep(2)

    def bank_url() -> tuple[str, object]:
        if "dns_failure" in CHAOS:
            return "http://bank-api.internal.invalid:8000", True
        if "cert_expired" in CHAOS:
            return "https://bank:8443", f"{CERT_DIR}/ca.pem"
        return "http://bank:8000", True

    def charge(amount: float) -> None:
        url, verify = bank_url()
        attempts = 5 if "retry_storm" in CHAOS else 1
        for attempt in range(1, attempts + 1):
            try:
                r = httpx.post(f"{url}/charge", json={"amount": amount}, verify=verify, timeout=3)
            except httpx.HTTPError as exc:
                log.error("ERROR call to bank failed: %s: %s", type(exc).__name__, exc)
                raise HTTPException(502, "bank unreachable")
            if r.status_code < 400:
                return
            if attempt < attempts:
                log.warning("retrying %d/%d: %s from bank", attempt, attempts, r.status_code)
                continue
            log.error("ERROR charge: %s from bank: %s", r.status_code, r.text[:120])
            raise HTTPException(502, f"{r.status_code} from bank")

    @app.post("/pay")
    def pay(body: dict):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO payments (amount) VALUES (:a)"), {"a": body["amount"]})
            if "connection_pool_exhausted" in CHAOS:
                time.sleep(1.5)  # a slow external call made while holding the connection
        charge(body["amount"])
        with open(f"{RECEIPTS}/{time.time_ns()}.txt", "w") as f:
            f.write(json.dumps(body) * 50)
        return {"paid": True}

    def _fill_disk():
        try:
            with open(f"{RECEIPTS}/filler.bin", "wb") as f:
                while True:
                    f.write(bytes(2**20))
        except OSError:
            pass

    def _free_disk():
        for name in os.listdir(RECEIPTS):
            os.remove(os.path.join(RECEIPTS, name))

    FAULTS = {"payment": {
        "dns_failure": (_noop, _noop), "cert_expired": (_noop, _noop), "retry_storm": (_noop, _noop),
        "connection_pool_exhausted": (_noop, _noop), "disk_full": (_fill_disk, _free_disk),
        "mem": (_hog_mem, _free_mem),
    }}


# --- bank (third-party mock) ----------------------------------------------------------

if SERVICE == "bank":
    def write_expired_cert():
        """A CA and a server cert for "bank" that expired yesterday, so TLS fails for real."""
        from cryptography import x509
        from cryptography.hazmat.primitives import hashes, serialization
        from cryptography.hazmat.primitives.asymmetric import ec
        from cryptography.x509.oid import NameOID

        os.makedirs(CERT_DIR, exist_ok=True)
        now = dt.datetime.now(dt.timezone.utc)
        key = ec.generate_private_key(ec.SECP256R1())
        ca_name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "lab-ca")])
        ca = (x509.CertificateBuilder().subject_name(ca_name).issuer_name(ca_name).public_key(key.public_key())
              .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=30))
              .not_valid_after(now + dt.timedelta(days=365))
              .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
              .add_extension(x509.KeyUsage(digital_signature=True, key_cert_sign=True, crl_sign=True, content_commitment=False,
                                           key_encipherment=False, data_encipherment=False, key_agreement=False,
                                           encipher_only=False, decipher_only=False), critical=True)
              .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
              .sign(key, hashes.SHA256()))
        server = (x509.CertificateBuilder().subject_name(x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "bank")]))
                  .issuer_name(ca_name).public_key(key.public_key()).serial_number(x509.random_serial_number())
                  .not_valid_before(now - dt.timedelta(days=10)).not_valid_after(now - dt.timedelta(days=1))
                  .add_extension(x509.SubjectAlternativeName([x509.DNSName("bank")]), critical=False)
                  .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(key.public_key()), critical=False)
                  .sign(key, hashes.SHA256()))
        pem = serialization.Encoding.PEM
        open(f"{CERT_DIR}/ca.pem", "wb").write(ca.public_bytes(pem))
        open(f"{CERT_DIR}/bank.pem", "wb").write(server.public_bytes(pem))
        open(f"{CERT_DIR}/bank.key", "wb").write(key.private_bytes(
            pem, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()))

    @app.post("/charge")
    def charge(body: dict):
        if "dependency_down" in CHAOS:
            log.info("maintenance window: rejecting charge")
            return JSONResponse({"error": "service unavailable"}, status_code=503)
        if "retry_storm" in CHAOS and random.random() < 0.6:
            return JSONResponse({"error": "busy"}, status_code=503)
        if "rate_limited" in CHAOS and random.random() < 0.7:
            return JSONResponse({"error": "Too Many Requests"}, status_code=429)
        if "quota_exceeded" in CHAOS:
            return JSONResponse({"error": "RESOURCE_EXHAUSTED: monthly quota exceeded"}, status_code=403)
        return {"charged": body.get("amount")}

    FAULTS = {"bank": {f: (_noop, _noop) for f in ("dependency_down", "retry_storm", "rate_limited", "quota_exceeded")}}


if SERVICE in ("gateway", "auth"):
    FAULTS = {SERVICE: {"clock_skew": (_noop, _noop)} if SERVICE == "auth" else {}}


if __name__ == "__main__":
    import asyncio

    import uvicorn

    servers = [uvicorn.Server(uvicorn.Config(app, host="0.0.0.0", port=8000, log_level="warning"))]
    if SERVICE == "bank":
        write_expired_cert()
        servers.append(uvicorn.Server(uvicorn.Config(
            app, host="0.0.0.0", port=8443, log_level="warning",
            ssl_certfile=f"{CERT_DIR}/bank.pem", ssl_keyfile=f"{CERT_DIR}/bank.key")))

    async def serve():
        await asyncio.gather(*(s.serve() for s in servers))

    asyncio.run(serve())
