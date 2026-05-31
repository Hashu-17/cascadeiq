# Packet loss

## Signals
- Latency rises like a network delay, because lost packets are retransmitted.
- Workload (successful request rate) drops: some requests time out or are dropped.
- CPU, memory and disk of the service stay near baseline or fall.
- Callers may log connection resets, timeouts or retries.

## Confirm
- A drop in throughput together with a latency rise points to loss rather than pure delay.
- Check TCP retransmits and interface error counters on the node.
- Check whether the loss is limited to one pod, one node or one zone.

## Mitigate
- Reschedule the pods away from the affected node.
- Drain and cordon the node if its network interface is faulty.
- Roll back recent network or mesh changes.
- Fail over traffic to healthy replicas or another zone.
