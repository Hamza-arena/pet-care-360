from flask_wtf import FlaskForm
from flask_wtf.file import FileAllowed, FileField
from wtforms import (
    BooleanField,
    DateField,
    DecimalField,
    FloatField,
    HiddenField,
    IntegerField,
    PasswordField,
    SelectField,
    SelectMultipleField,
    StringField,
    SubmitField,
    TextAreaField,
    TimeField,
)
from wtforms.validators import DataRequired, Email, EqualTo, Length, NumberRange, Optional
from wtforms.widgets import CheckboxInput, ListWidget

from app.models.clinic import EXCEPTION_TYPE_CHOICES
from app.utils.staff import WEEKDAY_CHOICES


class SetupForm(FlaskForm):
    # Clinic Details
    clinic_name = StringField('Clinic Name', validators=[
        DataRequired(message='Clinic name is required.'),
        Length(max=100)
    ], default='Veterinary Care Hospital')
    phone = StringField('Clinic Phone', validators=[
        DataRequired(message='Clinic phone is required.'),
        Length(max=30)
    ], default='+92 51 111 222 333')
    email = StringField('Clinic Email', validators=[
        DataRequired(message='Clinic email is required.'),
        Email(),
        Length(max=120)
    ], default='contact@vetclinic.com')
    address = StringField('Clinic Address', validators=[
        DataRequired(message='Clinic address is required.'),
        Length(max=200)
    ], default='Main Boulevard, Phase 4, DHA')
    city = StringField('City', validators=[
        DataRequired(message='City is required.'),
        Length(max=100)
    ], default='Islamabad')
    currency = StringField('Currency Code', validators=[
        DataRequired(),
        Length(max=10)
    ], default='PKR')
    tax_rate = FloatField('Sales Tax %', validators=[
        NumberRange(min=0, max=100)
    ], default=0.0)
    invoice_prefix = StringField('Invoice Prefix', validators=[
        DataRequired(),
        Length(max=15)
    ], default='INV-')
    appointment_slot_length = IntegerField('Appointment Slot Duration (Minutes)', validators=[
        DataRequired(),
        NumberRange(min=5, max=240)
    ], default=30)

    # First Admin Account
    admin_first_name = StringField('Admin First Name', validators=[
        DataRequired(message='First name is required.'),
        Length(max=50)
    ], default='Clinic')
    admin_last_name = StringField('Admin Last Name', validators=[
        DataRequired(message='Last name is required.'),
        Length(max=50)
    ], default='Director')
    admin_username = StringField('Admin Username', validators=[
        DataRequired(message='Username is required.'),
        Length(min=3, max=40)
    ], default='admin')
    admin_email = StringField('Admin Email (Login ID)', validators=[
        DataRequired(message='Admin email is required.'),
        Email(),
        Length(max=120)
    ], default='admin@vetclinic.com')
    admin_password = PasswordField('Admin Password', validators=[
        DataRequired(message='Password is required.'),
        Length(min=6, message='Password must be at least 6 characters.')
    ])
    admin_confirm_password = PasswordField('Confirm Password', validators=[
        DataRequired(message='Please confirm your password.'),
        EqualTo('admin_password', message='Passwords must match.')
    ])

    init_standard_catalog = BooleanField(
        'Initialize standard veterinary roles, species, payment methods & default consultation service',
        default=True
    )
    submit = SubmitField('Complete Setup & Open Clinic')


