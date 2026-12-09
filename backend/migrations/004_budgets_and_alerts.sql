CREATE TABLE finance_budget (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    month_start DATE NOT NULL,
    category_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL,
    scope_key VARCHAR(41) CHARACTER SET ascii COLLATE ascii_bin
        GENERATED ALWAYS AS (
            IFNULL(CONCAT('category:', category_id), 'business')
        ) STORED NOT NULL,
    spending_limit DECIMAL(49, 30) NOT NULL,
    CONSTRAINT pk_finance_budget PRIMARY KEY (id),
    CONSTRAINT uq_finance_budget_scope UNIQUE (month_start, scope_key),
    CONSTRAINT fk_finance_budget_category FOREIGN KEY (category_id)
        REFERENCES finance_category (id),
    CONSTRAINT ck_finance_budget_month CHECK (DAYOFMONTH(month_start) = 1),
    CONSTRAINT ck_finance_budget_limit CHECK (spending_limit > 0)
) ENGINE=InnoDB;

CREATE TABLE finance_budget_event (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    month_start DATE NOT NULL,
    category_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NULL,
    scope_key VARCHAR(41) CHARACTER SET ascii COLLATE ascii_bin
        GENERATED ALWAYS AS (
            IFNULL(CONCAT('category:', category_id), 'business')
        ) STORED NOT NULL,
    threshold TINYINT UNSIGNED NOT NULL,
    occurred_at DATETIME(6) NOT NULL,
    CONSTRAINT pk_finance_budget_event PRIMARY KEY (id),
    CONSTRAINT uq_finance_budget_event_scope_threshold
        UNIQUE (month_start, scope_key, threshold),
    CONSTRAINT fk_finance_budget_event_category FOREIGN KEY (category_id)
        REFERENCES finance_category (id),
    CONSTRAINT ck_finance_budget_event_month
        CHECK (DAYOFMONTH(month_start) = 1),
    CONSTRAINT ck_finance_budget_event_threshold CHECK (threshold IN (80, 100)),
    INDEX ix_finance_budget_event_newest (occurred_at, id)
) ENGINE=InnoDB;
