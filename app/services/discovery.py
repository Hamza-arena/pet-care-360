"""Local phrase matching. All proposed values must exist in the current directory."""
import re
import unicodedata

from flask import current_app

from ..models import Service, Species


AREAS = {
    "Johar Town, Lahore": ("johar town", "johar town lahore", "jauhar town", "جوہر ٹاؤن", "جوہر ٹاون", "جوہر ٹاؤن لاہور"),
    "Gulberg, Lahore": ("gulberg lahore", "گلبرگ لاہور"),
    "Gulshan-e-Iqbal, Karachi": ("gulshan e iqbal", "gulshan iqbal", "گلشن اقبال", "گلشنِ اقبال کراچی"),
    "Lahore": ("lahor", "لاہور"),
    "Karachi": ("karachi", "کراچی"),
    "Islamabad": ("islam abad", "اسلام آباد"),
    "Rawalpindi": ("pindi", "راولپنڈی", "پنڈی"),
    "Faisalabad": ("faisal abad", "فیصل آباد"),
    "Multan": ("ملتان",),
    "Peshawar": ("پشاور",),
    "Quetta": ("کوئٹہ",),
}

ANIMALS = {
    "cat cats": ("cat", "cats", "kitten", "billi", "bili", "billa", "بلی", "بلا"),
    "dog dogs": ("dog", "dogs", "puppy", "kutta", "kuta", "کتا", "کتے"),
    "bird birds": ("parinda", "parinday", "پرندہ", "پرندے"),
    "rabbit rabbits": ("khargosh", "خرگوش"),
}

SERVICES = {
    "exam consultation checkup": ("check up", "checkup", "consultation", "muaina", "muayna", "معائنہ", "چیک اپ"),
    "vaccination vaccinations vaccine vaccines": ("vaccination", "vaccine", "shots", "teeka", "tika", "ٹیکہ", "ویکسین"),
    "grooming groom": ("grooming", "haircut", "baal katwana", "nahana", "گرومنگ", "بال کٹوانا"),
    "surgery": ("operation", "surgery", "آپریشن", "سرجری"),
    "boarding": ("boarding", "pet hostel", "بورڈنگ"),
}
FILLERS = set("a for in near and pet ka ki ke ko k mein mai main aur chahiye paas ke liye میں کے کا کی کو اور چاہیے لیے".split())


def normalize(value):
    value = unicodedata.normalize("NFKC", value).casefold().translate(str.maketrans("يك", "یک"))
    value = "".join(c for c in value if unicodedata.category(c) != "Mn" and c != "ـ")
    return " ".join(re.findall(r"[^\W_]+", value))


def aliases(entries, mapping):
    for entry in entries:
        names = [normalize(entry.key), normalize(entry.label)]
        for keys, terms in mapping.items():
            if set(names).intersection(keys.split()):
                names.extend(terms)
        yield entry.key, names


def interpret(text):
    catalog = {
        "animal": dict(aliases(Species.query.all(), ANIMALS)),
        "services": dict(aliases(Service.query.all(), SERVICES)),
        "area": AREAS,
    }
    phrases = {}
    for field, choices in catalog.items():
        for key, terms in choices.items():
            for term in (key, *terms):
                phrase = tuple(normalize(term).split())
                if phrase:
                    phrases.setdefault(phrase, set()).add((field, key))
    words = normalize(text).split()
    longest = max(map(len, phrases))
    matches = {key: set() for key in catalog}
    ambiguous, unsupported = set(), False
    while words:
        size = min(len(words), longest)
        while size and tuple(words[:size]) not in phrases:
            size -= 1
        if not size:
            if words.pop(0) not in FILLERS:
                unsupported = True
            continue
        options = phrases[tuple(words[:size])]
        del words[:size]
        if len(options) > 1:
            ambiguous.update(field for field, _ in options)
        else:
            field, key = next(iter(options))
            matches[field].add(key)
    result = {}
    for field, values in matches.items():
        if len(values) > (12 if field == "services" else 1):
            ambiguous.add(field)
        if field in ambiguous:
            values = set()
        result[field] = sorted(values) if field == "services" else next(iter(values), "")
    # Only an explicitly configured local adapter may handle an entirely unknown query.
    adapter = current_app.config.get("SEARCH_FILTER_ADAPTER")
    if (current_app.config.get("SEARCH_AI_ENABLED") and callable(adapter)
            and unsupported and not ambiguous and not any(result.values())):
        try:
            proposal = adapter(text)
            if valid_proposal(proposal, catalog):
                result.update(proposal)
                unsupported = False
        except Exception:
            current_app.logger.warning("Filter adapter unavailable")
    return dict(**result, ambiguous=sorted(ambiguous), unsupported=unsupported or
                (not ambiguous and not any(result.values())))


def valid_proposal(proposal, catalog):
    if type(proposal) is not dict or not proposal or proposal.keys() - catalog.keys():
        return False
    for key, value in proposal.items():
        if key == "services":
            if type(value) is not list or not 1 <= len(value) <= 12:
                return False
            if any(type(item) is not str or item not in catalog[key] for item in value):
                return False
            if len(set(value)) != len(value):
                return False
        elif type(value) is not str or value not in catalog[key]:
            return False
    return True
