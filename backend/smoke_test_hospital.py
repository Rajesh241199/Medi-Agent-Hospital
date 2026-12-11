"""Live, synthetic-only MediAgent Hospital AI Phase 3/4 smoke test.
Run from backend with the local API running on port 8001.
Creates one fictional patient and three visits; never deletes records.
"""
from getpass import getpass
from uuid import uuid4
import sys

import httpx
from sqlalchemy import text

from app.core.config import settings
from app.database.connection import engine

BASE = 'http://127.0.0.1:8001'
DB = 'mediagent_hospital'
issues = []
sessions = {}
created = []


def require(condition, message):
    if not condition:
        raise RuntimeError(message)


def passed(message):
    print(f'PASS: {message}', flush=True)


def quality(condition, message):
    if condition:
        passed(message)
    else:
        issues.append(message)
        print(f'REVIEW: {message}', flush=True)


def snapshot():
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION READ ONLY'))
        require(conn.scalar(text('SELECT current_database()')) == DB,
                'Unexpected connected database')
        return dict(conn.execute(text('''SELECT
            (SELECT COUNT(*) FROM patients) AS patients,
            (SELECT COUNT(*) FROM patient_visits) AS visits,
            (SELECT COUNT(*) FROM appointment_slots) AS slots,
            (SELECT COUNT(*) FROM appointments) AS appointments
        ''')).mappings().one())


def preflight():
    require(settings.db_name == DB, 'Use the main local demonstration database')
    require(settings.poc_mode is True and settings.synthetic_data_only is True,
            'Synthetic POC mode is required')
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION READ ONLY'))
        require(conn.scalar(text('SELECT current_database()')) == DB,
                'Unexpected connected database')
        open_kiosks = conn.execute(text('''SELECT k.kiosk_code
            FROM intake_sessions i JOIN kiosks k ON k.id = i.kiosk_id
            WHERE i.status = 'in_progress'
            AND k.kiosk_code IN ('KIOSK-01', 'KIOSK-02')''')).scalars().all()
        require(not open_kiosks, 'Unfinished intake exists on: ' + ', '.join(open_kiosks))
        for code, dob in [('PAT-00001', '1952-02-02'), ('PAT-00002', '1959-03-03')]:
            ok = conn.scalar(text('''SELECT EXISTS (SELECT 1 FROM patients
                WHERE patient_code = :code AND date_of_birth = CAST(:dob AS date)
                AND is_synthetic IS TRUE)'''), {'code': code, 'dob': dob})
            require(ok, f'Expected fictional returning patient missing: {code}')


def headers(tokens):
    return {'Authorization': 'Bearer ' + tokens['access_token']}


def api(client, method, path, status=200, **kwargs):
    response = client.request(method, '/api/v1' + path, **kwargs)
    require(response.status_code == status,
            f'{method} {path}: expected HTTP {status}, got {response.status_code}')
    return response.json()


def login(client, label, username, kiosk=False):
    password = getpass(f'Password for {username}: ')
    path = '/auth/kiosk/login' if kiosk else '/auth/login'
    field = 'kiosk_code' if kiosk else 'username'
    try:
        tokens = api(client, 'POST', path, json={field: username, 'password': password})
    finally:
        del password
    sessions[label] = tokens
    passed(f'{username} authenticated')
    return tokens


def start(client, kiosk, patient_code=None, dob='1990-01-01'):
    payload = {'mode': 'returning' if patient_code else 'new', 'synthetic': True,
               'date_of_birth': dob, 'language': 'en'}
    if patient_code:
        payload['patient_code'] = patient_code
    intake = api(client, 'POST', '/intake/start', 201,
                 headers=headers(kiosk), json=payload)
    created.append(intake['session_code'])
    require(intake['status'] == 'in_progress' and intake['version'] == 0,
            'Unexpected initial intake state')
    return intake


def ih(kiosk, intake):
    return {**headers(kiosk), 'X-Intake-Token': intake['intake_token']}


def path(intake, suffix=''):
    return '/intake/' + intake['session_code'] + suffix


