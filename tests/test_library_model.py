import time

import library_model as lm

NOW = time.mktime((2026, 11, 29, 12, 0, 0, 0, 0, -1))


def e(cid, title="", days_ago=0, tags=(), app="", text=""):
    return {"id": cid, "title": title, "created": NOW - days_ago * 86400, "tags": list(tags), "app": app, "text": text}


ENTRIES = [e("a", "Login page", 1, ["bug", "web"], "chrome", "click the button"), e("b", "Invoice", 40, ["finance"], "Code"),
           e("c", "", 400, [], "", "an old note about invoices")]


def test_facets_group_by_date_program_and_tag_with_counts():
    f = {facet: (label, n) for label, facet, n in lm.build_facets(ENTRIES, NOW)}
    assert f[lm.ALL][1] == 3 and f[("recent",)][1] == 1
    assert f[("date", 2026, 0)][1] == 2 and f[("date", 2026, 11)][1] == 1 and f[("date", 2025, 0)][1] == 1
    assert f[("app", "chrome")] == ("Program: chrome", 1) and f[("app", "")][0] == "Program: unknown"
    assert f[("tag", "bug")][1] == 1 and f[("untagged",)][1] == 1
    labels = [x[0] for x in lm.build_facets(ENTRIES, NOW)]
    assert labels.index("2026") < labels.index("    November") < labels.index("2025")  # newest first, months under their year


def test_filter_and_search_by_title_tag_program_and_note_words():
    ids = lambda facet=lm.ALL, q="": [x["id"] for x in lm.visible(ENTRIES, facet, q, NOW)]
    assert ids() == ["a", "b", "c"]
    assert ids(("tag", "finance")) == ["b"] and ids(("app", "chrome")) == ["a"] and ids(("untagged",)) == ["c"]
    assert ids(q="invoice") == ["b", "c"]  # a title and a note
    assert ids(q="chrome button") == ["a"]  # every word must be found, in any field
    assert ids(q="BUG") == ["a"] and ids(q="nothing here") == []
    assert ids(("date", 2026, 11), "login") == ["a"]
