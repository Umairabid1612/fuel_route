import pytest
from django.db import connection


@pytest.mark.django_db
def test_physical_location_uses_gist_index():
    with connection.cursor() as cur:
        cur.execute(
            """
            EXPLAIN (FORMAT TEXT)
            SELECT id FROM stations_physicallocation
            WHERE ST_DWithin(
                coordinates,
                ST_SetSRID(ST_MakePoint(-96.0, 41.25), 4326)::geography,
                1609.34
            )
            """
        )
        plan = "\n".join(row[0] for row in cur.fetchall())
    assert "Index" in plan or "Bitmap" in plan