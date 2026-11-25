"""A notice whose category table is printed as panels side by side ("# CATEGORY TITLE" twice in the header):
each panel read top to bottom, left first; numbers start categories, "-" lines are sub-categories, capitals
are groups, other lines continue the line above; a footnote across the page ends the table. Synthetic
words, laid out as pdfplumber gives them; no client data."""

from tendersure.categories import _panel_categories, _panels


def _words(lines):
    """(x0, top, text) per line -> pdfplumber-like words, split on spaces."""
    out = []
    for x0, top, text in lines:
        x = x0
        for t in text.split():
            out.append({"text": t, "x0": x, "x1": x + 5 * len(t), "top": top, "bottom": top + 8})
            x += 5 * len(t) + 3
    return out


PAGE = _words([
    (40, 10, "NOTICE 2027-2028"),                       # above the table: never read
    (41, 50, "# CATEGORY TITLE"), (440, 50, "# CATEGORY TITLE"),
    (200, 60, "GENERAL"), (600, 60, "HOSPITALITY"),
    (36, 70, "1 Supply of Office Stationery"), (435, 70, "3 Supply of Grocery Items"),
    (36, 80, "2 Provision of Translation services (English, Amharic"), (466, 80, "- Ground Coffee"),
    (60, 90, "and sign language)"), (466, 90, "- Tea Leaves and"),
    (200, 100, "ICT"), (480, 100, "Tea Bags"),
    (36, 110, "10 Provision of cloud services"), (600, 110, "ENGINEERING (CONSULTANCY)"),
    (435, 120, "11 Provision of Interior Design"),
    (35, 140, "N.B. Participation is not a guarantee"), (480, 140, "for future business. Amref reserves"),
])


def test_the_panels_are_read_left_then_right():
    cats = _panel_categories(_panels(PAGE), "AAA", "2027")
    got = [(c.number, c.group, c.description, c.sub_categories) for c in cats]
    assert got == [
        (1, "GENERAL", "Supply of Office Stationery", []),
        (2, "GENERAL", "Provision of Translation services (English, Amharic and sign language)", []),
        (10, "ICT", "Provision of cloud services", []),
        (3, "HOSPITALITY", "Supply of Grocery Items", ["Ground Coffee", "Tea Leaves and Tea Bags"]),
        (11, "ENGINEERING (CONSULTANCY)", "Provision of Interior Design", []),     # the footnote is not part of it
    ]
    assert {c.client for c in cats} == {"AAA"} and {c.version for c in cats} == {"2027"}


def test_a_table_with_one_header_is_not_a_panel_table():
    assert _panels(_words([(41, 50, "# CATEGORY DESCRIPTION SUB-CATEGORY"), (36, 70, "1 Supply of Paper")])) == []
