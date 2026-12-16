from urllib.parse import urlparse

from flask_wtf import FlaskForm
from wtforms import BooleanField, FloatField, SelectField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, Length, NumberRange, Optional, Regexp, ValidationError

from .models import PlaceType


def https_url(form, field):
    if not field.data:
        return
    parsed = urlparse(field.data.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValidationError("Use a complete HTTPS URL, for example https://example.com/book.")


class PlaceForm(FlaskForm):
    name = StringField("Name", validators=[DataRequired(), Length(max=120)])
    place_type_id = SelectField("Place type", coerce=int, validators=[DataRequired()])
    latitude = FloatField("Latitude", validators=[DataRequired(), NumberRange(min=-90, max=90)])
    longitude = FloatField("Longitude", validators=[DataRequired(), NumberRange(min=-180, max=180)])
    address = StringField("Address", validators=[Optional(), Length(max=240)])
    city = StringField("City", validators=[Optional(), Length(max=100)])
    phone = StringField("Phone", validators=[Optional(), Length(max=32)])
    whatsapp = StringField("WhatsApp", validators=[Optional(), Length(max=32)])
    booking_url = StringField("Booking URL", validators=[Optional(), Length(max=500), https_url])
    opening_hours = TextAreaField("Opening hours", validators=[Optional(), Length(max=2000)])
    is_active = BooleanField("Active", default=True)
    is_public = BooleanField("Public on map", default=True)
    bookable = BooleanField("Has external booking", default=False)
    submit = SubmitField("Save place")

    def set_type_choices(self):
        self.place_type_id.choices = [
            (place_type.id, place_type.label)
            for place_type in PlaceType.query.filter_by(is_active=True).order_by(PlaceType.label).all()
        ]


class PlaceTypeForm(FlaskForm):
    key = StringField(
        "Key",
        validators=[
            DataRequired(),
            Length(max=50),
            Regexp(r"^[a-z0-9_]+$", message="Use lowercase letters, numbers, and underscores only."),
        ],
    )
    label = StringField("Label", validators=[DataRequired(), Length(max=100)])
    submit = SubmitField("Create place type")


class PlaceTypeEditForm(FlaskForm):
    label = StringField("Label", validators=[DataRequired(), Length(max=100)])
    submit = SubmitField("Save label")
