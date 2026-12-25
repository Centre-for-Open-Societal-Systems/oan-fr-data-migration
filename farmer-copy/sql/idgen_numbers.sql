-- The numbers to reserve; load.sh sends them right after this. Opened only now: a COPY that
-- waits for its data counts against statement_timeout, and the target works in between.
CREATE TEMP TABLE fc_number (id_type text, id_value text, have boolean) ON COMMIT DROP;
COPY fc_number FROM STDIN;
