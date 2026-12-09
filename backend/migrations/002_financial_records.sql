CREATE TABLE finance_category (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    name VARCHAR(120) NOT NULL,
    name_key VARCHAR(120) CHARACTER SET utf8mb4 COLLATE utf8mb4_0900_as_ci
        GENERATED ALWAYS AS (TRIM(name)) STORED,
    CONSTRAINT pk_finance_category PRIMARY KEY (id),
    CONSTRAINT uq_finance_category_name_key UNIQUE (name_key),
    CONSTRAINT ck_finance_category_name CHECK (CHAR_LENGTH(TRIM(name)) > 0)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE finance_transaction (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    type ENUM('income', 'expense') NOT NULL,
    transaction_date DATE NOT NULL,
    amount DECIMAL(49, 30) NOT NULL,
    category_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL,
    description VARCHAR(2000) NULL,
    version BIGINT NOT NULL DEFAULT 1,
    deleted_at DATETIME(6) NULL,
    CONSTRAINT pk_finance_transaction PRIMARY KEY (id),
    CONSTRAINT fk_finance_transaction_category FOREIGN KEY (category_id)
        REFERENCES finance_category (id),
    CONSTRAINT ck_finance_transaction_amount CHECK (amount > 0),
    CONSTRAINT ck_finance_transaction_version CHECK (version > 0),
    CONSTRAINT ck_finance_transaction_category CHECK (
        (type = 'expense' AND category_id IS NOT NULL)
        OR (type = 'income' AND category_id IS NULL)
    ),
    INDEX ix_finance_transaction_active_date (deleted_at, transaction_date, id),
    INDEX ix_finance_transaction_active_type_date (
        deleted_at, type, transaction_date, id
    ),
    INDEX ix_finance_transaction_category_active_date (
        category_id, deleted_at, transaction_date, id
    )
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
