# CPU saturation

## Signals
- Container CPU usage well above its baseline, often pinned at the CPU limit.
- Latency of the service rises; callers see slower responses but few errors.
- Other resources (memory, disk I/O) stay mostly flat.

## Confirm
- Check CPU throttling for the container (cfs throttled periods).
- Compare against the request rate: if workload is flat while CPU rises, the cause is inside the service (hot loop, runaway job, noisy neighbour), not traffic.
- Check for a recent deploy or config change on the service.

## Mitigate
- Scale out the service (add replicas) to spread load.
- Raise the CPU limit if the service is throttled at its limit.
- Roll back the latest deploy if the rise started with it.
- Kill or reschedule the noisy process if a stress or batch job is running in the pod.
