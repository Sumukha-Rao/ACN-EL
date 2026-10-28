import pytest
from backend.database import Database
from experiments.scenarios import configuration


@pytest.fixture
def db(tmp_path):
    database=Database(tmp_path/'test.sqlite3')
    database.catalog(configuration('normal'))
    return database
