BEGIN;

CREATE TABLE alembic_version (
    version_num VARCHAR(32) NOT NULL, 
    CONSTRAINT alembic_version_pkc PRIMARY KEY (version_num)
);

-- Running upgrade  -> c35b611f2352

CREATE TABLE departments (
    code VARCHAR(30) NOT NULL, 
    name VARCHAR(120) NOT NULL, 
    description TEXT, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_departments PRIMARY KEY (id), 
    CONSTRAINT uq_departments_code UNIQUE (code), 
    CONSTRAINT uq_departments_name UNIQUE (name)
);

CREATE TABLE kiosks (
    kiosk_code VARCHAR(30) NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    location VARCHAR(150) NOT NULL, 
    status VARCHAR(30) DEFAULT 'active' NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_kiosks PRIMARY KEY (id), 
    CONSTRAINT ck_kiosks_kiosk_status CHECK (status IN ('active', 'offline', 'maintenance')), 
    CONSTRAINT uq_kiosks_kiosk_code UNIQUE (kiosk_code)
);

CREATE TABLE patients (
    patient_code VARCHAR(30) NOT NULL, 
    full_name VARCHAR(150) NOT NULL, 
    date_of_birth DATE NOT NULL, 
    preferred_language VARCHAR(10) DEFAULT 'en' NOT NULL, 
    is_synthetic BOOLEAN DEFAULT true NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_patients PRIMARY KEY (id), 
    CONSTRAINT ck_patients_patient_language CHECK (preferred_language IN ('en', 'ta')), 
    CONSTRAINT ck_patients_synthetic_patient_only CHECK (is_synthetic = true), 
    CONSTRAINT uq_patients_patient_code UNIQUE (patient_code)
);

CREATE TABLE roles (
    code VARCHAR(40) NOT NULL, 
    name VARCHAR(100) NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_roles PRIMARY KEY (id), 
    CONSTRAINT ck_roles_role_code CHECK (code IN ('admin', 'doctor', 'clinical_assistant', 'receptionist')), 
    CONSTRAINT uq_roles_code UNIQUE (code)
);

CREATE TABLE patient_visits (
    visit_code VARCHAR(30) NOT NULL, 
    patient_id INTEGER NOT NULL, 
    requested_department_id INTEGER, 
    complaint TEXT, 
    symptom_duration VARCHAR(100), 
    status VARCHAR(30) DEFAULT 'intake' NOT NULL, 
    medical_history_status VARCHAR(30) DEFAULT 'not_reported' NOT NULL, 
    medication_status VARCHAR(30) DEFAULT 'not_reported' NOT NULL, 
    allergy_status VARCHAR(30) DEFAULT 'not_reported' NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_patient_visits PRIMARY KEY (id), 
    CONSTRAINT ck_patient_visits_allergy_status CHECK (allergy_status IN ('not_reported', 'unknown', 'none_reported', 'present', 'requires_clarification')), 
    CONSTRAINT ck_patient_visits_history_status CHECK (medical_history_status IN ('not_reported', 'unknown', 'none_reported', 'present', 'requires_clarification')), 
    CONSTRAINT ck_patient_visits_medication_status CHECK (medication_status IN ('not_reported', 'unknown', 'none_reported', 'present', 'requires_clarification')), 
    CONSTRAINT ck_patient_visits_visit_status CHECK (status IN ('intake', 'awaiting_review', 'awaiting_approval', 'booked', 'urgent_handoff', 'completed', 'cancelled')), 
    CONSTRAINT fk_patient_visits_patient_id_patients FOREIGN KEY(patient_id) REFERENCES patients (id), 
    CONSTRAINT fk_patient_visits_requested_department_id_departments FOREIGN KEY(requested_department_id) REFERENCES departments (id), 
    CONSTRAINT uq_patient_visits_visit_code UNIQUE (visit_code)
);

CREATE INDEX ix_patient_visits_patient_created ON patient_visits (patient_id, created_at);

CREATE INDEX ix_patient_visits_patient_id ON patient_visits (patient_id);

CREATE INDEX ix_patient_visits_status ON patient_visits (status);

CREATE TABLE users (
    role_id INTEGER NOT NULL, 
    username VARCHAR(100) NOT NULL, 
    full_name VARCHAR(150) NOT NULL, 
    password_hash VARCHAR(255), 
    is_active BOOLEAN DEFAULT false NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_users PRIMARY KEY (id), 
    CONSTRAINT ck_users_active_user_requires_password CHECK (NOT is_active OR password_hash IS NOT NULL), 
    CONSTRAINT fk_users_role_id_roles FOREIGN KEY(role_id) REFERENCES roles (id), 
    CONSTRAINT uq_users_username UNIQUE (username)
);

CREATE INDEX ix_users_role_id ON users (role_id);

