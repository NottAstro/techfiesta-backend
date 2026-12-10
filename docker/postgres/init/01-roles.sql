-- Runs once, on the first start of an empty data volume, as the container superuser.
-- Creates the two roles required by FR-DATA-6 / FR-DATA-16 / FR-LDG-12 / FR-AUD-3 (approved TB-50):
--   * a migration-owner role that owns every table and runs migrations (and, locally, creates the test DB);
--   * a restricted runtime role that the application connects as and that owns nothing.
-- Written as .sql rather than a shell script so CRLF checkouts cannot break it (Phase 1 risk R3).
-- Values come from the container environment through psql \getenv (PostgreSQL 15+).

\getenv db_name TF_DB_NAME
\getenv owner_user TF_DB_OWNER_USER
\getenv owner_pw TF_DB_OWNER_PASSWORD
\getenv app_user TF_DB_APP_USER
\getenv app_pw TF_DB_APP_PASSWORD

CREATE ROLE :"owner_user" LOGIN CREATEDB PASSWORD :'owner_pw';
CREATE ROLE :"app_user" LOGIN PASSWORD :'app_pw';

-- Membership lets tests (which connect as the owner) switch to the runtime role with SET ROLE,
-- so privilege restrictions are proven against the real role rather than assumed.
GRANT :"app_user" TO :"owner_user";

CREATE DATABASE :"db_name" OWNER :"owner_user";
