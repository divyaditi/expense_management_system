# Backend verification

The identity integration tests require a running, disposable MySQL server.
Set `EXPENSE_TEST_MYSQL_URL` in the environment that runs pytest to a
`mysql+pymysql` URL for that server, with no database name. Supply the URL
through local environment configuration or a CI secret, never a committed
credential.

The fixture creates, migrates, and drops a fresh schema per MySQL test. Use
a test-only account with permissions to create and drop those schemas and
to create triggers and read and write tables within them. With binary
logging enabled, the disposable server may also need
`log_bin_trust_function_creators=ON` to let a non-admin create triggers.
Never point this fixture at a production server. If
`EXPENSE_TEST_MYSQL_URL` is unset, the MySQL rollback and concurrency cases
are skipped rather than tested on SQLite.
