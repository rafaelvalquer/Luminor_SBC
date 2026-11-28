\set ON_ERROR_STOP on
\set VERBOSITY terse
\getenv registrar LUMINOR_REG_REGISTRAR
\getenv aor LUMINOR_REG_AOR
\getenv contact LUMINOR_REG_CONTACT
\getenv username LUMINOR_REG_USERNAME
\getenv password LUMINOR_REG_PASSWORD
\getenv expiry LUMINOR_REG_EXPIRY

BEGIN;

-- Require the OpenSIPS 3.6 schema and validate the private UDP lab values.
SELECT (
    EXISTS (SELECT FROM version WHERE table_name = 'registrant' AND table_version = 3)
    AND current_database() = 'luminor_registrant'
    AND :'registrar' ~ '^sip:(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)[0-9.]+(:[0-9]{1,5})?$'
    AND :'aor' ~ '^sip:[A-Za-z0-9_.+-]+@[A-Za-z0-9.-]+(:[0-9]{1,5})?$'
    AND :'contact' ~ '^sip:[A-Za-z0-9_.+-]+@(10\.|172\.(1[6-9]|2[0-9]|3[01])\.|192\.168\.)[0-9.]+(:[0-9]{1,5})?$'
    AND length(:'username') BETWEEN 1 AND 64
    AND length(:'password') BETWEEN 1 AND 64
    AND CASE WHEN :'expiry' ~ '^[0-9]{2,4}$'
             THEN :'expiry'::integer BETWEEN 60 AND 3600 ELSE false END
) AS valid \gset

\if :valid
INSERT INTO registrant (registrar, aor, binding_uri, username, password, expiry, state)
VALUES (:'registrar', :'aor', :'contact', :'username', :'password', :'expiry'::integer, 0)
ON CONFLICT (aor, binding_uri, registrar) DO UPDATE
SET username = EXCLUDED.username, password = EXCLUDED.password, expiry = EXCLUDED.expiry;
COMMIT;
\else
ROLLBACK;
DO $$ BEGIN RAISE EXCEPTION 'Invalid registrant profile or incompatible OpenSIPS schema'; END; $$;
\endif