class ClinicSettingsForm(FlaskForm):
    name = StringField('Clinic Name', validators=[DataRequired(), Length(max=100)])
    license_number = StringField('Veterinary License / Registration #', validators=[Optional(), Length(max=50)])
    phone = StringField('Clinic Phone', validators=[DataRequired(), Length(max=30)])
    email = StringField('Clinic Email', validators=[DataRequired(), Email(), Length(max=120)])
    address = StringField('Clinic Address', validators=[DataRequired(), Length(max=200)])
    city = StringField('City', validators=[DataRequired(), Length(max=100)])
    currency = StringField('Default Currency Code', validators=[DataRequired(), Length(max=10)], default='PKR')
    tax_rate = FloatField('Default Tax Rate %', validators=[NumberRange(min=0, max=100)], default=0.0)
    invoice_prefix = StringField('Invoice Prefix', validators=[DataRequired(), Length(max=15)], default='INV-')
    appointment_slot_length = IntegerField('Default Appointment Slot (Minutes)', validators=[DataRequired(), NumberRange(min=5, max=180)], default=30)
    cancellation_notice_hours = IntegerField('Minimum Cancellation Notice (Hours)', validators=[Optional(), NumberRange(min=0, max=168)], default=0)
    species_served = SelectField('Map Category — Pets Served', choices=[
        ('both', 'Cats + Dogs (both)'), ('cats', 'Cats only'),
        ('dogs', 'Dogs only')], default='both')
    emergency_24_7 = BooleanField('24/7 Emergency Clinic (map par coral pin)')
    google_review_url = StringField('Google Review Link (post-visit review ask)', validators=[Optional(), Length(max=500)], render_kw={'placeholder': 'https://g.page/r/...'})
    latitude = FloatField('Map Latitude', validators=[Optional(), NumberRange(min=-90, max=90, message='Latitude must be between -90 and 90.')])
    longitude = FloatField('Map Longitude', validators=[Optional(), NumberRange(min=-180, max=180, message='Longitude must be between -180 and 180.')])
    working_hours_start = TimeField('Clinic Opening Time', validators=[Optional()])
    working_hours_end = TimeField('Clinic Closing Time', validators=[Optional()])
    receipt_footer = TextAreaField('Receipt Footer Notice / Instructions', validators=[Optional()])
    logo = FileField('Clinic Logo (PNG, JPG, WEBP)', validators=[
        Optional(),
        FileAllowed(['png', 'jpg', 'jpeg', 'webp'], 'Images only!')
    ])
    submit = SubmitField('Save Clinic Settings')

    def validate(self, extra_validators=None):
        if not super().validate(extra_validators=extra_validators):
            return False
        if (self.latitude.data is None) != (self.longitude.data is None):
            msg = 'Latitude and longitude must be set together (or both left empty).'
            self.latitude.errors.append(msg)
            self.longitude.errors.append(msg)
            return False
        return True


class PaymentMethodForm(FlaskForm):
    name = StringField('Method Name', validators=[DataRequired(), Length(max=50)])
    description = StringField('Description / Account Info', validators=[Optional(), Length(max=200)])
    is_active = BooleanField('Active', default=True)
    submit = SubmitField('Save Payment Method')


class VeterinarianForm(FlaskForm):
    first_name = StringField('First Name', validators=[DataRequired(), Length(max=50)])
    last_name = StringField('Last Name', validators=[DataRequired(), Length(max=50)])
    email = StringField('Email Address (Login)', validators=[DataRequired(), Email(), Length(max=120)])
    phone = StringField('Contact Phone', validators=[DataRequired(), Length(max=30)])
    username = StringField('System Username', validators=[DataRequired(), Length(min=3, max=40)])
    password = PasswordField('Password', validators=[Optional(), Length(min=6)])
    specialization = StringField('Clinical Specialization', validators=[Optional(), Length(max=100)], default='Small Animal Medicine & Surgery')
    qualification = StringField('Qualifications / Degrees', validators=[Optional(), Length(max=200)], default='DVM, M.Phil')
    license_number = StringField('Veterinary Council License #', validators=[Optional(), Length(max=50)])
    consultation_fee = DecimalField('Standard Consultation Fee (PKR)', validators=[NumberRange(min=0)], default=1500.00, places=2)
    experience_years = IntegerField('Years of Experience', validators=[Optional(), NumberRange(min=0, max=60)], default=5)
    bio = TextAreaField('Professional Biography', validators=[Optional()])
    photo = FileField('Doctor Photo (JPG, PNG, WEBP)', validators=[
        Optional(),
        FileAllowed(['jpg', 'jpeg', 'png', 'webp'], 'Images only!')
    ])
    submit = SubmitField('Save Veterinarian')


