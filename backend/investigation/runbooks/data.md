# Data faults: bad migration, schema mismatch, malformed input

## Signals
- Database errors naming a column or table: "column does not exist", UndefinedColumn, Unknown column.
- Errors start right after a migration, or after a deploy that expects a newer schema.
- Malformed input: ValidationError, JSONDecodeError, "invalid input syntax", could not parse.

## Confirm
- Check recent_changes for a migration just before the alert.
- Compare the running code's expected schema with the database schema.
- For input errors, find the producer of the bad records and the first bad record's timestamp.

## Mitigate
- Roll back the migration or the deploy, whichever is newer; keep migrations backward compatible.
- Quarantine bad input records and reject them at the boundary with validation.
