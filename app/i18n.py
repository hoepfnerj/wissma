"""Languages: every school has its own (schools.language, set by the admin).

The administration page is independent of that: its language is chosen on
the page itself (stored in the browser) and sent along as `X-Lang`. German is
the fallback where no school is known (e.g. a student iPad that has not
joined a course yet).

Only texts generated on the server live here: page titles, API error
messages, CSV export, the options of a quick true/false round. All other UI
texts are in web/src/i18n/ (de.ts, en.ts); the pages get the language of the
school from the server.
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
        "err.other_lesson_running": "Es läuft bereits eine andere Stunde: {name}",
        "err.students_busy": "Einige Schüler sind noch mit der Stunde einer anderen Lehrkraft verbunden.",
        "err.join_locked": "Dieser Kurs nimmt gerade keine neuen Schüler auf.",
        "err.course_full": "Dieser Kurs ist voll.",
        "err.too_many": "Zu viele Versuche. Bitte warte ein paar Minuten.",
        "err.setup_code": "Code ungültig oder abgelaufen.",
        "err.language": "Unbekannte Sprache.",
        "err.name_missing": "Bitte einen Namen angeben.",
        "err.school_exists": "Eine Schule mit diesem Namen gibt es schon.",
        "err.school_not_found": "Schule nicht gefunden.",
        "err.year_end": "Ungültiges Datum.",
        "err.course_end": "Bitte ein gültiges Enddatum für den Kurs angeben.",
        "err.course_end_past": "Das Kursende darf nicht in der Vergangenheit liegen.",
        "err.school_not_empty": "Die Schule hat noch Lehrkräfte. Bitte zuerst die Lehrkräfte löschen.",
        "err.recovery_invalid": "Diesen Wiederherstellungscode gibt es nicht.",
        "err.student_not_found": "Schüler nicht gefunden.",
        "err.ai_off": "Die KI-Funktion ist auf diesem Server nicht eingerichtet.",
        "err.ai_busy": "Die KI ist gerade ausgelastet. Bitte in einer Minute noch einmal versuchen.",
        "err.ai_config": "Die KI ist falsch eingerichtet (API-Key oder Tarif). Bitte die Administration informieren.",
        "err.ai_failed": "Die KI hat keine brauchbaren Fragen geliefert. Bitte noch einmal versuchen.",
        "live.no_question": "Keine Frage angegeben.",
        "live.no_text": "Die Frage hat keinen Text.",
        "live.option_count": "Eine Frage braucht 2 bis 6 Antworten.",
        "live.no_correct": "Die richtige Antwort fehlt.",
        "live.unknown_cmd": "Unbekannter Befehl.",
        "live.board_while_open": "Die Rangliste kann nicht eingeblendet werden, während eine Frage läuft.",
        "tf.true": "Richtig",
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
        "csv.quick_tf": "Schnellfrage Richtig/Falsch",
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
        "err.other_lesson_running": "Another lesson is already running: {name}",
        "err.students_busy": "Some students are still connected to another teacher's lesson.",
        "err.join_locked": "This course is not accepting new students right now.",
        "err.course_full": "This course is full.",
        "err.too_many": "Too many attempts. Please wait a few minutes.",
        "err.setup_code": "Code invalid or expired.",
        "err.language": "Unknown language.",
        "err.name_missing": "Please enter a name.",
        "err.school_exists": "A school with this name already exists.",
        "err.school_not_found": "School not found.",
        "err.year_end": "Invalid date.",
        "err.course_end": "Please enter a valid end date for the course.",
        "err.course_end_past": "The end of the course must not be in the past.",
        "err.school_not_empty": "The school still has teachers. Please delete the teachers first.",
        "err.recovery_invalid": "This recovery code does not exist.",
        "err.student_not_found": "Student not found.",
        "err.ai_off": "The AI feature is not set up on this server.",
        "err.ai_busy": "The AI is busy right now. Please try again in a minute.",
        "err.ai_config": "The AI is not set up correctly (API key or plan). Please tell the administrator.",
        "err.ai_failed": "The AI did not return usable questions. Please try again.",
        "live.no_question": "No question given.",
        "live.no_text": "The question has no text.",
        "live.option_count": "A question needs 2 to 6 answers.",
        "live.no_correct": "The correct answer is missing.",
        "live.unknown_cmd": "Unknown command.",
        "live.board_while_open": "The leaderboard cannot be changed while a question is running.",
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
    """Server-side texts in the language of a school."""

    lang = DEFAULT_LANGUAGE  # where no school is known (e.g. a device that has not joined a course)

    def t(self, key: str, lang: str | None = None) -> str:
        """Text in `lang` (a school's language); unknown or missing: the default language."""
        lang = lang if lang in LANGUAGES else self.lang
        return MESSAGES[lang].get(key) or MESSAGES[DEFAULT_LANGUAGE].get(key, key)

    def translator(self, lang: str | None):
        """`t` bound to one language, to hand to code that doesn't know about languages."""
        return lambda key: self.t(key, lang)
