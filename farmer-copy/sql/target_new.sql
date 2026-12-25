-- The numbers taken from the ID generator; load.sh sends them right after this. Opened only
-- now: a COPY that waits for its data counts against statement_timeout.
CREATE TEMP TABLE fc_new (ord serial, value text) ON COMMIT DROP;
COPY fc_new (value) FROM STDIN;
