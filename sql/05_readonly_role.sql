\set ON_ERROR_STOP on
-- Creates the read-only role used by the Streamlit/Gemini agent.
-- Run from the project root as a role that can create roles (see README):
--   psql -X -d cse412_team19 -v agent_password='...' -f sql/05_readonly_role.sql
\if :{?agent_password}
\else
  \echo 'ERROR: agent_password is not set. Run: psql -X -d cse412_team19 -v agent_password=... -f sql/05_readonly_role.sql'
  \quit
\endif

-- Create the role only if it is missing (safe to re-run).
SELECT format(
  'CREATE ROLE agent_ro LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT CONNECTION LIMIT 5 PASSWORD %L',
  :'agent_password')
WHERE NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'agent_ro')
\gexec

ALTER ROLE agent_ro PASSWORD :'agent_password';

GRANT CONNECT ON DATABASE cse412_team19 TO agent_ro;
GRANT USAGE ON SCHEMA public TO agent_ro;
GRANT SELECT ON ALL TABLES IN SCHEMA public TO agent_ro;

-- Defence in depth: no writes even if a grant is added later, and bounded queries.
ALTER ROLE agent_ro SET default_transaction_read_only = on;
ALTER ROLE agent_ro SET statement_timeout = '15s';
ALTER ROLE agent_ro SET idle_in_transaction_session_timeout = '10s';

\echo 'agent_ro is ready.'
