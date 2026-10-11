-- CREATE THE DATABASE FIRST
CREATE DATABASE IF NOT EXISTS washwise_db;

-- USE THE DATABASE
USE washwise_db;

-- CREATE INDEPENDENT TABLES
CREATE TABLE Users (
    user_id INT AUTO_INCREMENT PRIMARY KEY,
    username VARCHAR(50) NOT NULL UNIQUE,
    password_hash VARCHAR(255) NOT NULL,
    role ENUM('owner', 'staff') NOT NULL,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE Customers (
    customer_id INT AUTO_INCREMENT PRIMARY KEY,
    first_name VARCHAR(50) NOT NULL,
    last_name VARCHAR(50) NOT NULL,
    middle_name VARCHAR(50) NOT NULL,
    contact_number VARCHAR(15) NOT NULL,
    address TEXT,
    created_at DATETIME DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE Services (
    service_id INT AUTO_INCREMENT PRIMARY KEY,
    service_name VARCHAR(50) NOT NULL,
    price_per_kg DECIMAL(10,2) NOT NULL,
    is_active BOOLEAN DEFAULT TRUE
);

-- CREATE DEPENDENT TABLES
CREATE TABLE Orders (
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
    
    -- FOREIGN KEYS
    FOREIGN KEY (customer_id) REFERENCES Customers(customer_id) ON UPDATE CASCADE,
    FOREIGN KEY (user_id) REFERENCES Users(user_id) ON UPDATE CASCADE,
    FOREIGN KEY (service_id) REFERENCES Services(service_id) ON UPDATE CASCADE
);

CREATE TABLE Payments (
    payment_id INT AUTO_INCREMENT PRIMARY KEY,
    order_id INT NOT NULL,
    payment_method ENUM('cash', 'online') NOT NULL,
    payment_status ENUM('unpaid', 'paid') DEFAULT 'unpaid',
    transaction_reference VARCHAR(100),
    paid_at DATETIME,
    
    -- FOREIGN KEYS
    FOREIGN KEY (order_id) REFERENCES Orders(order_id) ON UPDATE CASCADE ON DELETE CASCADE
);