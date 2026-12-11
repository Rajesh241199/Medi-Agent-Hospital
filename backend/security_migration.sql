BEGIN;

-- Running upgrade c35b611f2352 -> 1b67030c5580

CREATE TABLE kiosk_credentials (
    kiosk_id INTEGER NOT NULL, 
    password_hash VARCHAR(255) NOT NULL, 
    is_active BOOLEAN DEFAULT true NOT NULL, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_kiosk_credentials PRIMARY KEY (id), 
    CONSTRAINT fk_kiosk_credentials_kiosk_id_kiosks FOREIGN KEY(kiosk_id) REFERENCES kiosks (id), 
    CONSTRAINT uq_kiosk_credentials_kiosk_id UNIQUE (kiosk_id)
);

CREATE TABLE auth_sessions (
    user_id INTEGER, 
    kiosk_id INTEGER, 
    access_nonce VARCHAR(64) NOT NULL, 
    refresh_hash VARCHAR(64), 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_auth_sessions PRIMARY KEY (id), 
    CONSTRAINT ck_auth_sessions_auth_session_principal CHECK ((user_id IS NOT NULL AND kiosk_id IS NULL AND refresh_hash IS NOT NULL) OR (user_id IS NULL AND kiosk_id IS NOT NULL AND refresh_hash IS NULL)), 
    CONSTRAINT fk_auth_sessions_kiosk_id_kiosks FOREIGN KEY(kiosk_id) REFERENCES kiosks (id), 
    CONSTRAINT fk_auth_sessions_user_id_users FOREIGN KEY(user_id) REFERENCES users (id), 
    CONSTRAINT uq_auth_sessions_access_nonce UNIQUE (access_nonce), 
    CONSTRAINT uq_auth_sessions_refresh_hash UNIQUE (refresh_hash)
);

CREATE INDEX ix_auth_sessions_kiosk_id ON auth_sessions (kiosk_id);

CREATE INDEX ix_auth_sessions_user_id ON auth_sessions (user_id);

CREATE TABLE intake_access (
    intake_session_id INTEGER NOT NULL, 
    auth_session_id INTEGER NOT NULL, 
    token_hash VARCHAR(64) NOT NULL, 
    expires_at TIMESTAMP WITH TIME ZONE NOT NULL, 
    revoked_at TIMESTAMP WITH TIME ZONE, 
    id SERIAL NOT NULL, 
    created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL, 
    CONSTRAINT pk_intake_access PRIMARY KEY (id), 
    CONSTRAINT fk_intake_access_auth_session_id_auth_sessions FOREIGN KEY(auth_session_id) REFERENCES auth_sessions (id), 
    CONSTRAINT fk_intake_access_intake_session_id_intake_sessions FOREIGN KEY(intake_session_id) REFERENCES intake_sessions (id), 
    CONSTRAINT uq_intake_access_intake_session_id UNIQUE (intake_session_id), 
    CONSTRAINT uq_intake_access_token_hash UNIQUE (token_hash)
);

CREATE INDEX ix_intake_access_auth_session_id ON intake_access (auth_session_id);

UPDATE alembic_version SET version_num='1b67030c5580' WHERE alembic_version.version_num = 'c35b611f2352';

COMMIT;

