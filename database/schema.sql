-- ==============================================================================
-- MODULE: schema.sql (Database Initialization Script)
-- DESCRIPTION: Defines the relational database architecture for WashWise.
-- Implements strict data integrity, foreign key constraints, and schema
-- updates required for Biometric e-KYC and OAuth 2.0 capabilities.
-- ==============================================================================

-- 1. DATABASE INITIALIZATION
CREATE DATABASE IF NOT EXISTS washwise_db;
USE washwise_db;

-- ==========================================
-- INDEPENDENT ENTITIES (Master Data)
-- ==========================================

-- Table: Users (System Administrators & Staff)
-- Updated to support OAuth email dependencies and Biometric Face Encodings.
CREATE TABLE IF NOT EXISTS Users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    middle_name VARCHAR(50),
    last_name VARCHAR(50) NOT NULL,
    email VARCHAR(100) NOT NULL UNIQUE,
    username VARCHAR(50) NOT NULL UNIQUE,
    password VARCHAR(255) NOT NULL,
    role ENUM('Owner', 'Staff') NOT NULL,
    face_encoding LONGTEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Table: Customers (Client Directory)
CREATE TABLE IF NOT EXISTS Customers (
    customer_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    middle_name VARCHAR(50),
    contact_number VARCHAR(15) NOT NULL,
    address TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

-- Table: Services (Laundry Offerings & Pricing)
CREATE TABLE IF NOT EXISTS Services (
    service_id INT AUTO_INCREMENT PRIMARY KEY,
    service_name VARCHAR(50) NOT NULL,
    price_per_kg DECIMAL(10,2) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE
);

-- ==========================================
-- DEPENDENT ENTITIES (Transactional Data)
-- ==========================================

-- Table: Orders (Laundry Service Transactions)
CREATE TABLE IF NOT EXISTS Orders (
    order_id INT AUTO_INCREMENT PRIMARY KEY,
    customer_id INT NOT NULL,
    user_id INT NOT NULL,
    service_id INT NOT NULL,
    weight_kg DECIMAL(5,2) NOT NULL,
    total_amount DECIMAL(10,2) NOT NULL,
    status ENUM('pending', 'processing', 'ready', 'completed') DEFAULT 'pending',
    sms_status ENUM('pending', 'sent', 'failed') DEFAULT 'pending',
    notes TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
    completed_at DATETIME,
    
    -- Relational Integrity Constraints
    FOREIGN KEY (customer_id) REFERENCES Customers(customer_id) ON UPDATE CASCADE,
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON UPDATE CASCADE,
    FOREIGN KEY (service_id) REFERENCES Services(service_id) ON UPDATE CASCADE
);

-- Table: Payments (Financial Ledger)
CREATE TABLE IF NOT EXISTS Payments (
    payment_id INT AUTO_INCREMENT PRIMARY KEY,
    order_id INT NOT NULL,
    payment_method ENUM('cash', 'online') NOT NULL,
    payment_status ENUM('unpaid', 'paid') DEFAULT 'unpaid',
    transaction_reference VARCHAR(100),
    paid_at DATETIME,
    
    -- Relational Integrity Constraints
    FOREIGN KEY (order_id) REFERENCES Orders(order_id) ON UPDATE CASCADE ON DELETE CASCADE
);