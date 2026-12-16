import pytest
from hypothesis import settings

settings.register_profile("fuelroute", derandomize=True, deadline=None, database=None)
settings.load_profile("fuelroute")


@pytest.fixture(scope="session")
def django_db_setup(django_db_setup, django_db_blocker):
    from django.core.management import call_command
    from django.db import connection

    with django_db_blocker.unblock():
        existing = set(connection.introspection.table_names())
        if "fuelroute_cache" not in existing:
            call_command("createcachetable", verbosity=0)