CREATE TABLE audit_logs (
    event_key VARCHAR(100) NOT NULL, 
    actor_user_id INTEGER, 
    event_type VARCHAR(100) NOT NULL, 
    entity_type VARCHAR(100) NOT NULL, 
    entity_id VARCHAR(100), 
    event_data JSONB, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_audit_logs PRIMARY KEY (id), 
    CONSTRAINT fk_audit_logs_actor_user_id_users FOREIGN KEY(actor_user_id) REFERENCES users (id), 
    CONSTRAINT uq_audit_logs_event_key UNIQUE (event_key)
);

CREATE INDEX ix_audit_logs_actor_user_id ON audit_logs (actor_user_id);

CREATE INDEX ix_audit_logs_event_type ON audit_logs (event_type);

CREATE TABLE clinical_reviews (
    visit_id INTEGER NOT NULL, 
    reviewer_user_id INTEGER NOT NULL, 
    priority VARCHAR(30) NOT NULL, 
    disposition VARCHAR(30) NOT NULL, 
    review_notes TEXT NOT NULL, 
    reviewed_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_clinical_reviews PRIMARY KEY (id), 
    CONSTRAINT ck_clinical_reviews_priority_disposition_consistency CHECK ((disposition = 'appointment' AND priority IN ('routine', 'expedited')) OR (disposition = 'urgent_handoff' AND priority = 'urgent') OR (disposition = 'manual_review' AND priority = 'unassigned')), 
    CONSTRAINT ck_clinical_reviews_clinical_disposition CHECK (disposition IN ('appointment', 'urgent_handoff', 'manual_review')), 
    CONSTRAINT ck_clinical_reviews_clinical_priority CHECK (priority IN ('routine', 'expedited', 'urgent', 'unassigned')), 
    CONSTRAINT fk_clinical_reviews_reviewer_user_id_users FOREIGN KEY(reviewer_user_id) REFERENCES users (id), 
    CONSTRAINT fk_clinical_reviews_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_review_visit_disposition UNIQUE (id, visit_id, disposition)
);

CREATE INDEX ix_clinical_reviews_visit_id ON clinical_reviews (visit_id);

CREATE TABLE doctors (
    department_id INTEGER NOT NULL, 
    user_id INTEGER NOT NULL, 
    doctor_code VARCHAR(30) NOT NULL, 
    full_name VARCHAR(150) NOT NULL, 
    specialization VARCHAR(120) NOT NULL, 
    room_number VARCHAR(20) NOT NULL, 
    is_available BOOLEAN DEFAULT true NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_doctors PRIMARY KEY (id), 
    CONSTRAINT fk_doctors_department_id_departments FOREIGN KEY(department_id) REFERENCES departments (id), 
    CONSTRAINT fk_doctors_user_id_users FOREIGN KEY(user_id) REFERENCES users (id), 
    CONSTRAINT uq_doctors_doctor_code UNIQUE (doctor_code), 
    CONSTRAINT uq_doctors_id_user UNIQUE (id, user_id), 
    CONSTRAINT uq_doctors_user_id UNIQUE (user_id)
);

CREATE INDEX ix_doctors_department_id ON doctors (department_id);

CREATE TABLE intake_sessions (
    visit_id INTEGER NOT NULL, 
    kiosk_id INTEGER NOT NULL, 
    session_code VARCHAR(50) NOT NULL, 
    language VARCHAR(10) DEFAULT 'en' NOT NULL, 
    status VARCHAR(30) DEFAULT 'in_progress' NOT NULL, 
    draft_data JSONB, 
    confirmed_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_intake_sessions PRIMARY KEY (id), 
    CONSTRAINT ck_intake_sessions_intake_confirmation CHECK ((status = 'confirmed' AND confirmed_at IS NOT NULL) OR (status <> 'confirmed' AND confirmed_at IS NULL)), 
    CONSTRAINT ck_intake_sessions_intake_language CHECK (language IN ('en', 'ta')), 
    CONSTRAINT ck_intake_sessions_intake_status CHECK (status IN ('in_progress', 'confirmed', 'abandoned')), 
    CONSTRAINT fk_intake_sessions_kiosk_id_kiosks FOREIGN KEY(kiosk_id) REFERENCES kiosks (id), 
    CONSTRAINT fk_intake_sessions_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_intake_sessions_session_code UNIQUE (session_code)
);

CREATE INDEX ix_intake_sessions_kiosk_id ON intake_sessions (kiosk_id);

CREATE INDEX ix_intake_sessions_visit_id ON intake_sessions (visit_id);

CREATE UNIQUE INDEX uq_intake_active_kiosk ON intake_sessions (kiosk_id) WHERE status = 'in_progress';

CREATE UNIQUE INDEX uq_intake_active_visit ON intake_sessions (visit_id) WHERE status = 'in_progress';

