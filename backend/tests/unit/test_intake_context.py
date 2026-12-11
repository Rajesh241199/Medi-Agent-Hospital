from types import SimpleNamespace
import pytest
from app.services.intake_service import (
    prepare_message, save_extraction, present_draft, needs_staff_help,
)


def session(**values):
    return SimpleNamespace(session_code='SYNTHETIC-TEST', status='in_progress',
        draft_data={'version': 0, 'messages': [], 'suggested': values, 'extraction_pending': False})


def turn(s, answer, extracted):
    _, version = prepare_message(s, answer, s.draft_data['version'])
    return save_extraction(s, version, extracted)


@pytest.mark.parametrize('answer', ['No', 'None.', 'Nope', 'I have no known medical conditions.'])
def test_contextual_negative_history(answer):
    s = session(complaint='knee pain', symptom_duration='7 days')
    r = turn(s, answer, {'medical_history': None})
    assert r['suggested']['medical_history'] == []
    assert r['suggested']['complaint'] == 'knee pain'
    assert 'medicines' in r['next_question']


def test_complete_negative_flow_and_raw_messages():
    s = session(complaint='knee pain', symptom_duration='7 days')
    turn(s, 'No', {})
    turn(s, 'None', {})
    r = turn(s, 'No', {})
    assert r['suggested']['medical_history'] == []
    assert r['suggested']['medications'] == []
    assert r['suggested']['allergies'] == []
    assert 'confirm' in r['next_question']
    assert s.draft_data['messages'] == ['No', 'None', 'No']
    assert s.draft_data['extraction_messages'][0] == 'I have no known medical conditions.'


@pytest.mark.parametrize('answer', ['Unknown', 'Not sure', "I don't know"])
def test_unknown_all_categories_and_duration(answer):
    s = session(complaint='knee pain')
    for key in ['symptom_duration', 'medical_history', 'medications', 'allergies']:
        r = turn(s, answer, {})
        assert r['suggested'][key] is None
        assert key in r['explicitly_unknown_fields']
    assert 'confirm' in r['next_question']
    assert len(r['explicitly_unknown_fields']) == 4


def test_yes_requests_details_without_fabricating_items():
    s = session(complaint='knee pain', symptom_duration='5 days')
    r = turn(s, 'Yes', {'medical_history': ['invented']})
    assert r['suggested']['medical_history'] is None
    assert r['next_question'].startswith('Which medical conditions')
    r = turn(s, 'Diabetes', {'medical_history': ['diabetes']})
    assert r['suggested']['medical_history'] == ['diabetes']
    assert 'medicines' in r['next_question']


def test_negative_then_positive_medication_preserves_history():
    s = session(complaint='knee pain', symptom_duration='7 days')
    turn(s, 'No', {})
    r = turn(s, 'Metformin', {'medical_history': None, 'medications': ['metformin']})
    assert r['suggested']['medical_history'] == []
    assert r['suggested']['medications'] == ['metformin']
    assert 'allergies' in r['next_question']


def test_negative_only_applies_to_active_question():
    s = session(complaint='knee pain', symptom_duration='5 days', medical_history=['diabetes'])
    r = turn(s, 'No', {'medical_history': [], 'allergies': []})
    assert r['suggested']['medical_history'] == ['diabetes']
    assert r['suggested']['medications'] == []
    assert r['suggested'].get('allergies') is None


def test_mixed_negative_does_not_become_absence():
    s = session(complaint='knee pain', symptom_duration='5 days')
    r = turn(s, 'No, but I have diabetes.', {'medical_history': ['diabetes']})
    assert r['suggested']['medical_history'] == ['diabetes']


def test_question_is_not_a_negative():
    s = session(complaint='knee pain', symptom_duration='5 days')
    r = turn(s, 'No?', {'medical_history': None})
    assert r['suggested'].get('medical_history') is None


def test_unresolved_twice_goes_to_manual_review():
    s = session(complaint='knee pain', symptom_duration='5 days')
    turn(s, '...', {})
    r = turn(s, '...', {})
    assert 'review' in r['next_question']
    assert r['manual_entry_available']
    assert r['suggested'].get('medical_history') is None


def test_repeated_yes_goes_to_manual_review():
    s = session(complaint='knee pain', symptom_duration='5 days')
    turn(s, 'Yes', {})
    r = turn(s, 'Yes', {})
    assert 'review' in r['next_question']


def test_inference_failure_keeps_prior_draft_and_manual_fallback():
    s = session(complaint='knee pain', symptom_duration='5 days')
    r = turn(s, 'Diabetes', None)
    assert r['suggested']['complaint'] == 'knee pain'
    assert 'manual' in r['notice']
    assert 'review' in r['next_question']


def test_later_conflicting_positive_requires_review():
    s = session(complaint='knee pain', symptom_duration='5 days')
    turn(s, 'No', {})
    r = turn(s, 'Actually I have diabetes and take metformin.', {'medical_history':['diabetes'], 'medications':['metformin']})
    assert r['suggested']['medical_history'] == ['diabetes']
    assert 'review' in r['next_question']


def test_stale_version_still_rejected():
    s = session(complaint='knee pain', symptom_duration='5 days')
    turn(s, 'No', {})
    with pytest.raises(Exception) as error:
        save_extraction(s, 0, {})
    assert error.value.status_code == 409


def test_existing_urgent_detector_unchanged():
    assert needs_staff_help('I have chest pain right now.')
    assert not needs_staff_help('No')
