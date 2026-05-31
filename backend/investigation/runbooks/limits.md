# Limits: rate limits, quotas, autoscaling ceiling

## Signals
- HTTP 429 or "Too Many Requests" from a dependency.
- "quota exceeded" or RESOURCE_EXHAUSTED from a cloud API.
- Replicas pinned at the autoscaler's maximum while load keeps rising.

## Confirm
- Compare the request rate to the provider's limit and its reset window.
- Check the quota usage dashboard for the account or project.
- Check the autoscaler's current and maximum replica counts.

## Mitigate
- Throttle or batch requests; add backoff on 429 responses.
- Request a quota increase.
- Raise the autoscaler maximum if the cluster has capacity.
