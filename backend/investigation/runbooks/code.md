# Code faults: bad deploy, unhandled null, deadlock, retry storm

## Signals
- Errors start within minutes of a deploy of the failing service.
- New exception types or stack traces that were not in the logs before: NullPointerException, 'NoneType' object has no attribute, Cannot read properties of undefined.
- Deadlock: throughput drops to near zero with few errors; "deadlock detected" or lock wait timeouts.
- Retry storm: request volume to a dependency multiplies while successful requests stay flat; "retrying" lines repeat.

## Confirm
- Check recent_changes for a deploy of the suspect service just before the alert.
- Read the stack trace: the top frame in the service's own code names the bug location.
- Compare the error to the previous version: does it only happen on the new version's pods?
- For a retry storm, check whether retries have backoff and a cap.

## Mitigate
- Roll back the deploy; fix forward only if the fix is small and already tested.
- For a deadlock, restart the service to clear it, then capture a thread dump if it recurs.
- For a retry storm, throttle the caller and add exponential backoff with jitter.
