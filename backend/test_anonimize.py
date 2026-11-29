from anonymize import Anonymizer
from chat_parser import parse_chat


def make(raw):
    return Anonymizer(parse_chat(raw))


RAW = (
    "12/10/24, 4:00 pm - Rahul Sharma: hello\n"
    "12/10/24, 4:01 pm - Priya: hi\n"
    "12/10/24, 4:02 pm - +91 98765 43210: hey\n"
)


def test_phone_numbers_are_hidden():
    a = make(RAW)
    assert a.anonymize("call 98765 43210 today") == "call [PHONE] today"
    assert a.anonymize("call +91 91234 56789") == "call [PHONE]"
    assert a.anonymize("mention @919876543210 please") == "mention @[PHONE] please"
    assert a.anonymize("call 9876543210.") == "call [PHONE]."


def test_dates_and_short_numbers_are_kept():
    a = make(RAW)
    assert a.anonymize("due 12/10/2024 at 4:30, room 204") == "due 12/10/2024 at 4:30, room 204"


def test_emails_are_hidden():
    a = make(RAW)
    assert a.anonymize("mail me at rahul.s@gmail.com") == "mail me at [EMAIL]"


def test_sender_names_become_people():
    a = make(RAW)
    assert a.anonymize("Priya said hi") == "Person 2 said hi"
    assert a.anonymize("priya said hi") == "Person 2 said hi"       # case-insensitive
    assert a.anonymize("Rahul Sharma said") == "Person 1 said"       # full name
    assert a.anonymize("ask Rahul") == "ask Person 1"                # first name too


def test_names_inside_longer_words_are_kept():
    a = make(RAW)
    assert a.anonymize("Priyanka is here") == "Priyanka is here"


def test_phone_number_sender_is_hidden():
    a = make(RAW)
    assert a.anonymize("+91 98765 43210 sent notes") == "Person 3 sent notes"


def test_ambiguous_first_names_are_not_guessed():
    a = make("12/10/24, 4:00 pm - Rahul Sharma: a\n12/10/24, 4:01 pm - Rahul Verma: b\n")
    assert a.anonymize("Rahul said") == "Rahul said"
    assert a.anonymize("Rahul Verma said") == "Person 2 said"


def test_restore_puts_real_names_back():
    a = make(RAW)
    assert a.restore("Person 2 said Person 1 will bring it") == "Priya said Rahul Sharma will bring it"


def test_restore_handles_person_10_and_unknown_numbers():
    raw = "".join(f"12/10/24, 4:{i:02d} pm - Student{chr(65 + i)}: x\n" for i in range(11))
    a = make(raw)
    assert a.restore("Person 10 and Person 1") == "StudentJ and StudentA"
    assert a.restore("Person 99") == "Person 99"


def test_empty_chat_does_not_crash():
    a = Anonymizer([])
    assert a.anonymize("hello 98765 43210") == "hello [PHONE]"
    assert a.restore("Person 1") == "Person 1"