CREATE TABLE medical_history (
    visit_id INTEGER NOT NULL, 
    condition_name VARCHAR(200) NOT NULL, 
    notes TEXT, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_medical_history PRIMARY KEY (id), 
    CONSTRAINT fk_medical_history_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_history_visit_condition UNIQUE (visit_id, condition_name)
);

CREATE INDEX ix_medical_history_visit_id ON medical_history (visit_id);

CREATE TABLE notifications (
    visit_id INTEGER NOT NULL, 
    recipient_user_id INTEGER NOT NULL, 
    notification_type VARCHAR(40) NOT NULL, 
    message VARCHAR(500) NOT NULL, 
    acknowledged_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_notifications PRIMARY KEY (id), 
    CONSTRAINT ck_notifications_notification_type CHECK (notification_type IN ('urgent_handoff', 'approval_request', 'appointment_confirmed', 'manual_review')), 
    CONSTRAINT fk_notifications_recipient_user_id_users FOREIGN KEY(recipient_user_id) REFERENCES users (id), 
    CONSTRAINT fk_notifications_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id)
);

CREATE INDEX ix_notifications_recipient_user_id ON notifications (recipient_user_id);

CREATE INDEX ix_notifications_visit_id ON notifications (visit_id);

CREATE TABLE patient_allergies (
    visit_id INTEGER NOT NULL, 
    allergen VARCHAR(200) NOT NULL, 
    reported_reaction TEXT, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_patient_allergies PRIMARY KEY (id), 
    CONSTRAINT fk_patient_allergies_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_allergies_visit_allergen UNIQUE (visit_id, allergen)
);

CREATE INDEX ix_patient_allergies_visit_id ON patient_allergies (visit_id);

CREATE TABLE patient_medications (
    visit_id INTEGER NOT NULL, 
    medication_name VARCHAR(200) NOT NULL, 
    reported_dosage VARCHAR(100), 
    reported_frequency VARCHAR(100), 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_patient_medications PRIMARY KEY (id), 
    CONSTRAINT fk_patient_medications_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_medications_visit_name UNIQUE (visit_id, medication_name)
);

CREATE INDEX ix_patient_medications_visit_id ON patient_medications (visit_id);

CREATE TABLE doctor_schedules (
    doctor_id INTEGER NOT NULL, 
    starts_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    ends_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_doctor_schedules PRIMARY KEY (id), 
    CONSTRAINT ck_doctor_schedules_valid_schedule_interval CHECK (ends_at > starts_at), 
    CONSTRAINT fk_doctor_schedules_doctor_id_doctors FOREIGN KEY(doctor_id) REFERENCES doctors (id), 
    CONSTRAINT uq_schedule_doctor_start UNIQUE (doctor_id, starts_at), 
    CONSTRAINT uq_schedule_id_doctor UNIQUE (id, doctor_id)
);

CREATE INDEX ix_doctor_schedules_doctor_id ON doctor_schedules (doctor_id);

CREATE TABLE appointment_slots (
    schedule_id INTEGER NOT NULL, 
    doctor_id INTEGER NOT NULL, 
    starts_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    ends_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    is_blocked BOOLEAN DEFAULT false NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_appointment_slots PRIMARY KEY (id), 
    CONSTRAINT ck_appointment_slots_slot_duration CHECK (ends_at = starts_at + interval '15 minutes'), 
    CONSTRAINT ck_appointment_slots_slot_time_alignment CHECK (mod(EXTRACT(EPOCH FROM starts_at), 900) = 0), 
    CONSTRAINT fk_appointment_slots_doctor_id_doctors FOREIGN KEY(doctor_id) REFERENCES doctors (id), 
    CONSTRAINT fk_slot_schedule_doctor FOREIGN KEY(schedule_id, doctor_id) REFERENCES doctor_schedules (id, doctor_id), 
    CONSTRAINT uq_slot_doctor_start UNIQUE (doctor_id, starts_at), 
    CONSTRAINT uq_slot_id_doctor UNIQUE (id, doctor_id)
);

CREATE INDEX ix_appointment_slots_schedule_id ON appointment_slots (schedule_id);

CREATE INDEX ix_slots_doctor_time ON appointment_slots (doctor_id, starts_at);

