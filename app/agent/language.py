"""Which language the assistant should reply in after a tool call."""

import re

_ENGLISH = re.compile(r"\b(the|is|are|my|me|i|please|show|what|cancel|booking|flights?|from|and|yes)\b", re.I)
# Words and word starts that English and the other Latin-script languages don't have.
_UZBEK = re.compile(
    r"[og]['’‘ʻ`]|\b(va|bilan|uchun|kerak|iltimos|rahmat|salom|assalomu|nega|qachon|bugun|ertaga|kishi|odam|ekonom|biznes)\b"
    r"|\b(bron(im|ni|lash)|familiya|parvoz|reys|bekor|qil(ing|ish|a)|bormi|mumkinmi|toshkent)",
    re.I,
)
_NOT_LATIN = ("russian", "korean")


def _without_names_and_codes(text: str, last_name: str) -> str:
    """Drop the last name and anything with a digit. They say nothing about the language."""
    if last_name:
        text = re.sub(re.escape(last_name), " ", text, flags=re.I)
    return re.sub(r"\w*\d\w*", " ", text)


def pick_reply_language(declared: object, last_name: object, user_messages: list[str]) -> str | None:
    """Return the language the model declared, corrected if the user's letters contradict it.

    The model judged by the name: "Каримов" in an Uzbek chat made it Russian, "Smith"
    in a Korean sentence made it English, "Mueller" in an Uzbek one too. Returns None if there is nothing to go by.
    """
    # The model wrote this, and it goes into a system message: allow only a language name.
    if not isinstance(declared, str) or not re.fullmatch(r"[A-Za-z]{2,20}( [A-Za-z]{2,20})?", declared):
        return None

    last_name = last_name.strip() if isinstance(last_name, str) else ""
    if last_name:
        # During a name lookup a one-word message is most likely a name, maybe in other letters.
        user_messages = [m for m in user_messages if len(m.split()) > 1]
    texts = (_without_names_and_codes(text, last_name) for text in reversed(user_messages))
    text = next((t for t in texts if re.search(r"[^\W\d_]{2}", t)), None)
    if text is None:
        return declared

    if re.search(r"[가-힣]", text):
        return "Korean"
    if re.search(r"[а-яё]", text, re.I):
        # Other languages use these letters too, so only correct the impossible ones.
        return "Russian" if declared.lower() in ("english", "korean") else declared
    if _ENGLISH.search(text):
        return "English" if declared.lower() in _NOT_LATIN else declared
    if _UZBEK.search(text) or (re.search(r"[a-z]", text, re.I) and declared.lower() in _NOT_LATIN):
        return "Uzbek"
    return declared
