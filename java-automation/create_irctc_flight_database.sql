CREATE DATABASE IF NOT EXISTS irctc_flight CHARACTER SET utf8mb4;
USE irctc_flight;
CREATE TABLE IF NOT EXISTS flight_search_data (
    dataset_key VARCHAR(100) PRIMARY KEY,
    trip_type VARCHAR(30) NOT NULL,
    source_city VARCHAR(100) NOT NULL,
    source_code VARCHAR(10) NOT NULL,
    destination_city VARCHAR(100) NOT NULL,
    destination_code VARCHAR(10) NOT NULL,
    departure_offset INT NOT NULL,
    return_offset INT NOT NULL,
    adults INT NOT NULL,
    children INT NOT NULL,
    infants INT NOT NULL,
    travel_class VARCHAR(50) NOT NULL,
    fallback_classes VARCHAR(200),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP
);
