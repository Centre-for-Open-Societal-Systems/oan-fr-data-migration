"""export on a made-up Gen1 database (TEST_PG, as the repository's tests/db use): where each photo is read from, which
farmers are taken, and Odoo's 1024 copy for a person with no original (--resized-when-no-original)."""
import argparse
import csv
import hashlib
import io
import json
import os

import pytest

psycopg2 = pytest.importorskip("psycopg2")
Image = pytest.importorskip("PIL.Image")

from gen1_photos.source import export  # noqa: E402

TEST_PG = os.environ.get("TEST_PG")
pytestmark = pytest.mark.skipif(not TEST_PG, reason="no TEST_PG (a PostgreSQL to make the test database in)")
DB = "gen1_photos_test"


def jpeg(width, height, colour=(200, 120, 40)):
    buf = io.BytesIO()
    Image.new("RGB", (width, height), colour).save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def gen1(tmp_path, monkeypatch):
    """An empty Gen1 database with the two tables export reads, and an Odoo filestore folder."""
    admin = psycopg2.connect(f"{TEST_PG} dbname=postgres")
    admin.autocommit = True
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    admin.cursor().execute(f"CREATE DATABASE {DB}")
    conn = psycopg2.connect(f"{TEST_PG} dbname={DB}")
    conn.autocommit = True
    conn.cursor().execute("""
        CREATE TABLE res_partner (id integer PRIMARY KEY, farmer_id varchar, is_registrant boolean, is_group boolean,
                                  active boolean);
        CREATE TABLE ir_attachment (id serial PRIMARY KEY, res_model varchar, res_field varchar, res_id integer,
                                    mimetype varchar, checksum varchar, store_fname varchar, db_datas bytea,
                                    write_date timestamp DEFAULT now())""")
    monkeypatch.setenv("SOURCE_DSN", f"{TEST_PG} dbname={DB}")
    filestore = tmp_path / "filestore"
    filestore.mkdir()
    yield conn, filestore
    conn.close()
    admin.cursor().execute(f"DROP DATABASE IF EXISTS {DB} WITH (FORCE)")
    admin.close()


def person(conn, pid, active=True, group=False):
    conn.cursor().execute("INSERT INTO res_partner VALUES (%s, %s, true, %s, %s)", (pid, f"FR-{pid}", group, active))


def photo(conn, filestore, pid, field, content, in_db=False):
    """An attachment as Odoo writes it: in the filestore (ab/<sha1>) or in the database, with its SHA-1."""
    sha1 = hashlib.sha1(content).hexdigest()
    store_fname = None
    if not in_db:
        store_fname = f"{sha1[:2]}/{sha1}"
        (filestore / sha1[:2]).mkdir(exist_ok=True)
        (filestore / store_fname).write_bytes(content)
    conn.cursor().execute(
        "INSERT INTO ir_attachment (res_model, res_field, res_id, mimetype, checksum, store_fname, db_datas) "
        "VALUES ('res.partner', %s, %s, 'image/jpeg', %s, %s, %s)",
        (field, pid, sha1, store_fname, psycopg2.Binary(content) if in_db else None))


def run_export(tmp_path, filestore, **flags):
    run = tmp_path / f"run-{len(list(tmp_path.glob('run-*')))}"
    run.mkdir()
    a = argparse.Namespace(**{"filestore": str(filestore) if filestore else None, "ids": None, "limit": None,
                              "resized_when_no_original": False, **flags})
    code = export(a, run)
    manifest = {int(r["partner_id"]): r for r in csv.DictReader(open(run / "manifest.csv", encoding="utf-8"))}
    return code, manifest, json.loads((run / "summary.json").read_text())["export"], run


def test_photos_are_read_from_the_filestore_and_the_database(gen1, tmp_path):
    """Gen1 production keeps every photo in the filestore; staging keeps them in the database."""
    conn, filestore = gen1
    original = jpeg(1920, 1080)
    for pid in (1, 2, 3, 4):
        person(conn, pid, active=pid != 4)                    # 4: archived, loaded ARCHIVED, so taken too
    person(conn, 5, group=True)                               # a household: not a person
    photo(conn, filestore, 1, "image_1920", original)
    photo(conn, filestore, 1, "image_1024", jpeg(1024, 576))  # a resized copy beside the original: not taken
    photo(conn, filestore, 2, "image_1920", jpeg(800, 600, (10, 20, 30)), in_db=True)
    photo(conn, filestore, 4, "image_1920", jpeg(640, 480))
    photo(conn, filestore, 5, "image_1920", jpeg(640, 480))
    code, manifest, summary, _ = run_export(tmp_path, filestore)
    assert code == 0 and sorted(manifest) == [1, 2, 4]
    assert [manifest[p]["stored_in"] for p in (1, 2, 4)] == ["filestore", "db", "filestore"]
    assert manifest[1]["original_size"] == str(len(original))  # the original, byte for byte
    assert (summary["from_filestore"], summary["from_db"], summary["from_resized_copy"]) == (2, 1, 0)


def test_without_the_filestore_its_photos_are_not_read(gen1, tmp_path):
    conn, filestore = gen1
    person(conn, 1)
    photo(conn, filestore, 1, "image_1920", jpeg(640, 480))
    code, manifest, summary, run = run_export(tmp_path, None)
    assert code == 1 and manifest == {}
    issues = list(csv.DictReader(open(run / "issues.csv", encoding="utf-8")))
    assert [(r["partner_id"], r["issue"]) for r in issues] == [("1", "no_data")]
    assert "no --filestore" in issues[0]["detail"]


def test_a_person_with_no_original_takes_the_1024_copy_only_when_asked(gen1, tmp_path):
    conn, filestore = gen1
    person(conn, 1)
    person(conn, 2)
    photo(conn, filestore, 1, "image_1920", jpeg(1920, 1080))
    photo(conn, filestore, 1, "image_1024", jpeg(1024, 576))
    copy = jpeg(1024, 576, (1, 2, 3))
    photo(conn, filestore, 2, "image_1024", copy)             # Odoo's copy, and no original
    photo(conn, filestore, 2, "image_128", jpeg(128, 72))
    _, manifest, summary, run = run_export(tmp_path, filestore)
    assert sorted(manifest) == [1] and summary["from_resized_copy"] == 0 and not (run / "resized.csv").exists()
    _, manifest, summary, run = run_export(tmp_path, filestore, resized_when_no_original=True)
    assert sorted(manifest) == [1, 2] and summary["from_resized_copy"] == 1
    assert manifest[2]["original_size"] == str(len(copy))     # the 1024 copy, byte for byte
    assert manifest[1]["original_size"] != str(len(jpeg(1024, 576)))  # the original still wins for 1
    assert [r["partner_id"] for r in csv.DictReader(open(run / "resized.csv", encoding="utf-8"))] == ["2"]
