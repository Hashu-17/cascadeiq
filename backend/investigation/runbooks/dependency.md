# Dependency faults: third-party API down, slow database, connection pool exhausted

## Signals
- The failing service shows timeouts or 502/503/504 when calling one dependency; its own CPU and memory are normal.
- Circuit breaker open, connection refused, upstream connect errors.
- Slow database: "slow query", statement timeouts, latency up while the app's CPU stays low.
- Pool exhausted: "QueuePool limit", timeout acquiring connection, too many connections.

## Confirm
- Check whether errors all point to the same downstream host.
- Check the dependency's status page or health endpoint.
- For the database, list long-running queries and lock waits.
- For the pool, compare pool size to concurrent requests; look for connections not returned.

## Mitigate
- Fail over to a backup provider or serve a degraded response.
- Kill runaway queries; add the missing index.
- Raise the pool size only if the database has headroom; otherwise scale out the database or shed load.
