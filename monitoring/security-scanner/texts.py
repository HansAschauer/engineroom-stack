"""Every sentence the scanner sends, per language. A pair is (singular, plural), chosen by n."""

ENGLISH = {
    "critical": "critical", "high": "high", "medium": "medium", "low": "low",
    "public": "reachable from outside", "login": "behind the login", "internal": "internal only",
    "app": "{service} app {app}", "group": "{program} {version} on {server}", "host": "host",
    "exploited": ", already being exploited", "unclear": ", version unclear: please check",
    "fixed_in": " – fixed in {fix}", "no_fix": " – no fix named",
    "release": "{version} is out. The release notes say whether it closes any holes.",
    "reboot": ("Restart needed, for at least {n} day", "Restart needed, for at least {n} days"),
    "docker": "Update for Docker is waiting: {packages}",
    "packages": ("{n} package update is waiting", "{n} package updates are waiting"),
    "unsupported": "no longer maintained", "support_ended": "support ended on {date}", "support_ends": "support ends on {date}",
    "not_compared": " – version not compared",
    "more": "… and {n} more", "more_programs": "… and {n} more programs (complete list in the journal)",
    "more_journal": "… and {n} more (complete list in the journal)",
    "exploited_title": "Please check today: already being exploited",
    "exploited_text": "I could not find out whether our version is affected.",
    "open_title": ("{n} urgent hole still open, plus new findings", "{n} urgent holes still open, plus new findings"),
    "open_text": "The urgent ones came as their own message. The findings here are not urgent.",
    "check_title": "Nothing urgent known, but something to check",
    "check_text": "Under \"Please check\" it is open whether our version is affected. The rest can wait.",
    "calm_title": "Nothing urgent, new findings",
    "calm_text": "No known serious hole can be reached from outside, and none is known to be exploited.",
    "incomplete": " (incomplete)",
    "incomplete_text": ("Careful: {n} source did not answer just now, so the picture is incomplete.",
                        "Careful: {n} sources did not answer just now, so the picture is incomplete."),
    "section_check": "Please check", "section_update": "Update when convenient",
    "section_wait": "No update yet, wait", "section_plan": "Plan ahead",
    "holes": ("1 hole, level {severity}, {exposure}", "{n} holes, highest level {severity}, {exposure}"),
    "newer": " → {fix} or newer", "without_fix": " ({n} without a named fix)",
    "urgent_title": "Security hole: {group}",
    "public_title": "Security message", "public_text": "Please look at your own messages.",
    "silent_title": "Security check has gaps", "silent_text": "No answer for more than a day from:",
    "alive_title": "Security check is running",
    "alive_text": "{answered} sources checked, {failed} without an answer.\nOpen: {urgent} urgent, {other} others.",
    "unwatched": "Not checked: {names}",
}

GERMAN = {
    "critical": "kritisch", "high": "hoch", "medium": "mittel", "low": "niedrig",
    "public": "von außen erreichbar", "login": "hinter der Anmeldung", "internal": "nur intern erreichbar",
    "app": "{service}-App {app}", "group": "{program} {version} auf {server}", "host": "Server",
    "exploited": ", wird bereits ausgenutzt", "unclear": ", Version unklar: bitte prüfen",
    "fixed_in": " – behoben in {fix}", "no_fix": " – kein Fix genannt",
    "release": "{version} ist da. Ob es Lücken schließt, steht in den Release Notes.",
    "reboot": ("Neustart nötig, seit mindestens {n} Tag", "Neustart nötig, seit mindestens {n} Tagen"),
    "docker": "Update für Docker wartet: {packages}",
    "packages": ("{n} Paket-Update wartet", "{n} Paket-Updates warten"),
    "unsupported": "wird nicht mehr gepflegt", "support_ended": "Pflege endete am {date}", "support_ends": "Pflege endet am {date}",
    "not_compared": " – Version nicht geprüft",
    "more": "… und {n} weitere", "more_programs": "… und {n} weitere Programme (vollständig im Journal)",
    "more_journal": "… und {n} weitere (vollständig im Journal)",
    "exploited_title": "Bitte heute prüfen: wird bereits ausgenutzt",
    "exploited_text": "Ob unsere Version betroffen ist, konnte ich nicht feststellen.",
    "open_title": ("Noch {n} dringende Lücke offen, dazu neue Hinweise", "Noch {n} dringende Lücken offen, dazu neue Hinweise"),
    "open_text": "Die dringenden kamen als eigene Meldung. Die Hinweise hier sind nicht dringend.",
    "check_title": "Nichts Dringendes bekannt, aber etwas zu prüfen",
    "check_text": "Bei „Bitte prüfen“ ist offen, ob unsere Version betroffen ist. Der Rest hat Zeit.",
    "calm_title": "Nichts Dringendes, neue Hinweise",
    "calm_text": "Keine bekannte schwere Lücke ist von außen erreichbar, und keine wird nachweislich ausgenutzt.",
    "incomplete": " (unvollständig)",
    "incomplete_text": ("Achtung: {n} Quelle hat gerade nicht geantwortet, das Bild ist also unvollständig.",
                        "Achtung: {n} Quellen haben gerade nicht geantwortet, das Bild ist also unvollständig."),
    "section_check": "Bitte prüfen", "section_update": "Bei Gelegenheit aktualisieren",
    "section_wait": "Noch kein Update, abwarten", "section_plan": "Einplanen",
    "holes": ("1 Lücke, höchste Stufe {severity}, {exposure}", "{n} Lücken, höchste Stufe {severity}, {exposure}"),
    "newer": " → {fix} oder neuer", "without_fix": " ({n} ohne genannten Fix)",
    "urgent_title": "Sicherheitslücke: {group}",
    "public_title": "Sicherheitsmeldung", "public_text": "Bitte die eigenen Meldungen ansehen.",
    "silent_title": "Sicherheitsprüfung lückenhaft", "silent_text": "Seit über einem Tag keine Antwort von:",
    "alive_title": "Sicherheitsprüfung läuft",
    "alive_text": "{answered} Quellen geprüft, {failed} ohne Antwort.\nOffen: {urgent} dringend, {other} weitere.",
    "unwatched": "Ohne Prüfung: {names}",
}

LANGUAGES = {"en": ENGLISH, "de": GERMAN}
_current = ENGLISH


def use(language: str) -> None:
    global _current
    _current = LANGUAGES[language]


def t(name: str, **values) -> str:
    text = _current[name]
    if isinstance(text, tuple):
        text = text[0 if values["n"] == 1 else 1]
    return text.format(**values)