CREATE TABLE approval_requests (
    visit_id INTEGER NOT NULL, 
    review_id INTEGER NOT NULL, 
    review_disposition VARCHAR(30) DEFAULT 'appointment' NOT NULL, 
    slot_id INTEGER NOT NULL, 
    doctor_id INTEGER NOT NULL, 
    requested_by_id INTEGER NOT NULL, 
    decision VARCHAR(30) DEFAULT 'pending' NOT NULL, 
    decided_by_id INTEGER, 
    decided_at TIMESTAMP WITH TIME ZONE, 
    decision_notes TEXT, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_approval_requests PRIMARY KEY (id), 
    CONSTRAINT ck_approval_requests_approval_decision_metadata CHECK ((decision = 'pending' AND decided_by_id IS NULL AND decided_at IS NULL) OR (decision IN ('approved', 'rejected') AND decided_by_id IS NOT NULL AND decided_at IS NOT NULL)), 
    CONSTRAINT ck_approval_requests_approval_decision CHECK (decision IN ('pending', 'approved', 'rejected')), 
    CONSTRAINT ck_approval_requests_approval_requires_appointment_review CHECK (review_disposition = 'appointment'), 
    CONSTRAINT fk_approval_requests_decided_by_id_users FOREIGN KEY(decided_by_id) REFERENCES users (id), 
    CONSTRAINT fk_approval_deciding_doctor FOREIGN KEY(doctor_id, decided_by_id) REFERENCES doctors (id, user_id), 
    CONSTRAINT fk_approval_requests_doctor_id_doctors FOREIGN KEY(doctor_id) REFERENCES doctors (id), 
    CONSTRAINT fk_approval_requests_requested_by_id_users FOREIGN KEY(requested_by_id) REFERENCES users (id), 
    CONSTRAINT fk_approval_review_visit_disposition FOREIGN KEY(review_id, visit_id, review_disposition) REFERENCES clinical_reviews (id, visit_id, disposition), 
    CONSTRAINT fk_approval_slot_doctor FOREIGN KEY(slot_id, doctor_id) REFERENCES appointment_slots (id, doctor_id), 
    CONSTRAINT fk_approval_requests_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_approval_visit_slot_decision UNIQUE (id, visit_id, slot_id, decision)
);

CREATE INDEX ix_approval_requests_decision ON approval_requests (decision);

CREATE INDEX ix_approval_requests_doctor_id ON approval_requests (doctor_id);

CREATE INDEX ix_approval_requests_visit_id ON approval_requests (visit_id);

CREATE TABLE appointments (
    appointment_code VARCHAR(40) NOT NULL, 
    visit_id INTEGER NOT NULL, 
    slot_id INTEGER NOT NULL, 
    approval_id INTEGER NOT NULL, 
    approval_decision VARCHAR(30) DEFAULT 'approved' NOT NULL, 
    status VARCHAR(30) DEFAULT 'booked' NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_appointments PRIMARY KEY (id), 
    CONSTRAINT ck_appointments_appointment_requires_approval CHECK (approval_decision = 'approved'), 
    CONSTRAINT ck_appointments_appointment_status CHECK (status IN ('booked', 'checked_in', 'completed', 'cancelled', 'no_show')), 
    CONSTRAINT fk_appointment_approved_request FOREIGN KEY(approval_id, visit_id, slot_id, approval_decision) REFERENCES approval_requests (id, visit_id, slot_id, decision), 
    CONSTRAINT fk_appointments_slot_id_appointment_slots FOREIGN KEY(slot_id) REFERENCES appointment_slots (id), 
    CONSTRAINT fk_appointments_visit_id_patient_visits FOREIGN KEY(visit_id) REFERENCES patient_visits (id), 
    CONSTRAINT uq_appointments_appointment_code UNIQUE (appointment_code), 
    CONSTRAINT uq_appointments_approval_id UNIQUE (approval_id)
);

CREATE INDEX ix_appointments_slot_id ON appointments (slot_id);

CREATE INDEX ix_appointments_visit_id ON appointments (visit_id);

CREATE UNIQUE INDEX uq_appointments_active_visit ON appointments (visit_id) WHERE status IN ('booked', 'checked_in');

CREATE UNIQUE INDEX uq_appointments_occupied_slot ON appointments (slot_id) WHERE status <> 'cancelled';

CREATE TABLE priority_queue (
    appointment_id INTEGER NOT NULL, 
    queue_token VARCHAR(40) NOT NULL, 
    status VARCHAR(30) DEFAULT 'waiting' NOT NULL, 
    checked_in_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_priority_queue PRIMARY KEY (id), 
    CONSTRAINT ck_priority_queue_queue_status CHECK (status IN ('waiting', 'called', 'in_consultation', 'completed', 'cancelled')), 
    CONSTRAINT fk_priority_queue_appointment_id_appointments FOREIGN KEY(appointment_id) REFERENCES appointments (id), 
    CONSTRAINT uq_priority_queue_appointment_id UNIQUE (appointment_id), 
    CONSTRAINT uq_priority_queue_queue_token UNIQUE (queue_token)
);

CREATE INDEX ix_priority_queue_status ON priority_queue (status);

INSERT INTO alembic_version (version_num) VALUES ('c35b611f2352') RETURNING alembic_version.version_num;

COMMIT;

