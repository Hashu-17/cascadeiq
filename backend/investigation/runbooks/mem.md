# Memory pressure

## Signals
- Container memory climbs steadily and does not drop after garbage collection.
- CPU often rises as well, from garbage collection and allocation work.
- Disk I/O stays flat; if disk I/O is also high, suspect a disk fault instead.
- Late stage: OOMKilled restarts (exit code 137).

## Confirm
- Check memory usage against the container limit and restart count.
- Look for a leak pattern: memory grows linearly with time or requests.
- Check for a recent deploy that added caching or large payloads.

## Mitigate
- Restart the affected pods to reclaim memory (temporary).
- Raise the memory limit if usage is legitimate.
- Roll back the deploy if a leak was introduced.
- Capture a heap dump before restarting if the leak needs to be found.
