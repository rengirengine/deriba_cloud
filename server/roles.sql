-- deriba_owner owns and migrates the tables. The server and the worker use deriba_app, which cannot turn off
-- row-level security. Therefore, incorrect queries do not return the data of other companies.
CREATE ROLE deriba_owner LOGIN PASSWORD 'local' CREATEDB NOSUPERUSER NOBYPASSRLS;
CREATE ROLE deriba_app LOGIN PASSWORD 'local' NOSUPERUSER NOBYPASSRLS NOCREATEDB;
-- Metabase uses this role, which can only read the anonymous figures (Figure in fleet/models.py).
CREATE ROLE deriba_reports LOGIN PASSWORD 'local' NOSUPERUSER NOBYPASSRLS NOCREATEDB;
CREATE DATABASE deriba OWNER deriba_owner;
