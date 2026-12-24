-- The target's one transaction starts here; load.sh sends the stream's lines after the
-- COPY command. Nothing is committed unless the wrapper says so at the very end.
BEGIN ISOLATION LEVEL REPEATABLE READ;
SET LOCAL timezone = 'UTC';
SET LOCAL datestyle = 'ISO';
SET LOCAL extra_float_digits = 1;
SET LOCAL lock_timeout = :'lock_timeout';
SET LOCAL statement_timeout = :'statement_timeout';
SET LOCAL idle_in_transaction_session_timeout = :'idle_timeout';
CREATE TEMP TABLE fc_in (tag text, row jsonb) ON COMMIT DROP;
CREATE TEMP TABLE fc_stop (why text) ON COMMIT DROP;
COPY fc_in FROM STDIN;
