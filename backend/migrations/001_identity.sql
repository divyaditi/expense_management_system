CREATE TABLE identity_account (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    email VARBINARY(1016) NOT NULL,
    name VARCHAR(255) NOT NULL,
    role ENUM('owner', 'staff') NOT NULL,
    status ENUM('pending', 'active', 'revoked') NOT NULL,
    password_hash VARCHAR(255) CHARACTER SET ascii COLLATE ascii_bin NULL,
    CONSTRAINT pk_identity_account PRIMARY KEY (id),
    CONSTRAINT uq_identity_account_email UNIQUE (email),
    INDEX ix_identity_account_role_name (role, name, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE identity_session (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    account_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    csrf_token CHAR(43) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    invalidated_at DATETIME(6) NULL,
    CONSTRAINT pk_identity_session PRIMARY KEY (id),
    CONSTRAINT fk_identity_session_account FOREIGN KEY (account_id)
        REFERENCES identity_account (id),
    INDEX ix_identity_session_account (account_id, invalidated_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE identity_link (
    id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    account_id CHAR(32) CHARACTER SET ascii COLLATE ascii_bin NOT NULL,
    purpose ENUM('invitation', 'password_reset') NOT NULL,
    verifier BINARY(32) NOT NULL,
    expires_at DATETIME(6) NOT NULL,
    used_at DATETIME(6) NULL,
    invalidated_at DATETIME(6) NULL,
    CONSTRAINT pk_identity_link PRIMARY KEY (id),
    CONSTRAINT uq_identity_link_verifier UNIQUE (purpose, verifier),
    CONSTRAINT fk_identity_link_account FOREIGN KEY (account_id)
        REFERENCES identity_account (id),
    INDEX ix_identity_link_account (account_id, invalidated_at, used_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