def db_visit(visit_code, event_type):
    with engine.connect() as conn:
        conn.execute(text('SET TRANSACTION READ ONLY'))
        require(conn.scalar(text('SELECT current_database()')) == DB, 'Unexpected database')
        row = conn.execute(text('''SELECT v.id, v.status, p.is_synthetic
            FROM patient_visits v JOIN patients p ON p.id = v.patient_id
            WHERE v.visit_code = :code'''), {'code': visit_code}).mappings().one()
        require(row['is_synthetic'] is True, 'Non-synthetic record encountered')
        event = conn.scalar(text('''SELECT EXISTS (SELECT 1 FROM audit_logs
            WHERE entity_type = 'patient_visit' AND entity_id::text = :id
            AND event_type = :event)'''), {'id': str(row['id']), 'event': event_type})
        require(event, f'Audit event missing: {event_type}')
        return dict(row)


def verify_handoff(client, intake, result, assistant, doctor, reported=None):
    require(result['status'] == 'urgent_handoff' and result['clinical_priority'] == 'unassigned',
            'Handoff did not bypass routine processing')
    require(result['staff_notification_records'] >= 1, 'No staff notification was created')
    record = db_visit(intake['visit_code'], 'IMMEDIATE_STAFF_HELP_REQUESTED')
    require(record['status'] == 'urgent_handoff', 'Handoff not persisted')
    detail = api(client, 'GET', '/staff/visits/' + intake['visit_code'], headers=headers(assistant))
    if reported is not None:
        require(detail['reported_handoff_message'] == reported, 'Handoff text not preserved')
    queue = api(client, 'GET', '/staff/intake-queue', headers=headers(assistant))
    require(any(x['visit_code'] == intake['visit_code'] and x['status'] == 'urgent_handoff'
                for x in queue['visits']), 'Handoff missing from staff queue')
    notices = api(client, 'GET', '/staff/notifications', headers=headers(assistant))
    notice = next((x for x in notices['notifications']
                   if x['visit_id'] == record['id'] and x['type'] == 'urgent_handoff'), None)
    require(notice is not None, 'New handoff notification not found')
    ack = f"/staff/notifications/{notice['id']}/ack"
    api(client, 'POST', ack, 404, headers=headers(doctor))
    require(api(client, 'POST', ack, headers=headers(assistant))['acknowledged'] is True,
            'Acknowledgement failed')
    notices = api(client, 'GET', '/staff/notifications', headers=headers(assistant))
    require(any(x['id'] == notice['id'] and x['acknowledged_at'] is not None
                for x in notices['notifications']), 'Acknowledgement not persisted')
    passed('Immediate staff help, notification ownership, acknowledgement and audit')


