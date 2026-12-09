CREATE TABLE finance_month_lock (
    month_start DATE NOT NULL,
    CONSTRAINT pk_finance_month_lock PRIMARY KEY (month_start),
    CONSTRAINT ck_finance_month_lock_start CHECK (DAYOFMONTH(month_start) = 1)
) ENGINE=InnoDB;

CREATE TABLE finance_transaction_audit (
    sequence_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    transaction_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    actor_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    actor_name VARCHAR(255) NOT NULL,
    occurred_at DATETIME(6) NOT NULL,
    operation ENUM('edit', 'delete') NOT NULL,
    before_snapshot JSON NOT NULL,
    after_snapshot JSON NULL,
    CONSTRAINT pk_finance_transaction_audit PRIMARY KEY (sequence_id),
    CONSTRAINT uq_finance_transaction_audit_id UNIQUE (id),
    CONSTRAINT ck_finance_transaction_audit_snapshots CHECK (
        JSON_TYPE(before_snapshot) = 'OBJECT'
        AND ((operation = 'edit' AND after_snapshot IS NOT NULL
             AND JSON_TYPE(after_snapshot) = 'OBJECT')
             OR (operation = 'delete' AND after_snapshot IS NULL))
    ),
    INDEX ix_finance_transaction_audit_newest (occurred_at, sequence_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
