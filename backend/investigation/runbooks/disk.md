# Disk I/O saturation

## Signals
- Disk I/O for the container jumps far above baseline (the strongest signal).
- Memory often rises too, from page cache and buffered writes.
- CPU rises from I/O wait and the process doing the writes.
- Writes become slow; requests that touch disk (logging, local storage, databases) stall.

## Confirm
- Check disk throughput and I/O wait on the node and container.
- Check free disk space and inode usage; a full volume shows "No space left on device".
- Find the process doing the I/O: log storms, compaction, backups, runaway temp files.

## Mitigate
- Stop or throttle the process generating the I/O.
- Rotate or truncate logs and free space on the volume.
- Move the workload to a node with faster or less contended storage.
- Raise the log level to reduce log volume if a log storm is the cause.