def run(client):
    preflight()
    before = snapshot()
    ready = client.get('/ready')
    require(ready.status_code == 200, 'Readiness endpoint failed')
    data = ready.json()
    require(data.get('status') == 'ready' and data.get('poc_mode') is True,
            'Backend is not ready in POC mode')
    require(data.get('deployment') == 'local', 'Backend is not reporting local deployment')
    require(data.get('services', {}).get('postgresql') == 'available', 'PostgreSQL unavailable')
    require(data.get('services', {}).get('ollama') == 'model_available', 'Ollama unavailable')
    passed('Local backend, database and Ollama readiness')
    print('Baseline:', before, flush=True)

    admin = login(client, 'admin', 'demo_admin')
    doctor = login(client, 'doctor', 'doctor01')
    assistant = login(client, 'assistant', 'assistant01')
    reception = login(client, 'reception', 'demo_receptionist')
    k1 = login(client, 'kiosk1', 'KIOSK-01', kiosk=True)
    k2 = login(client, 'kiosk2', 'KIOSK-02', kiosk=True)
    for tokens, role in [(admin, 'admin'), (doctor, 'doctor'),
                         (assistant, 'clinical_assistant'), (reception, 'receptionist')]:
        require(api(client, 'GET', '/auth/me', headers=headers(tokens))['role'] == role,
                f'Incorrect role for {role}')
    api(client, 'POST', '/auth/login', 401,
        json={'username': 'demo_admin', 'password': uuid4().hex})
    api(client, 'GET', '/auth/me', 401)
    api(client, 'GET', '/auth/me', 403, headers=headers(k1))
    passed('Credential rejection and staff/kiosk role separation')

    old = admin
    admin = api(client, 'POST', '/auth/refresh', json={'refresh_token': old['refresh_token']})
    sessions['admin'] = admin
    require(admin['refresh_token'] != old['refresh_token'], 'Refresh token not rotated')
    api(client, 'GET', '/auth/me', 401, headers=headers(old))
    api(client, 'POST', '/auth/refresh', 401, json={'refresh_token': old['refresh_token']})
    api(client, 'GET', '/auth/me', headers=headers(admin))
    api(client, 'GET', '/staff/operations', headers=headers(admin))
    api(client, 'GET', '/staff/operations', headers=headers(reception))
    api(client, 'GET', '/staff/operations', 403, headers=headers(doctor))
    api(client, 'GET', '/staff/visits/DEMO-VISIT-001', headers=headers(doctor))
    api(client, 'GET', '/staff/visits/DEMO-VISIT-002', 404, headers=headers(doctor))
    passed('JWT rotation, RBAC and doctor resource-level access')

    intake = start(client, k1)
    require(intake['patient_code'].startswith('PAT-NEW-'), 'New patient code not generated')
    api(client, 'GET', path(intake), 404, headers=ih(k2, intake))
    api(client, 'GET', path(intake), 404,
        headers={**headers(k1), 'X-Intake-Token': 'z' * 64})
    api(client, 'GET', path(intake), headers=ih(k1, intake))
    passed('New patient registration and kiosk session isolation')

    print('Calling actual local Ollama extraction...', flush=True)
    first = api(client, 'POST', path(intake, '/message'), headers=ih(k1, intake),
                json={'version': 0, 'message': 'I have knee pain for 5 days.'})
    require(first.get('version') == 1, 'Unexpected first message version')
    first_suggestion = first.get('suggested') or {}
    complaint = str(first_suggestion.get('complaint') or '').lower()
    duration = str(first_suggestion.get('symptom_duration') or '').lower()
    quality('knee' in complaint and 'pain' in complaint and ('5 days' in duration or 'five days' in duration),
            'Live extraction identifies complaint and symptom duration')
    quality(all(first_suggestion.get(k) is None for k in ('medical_history', 'medications', 'allergies')),
            'Unreported medical information remains unknown')
    quality('medical conditions' in str(first.get('next_question', '')).lower(),
            'Adaptive follow-up requests medical history')
    second = api(client, 'POST', path(intake, '/message'), headers=ih(k1, intake),
                 json={'version': first['version'], 'message':
                       'I have diabetes and take metformin. I do not know whether I have any allergies.'})
    require(second.get('version') == 2, 'Unexpected second message version')
    suggestion = second.get('suggested') or {}
    quality('diabetes' in str(suggestion.get('medical_history')).lower() and
            'metformin' in str(suggestion.get('medications')).lower(),
            'Live extraction preserves reported history and medication')
    quality(bool(suggestion) and suggestion.get('allergies') is None,
            'Explicitly unknown allergies are not converted to no known allergies')
    quality('confirm' in str(second.get('next_question', '')).lower(),
            'Follow-up advances to confirmation after explicit unknown allergy answer')

    payload = {'version': second['version'], 'confirmed': True, 'complaint': 'Knee pain',
               'symptom_duration': '5 days', 'medical_history': {'status': 'present', 'items': ['Diabetes']},
               'medications': {'status': 'present', 'items': ['Metformin']},
               'allergies': {'status': 'unknown', 'items': []}}
    api(client, 'POST', path(intake, '/confirm'), 409, headers=ih(k1, intake),
        json={**payload, 'version': 0})
    confirmed = api(client, 'POST', path(intake, '/confirm'), headers=ih(k1, intake), json=payload)
    require(confirmed['status'] == 'awaiting_review' and confirmed['patient_confirmed'] is True,
            'Patient confirmation failed')
    code = confirmed['visit_code']
    record = db_visit(code, 'INTAKE_CONFIRMED')
    require(record['status'] == 'awaiting_review', 'Confirmed status not persisted')
    detail = api(client, 'GET', '/staff/visits/' + code, headers=headers(assistant))
    require(detail['complaint'] == 'Knee pain' and detail['symptom_duration'] == '5 days',
            'Confirmed complaint or duration not persisted')
    require(detail['medical_history'] == {'status': 'present', 'items': ['Diabetes']}, 'History mismatch')
    require(detail['medications'] == {'status': 'present', 'items': ['Metformin']}, 'Medication mismatch')
    require(detail['allergies'] == {'status': 'unknown', 'items': []}, 'Allergy status mismatch')
    api(client, 'GET', '/staff/visits/' + code, 403, headers=headers(reception))
    api(client, 'GET', '/staff/visits/' + code, 404, headers=headers(doctor))
    api(client, 'GET', path(intake), 404, headers=ih(k1, intake))
    queue = api(client, 'GET', '/staff/intake-queue', headers=headers(assistant))
    require(any(x['visit_code'] == code and x['status'] == 'awaiting_review' for x in queue['visits']),
            'Confirmed intake missing from staff queue')
    passed('Confirmation, stale update rejection, persistence, staff queue and audit')

    api(client, 'POST', '/intake/start', 404, headers=headers(k1), json={
        'mode': 'returning', 'synthetic': True, 'patient_code': 'PAT-00001',
        'date_of_birth': '1999-01-01', 'language': 'en'})
    returning = start(client, k1, 'PAT-00001', '1952-02-02')
    require(returning['patient_code'] == 'PAT-00001', 'Incorrect returning patient')
    passed('Returning patient verification and incorrect birth date rejection')
    statement = 'I have chest pain right now.'
    urgent = api(client, 'POST', path(returning, '/message'), headers=ih(k1, returning),
                 json={'version': 0, 'message': statement})
    verify_handoff(client, returning, urgent, assistant, doctor, reported=statement)
    api(client, 'GET', path(returning), 404, headers=ih(k1, returning))

    other = start(client, k2, 'PAT-00002', '1959-03-03')
    help_result = api(client, 'POST', path(other, '/staff-help'), headers=ih(k2, other))
    verify_handoff(client, other, help_result, assistant, doctor)
    api(client, 'GET', path(other), 404, headers=ih(k2, other))
    passed('Explicit staff-help endpoint and closed intake isolation')

    after = snapshot()
    print('Final dataset:', after, flush=True)
    require(after['patients'] == before['patients'] + 1 and after['visits'] == before['visits'] + 3,
            'Unexpected synthetic patient or visit count change')
    require(after['slots'] == before['slots'] and after['appointments'] == before['appointments'],
            'Appointment data changed unexpectedly')
    passed('Expected record changes; appointment counts unchanged')


