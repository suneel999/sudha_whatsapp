"""
Clinic Configuration
Sudha Hospital - WhatsApp Patient Assistant
"""

import os

MAIN_MENU_OPTIONS = {
    "opd": ["1", "opd", "out patient", "outpatient", "consultation"],
    "ultrasound": ["2", "ultrasound", "scan", "usg"],
    "lab": ["3", "lab", "laboratory", "test", "blood"],
    "location": ["4", "location", "address", "directions", "map"],
    "about": ["5", "about", "website", "hospital"],
    "ipd": ["6", "ipd", "in patient", "inpatient", "admission", "surgery"],
}

OPD_CONCERNS = [
    {"id": "pregnancy", "name": "Pregnancy"},
    {"id": "post_delivery", "name": "Post Delivery Care"},
    {"id": "menstrual", "name": "Menstrual Problems"},
    {"id": "infertility", "name": "Infertility"},
    {"id": "menopause", "name": "Menopause"},
    {"id": "cancer_screening", "name": "Cancer Screening"},
    {"id": "wellness", "name": "General Wellness Checkup"},
]

PREGNANT_SCANS = [
    {"id": "location", "name": "Location of Pregnancy Scan"},
    {"id": "cardiac", "name": "Cardiac Activity Scan"},
    {"id": "nt", "name": "NT Scan"},
    {"id": "tiffa", "name": "TIFFA Scan"},
    {"id": "growth", "name": "Growth Scan"},
    {"id": "growth_doppler", "name": "Growth Doppler"},
]

NON_PREGNANT_SCANS = [
    {"id": "pelvis", "name": "Pelvis Scan"},
    {"id": "abd_pelvis", "name": "Whole Abdomen + Pelvis"},
    {"id": "follicular", "name": "Follicular Study"},
]

LAB_TESTS = [
    {"id": "blood", "name": "Blood Test"},
    {"id": "thyroid", "name": "Thyroid"},
    {"id": "sugar", "name": "Sugar"},
    {"id": "urine", "name": "Urine Test"},
    {"id": "cbc", "name": "CBC"},
    {"id": "others", "name": "Others"},
]

MENSTRUAL_SYMPTOMS = [
    {"id": "irregular", "name": "Irregular periods"},
    {"id": "heavy", "name": "Heavy bleeding"},
    {"id": "painful", "name": "Painful periods"},
    {"id": "missed", "name": "Missed periods"},
]

IPD_ENQUIRIES = [
    {"id": "admission", "name": "Admission / Surgery"},
    {"id": "reception", "name": "Contact Reception"},
]

IPD_SURGERIES = [
    {"id": "caesarean", "name": "Caesarean section", "group": "obstetric"},
    {"id": "cerclage", "name": "Cerclage", "group": "obstetric"},
    {"id": "dnc", "name": "D and C", "group": "obstetric"},
    {"id": "endometrial", "name": "Endometrial Biopsy", "group": "gynecological"},
    {"id": "lap_tubectomy", "name": "Lap tubectomy", "group": "gynecological"},
    {"id": "open_tubectomy", "name": "Open tubectomy", "group": "gynecological"},
    {"id": "lap_hysterectomy", "name": "Lap hysterectomy", "group": "gynecological"},
    {"id": "open_hysterectomy", "name": "Open hysterectomy", "group": "gynecological"},
    {"id": "diag_hysteroscopy", "name": "Diagnostic Hysteroscopy", "group": "gynecological"},
    {"id": "diag_laparoscopy", "name": "Diagnostic Laparoscopy", "group": "gynecological"},
    {"id": "lap_cystectomy", "name": "Lap cystectomy", "group": "gynecological"},
    {"id": "bartholin", "name": "Bartholin abscess drainage", "group": "gynecological"},
]

