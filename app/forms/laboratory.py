from flask_wtf import FlaskForm
from wtforms import (
    BooleanField,
    DateTimeLocalField,
    FloatField,
    IntegerField,
    SelectField,
    StringField,
    SubmitField,
    TextAreaField,
)
from wtforms.validators import DataRequired, NumberRange, Optional

from app.forms.fields import LookupSelectField

LAB_CATEGORY_CHOICES = [
    ('Hematology', 'Hematology (Blood Count & Cells)'),
    ('Biochemistry', 'Biochemistry (Liver, Kidney, Electrolytes)'),
    ('Urinalysis', 'Urinalysis (Urine Chemistry & Sediment)'),
    ('Microbiology', 'Microbiology (Culture & Cytology)'),
    ('Pathology', 'Pathology & Histology (Biopsy, Cytopathology)'),
    ('Parasitology', 'Parasitology (Fecal, Blood Parasites)'),
    ('Serology / Immunology', 'Serology & Rapid Antigens (FIV, FeLV, Parvo)'),
    ('Radiology / Imaging', 'Radiology / Ultrasound Diagnostic Scan'),
    ('Other', 'Other Specialized Diagnostic'),
]


class LabOrderForm(FlaskForm):
    pet_id = LookupSelectField('Patient / Pet', validators=[DataRequired()])
    doctor_id = SelectField('Ordering Doctor', coerce=int, validators=[DataRequired()])

    # Predefined vs Manual toggle
    test_mode = SelectField('Test Source', choices=[
        ('predefined', 'Predefined Catalog Test'),
        ('manual', 'Manual / Custom Test Entry'),
    ], default='predefined')

    # Predefined test selection
    lab_test_id = LookupSelectField('Diagnostic Test', validators=[Optional()])

    # Manual / Custom test fields
    manual_name = StringField('Manual Test Name', validators=[Optional()])
    manual_category = SelectField('Category', choices=LAB_CATEGORY_CHOICES, default='Hematology')
    manual_sample_type = StringField('Sample Type (e.g. Whole Blood, Serum, Urine, Swab)', validators=[Optional()])
    manual_normal_range = StringField('Normal / Reference Range (e.g. 70-110 mg/dL or Negative)', validators=[Optional()])
    manual_unit = StringField('Unit of Measurement (e.g. mg/dL, U/L, %)', validators=[Optional()])
    manual_price = FloatField('Base Price (PKR)', validators=[Optional(), NumberRange(min=0)], default=0.0)

    priority = SelectField('Priority', choices=[
        ('Routine', 'Routine'),
        ('Urgent', 'Urgent'),
        ('STAT', 'STAT (Emergency)'),
    ], default='Routine')
    notes = TextAreaField('Clinical Indications / Notes', validators=[Optional()])
    submit = SubmitField('Submit Lab Order')


class AddLabOrderItemForm(FlaskForm):
    test_mode = SelectField('Test Source', choices=[
        ('predefined', 'Predefined Catalog Test'),
        ('manual', 'Manual / Custom Test Entry'),
    ], default='predefined')
    lab_test_id = LookupSelectField('Diagnostic Test', validators=[Optional()])
    manual_name = StringField('Manual Test Name', validators=[Optional()])
    manual_category = SelectField('Category', choices=LAB_CATEGORY_CHOICES, default='Hematology')
    manual_sample_type = StringField('Sample Type', validators=[Optional()])
    manual_normal_range = StringField('Normal / Reference Range', validators=[Optional()])
    manual_unit = StringField('Unit', validators=[Optional()])
    manual_price = FloatField('Base Price (PKR)', validators=[Optional(), NumberRange(min=0)], default=0.0)
    notes = TextAreaField('Test Notes (optional)', validators=[Optional()])
    submit = SubmitField('Add Test Item')


class LabTestForm(FlaskForm):
    name = StringField('Test Name', validators=[DataRequired()])
    code = StringField('Test Code (optional, e.g. CBC-01)', validators=[Optional()])
    category = SelectField('Category', choices=LAB_CATEGORY_CHOICES, default='Hematology')
    sample_type = StringField('Sample Type (e.g. Whole Blood, Serum, Urine, Swab)', validators=[Optional()])
    normal_range = StringField('Normal / Reference Range (e.g. 70-110 mg/dL or Negative)', validators=[Optional()])
    unit = StringField('Unit of Measurement (e.g. mg/dL, U/L, %)', validators=[Optional()])
    base_price = FloatField('Base Price (PKR)', validators=[Optional(), NumberRange(min=0)], default=0.0)
    turnaround_hours = IntegerField('Expected Turnaround (Hours)', validators=[Optional(), NumberRange(min=1)], default=24)
    description = TextAreaField('Description / Clinical Purpose', validators=[Optional()])
    submit = SubmitField('Save Diagnostic Test')


class LabResultForm(FlaskForm):
    result_value = StringField('Numerical / Short Result Value', validators=[Optional()])
    result_text = TextAreaField('Detailed Findings & Interpretation', validators=[DataRequired()])
    is_abnormal = BooleanField('Flag as Abnormal / Critical')
    notes = TextAreaField('Technician Notes', validators=[Optional()])
    submit = SubmitField('Record Lab Result')


class SurgeryForm(FlaskForm):
    pet_id = LookupSelectField('Pet', validators=[DataRequired()])
    doctor_id = SelectField('Lead Surgeon', coerce=int, validators=[DataRequired()])
    room_id = SelectField('Operating Theater / Room', coerce=int, validators=[Optional()])
    surgery_type = StringField('Surgical Procedure Name', validators=[DataRequired()])
    scheduled_date = DateTimeLocalField('Scheduled Date & Time', format='%Y-%m-%dT%H:%M', validators=[DataRequired()])
    description = TextAreaField('Pre-Op Notes & Procedure Plan', validators=[Optional()])
    anesthesia_type = StringField('Anesthesia Protocol', validators=[Optional()])
    submit = SubmitField('Schedule Surgery')

