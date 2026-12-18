from urllib.parse import urlparse

from flask_wtf import FlaskForm
from wtforms import BooleanField, FloatField, PasswordField, SelectField, SelectMultipleField, StringField, SubmitField, TextAreaField
from wtforms.validators import DataRequired, EqualTo, Length, NumberRange, Optional, Regexp, ValidationError

from .models import Business, Category, PlaceType, Service, Species


def https_url(form, field):
    if not field.data:
        return
    parsed = urlparse(field.data.strip())
    if parsed.scheme != "https" or not parsed.netloc:
        raise ValidationError("Use a complete HTTPS URL, for example https://example.com/book.")


class PlaceForm(FlaskForm):
    business_id = SelectField("Business", coerce=int, default=0)
    business_name = StringField("New business name", validators=[Optional(), Length(max=120)])
    offerings = SelectMultipleField("Services and animals")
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
        if self.business_id is not None:
            self.business_id.choices = [(0, "Create a separate business")] + [
                (b.id, f"{b.name} · #{b.id}") for b in Business.query.order_by(Business.name, Business.id)
            ]
        self.services = Service.query.order_by(Service.label).all()
        self.animals = Species.query.order_by(Species.label).all()
        self.offerings.choices = [
            (f"{s.id}:{a.id}", f"{s.label} · {a.label}") for s in self.services for a in self.animals
        ]
        self.place_type_id.choices = [
            (place_type.id, place_type.label)
            for place_type in PlaceType.query.filter(PlaceType.public_filter()).order_by(PlaceType.label).all()
        ]


class CatalogForm(FlaskForm):
    key = StringField(
        "Key",
        validators=[
            DataRequired(),
            Length(max=50),
            Regexp(r"^[a-z0-9_]+$", message="Use lowercase letters, numbers, and underscores only."),
        ],
    )
    label = StringField("Label", validators=[DataRequired(), Length(max=100)])


class PlaceTypeForm(CatalogForm):
    category_id = SelectField("Parent category", coerce=int, default=0)
    submit = SubmitField("Create place type")


class PlaceTypeEditForm(FlaskForm):
    category_id = SelectField("Parent category", coerce=int, default=0)
    label = StringField("Label", validators=[DataRequired(), Length(max=100)])
    submit = SubmitField("Save label")


def category_choices():
    return [(0, "No parent category")] + [
        (c.id, c.label if c.is_active else f"{c.label} (inactive)")
        for c in Category.query.order_by(Category.label)
    ]


class DirectoryForm(CatalogForm):
    kind = SelectField("Add to")
    submit = SubmitField("Add entry")


class BusinessForm(FlaskForm):
    name = StringField("Business name", validators=[DataRequired(), Length(max=120)])
    submit = SubmitField("Save name")


class OwnerLoginForm(FlaskForm):
    username = StringField("Username", validators=[
        DataRequired(), Regexp(r"^[a-zA-Z0-9_]{3,40}\Z", message="Use 3–40 letters, numbers or underscores."),
    ])
    password = PasswordField("Password", validators=[DataRequired(), Length(max=256)])


class OwnerRegisterForm(OwnerLoginForm):
    password = PasswordField("Password", validators=[DataRequired(), Length(min=12, max=256)])
    confirm = PasswordField("Confirm password", validators=[DataRequired(), EqualTo("password", message="Passwords must match.")])


class PetForm(FlaskForm):
    name = StringField("Pet name", validators=[DataRequired(), Length(max=80)])
    animal = StringField("Animal type", validators=[DataRequired(), Length(max=100)])
    breed = StringField("Breed (optional)", validators=[Optional(), Length(max=100)])


class PreferenceForm(FlaskForm):
    radius_km = SelectField("Default radius", coerce=int)
    list_view = BooleanField("Start in list view")

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.radius_km.choices = [(n, f"{n} km") for n in (5, 10, 20)]