class StaffMemberForm(FlaskForm):
    clinic_id = HiddenField()
    first_name = StringField('First Name', validators=[DataRequired(), Length(max=50)])
    last_name = StringField('Last Name', validators=[DataRequired(), Length(max=50)])
    email = StringField('Email Address (Login)', validators=[DataRequired(), Email(), Length(max=120)])
    phone = StringField('Contact Phone', validators=[DataRequired(), Length(max=30)])
    username = StringField('System Username', validators=[DataRequired(), Length(min=3, max=40)])
    role_id = SelectField('Assigned Role', coerce=int, validators=[DataRequired()])
    department = StringField('Department / Station', validators=[Optional(), Length(max=100)], default='Front Desk')
    specialization = StringField('Clinical Specialization', validators=[Optional(), Length(max=100)])
    qualification = StringField('Qualifications / Degrees', validators=[Optional(), Length(max=200)])
    experience_years = IntegerField('Years of Experience', validators=[Optional(), NumberRange(min=0, max=60)])
    bio = TextAreaField('Professional Biography', validators=[Optional()])
    cnic = StringField('National ID / CNIC (Optional)', validators=[Optional(), Length(max=30)])
    joining_date = DateField('Joining Date', validators=[Optional()])
    photo = FileField('Staff Photo', validators=[
        Optional(),
        FileAllowed(['jpg', 'jpeg', 'png', 'webp'], 'Images only!')
    ])
    submit = SubmitField('Save Staff Member')


class ClinicServiceForm(FlaskForm):
    name = StringField('Service Name', validators=[DataRequired(), Length(max=100)])
    code = StringField('Service Code (e.g. SRV-01)', validators=[Optional(), Length(max=30)])
    category = SelectField('Category', choices=[
        ('Consultation', 'Consultation'),
        ('Vaccination', 'Vaccination'),
        ('Surgery', 'Surgery'),
        ('Grooming', 'Grooming'),
        ('Boarding', 'Boarding'),
        ('Laboratory', 'Laboratory Diagnostics'),
        ('Dental', 'Dental Scaling & Oral Care'),
        ('Emergency', 'Emergency Care'),
        ('Other', 'Other Clinical Service'),
    ], default='Consultation')
    price = DecimalField('Price (PKR)', validators=[DataRequired(), NumberRange(min=0)], places=2)
    duration_minutes = IntegerField('Estimated Duration (Minutes)', validators=[DataRequired(), NumberRange(min=5, max=480)], default=30)
    description = TextAreaField('Description / Service Inclusions', validators=[Optional()])
    is_active = BooleanField('Active in Price List', default=True)
    submit = SubmitField('Save Service')


class DoctorScheduleForm(FlaskForm):
    doctor_id = SelectField('Doctor', coerce=int, validators=[DataRequired()])
    day_of_week = SelectField('Weekday', coerce=int, choices=WEEKDAY_CHOICES, validators=[])
    start_time = TimeField('Start Time', validators=[DataRequired()])
    end_time = TimeField('End Time', validators=[DataRequired()])
    max_appointments = IntegerField('Max Appointments / Day', validators=[DataRequired(), NumberRange(min=1, max=200)], default=20)
    is_available = BooleanField('Available for Booking', default=True)
    copy_to_days = SelectMultipleField(
        'Copy to Other Days (Optional)',
        coerce=int,
        choices=WEEKDAY_CHOICES,
        option_widget=CheckboxInput(),
        widget=ListWidget(prefix_label=False),
        validators=[Optional()],
    )
    submit = SubmitField('Save Schedule')


class DoctorLeaveForm(FlaskForm):
    doctor_id = SelectField('Doctor', coerce=int, validators=[DataRequired()])
    start_date = DateField('Start Date', validators=[DataRequired()])
    end_date = DateField('End Date', validators=[DataRequired()])
    reason = StringField('Reason / Notes', validators=[Optional(), Length(max=255)])
    submit = SubmitField('Save Leave')


class ScheduleExceptionForm(FlaskForm):
    doctor_id = SelectField('Doctor (or Clinic-Wide)', coerce=int, validators=[Optional()], default=0)
    exception_type = SelectField('Exception Type', choices=EXCEPTION_TYPE_CHOICES, validators=[DataRequired()])
    start_date = DateField('Start Date', validators=[DataRequired()])
    end_date = DateField('End Date', validators=[DataRequired()])
    start_time = TimeField('Start Time', validators=[Optional()])
    end_time = TimeField('End Time', validators=[Optional()])
    reason = StringField('Reason / Notes', validators=[Optional(), Length(max=255)])
    submit = SubmitField('Save Exception')


class ExceptionReviewForm(FlaskForm):
    review_notes = StringField('Review Notes (Optional)', validators=[Optional(), Length(max=255)])
    submit = SubmitField('Confirm')
