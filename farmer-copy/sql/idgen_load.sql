-- The ID generator's transaction: held open while the target writes and checks.
BEGIN;
SET LOCAL lock_timeout = :'lock_timeout';
SET LOCAL statement_timeout = :'statement_timeout';
SET LOCAL idle_in_transaction_session_timeout = :'idle_timeout';
CREATE TEMP TABLE fc_used (id_value text) ON COMMIT DROP;
COPY fc_used FROM STDIN;
