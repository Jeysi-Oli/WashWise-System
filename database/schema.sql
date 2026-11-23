-- ============================================================================
-- MODULE      : database/schema.sql
-- DESCRIPTION : WashWise Database Schema for BM's Laundry Shop
-- ============================================================================

-- DROP DATABASE IF EXISTS washwise_db;

CREATE DATABASE IF NOT EXISTS washwise_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE washwise_db;


-- ============================================================================
-- 1. USERS (Staff & Owner Accounts)
-- ============================================================================

CREATE TABLE IF NOT EXISTS users (
    user_id            INT AUTO_INCREMENT PRIMARY KEY,
    first_name         VARCHAR(100) NOT NULL,
    middle_name        VARCHAR(100) NULL,
    last_name          VARCHAR(100) NOT NULL,
    email              VARCHAR(150) NOT NULL UNIQUE,
    username           VARCHAR(50)  NOT NULL UNIQUE,
    password           VARCHAR(255) NULL,
    role               ENUM('Owner', 'Staff') NOT NULL DEFAULT 'Staff',
    auth_provider      ENUM('local', 'google') NOT NULL DEFAULT 'local',
    google_id          VARCHAR(255) NULL UNIQUE,
    email_verified     BOOLEAN NOT NULL DEFAULT FALSE,
    email_verified_at  DATETIME NULL,
    face_encoding      LONGTEXT NULL,
    id_image_path      VARCHAR(255) NULL,
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at      DATETIME NULL,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_users_role (role),
    INDEX idx_users_is_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 2. CUSTOMERS
-- ============================================================================

CREATE TABLE IF NOT EXISTS customers (
    customer_id        INT AUTO_INCREMENT PRIMARY KEY,
    first_name         VARCHAR(100) NOT NULL,
    last_name          VARCHAR(100) NOT NULL,
    contact_number     VARCHAR(20)  NOT NULL,
    address            TEXT NOT NULL,
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_customers_last_name (last_name),
    INDEX idx_customers_contact (contact_number),
    INDEX idx_customers_is_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 3. SERVICES
-- ============================================================================

CREATE TABLE IF NOT EXISTS services (
    service_id         INT AUTO_INCREMENT PRIMARY KEY,
    service_name       VARCHAR(100) NOT NULL,
    service_type       ENUM('per_kg', 'per_piece', 'fixed') NOT NULL DEFAULT 'per_kg',
    price              DECIMAL(10, 2) NOT NULL,
    unit_label         VARCHAR(20) NOT NULL DEFAULT 'kg',
    description        TEXT NULL,
    image_path         VARCHAR(255) NULL,
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CHECK (price >= 0),
    INDEX idx_services_is_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 4. ORDERS
-- ============================================================================

CREATE TABLE IF NOT EXISTS orders (
    order_id            INT AUTO_INCREMENT PRIMARY KEY,
    order_number        VARCHAR(50) NOT NULL UNIQUE,
    customer_id         INT NOT NULL,
    user_id             INT NOT NULL,
    total_weight_kg     DECIMAL(8, 2) NOT NULL DEFAULT 0,
    subtotal_amount     DECIMAL(10, 2) NOT NULL DEFAULT 0,
    discount_amount     DECIMAL(10, 2) NOT NULL DEFAULT 0,
    total_amount        DECIMAL(10, 2) NOT NULL,
    status              ENUM('pending', 'in process', 'ready', 'completed', 'cancelled', 'voided')
                        NOT NULL DEFAULT 'pending',
    notes               TEXT NULL,
    ready_at            DATETIME NULL,
    claimed_at          DATETIME NULL,
    cancelled_at        DATETIME NULL,
    cancelled_by        INT NULL,
    cancellation_reason VARCHAR(255) NULL,
    created_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at          TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (customer_id)  REFERENCES customers(customer_id) ON DELETE RESTRICT,
    FOREIGN KEY (user_id)      REFERENCES users(user_id)         ON DELETE RESTRICT,
    FOREIGN KEY (cancelled_by) REFERENCES users(user_id)         ON DELETE SET NULL,
    CHECK (total_amount >= 0),
    CHECK (subtotal_amount >= 0),
    CHECK (discount_amount >= 0),
    CHECK (total_weight_kg >= 0),
    INDEX idx_orders_created_at (created_at),
    INDEX idx_orders_status (status),
    INDEX idx_orders_user_rbac (user_id, status, created_at),
    INDEX idx_orders_ready_at (ready_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 5. ORDER ITEMS
-- ============================================================================

CREATE TABLE IF NOT EXISTS order_items (
    order_item_id      INT AUTO_INCREMENT PRIMARY KEY,
    order_id           INT NOT NULL,
    service_id         INT NOT NULL,
    service_name       VARCHAR(100) NOT NULL,
    quantity           DECIMAL(8, 2) NOT NULL,
    unit_type          ENUM('kg', 'piece', 'fixed') NOT NULL DEFAULT 'kg',
    rate_applied       DECIMAL(10, 2) NOT NULL,
    subtotal           DECIMAL(10, 2) NOT NULL,
    notes              VARCHAR(255) NULL,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id)   REFERENCES orders(order_id)      ON DELETE CASCADE,
    FOREIGN KEY (service_id) REFERENCES services(service_id)  ON DELETE RESTRICT,
    CHECK (quantity > 0),
    CHECK (rate_applied >= 0),
    CHECK (subtotal >= 0),
    INDEX idx_order_items_order (order_id),
    INDEX idx_order_items_service (service_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 6. PAYMENTS
-- ============================================================================

CREATE TABLE IF NOT EXISTS payments (
    payment_id            INT AUTO_INCREMENT PRIMARY KEY,
    order_id              INT NOT NULL,
    received_by           INT NOT NULL,
    amount                DECIMAL(10, 2) NOT NULL,
    payment_method        ENUM('cash', 'gcash') NOT NULL,
    payment_provider      ENUM('manual', 'xendit') NOT NULL DEFAULT 'manual',
    transaction_reference VARCHAR(100) NULL,
    payment_status        ENUM('pending', 'paid', 'failed', 'refunded') NOT NULL DEFAULT 'paid',
    paid_at               DATETIME NOT NULL,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,

    -- RESTRICT prevents accidental financial ledger loss if an order delete is attempted.
    FOREIGN KEY (order_id)    REFERENCES orders(order_id) ON DELETE RESTRICT,
    FOREIGN KEY (received_by) REFERENCES users(user_id)   ON DELETE RESTRICT,

    CHECK (amount > 0),

    -- Prevents duplicate Xendit/e-wallet postings while allowing multiple NULLs for cash.
    UNIQUE INDEX uq_payments_tx_ref (transaction_reference),
    INDEX idx_payments_order (order_id),
    INDEX idx_payments_paid_at (paid_at),
    INDEX idx_payments_analytics (payment_status, payment_method, paid_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 7. SMS NOTIFICATIONS
-- ============================================================================

CREATE TABLE IF NOT EXISTS sms_notifications (
    sms_id                BIGINT AUTO_INCREMENT PRIMARY KEY,
    recipient_number      VARCHAR(20) NOT NULL,
    message_content       TEXT NOT NULL,
    notification_type     ENUM('order_ready', 'payment_received', 'other') NOT NULL DEFAULT 'order_ready',
    order_id              INT NULL,
    customer_id           INT NULL,
    semaphore_message_id  VARCHAR(100) NULL,
    semaphore_status      ENUM('queued', 'sent', 'delivered', 'failed') NOT NULL DEFAULT 'queued',
    semaphore_error       TEXT NULL,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id)    REFERENCES orders(order_id)       ON DELETE SET NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id) ON DELETE SET NULL,
    INDEX idx_sms_created (created_at),
    INDEX idx_sms_status (semaphore_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 8. SYSTEM SETTINGS
-- ============================================================================

CREATE TABLE IF NOT EXISTS system_settings (
    setting_key           VARCHAR(50) PRIMARY KEY,
    setting_value         TEXT NOT NULL,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- 9. AUDIT LOG
-- ============================================================================

CREATE TABLE IF NOT EXISTS audit_log (
    log_id                BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id               INT NULL,
    action                VARCHAR(50) NOT NULL,
    entity_type           VARCHAR(50) NOT NULL,
    entity_id             INT NULL,
    old_values            JSON NULL,
    new_values            JSON NULL,
    ip_address            VARCHAR(45) NULL,
    user_agent            VARCHAR(255) NULL,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL,
    INDEX idx_audit_created (created_at),
    INDEX idx_audit_entity (entity_type, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;


-- ============================================================================
-- BOOTSTRAP DEFAULT SETTINGS & INITIAL SERVICES (Idempotent)
-- ============================================================================

INSERT IGNORE INTO system_settings (setting_key, setting_value) VALUES
    ('registration_open', 'true'),
    ('sms_template', 'Your laundry order at BM''s Laundry Shop is now ready for pickup. Thank you!');


-- Insert starter services only if they do not already exist.

INSERT INTO services (service_name, service_type, price, unit_label, description, is_active)
SELECT
    'Wash',
    'per_kg',
    40.00,
    'kg',
    'Regular wash service per kilogram',
    TRUE
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1
    FROM services
    WHERE service_name = 'Wash'
);

INSERT INTO services (service_name, service_type, price, unit_label, description, is_active)
SELECT
    'Wash and Dry',
    'per_kg',
    60.00,
    'kg',
    'Wash with machine drying per kilogram',
    TRUE
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1
    FROM services
    WHERE service_name = 'Wash and Dry'
);

INSERT INTO services (service_name, service_type, price, unit_label, description, is_active)
SELECT
    'Dry Clean',
    'per_piece',
    80.00,
    'piece',
    'Dry cleaning service per piece',
    TRUE
FROM DUAL
WHERE NOT EXISTS (
    SELECT 1
    FROM services
    WHERE service_name = 'Dry Clean'
);


-- ============================================================================
-- 10. SMS LOGS
-- ============================================================================

CREATE TABLE IF NOT EXISTS sms_logs (
    sms_id          INT UNSIGNED AUTO_INCREMENT PRIMARY KEY,
    customer_id     INT UNSIGNED NULL,
    order_id        INT UNSIGNED NULL,
    recipient_name  VARCHAR(120) NOT NULL,
    phone_number    VARCHAR(25) NOT NULL,
    message_type    VARCHAR(50) NOT NULL DEFAULT 'Custom SMS',
    message_body    TEXT NOT NULL,
    delivery_status VARCHAR(30) NOT NULL DEFAULT 'Sent',
    sent_by         INT UNSIGNED NULL,
    created_at      DATETIME NOT NULL DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