CLINICS = {
    "default": {
        "name": "Sudha Hospital",
        "type": "Women & Multi-specialty Hospital",
        "phone": "+91 81438 00624",
        "reception_phone": "+91 81438 00624",
        "reception_tel": "tel:+918143800624",
        "alternate_phone": "+91 63098 00624",
        "email": "info@sudhahospitalkphb.com",
        "website": "https://sudhahospitalkphb.com/",
        "address": "H.No. 16-31, MIG-II, 197, Kukatpally Housing Board Colony, KPHB Phase 9, Hyderabad, Telangana",
        "maps_url": "https://www.google.com/maps/search/?api=1&query=Sudha+Hospital+KPHB+Phase+9+Hyderabad",
        # Exact map pin (optional). Set HOSPITAL_LAT / HOSPITAL_LNG in .env - copy them from Google Maps
        # (right-click the hospital > the numbers at the top). Without them a Maps link is sent.
        "latitude": os.getenv("HOSPITAL_LAT", "").strip(),
        "longitude": os.getenv("HOSPITAL_LNG", "").strip(),
        "hours": "Mon-Sat: 9 AM - 1 PM and 5 PM - 8 PM | Sun: 10 AM - 2 PM | Emergency: 24x7",
        # ---- Booking rules ----
        # Doctor's consultation hours. One bookable slot per hour inside each session.
        "sessions": [
            {"name": "Morning", "start": "09:00", "end": "13:00"},
            {"name": "Evening", "start": "17:00", "end": "20:00"},
        ],
        # Days with different hours (0=Mon ... 6=Sun). Sunday: 10 AM - 2 PM only.
        "weekday_sessions": {
            6: [{"name": "Morning", "start": "10:00", "end": "14:00"}],
        },
        "slot_minutes": 60,
        # Max patients per hour, per department ("default" for the rest).
        # SLOT_CAPACITY in .env overrides "default".
        "slot_capacity": {
            "Out Patient Services": 3,   # doctor consultation: 3 per hour
            "default": 0,                # 0 = no limit (Ultrasound, Lab)
        },
        "booking_days_ahead": 7,          # how many bookable days to offer
        "closed_weekdays": [],            # 0=Mon ... 6=Sun (e.g. [6] to close Sundays)
        "same_day_booking": True,         # offer today while slots remain
        "same_day_buffer_minutes": 15,    # a slot disappears this many minutes before it starts
        # Holidays / doctor leave (YYYY-MM-DD). HOLIDAYS in .env (comma-separated) adds more.
        "holidays": [],
        "services": [
            "Out Patient Services",
            "Ultrasound Scanning",
            "Lab Services",
            "Location",
            "About Hospital",
            "Admission / In Patient",
        ],
        "opd_concerns": OPD_CONCERNS,
        "pregnant_scans": PREGNANT_SCANS,
        "non_pregnant_scans": NON_PREGNANT_SCANS,
        "lab_tests": LAB_TESTS,
        "menstrual_symptoms": MENSTRUAL_SYMPTOMS,
        "ipd_enquiries": IPD_ENQUIRIES,
        "ipd_surgeries": IPD_SURGERIES,
        "faq_data": """
SUDHA HOSPITAL - Patient Information

SERVICES:
- Out Patient (Pregnancy, Post Delivery Care, Menstrual, Infertility, Menopause, Cancer Screening, Wellness)
- Ultrasound Scanning (Pregnant & Non Pregnant)
- Lab Services (Blood, Thyroid, Sugar, Urine, CBC, Others)
- Location & About Hospital
- Admission / Surgery (Obstetric & Gynecological)

RECEPTION:
- tel:+918143800624
- +91 81438 00624

WEBSITE:
- https://sudhahospitalkphb.com/

HOURS:
- OPD: Monday to Saturday 9:00 AM to 7:00 PM
- Emergency / In-patient support: 24x7
""",
    }
}


def get_clinic_config(phone_number_id: str = None) -> dict:
    """Returns clinic config. Extend this to map phone_number_id to clinic."""
    return CLINICS["default"]


def get_holidays(clinic: dict = None) -> set:
    """Closed dates (YYYY-MM-DD) from config plus the HOLIDAYS env var."""
    clinic = clinic or CLINICS["default"]
    days = {d.strip() for d in clinic.get("holidays", []) if d and d.strip()}
    days |= {d.strip() for d in os.getenv("HOLIDAYS", "").split(",") if d.strip()}
    return days


def get_slot_capacity(clinic: dict = None, department: str = None) -> int:
    """Max bookings per hour for a department. 0 means no limit.
    SLOT_CAPACITY in .env overrides the Out Patient limit."""
    clinic = clinic or CLINICS["default"]
    caps = clinic.get("slot_capacity", {}) or {}
    env_opd = os.getenv("SLOT_CAPACITY", "").strip()
    if department == "Out Patient Services" and env_opd.isdigit():
        return int(env_opd)
    if department and department in caps:
        return int(caps[department])
    return int(caps.get("default", 0))


def get_main_menu_keywords() -> dict:
    """Returns main menu option keywords."""
    return MAIN_MENU_OPTIONS


def get_diagnostics_tests() -> list:
    """Compatibility helper (legacy imports / flow checks)."""
    return LAB_TESTS


def get_admission_types() -> list:
    """Compatibility helper for IPD enquiry types."""
    return IPD_ENQUIRIES
