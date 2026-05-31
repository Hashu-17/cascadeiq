# Infrastructure faults: expired certificate, DNS, evicted pods, clock skew

## Signals
- TLS errors: "x509: certificate has expired", CERTIFICATE_VERIFY_FAILED, handshake failures.
- DNS: "no such host", NXDOMAIN, "Temporary failure in name resolution".
- Pods evicted, OOMKilled, or nodes NotReady in platform events.
- Clock skew: tokens rejected as "used before issued" or "not yet valid".

## Confirm
- Check the certificate's expiry date on the endpoint that fails.
- Resolve the failing hostname from inside the cluster.
- Check node pressure (memory, disk) and recent eviction events.
- Compare clocks across hosts; check that NTP is running.

## Mitigate
- Rotate the certificate; add expiry monitoring at 30 and 7 days.
- Fix the DNS record or fall back to the previous resolver.
- Reschedule pods to healthy nodes; raise memory limits for OOMKilled pods.
- Resync clocks with NTP.
