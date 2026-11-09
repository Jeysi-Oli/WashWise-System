-- ============================================================================
-- WashWise Database Schema
-- Integrated Web-based Laundry Order Management and Sales Analytics System
-- ============================================================================

CREATE DATABASE washwise_db
    CHARACTER SET utf8mb4
    COLLATE utf8mb4_unicode_ci;

USE washwise_db;

-- ----------------------------------------------------------------------------
-- USERS
-- Staff and Owner accounts. Supports both password-based and Google OAuth
-- authentication. Stores biometric encoding for e-KYC face verification.
-- ----------------------------------------------------------------------------
CREATE TABLE users (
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
    face_encoding      JSON NULL,                                
    is_active          BOOLEAN NOT NULL DEFAULT TRUE,
    last_login_at      DATETIME NULL,
    created_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at         TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX idx_users_role (role),
    INDEX idx_users_is_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- CUSTOMERS
-- Client directory with integrated e-KYC ID verification fields.
-- ----------------------------------------------------------------------------
CREATE TABLE customers (
    customer_id           INT AUTO_INCREMENT PRIMARY KEY,
    first_name            VARCHAR(100) NOT NULL,
    last_name             VARCHAR(100) NOT NULL,
    contact_number        VARCHAR(20)  NOT NULL,
    email                 VARCHAR(150) NULL,                     
    address               TEXT NOT NULL,

    -- ID Verification
    id_type               ENUM('philsys', 'drivers_license', 'passport',
				              'umid', 'voters_id', 'postal_id', 'other') NULL,
    id_number             VARCHAR(100) NULL,
    id_front_path         VARCHAR(255) NULL,                     
    id_back_path          VARCHAR(255) NULL,
    selfie_with_id_path   VARCHAR(255) NULL,
    verification_status   ENUM('unverified', 'pending', 'verified', 'rejected')
                          NOT NULL DEFAULT 'unverified',
    verification_notes    TEXT NULL,
    verified_at           DATETIME NULL,
    verified_by           INT NULL,                              

    is_active             BOOLEAN NOT NULL DEFAULT TRUE,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (verified_by) REFERENCES users(user_id) ON DELETE SET NULL,
    INDEX idx_customers_last_name (last_name),
    INDEX idx_customers_verification (verification_status),
    INDEX idx_customers_is_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- SERVICES
-- Laundry service catalog. Supports per-kg, per-piece, and fixed pricing.
-- ----------------------------------------------------------------------------
CREATE TABLE services (
    service_id     INT AUTO_INCREMENT PRIMARY KEY,
    service_name   VARCHAR(100) NOT NULL,
    service_type   ENUM('per_kg', 'per_piece', 'fixed') NOT NULL DEFAULT 'per_kg',
    price          DECIMAL(10, 2) NOT NULL,                      
    unit_label     VARCHAR(20) NOT NULL DEFAULT 'kg',            
    description    TEXT NULL,
    is_active      BOOLEAN NOT NULL DEFAULT TRUE,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    CHECK (price >= 0),
    INDEX idx_services_is_active (is_active)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- ORDERS
-- Transaction header. Line-level services live in order_items.
-- Tracks full lifecycle: pending → in process → ready → completed (or cancelled).
-- ----------------------------------------------------------------------------
CREATE TABLE orders (
    order_id            INT AUTO_INCREMENT PRIMARY KEY,
    order_number        VARCHAR(50) NOT NULL UNIQUE,
    customer_id         INT NOT NULL,
    user_id             INT NOT NULL,                            
    total_weight_kg     DECIMAL(8, 2) NOT NULL DEFAULT 0,        
    subtotal_amount     DECIMAL(10, 2) NOT NULL DEFAULT 0,
    discount_amount     DECIMAL(10, 2) NOT NULL DEFAULT 0,
    total_amount        DECIMAL(10, 2) NOT NULL,
    status              ENUM('pending', 'in process', 'ready',
                             'completed', 'cancelled', 'voided')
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
    CHECK (total_weight_kg >= 0),
    INDEX idx_orders_created_at (created_at),
    INDEX idx_orders_status (status),
    INDEX idx_orders_ready_at (ready_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- ORDER ITEMS
-- Line-level details per order. Supports multiple services per receipt.
-- service_name and rate_applied are snapshots preserving historical accuracy.
-- ----------------------------------------------------------------------------
CREATE TABLE order_items (
    order_item_id  INT AUTO_INCREMENT PRIMARY KEY,
    order_id       INT NOT NULL,
    service_id     INT NOT NULL,
    service_name   VARCHAR(100) NOT NULL,                        
    quantity       DECIMAL(8, 2) NOT NULL,                       
    unit_type      ENUM('kg', 'piece') NOT NULL DEFAULT 'kg',
    rate_applied   DECIMAL(10, 2) NOT NULL,                      
    subtotal       DECIMAL(10, 2) NOT NULL,
    notes          VARCHAR(255) NULL,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id)   REFERENCES orders(order_id)     ON DELETE CASCADE,
    FOREIGN KEY (service_id) REFERENCES services(service_id) ON DELETE RESTRICT,
    CHECK (quantity > 0),
    CHECK (subtotal >= 0),
    INDEX idx_order_items_order (order_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- PAYMENTS
-- Financial ledger. Supports manual cashier entry and PayMongo online payments.
-- Includes full refund and verification trail for auditability.
-- ----------------------------------------------------------------------------
CREATE TABLE payments (
    payment_id               INT AUTO_INCREMENT PRIMARY KEY,
    order_id                 INT NOT NULL,
    received_by              INT NOT NULL,                       
    amount                   DECIMAL(10, 2) NOT NULL,
    payment_method           ENUM('cash', 'gcash', 'maya',
                                  'bank_transfer', 'card', 'other') NOT NULL,
    payment_provider         ENUM('manual', 'paymongo') NOT NULL DEFAULT 'manual',

    -- PayMongo integration
    paymongo_payment_id      VARCHAR(100) NULL UNIQUE,
    paymongo_payment_intent  VARCHAR(100) NULL,
    paymongo_status          VARCHAR(50)  NULL,                  
    paymongo_checkout_url    VARCHAR(500) NULL,

    -- Manual verification (GCash/Maya screenshot uploads)
    transaction_reference    VARCHAR(100) NULL,
    payment_proof_path       VARCHAR(255) NULL,

    -- Status
    payment_status           ENUM('pending', 'paid', 'failed', 'refunded')
                             NOT NULL DEFAULT 'paid',
    verified_at              DATETIME NULL,
    verified_by              INT NULL,

    -- Refund trail
    refunded_at              DATETIME NULL,
    refunded_by              INT NULL,
    refund_reason            VARCHAR(255) NULL,
    refund_amount            DECIMAL(10, 2) NULL,

    paid_at                  DATETIME NOT NULL,
    created_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at               TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id)    REFERENCES orders(order_id) ON DELETE CASCADE,
    FOREIGN KEY (received_by) REFERENCES users(user_id)   ON DELETE RESTRICT,
    FOREIGN KEY (verified_by) REFERENCES users(user_id)   ON DELETE SET NULL,
    FOREIGN KEY (refunded_by) REFERENCES users(user_id)   ON DELETE SET NULL,
    CHECK (amount > 0),
    CHECK (refund_amount IS NULL OR refund_amount >= 0),
    INDEX idx_payments_paid_at (paid_at),
    INDEX idx_payments_method (payment_method),
    INDEX idx_payments_status (payment_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- SMS NOTIFICATIONS
-- Outbound SMS log for Semaphore API integration. Tracks delivery status and
-- stores Semaphore's message ID for webhook reconciliation.
-- ----------------------------------------------------------------------------
CREATE TABLE sms_notifications (
    sms_id                BIGINT AUTO_INCREMENT PRIMARY KEY,
    recipient_number      VARCHAR(20) NOT NULL,
    message_content       TEXT NOT NULL,
    notification_type     ENUM('order_ready', 'payment_received',
                               'verification_code', 'marketing', 'other') NOT NULL,
    order_id              INT NULL,
    customer_id           INT NULL,
    user_id               INT NULL,                              

    -- Semaphore integration
    semaphore_message_id  VARCHAR(100) NULL UNIQUE,
    semaphore_status      ENUM('queued', 'sent', 'delivered', 'failed')
                          NOT NULL DEFAULT 'queued',
    semaphore_error       VARCHAR(255) NULL,

    sent_at               DATETIME NULL,
    delivered_at          DATETIME NULL,
    created_at            TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (order_id)    REFERENCES orders(order_id)       ON DELETE SET NULL,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id) ON DELETE SET NULL,
    FOREIGN KEY (user_id)     REFERENCES users(user_id)         ON DELETE SET NULL,
    INDEX idx_sms_created (created_at),
    INDEX idx_sms_status (semaphore_status)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- VERIFICATION CODES
-- Short-lived OTPs for email/phone verification, password reset, and login 2FA.
-- Only the hash of the code is stored, never the plaintext.
-- ----------------------------------------------------------------------------
CREATE TABLE verification_codes (
    code_id        INT AUTO_INCREMENT PRIMARY KEY,
    user_id        INT NULL,
    customer_id    INT NULL,
    contact_type   ENUM('email', 'phone') NOT NULL,
    contact_value  VARCHAR(150) NOT NULL,
    code_hash      VARCHAR(255) NOT NULL,
    purpose        ENUM('email_verification', 'phone_verification',
                        'password_reset', 'login_otp') NOT NULL,
    attempts       INT NOT NULL DEFAULT 0,
    max_attempts   INT NOT NULL DEFAULT 5,
    expires_at     DATETIME NOT NULL,
    used_at        DATETIME NULL,
    created_at     TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id)     REFERENCES users(user_id)         ON DELETE CASCADE,
    FOREIGN KEY (customer_id) REFERENCES customers(customer_id) ON DELETE CASCADE,
    INDEX idx_vc_contact (contact_value, purpose),
    INDEX idx_vc_expires (expires_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ----------------------------------------------------------------------------
-- AUDIT LOG
-- System-wide audit trail for sensitive operations: order voids, payment
-- refunds, ID verifications, and role changes.
-- ----------------------------------------------------------------------------
CREATE TABLE audit_log (
    log_id       BIGINT AUTO_INCREMENT PRIMARY KEY,
    user_id      INT NULL,
    action       VARCHAR(50) NOT NULL,                           
    entity_type  VARCHAR(50) NOT NULL,                           
    entity_id    INT NULL,
    old_values   JSON NULL,
    new_values   JSON NULL,
    ip_address   VARCHAR(45) NULL,
    user_agent   VARCHAR(255) NULL,
    created_at   TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (user_id) REFERENCES users(user_id) ON DELETE SET NULL,
    INDEX idx_audit_created (created_at),
    INDEX idx_audit_entity (entity_type, entity_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- ============================================================================
-- MINIMAL BOOTSTRAP SEED
-- Enough data to log in and start encoding orders.
-- Additional demo data (customers, orders, payments) belongs in seed.sql.
-- ============================================================================

INSERT INTO services (service_name, service_type, price, unit_label, description, is_active) VALUES
('Wash', 'per_kg', 40.00, 'kg', 'Regular wash service per kilogram', TRUE),
('Wash and Dry', 'per_kg', 60.00, 'kg', 'Wash with machine drying per kilogram', TRUE),
('Dry Clean', 'per_piece', 80.00, 'piece', 'Dry cleaning service per piece', TRUE);

-- Default Owner account.
INSERT INTO users (first_name, last_name, email, username, password, role, auth_provider, email_verified, is_active)
VALUES ('Ana', 'Dela Cruz', 'owner@washwise.ph', 'owner',
        'REPLACE_WITH_REAL_HASH', 'Owner', 'local', TRUE, TRUE);