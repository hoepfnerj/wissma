"""Application language (one for the whole installation, set by the admin).

Only texts generated on the server live here: page titles, API error
messages, CSV export, the options of a quick true/false round. All other UI
texts are in static/i18n.js. The current language is stored in the
`settings` table and handed to the pages as <html lang="..">.
"""

LANGUAGES = {"de": "Deutsch", "en": "English"}
DEFAULT_LANGUAGE = "de"

MESSAGES: dict[str, dict[str, str]] = {
    "de": {
        "app.name": "wissma",
        "page.admin": "wissma · Verwaltung",
        "page.teacher": "wissma · Lehrkraft",
        "page.teacher_short": "wissma Lehrkraft",
        "page.loading": "Lädt …",
        "page.offline": "Verbindung wird wiederhergestellt …",
        "err.unauthorized": "Nicht autorisiert",
        "err.device_unknown": "Gerät unbekannt",
        "err.course_not_found": "Kurs nicht gefunden",
        "err.set_not_found": "Fragensammlung nicht gefunden",
        "err.lesson_not_found": "Stunde nicht gefunden",
        "err.course_name": "Bitte Fach/Klasse oder einen Namen angeben.",
        "err.join_code": "Diesen Kurs-Code gibt es nicht.",
        "err.setup_code": "Code ungültig oder abgelaufen.",
        "err.language": "Unbekannte Sprache.",
        "live.no_question": "Keine Frage angegeben.",
        "live.no_text": "Die Frage hat keinen Text.",
        "live.option_count": "Eine Frage braucht 2 bis 6 Antworten.",
        "live.no_correct": "Die richtige Antwort fehlt.",
        "live.unknown_cmd": "Unbekannter Befehl.",
        "tf.true": "Wahr",
        "tf.false": "Falsch",
        "set.copy_suffix": "(Kopie)",
        "csv.course": "Kurs",
        "csv.date": "Datum",
        "csv.round": "Runde",
        "csv.question": "Frage",
        "csv.correct_answer": "Richtige Antwort",
        "csv.nickname": "Nickname",
        "csv.answer": "Antwort",
        "csv.answer_text": "Antworttext",
        "csv.correct": "Richtig",
        "csv.seconds": "Antwortzeit (s)",
        "csv.no_answer": "keine Antwort",
        "csv.yes": "ja",
        "csv.no": "nein",
        "csv.quick_abcd": "Schnellfrage A–D",
        "csv.quick_tf": "Schnellfrage Wahr/Falsch",
        "csv.date_format": "%d.%m.%Y %H:%M",
        "csv.decimal": ",",
        "csv.delimiter": ";",
    },
    "en": {
        "app.name": "wissma",
        "page.admin": "wissma · Administration",
        "page.teacher": "wissma · Teacher",
        "page.teacher_short": "wissma Teacher",
        "page.loading": "Loading …",
        "page.offline": "Reconnecting …",
        "err.unauthorized": "Not authorized",
        "err.device_unknown": "Unknown device",
        "err.course_not_found": "Course not found",
        "err.set_not_found": "Question set not found",
        "err.lesson_not_found": "Lesson not found",
        "err.course_name": "Please enter subject/class or a name.",
        "err.join_code": "This course code does not exist.",
        "err.setup_code": "Code invalid or expired.",
        "err.language": "Unknown language.",
        "live.no_question": "No question given.",
        "live.no_text": "The question has no text.",
        "live.option_count": "A question needs 2 to 6 answers.",
        "live.no_correct": "The correct answer is missing.",
        "live.unknown_cmd": "Unknown command.",
        "tf.true": "True",
        "tf.false": "False",
        "set.copy_suffix": "(copy)",
        "csv.course": "Course",
        "csv.date": "Date",
        "csv.round": "Round",
        "csv.question": "Question",
        "csv.correct_answer": "Correct answer",
        "csv.nickname": "Nickname",
        "csv.answer": "Answer",
        "csv.answer_text": "Answer text",
        "csv.correct": "Correct",
        "csv.seconds": "Answer time (s)",
        "csv.no_answer": "no answer",
        "csv.yes": "yes",
        "csv.no": "no",
        "csv.quick_abcd": "Quick question A–D",
        "csv.quick_tf": "Quick question True/False",
        "csv.date_format": "%Y-%m-%d %H:%M",
        "csv.decimal": ".",
        "csv.delimiter": ",",
    },
}


class I18n:
    """Holds the current language (cached; persisted in the settings table)."""

    def __init__(self, db):
        self.db = db
        row = db.one("SELECT value FROM settings WHERE key='language'")
        lang = row["value"] if row else DEFAULT_LANGUAGE
        self.lang = lang if lang in LANGUAGES else DEFAULT_LANGUAGE

    def set_language(self, lang: str) -> None:
        if lang not in LANGUAGES:
            raise ValueError(lang)
        self.db.run("INSERT INTO settings(key, value) VALUES('language', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value=excluded.value", lang)
        self.lang = lang

    def t(self, key: str) -> str:
        return MESSAGES[self.lang].get(key) or MESSAGES[DEFAULT_LANGUAGE].get(key, key)
