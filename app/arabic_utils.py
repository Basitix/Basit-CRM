"""Arabic text utilities and Egyptian dialect normalizer for high-performance property search."""
import re
from typing import List, Set

# Arabic diacritics / tashkeel
TASHKEEL = re.compile(r"[\u0617-\u061A\u064B-\u0652\u0670\u06D6-\u06ED]")
TATWEEL = re.compile(r"\u0640")

# Character normalizations
ALEF_VARIANTS = re.compile(r"[إأآاٱ]")
TEH_MARBUTA = re.compile(r"[ةه]")
YAA_VARIANTS = re.compile(r"[ىي]")
WAW_HAMZA = re.compile(r"[ؤ]")
YAA_HAMZA = re.compile(r"[ئ]")

# Numbers normalization
ARABIC_EASTERN_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩٬٫", "0123456789,.")

# Common Egyptian dialect and real-estate synonym mappings
SYNONYMS = {
    "شقه": ["شقة", "شقق", "شقه", "وحدة", "شاليه", "دوبلكس"],
    "فيلا": ["فيلا", "فيلات", "فيلل", "تاون هاوس", "توين هاوس", "قصر"],
    "غرفه": ["غرفة", "غرف", "اوض", "اوضه", "أوض", "أوضة", "نوم"],
    "حمام": ["حمام", "حمامات", "تواليت"],
    "مطبخ": ["مطبخ", "مطابخ", "امريكان"],
    "دور": ["دور", "طابق", "ارضي", "اخير", "متكرر"],
    "بحرى": ["بحري", "بحرية", "واجهة بحرية"],
    "قبلى": ["قبلي", "قبلية"],
    "تشطيب": ["تشطيب", "سوبر لوكس", "الترا لوكس", "لوكس", "نص تشطيب", "محارة", "كامل التشطيب", "متشطبة"],
    "مفروش": ["مفروش", "مفروشة", "فرش"],
    "ايجار": ["ايجار", "إيجار", "للايجار", "مفروش", "سكن"],
    "بيع": ["بيع", "للبيع", "تمليك", "شراء"],
    "جامعه": ["جامعة", "جامعه", "الجامعة", "كلية", "كليات"],
    "هادى": ["هادئ", "هادئة", "هاديه", "هدوء", "منطقة هادية"],
    "فيو": ["فيو", "اطلالة", "إطلالة", "مفتوح", "علي الشارع", "على الشارع", "حديقة"],
    "اسانسير": ["اسانسير", "أسانسير", "مصعد", "مصاعد"],
    "جراج": ["جراج", "باركينج", "موقف سيارات"],
    "متر": ["متر", "م2", "متر مربع", "مساحة"],
}

# Reverse lookup dictionary for expansion
KEYWORD_TO_ROOT = {}
for root, variants in SYNONYMS.items():
    for v in variants:
        KEYWORD_TO_ROOT[v] = root


def normalize_arabic(text: str) -> str:
    """Normalize Arabic text by removing tashkeel, normalizing alef, teh marbuta, yaa, and digits."""
    if not text:
        return ""
    s = str(text).translate(ARABIC_EASTERN_DIGITS)
    s = TASHKEEL.sub("", s)
    s = TATWEEL.sub("", s)
    s = ALEF_VARIANTS.sub("ا", s)
    s = TEH_MARBUTA.sub("ه", s)
    s = YAA_VARIANTS.sub("ي", s)
    s = WAW_HAMZA.sub("و", s)
    s = YAA_HAMZA.sub("ي", s)
    # Collapse whitespace
    s = re.sub(r"\s+", " ", s).strip()
    return s.lower()


def extract_keywords(text: str) -> List[str]:
    """Extract normalized Arabic keywords from customer text."""
    if not text:
        return []
    clean = normalize_arabic(text)
    # Split into words (letters and numbers only)
    tokens = re.findall(r"[\w]+", clean)
    # Filter stopwords and short tokens (< 2 chars)
    stopwords = {"في", "من", "علي", "على", "الى", "إلى", "عايز", "عاوز", "بدي", "محتاج", "دور", "عن", "مع", "حدود", "او", "أو", "و"}
    return [t for t in tokens if len(t) >= 2 and t not in stopwords]


def expand_synonyms(token: str) -> Set[str]:
    """Expand an Arabic token to known Egyptian synonyms."""
    norm = normalize_arabic(token)
    expanded = {norm, token}
    root = KEYWORD_TO_ROOT.get(norm)
    if root and root in SYNONYMS:
        for v in SYNONYMS[root]:
            expanded.add(normalize_arabic(v))
            expanded.add(v)
    return expanded


def contains_egyptian_real_estate_terms(text: str) -> bool:
    """Return True if the text contains any identifiable Egyptian real-estate dialect terms or roots."""
    if not text:
        return False
    norm = normalize_arabic(text)
    for root, variants in SYNONYMS.items():
        if root in norm or any(normalize_arabic(v) in norm for v in variants):
            return True
    return False


def matches_arabic_text(pattern_words: List[str], target_text: str) -> bool:
    """Check if any pattern words or their Egyptian synonyms exist in target text."""
    if not pattern_words or not target_text:
        return False
    norm_target = normalize_arabic(target_text)
    for w in pattern_words:
        variants = expand_synonyms(w)
        if any(v in norm_target for v in variants if len(v) >= 2):
            return True
    return False
