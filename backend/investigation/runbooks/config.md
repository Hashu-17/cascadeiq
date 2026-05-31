# Config faults: bad config push, missing environment variable, feature flag

## Signals
- Errors start right after a config push or a feature-flag change, without a code deploy.
- Startup failures: "environment variable not set", KeyError on a setting name, missing required config.
- Only the code path behind a flag fails; other endpoints are fine.

## Confirm
- Check recent_changes for config or flag events just before the alert.
- Diff the new config against the last known good version.
- Turn the flag off for a small share of traffic and see whether errors drop.

## Mitigate
- Revert the config or flip the flag back.
- Add validation of required settings at startup so bad config fails the deploy, not production traffic.
