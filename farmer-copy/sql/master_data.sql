-- The ids the new rows use that the target's Master Data does not have. Reads only.
BEGIN;
SET LOCAL lock_timeout = :'lock_timeout';
SET LOCAL statement_timeout = :'statement_timeout';
CREATE TEMP TABLE fc_need (kind text, attributes text, value text) ON COMMIT DROP;
COPY fc_need FROM STDIN;
