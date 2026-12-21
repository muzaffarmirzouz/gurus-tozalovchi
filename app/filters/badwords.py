"""
O'zbekcha va ruscha keng tarqalgan haqoratli/so'kinish so'zlari ro'yxati.
Bu ro'yxat to'liq emas - /addword va /removeword buyruqlari orqali
har bir guruh o'zining qo'shimcha so'zlarini qo'sha oladi.

Diqqat: so'zlar oddiy matn ko'rinishida saqlanadi, lekin tekshiruvda
harflar orasiga qo'yilgan belgilar (masalan "б.л.я", "х_у_й") va lotin-krill
almashtirishlar (masalan "0" -> "o", "3" -> "e") ham hisobga olinadi.
"""

import re

# Asosiy (yadro) so'zlar - o'zak shaklda, keng tarqalgan yozilishlari bilan
BASE_BAD_WORDS = [
    # o'zbekcha
    "jalab", "kotak", "qotoq", "qotaq", "kot", "amma qotoq", "sikish",
    "sikiq", "siktir", "sik", "chuchuk", "kesak", "gandon", "gandon bola",
    "onangni", "onani", "onaxotin", "padar", "padarla'nat", "padarlanat",
    "ahmoq eshak", "eshshak", "eshak", "junjib", "ablah", "qanjiq",
    "iflos", "harom", "kaltak yeg", "sigir emgan", "sigiremgan",
    "bo'q", "boq yegan", "sassiq og'iz",
    # ruscha
    "blyat", "blya", "suka", "pidor", "pidr", "huy", "xuy", "hui",
    "pizda", "pizdec", "pizdets", "ebat", "ebal", "ebu", "eblan",
    "muda", "mudak", "govno", "chmo", "tvar", "svoloch", "kozel",
    "dolbo", "urod", "gnida", "shluha", "shlyuha", "manda",
    "eban", "ebla", "ublyud", "ublyudok", "zalupa", "prostitut",
    # o'zbekcha qo'shimcha (lotin va krill yozilishlari bir xil tekshiriladi)
    "fohisha", "kaltak", "ahmoq", "lanat", "sukmas", "sukma",
]

# Krill -> lotin harflari. Matnning ikkala yozuvi ham bir xil tekshirilishi uchun
# so'zlar va matn avval lotinga o'giriladi.
_CYR_TO_LAT = {
    "а": "a", "б": "b", "в": "v", "г": "g", "ғ": "g", "д": "d", "е": "e",
    "ё": "yo", "ж": "j", "з": "z", "и": "i", "й": "y", "к": "k", "қ": "q",
    "л": "l", "м": "m", "н": "n", "о": "o", "ў": "o", "ө": "o", "п": "p",
    "р": "r", "с": "s", "т": "t", "у": "u", "ф": "f", "х": "h", "ҳ": "h",
    "ц": "s", "ч": "ch", "ш": "sh", "щ": "sh", "ъ": "", "ы": "i", "ь": "",
    "э": "e", "ю": "yu", "я": "ya",
}

# Lotin yozuvidagi o'xshash belgilar (raqam/simvol bilan almashtirish)
_LEET = {"0": "o", "3": "e", "1": "i", "@": "a", "$": "s", "5": "s", "7": "t", "8": "b"}


def _normalize(text: str) -> str:
    """Matnni tekshiruv uchun soddalashtiradi:
    - kichik harfga o'tkazish;
    - krill harflarni lotinga o'girish (ikkala yozuv bir xil tekshiriladi);
    - raqam/simvol bilan almashtirishlarni tiklash (0->o, 3->e, @->a ...);
    - apostrof, bo'shliq, nuqta, emoji va boshqa har qanday belgilarni olib
      tashlash ("s.u.k.a", "с у к а", "s-u-k-a" -> "suka");
    - bir xil harflarning takrorlanishini qisqartirish ("sukkkaaa" -> "suka")."""
    text = text.lower()
    text = "".join(_CYR_TO_LAT.get(ch, ch) for ch in text)
    text = "".join(_LEET.get(ch, ch) for ch in text)
    # harf va raqam bo'lmagan barcha belgilarni olib tashlaymiz
    text = re.sub(r"[^a-z0-9]", "", text)
    # 3+ takrorlangan harfni bittaga tushiramiz
    text = re.sub(r"(.)\1{2,}", r"\1", text)
    return text


def contains_bad_word(text: str, extra_words: list[str] | None = None) -> str | None:
    """Matnda haqoratli so'z topilsa, o'sha so'zni qaytaradi; aks holda None."""
    if not text:
        return None
    normalized = _normalize(text)
    words = list(BASE_BAD_WORDS) + [w.lower() for w in (extra_words or [])]
    for word in words:
        w_norm = _normalize(word)
        if len(w_norm) >= 3 and w_norm in normalized:
            return word
    return None