def cleanup(client):
    for label, tokens in list(sessions.items()):
        try:
            api(client, 'POST', '/auth/logout', headers=headers(tokens))
            api(client, 'GET', '/auth/me', 401, headers=headers(tokens))
            if 'refresh_token' in tokens:
                api(client, 'POST', '/auth/refresh', 401,
                    json={'refresh_token': tokens['refresh_token']})
            passed(f'{label} logout and token revocation')
        except Exception as exc:
            issues.append(f'{label} logout verification failed: {type(exc).__name__}')
            print(f'REVIEW: {label} logout could not be verified', flush=True)
    sessions.clear()


if __name__ == '__main__':
    try:
        with httpx.Client(base_url=BASE, timeout=180.0, trust_env=False) as client:
            try:
                run(client)
            except (Exception, KeyboardInterrupt) as exc:
                message = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                issues.append(message)
                print(f'FAIL: {message}', flush=True)
            finally:
                cleanup(client)
    finally:
        if created:
            print('Synthetic intake session codes:', ', '.join(created), flush=True)
        if issues:
            print('\nSMOKE TEST REQUIRES REVIEW', flush=True)
            for issue in issues:
                print('-', issue, flush=True)
            sys.exit(1)
        print('\nPHASE 3 AND PHASE 4 LIVE SMOKE TEST PASSED', flush=True)
