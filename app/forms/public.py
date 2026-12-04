from flask_wtf import FlaskForm
from wtforms import StringField, SubmitField, TextAreaField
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
