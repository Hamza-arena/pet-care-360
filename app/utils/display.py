"""Small display helpers shared by templates and routes."""
import re

# Only the "Dr." abbreviation is a title; a first name literally stored as
# "Doctor" is a name, not a prefix to strip.
_DR_PREFIX = re.compile(r'^dr\.?\s+', re.IGNORECASE)


def strip_dr_prefix(name):
    """Return *name* without a leading Dr./Doctor title (repeatedly)."""
    cleaned = (name or '').strip()
    while True:
        stripped = _DR_PREFIX.sub('', cleaned).strip()
        if stripped == cleaned:
            return cleaned
        cleaned = stripped


def doctor_display_name(name):
    """'Dr. Ayesha' for any stored variant, never 'Dr. Dr. Ayesha'."""
    cleaned = strip_dr_prefix(name)
    return f'Dr. {cleaned}' if cleaned else ''


def person_initials(first_name, last_name='', username=''):
    first = strip_dr_prefix(first_name or '')
    initials = ''
    if first:
        initials += first[0]
    if last_name:
        initials += strip_dr_prefix(last_name)[0]
    if not initials and username:
        initials = username[0]
    return initials.upper()
