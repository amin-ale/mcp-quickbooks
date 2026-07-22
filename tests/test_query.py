from __future__ import annotations

from mcp_quickbooks import query as q


def test_escape_literal_neutralizes_quotes():
    assert q.escape_literal("O'Brien") == "O\\'Brien"
    assert q.escape_literal("a\\b") == "a\\\\b"


def test_build_query_paginates_and_bounds():
    statement = q.build_query("invoice", start_position=0, max_results=5000)
    assert "SELECT * FROM Invoice" in statement
    assert "STARTPOSITION 1" in statement
    assert "MAXRESULTS 1000" in statement


def test_customer_conditions_use_prefix_and_active():
    conditions = q.customer_conditions(name_contains="Aur", active=False)
    assert "DisplayName LIKE 'Aur%'" in conditions
    assert "Active = false" in conditions


def test_invoice_conditions_inject_safely():
    conditions = q.invoice_conditions(doc_number="10'42")
    assert conditions == ["DocNumber = '10\\'42'"]


def test_build_query_composes_conditions():
    statement = q.build_query("customer", conditions=q.customer_conditions(email="a@b.example"))
    assert "WHERE PrimaryEmailAddr = 'a@b.example'" in statement
