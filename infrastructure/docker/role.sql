\set ON_ERROR_STOP on
\getenv app_password SENSORFLOW_DB_PASSWORD
CREATE ROLE sensorflow_app LOGIN PASSWORD :'app_password';
GRANT CONNECT ON DATABASE sensorflow TO sensorflow_app;
GRANT USAGE, CREATE ON SCHEMA public TO sensorflow_app;
