CREATE DATABASE IF NOT EXISTS dental_clinic_db
  CHARACTER SET utf8mb4
  COLLATE utf8mb4_unicode_ci;

USE dental_clinic_db;

CREATE TABLE IF NOT EXISTS Dentists (
    dentist_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    cognito_sub VARCHAR(255) NULL,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(255) NOT NULL,
    specialty VARCHAR(150) NOT NULL DEFAULT 'General & Preventive Dentistry',
    chair_number VARCHAR(50) NOT NULL DEFAULT 'Chair 1',
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (dentist_id),
    UNIQUE KEY uq_dentists_email (email),
    UNIQUE KEY uq_dentists_cognito_sub (cognito_sub)
);

CREATE TABLE IF NOT EXISTS Patients (
    patient_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    cognito_sub VARCHAR(255) NULL,
    full_name VARCHAR(150) NOT NULL,
    email VARCHAR(255) NULL,
    phone VARCHAR(50) NOT NULL DEFAULT 'Not Provided',
    date_of_birth DATE NULL,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (patient_id),
    UNIQUE KEY uq_patients_cognito_sub (cognito_sub),
    KEY idx_patients_email (email)
);

CREATE TABLE IF NOT EXISTS Appointments (
    appointment_id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    patient_id BIGINT UNSIGNED NOT NULL,
    dentist_id BIGINT UNSIGNED NOT NULL,
    appointment_date DATE NOT NULL,
    start_time TIME NOT NULL,
    end_time TIME NOT NULL,
    treatment_type VARCHAR(150) NOT NULL,
    notes TEXT NULL,
    document_s3_key VARCHAR(1024) NULL,
    status VARCHAR(20) NOT NULL DEFAULT 'BOOKED',
    day_before_sent BOOLEAN NOT NULL DEFAULT FALSE,
    morning_sent BOOLEAN NOT NULL DEFAULT FALSE,
    reminder_sent BOOLEAN NOT NULL DEFAULT FALSE,
    created_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP NOT NULL DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    PRIMARY KEY (appointment_id),
    UNIQUE KEY uq_dentist_slot (dentist_id, appointment_date, start_time),
    KEY idx_appointments_patient (patient_id),
    KEY idx_appointments_schedule (dentist_id, appointment_date, status),
    CONSTRAINT fk_appointments_patient
        FOREIGN KEY (patient_id) REFERENCES Patients(patient_id)
        ON DELETE RESTRICT,
    CONSTRAINT fk_appointments_dentist
        FOREIGN KEY (dentist_id) REFERENCES Dentists(dentist_id)
        ON DELETE RESTRICT,
    CONSTRAINT chk_appointment_status
        CHECK (status IN ('BOOKED', 'CONFIRMED', 'COMPLETED', 'NO_SHOW', 'CANCELLED')),
    CONSTRAINT chk_appointment_time
        CHECK (end_time > start_time)
);
