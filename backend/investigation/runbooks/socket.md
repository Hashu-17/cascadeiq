# Socket exhaustion

## Signals
- Open sockets / connections of the service rise far above baseline.
- CPU often rises from connection handling.
- Errors like "too many open files", "cannot assign requested address" or connection refused.
- Latency rises as new connections wait or fail.

## Confirm
- Compare open sockets to the file descriptor limit (ulimit -n).
- Look for connection leaks: sockets grow while request rate is flat.
- Check for many connections in TIME_WAIT or CLOSE_WAIT.
- Check connection pool settings to downstream services and databases.

## Mitigate
- Restart the affected pods to release leaked sockets (temporary).
- Raise the file descriptor limit if usage is legitimate.
- Fix or cap connection pools; enable keep-alive and connection reuse.
- Roll back the deploy if a leak was introduced.
