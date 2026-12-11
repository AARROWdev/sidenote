"""a control's name that carries a file path, a network path, an address or an e-mail is not written into a step's words."""
import steps

BS = chr(92)
BAD = [
    "1: C:" + BS + "Users" + BS + "person" + BS + "Documents" + BS + "statement.pdf",
    BS * 2 + "fileserver" + BS + "share" + BS + "report.xlsx",
    "https://bank.example/account",
    "www.example.com/login",
    "person@example.com",
    "%USERPROFILE%" + BS + "Desktop" + BS + "notes.txt",
    # paths and addresses that the first version let through
    "~" + BS + "Clients" + BS + "Acme" + BS + "contract.docx",
    "Desktop" + BS + "salaries.xlsx",
    "Finance/2026/salaries.xlsx",
    "C:salaries.xlsx",
    "OneDrive - Contoso" + BS + "HR" + BS + "notes.docx",
    "." + BS + "notes.txt",
    ".." + BS + "notes.txt",
    "/home/jane/payroll.csv [SSH: build01]",
    "192.168.10.5",
    "intranet.example.org/hr/payroll",
]
GOOD = ["Sign in", "Save", "Copy key", "Section 2: Settings"]


def test_names_with_a_path_an_address_or_an_email_are_not_step_words():
    assert [n for n in BAD if not steps.private_looking(n)] == []


def test_an_ordinary_name_is_still_a_step_word():
    assert [n for n in GOOD if steps.private_looking(n)] == []


def test_a_split_button_gives_only_its_kind():
    """a split button is a breadcrumb named after the folder it opens (the profile folder, a project folder): its name
    is never written into a step. Only the kind is."""
    import uia

    assert 50031 not in uia.LABEL_TYPES
