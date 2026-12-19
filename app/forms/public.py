from flask_wtf import FlaskForm
from wtforms import BooleanField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Email, Length, Optional


class ContactForm(FlaskForm):
    """Public contact inquiry form for the clinic landing page."""

    name = StringField(
        'Your Name',
        validators=[
            DataRequired(message='Please enter your name.'),
            Length(min=2, max=100, message='Name must be between 2 and 100 characters.'),
        ],
    )
    email = StringField(
        'Email Address',
        validators=[
            DataRequired(message='Please enter your email address.'),
            Email(message='Please enter a valid email address.'),
            Length(max=120),
        ],
    )
    phone = StringField(
        'Phone Number',
        validators=[
            Optional(),
            Length(max=30, message='Phone number is too long.'),
        ],
    )
    subject = StringField(
        'Subject',
        validators=[
            DataRequired(message='Please enter a subject.'),
            Length(min=2, max=120, message='Subject must be between 2 and 120 characters.'),
        ],
    )
    message = TextAreaField(
        'How can we help your pet?',
        validators=[
            DataRequired(message='Please enter your message.'),
            Length(min=10, max=2000, message='Message must be at least 10 characters.'),
        ],
    )
    submit = SubmitField('Send Message')


class ClaimClinicForm(FlaskForm):
    """Claim-your-clinic request: a clinic owner asks to take over /
    create their map listing. Stored as an audit-log lead for manual
    verification — listings are never auto-published unverified."""


    clinic_name = StringField(
        'Clinic Name',
        validators=[DataRequired(message='Clinic ka naam likhein.'),
                    Length(min=2, max=100)],
    )
    owner_name = StringField(
        'Your Name',
        validators=[DataRequired(message='Apna naam likhein.'),
                    Length(min=2, max=100)],
    )
    whatsapp = StringField(
        'WhatsApp Number',
        validators=[DataRequired(message='WhatsApp number likhein, hum wahi rabta karenge.'),
                    Length(min=10, max=30)],
    )
    city = StringField(
        'City / Area',
        validators=[DataRequired(message='City ya area likhein.'),
                    Length(min=2, max=100)],
    )
    species_served = SelectField(
        'Map Category — Pets Served',
        choices=[('both', 'Cats + Dogs (both)'), ('cats', 'Cats only'),
                 ('dogs', 'Dogs only')],
        default='both',
    )
    emergency_24_7 = BooleanField('Hum 24/7 emergency clinic hain')
    message = TextAreaField(
        'Kuch aur batana hai? (optional)',
        validators=[Optional(), Length(max=1000)],
    )
    submit = SubmitField('Claim Request Bhejein')
