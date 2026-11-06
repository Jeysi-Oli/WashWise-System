-- ==============================================================================
-- MODULE: schema.sql (Database Initialization Script)
-- DESCRIPTION: Defines the complete relational database architecture for
-- WashWise. Enforces strict foreign key integrity, ACID compliance, UTF-8
-- multi-byte character support, and biometric facial encoding storage.
-- ==============================================================================

-- 1. DATABASE CREATION & CONTEXT
DROP DATABASE IF EXISTS `washwise_db`;

CREATE DATABASE `washwise_db` 
CHARACTER SET utf8mb4 
COLLATE utf8mb4_unicode_ci;

USE `washwise_db`;

-- ==============================================================================
-- 2. TABLE: Users (Staff, Cashiers, and Shop Owners)
--    Supports Role-Based Access Control (RBAC) and Biometric Face Encodings.
-- ==============================================================================
CREATE TABLE `Users` (
    `user_id` INT AUTO_INCREMENT PRIMARY KEY,
    `username` VARCHAR(50) NOT NULL UNIQUE,
    `email` VARCHAR(100) NOT NULL UNIQUE,
    `password` VARCHAR(255) NOT NULL,
    `role` ENUM('Owner', 'Staff') NOT NULL DEFAULT 'Staff',
    `face_encoding` LONGTEXT NULL,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ==============================================================================
-- 3. TABLE: Customers (Client Directory)
--    Streamlined to First Name and Last Name only for rapid POS check-in.
-- ==============================================================================
CREATE TABLE `Customers` (
    `customer_id` INT AUTO_INCREMENT PRIMARY KEY,
    `first_name` VARCHAR(50) NOT NULL,
    `last_name` VARCHAR(50) NOT NULL,
    `contact_number` VARCHAR(20) NOT NULL,
    `email` VARCHAR(100) NULL,
    `address` TEXT NULL,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ==============================================================================
-- 4. TABLE: Services (Laundry Offerings & Rates per Kilogram)
-- ==============================================================================
CREATE TABLE `Services` (
    `service_id` INT AUTO_INCREMENT PRIMARY KEY,
    `service_name` VARCHAR(100) NOT NULL,
    `price_per_kg` DECIMAL(10, 2) NOT NULL,
    `description` TEXT NULL,
    `is_active` BOOLEAN DEFAULT TRUE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ==============================================================================
-- 5. TABLE: Orders (Laundry Job Orders / POS Transactions)
-- ==============================================================================
CREATE TABLE `Orders` (
    `order_id` INT AUTO_INCREMENT PRIMARY KEY,
    `customer_id` INT NOT NULL,
    `user_id` INT NOT NULL,
    `service_id` INT NOT NULL,
    `weight_kg` DECIMAL(8, 2) NOT NULL,
    `total_amount` DECIMAL(10, 2) NOT NULL,
    `order_status` ENUM('Pending', 'In Process', 'Ready for Pickup', 'Completed', 'Cancelled') NOT NULL DEFAULT 'Pending',
    `sms_status` ENUM('Pending', 'Sent', 'Failed') NOT NULL DEFAULT 'Pending',
    `notes` TEXT NULL,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    `completed_at` DATETIME NULL,
    
    -- Relational Integrity Constraints
    CONSTRAINT `fk_orders_customer` 
        FOREIGN KEY (`customer_id`) REFERENCES `Customers` (`customer_id`) 
        ON UPDATE CASCADE ON DELETE RESTRICT,
        
    CONSTRAINT `fk_orders_user` 
        FOREIGN KEY (`user_id`) REFERENCES `Users` (`user_id`) 
        ON UPDATE CASCADE ON DELETE RESTRICT,
        
    CONSTRAINT `fk_orders_service` 
        FOREIGN KEY (`service_id`) REFERENCES `Services` (`service_id`) 
        ON UPDATE CASCADE ON DELETE RESTRICT
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ==============================================================================
-- 6. TABLE: Payments (Financial Ledger - Cash and Digital Payments)
-- ==============================================================================
CREATE TABLE `Payments` (
    `payment_id` INT AUTO_INCREMENT PRIMARY KEY,
    `order_id` INT NOT NULL,
    `amount_paid` DECIMAL(10, 2) NOT NULL,
    `payment_method` ENUM('Cash', 'GCash', 'Maya', 'Card') NOT NULL DEFAULT 'Cash',
    `payment_status` ENUM('Paid', 'Pending', 'Refunded') NOT NULL DEFAULT 'Paid',
    `transaction_reference` VARCHAR(100) NULL,
    `payment_date` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    
    -- Relational Integrity Constraints (Cascade deletion upon Order removal)
    CONSTRAINT `fk_payments_order` 
        FOREIGN KEY (`order_id`) REFERENCES `Orders` (`order_id`) 
        ON UPDATE CASCADE ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

-- ==============================================================================
-- 7. INITIAL SEED DATA
-- ==============================================================================

-- Default Laundry Services
INSERT INTO `Services` (`service_id`, `service_name`, `price_per_kg`, `description`, `is_active`) VALUES
(1, 'Wash, Dry & Fold', 35.00, 'Regular daily clothes, machine wash, high-heat dryer, and neat fold.', TRUE),
(2, 'Wash & Dry Only', 25.00, 'Fast cycle wash and spin-dry without folding.', TRUE),
(3, 'Dry Clean Premium', 75.00, 'Special care for Barongs, Suits, Evening Gowns, and delicate fabrics.', TRUE),
(4, 'Comforter & Blankets', 50.00, 'Heavy beddings, duvet covers, thick comforters, and curtains.', TRUE);

-- Initial Administrator Account
-- Username: admin
-- Email: admin@washwise.com
-- Password: password123 (Hashed using Werkzeug standard scrypt)
INSERT INTO `Users` (`user_id`, `username`, `email`, `password`, `role`, `face_encoding`) VALUES
(1, 'admin', 'admin@washwise.com', 'scrypt:32768:8:1$7U60pLhYkFf6v1T9$f9faae7817eb0fc730c4f826bc5fe561e1fa4e0192837bc281ee08316dfa996f9bf19929d2b27ae455ad4ecf1469beab3c59bf15664177dca718b53298a0d4c1', 'Owner', NULL);