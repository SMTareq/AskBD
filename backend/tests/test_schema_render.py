from app.db.schema import Column, Table, render_schema


def sample() -> list[Table]:
    return [
        Table(
            "orders",
            [
                Column("id", "integer", False, primary_key=True),
                Column("customer_id", "integer", False, references="customers.id"),
                Column("status", "text", False, values=["cancelled", "delivered"]),
                Column("note", "text", True),
            ],
            row_count=2000,
        )
    ]


def test_render_has_table_and_row_count():
    assert "Table orders (2000 rows)" in render_schema(sample())


def test_render_marks_keys_and_nullable():
    text = render_schema(sample())
    assert "id integer PK" in text
    assert "customer_id integer -> customers.id" in text
    assert "note text nullable" in text


def test_render_lists_allowed_values():
    assert "status text {cancelled, delivered}" in render_schema(sample())
