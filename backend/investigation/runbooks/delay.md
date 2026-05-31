# Network latency

## Signals
- Latency (p50 and p90) of the service rises sharply.
- CPU, memory and disk of the service stay near baseline.
- Request volume stays roughly the same; requests are slow, not dropped.
- Callers of the service show the same latency rise, one hop later.

## Confirm
- Compare latency of the service with latency of its callers: the root cause is the deepest service whose own latency rose without a slower dependency below it.
- Check network metrics (RTT, retransmits) between the service and its callers.
- Check for recent network policy, service mesh or node changes.

## Mitigate
- Reschedule the pods onto healthy nodes.
- Roll back recent network, mesh or sidecar configuration.
- Raise client timeouts and enable retries with backoff as a temporary measure.
- Fail over to another zone or replica set if the problem is zonal.
