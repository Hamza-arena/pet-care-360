"""Clearly-labelled demo data for the public Find a Clinic surface.

These listings exist so the Phase 1 frontend can be reviewed end to end.
They are NOT verified real clinics and must be replaced with manually
verified listings before any public launch.
"""
import re

DEMO_NOTICE = (
    "Demo listings for design review only — names, numbers and hours are "
    "sample data, not verified clinics."
)

# Area gazetteer: owners search by sector/area, not full addresses.
# Local lookup only; no external geocoder is called.
AREAS = [
    {"name": "F-6", "city": "Islamabad", "lat": 33.7295, "lng": 73.0745},
    {"name": "F-7", "city": "Islamabad", "lat": 33.7200, "lng": 73.0550},
    {"name": "F-10", "city": "Islamabad", "lat": 33.6938, "lng": 73.0117},
    {"name": "F-11", "city": "Islamabad", "lat": 33.6844, "lng": 72.9950},
    {"name": "G-9", "city": "Islamabad", "lat": 33.6844, "lng": 73.0339},
    {"name": "G-11", "city": "Islamabad", "lat": 33.6680, "lng": 73.0070},
    {"name": "I-8", "city": "Islamabad", "lat": 33.6610, "lng": 73.0740},
    {"name": "Bahria Town", "city": "Rawalpindi", "lat": 33.5200, "lng": 73.1000},
    {"name": "DHA", "city": "Islamabad", "lat": 33.5300, "lng": 73.1500},
    {"name": "Saddar", "city": "Rawalpindi", "lat": 33.5950, "lng": 73.0550},
]

DEMO_CLINICS = [
    {
        "slug": "demo-greenpaws-f7",
        "name": "Demo — GreenPaws Veterinary Clinic",
        "area": "F-7", "city": "Islamabad",
        "address": "Demo address, F-7 Markaz, Islamabad",
        "lat": 33.7205, "lng": 73.0560,
        "phone": "+925100000001",
        "hours_label": "9:00 AM – 10:00 PM", "open_hour": 9, "close_hour": 22,
        "species_served": "both",
        "emergency_24_7": False,
        "services": ["Consultation", "Vaccination", "Grooming"],
        "bookable": True,
        "badge": "Demo listing",
        "blurb": "Sample clinic profile showing how a PetCare360 clinic appears to pet owners.",
    },
    {
        "slug": "demo-capital-pets-g9",
        "name": "Demo — Capital Pets Hospital",
        "area": "G-9", "city": "Islamabad",
        "address": "Demo address, G-9 Markaz, Islamabad",
        "lat": 33.6850, "lng": 73.0345,
        "phone": "+925100000002",
        "hours_label": "Open 24 hours", "open_hour": 0, "close_hour": 24,
        "species_served": "cats",
        "emergency_24_7": True,
        "services": ["Consultation", "Surgery", "Vaccination"],
        "bookable": False,
        "badge": "Demo listing",
        "blurb": "Sample 24/7 emergency listing. Non-subscriber clinics show Call / WhatsApp / Directions only.",
    },
    {
        "slug": "demo-paws-claws-f10",
        "name": "Demo — Paws & Claws Clinic",
        "area": "F-10", "city": "Islamabad",
        "address": "Demo address, F-10 Markaz, Islamabad",
        "lat": 33.6945, "lng": 73.0125,
        "phone": "+925100000003",
        "hours_label": "10:00 AM – 9:00 PM", "open_hour": 10, "close_hour": 21,
        "species_served": "dogs",
        "emergency_24_7": False,
        "services": ["Consultation", "Vaccination"],
        "bookable": False,
        "badge": "Demo listing",
        "blurb": "Sample neighbourhood clinic profile.",
    },
    {
        "slug": "demo-bahria-pet-care",
        "name": "Demo — Bahria Pet Care",
        "area": "Bahria Town", "city": "Rawalpindi",
        "address": "Demo address, Bahria Town Phase 4, Rawalpindi",
        "lat": 33.5210, "lng": 73.1010,
        "phone": "+925100000004",
        "hours_label": "9:00 AM – 11:00 PM", "open_hour": 9, "close_hour": 23,
        "species_served": "both",
        "emergency_24_7": False,
        "services": ["Consultation", "Grooming", "Vaccination"],
        "bookable": False,
        "badge": "Demo listing",
        "blurb": "Sample Rawalpindi listing with grooming.",
    },
    {
        "slug": "demo-i8-animal-clinic",
        "name": "Demo — I-8 Animal Clinic",
        "area": "I-8", "city": "Islamabad",
        "address": "Demo address, I-8 Markaz, Islamabad",
        "lat": 33.6615, "lng": 73.0745,
        "phone": "+925100000005",
        "hours_label": "8:00 AM – 8:00 PM", "open_hour": 8, "close_hour": 20,
        "species_served": "cats",
        "emergency_24_7": False,
        "services": ["Consultation", "Surgery"],
        "bookable": False,
        "badge": "Demo listing",
        "blurb": "Sample surgical clinic profile.",
    },
    {
        "slug": "demo-saddar-vet",
        "name": "Demo — Saddar Veterinary Centre",
        "area": "Saddar", "city": "Rawalpindi",
        "address": "Demo address, Saddar, Rawalpindi",
        "lat": 33.5955, "lng": 73.0555,
        "phone": "+925100000006",
        "hours_label": "Open 24 hours", "open_hour": 0, "close_hour": 24,
        "species_served": "dogs",
        "emergency_24_7": True,
        "services": ["Consultation", "Vaccination", "Surgery", "Grooming"],
        "bookable": False,
        "badge": "Demo listing",
        "blurb": "Sample full-service emergency listing.",
    },
]


def slugify(value):
    slug = re.sub(r"[^a-z0-9]+", "-", (value or "").lower()).strip("-")
    return slug or "clinic"


def demo_clinic_by_slug(slug):
    for clinic in DEMO_CLINICS:
        if clinic["slug"] == slug:
            return clinic
    return None
