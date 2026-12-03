"""What link decides for each photo, and what verify says of it: no database or Garage needed."""
from gen1_photos.link import GEN2_BUCKET, LINKED, OUT_OF_SCOPE, STATUSES, TO_RESOLVE, decide, from_issues, map_row, verify_one
from gen1_photos.manifest import HEADER, Photo, gen2_ids, read_manifest, row_of, write_csv

KEY = "farmer-profile/photo/9.jpg"


def photo(pid=9, key=KEY, size=4694, md5="a" * 32):
    farmer, doc = gen2_ids(pid)
    return Photo(partner_id=pid, farmer_id="FR-0000000009", attachment_id=172, gen2_farmer_id=farmer, document_id=doc,
                 object_key=key, file=f"photos/{key}" if key else "", content_type="image/jpeg" if key else "",
                 size=size if key else 0, md5=md5 if key else "", sha256="b" * 64 if key else "", stored_in="db",
                 was_base64=False, odoo_write_date="2026-11-30T15:00:00",
                 original_key=f"farmer-profile/photo-original/{pid}.webp",
                 original_file=f"photos/farmer-profile/photo-original/{pid}.webp", original_content_type="image/webp",
                 original_size=9000, original_md5="c" * 32, original_sha256="d" * 64,
                 width=300 if key else 0, height=400 if key else 0)


def run(p=None, garage=None, migrated=None, farmers=None, docs=None, by_key=None):
    p = p or photo()
    row = map_row(p, "photos-x")
    garage = {KEY: (4694, "a" * 32)} if garage is None else garage
    migrated = {p.partner_id: p.gen2_farmer_id} if migrated is None else migrated
    farmers = {p.gen2_farmer_id: ("FR-0000000009", None)} if farmers is None else farmers
    action = decide(row, garage, migrated, farmers, docs or {}, by_key or {})
    return row, action


def test_every_status_is_described_once():
    assert set(STATUSES) == {LINKED, *OUT_OF_SCOPE, *TO_RESOLVE} and len(STATUSES) == len(set(STATUSES))


def test_a_photo_is_linked_to_its_farmer():
    row, action = run()
    assert row["status"] == LINKED and action == (True, True)
    assert row["functional_record_id"] == "FR-0000000009" and row["garage_bucket"] == GEN2_BUCKET == "documents"
    assert row["gen2_document_id"] == gen2_ids(9)[1] and row["garage_key"] == KEY


def test_a_rerun_writes_nothing_new():
    p = photo()
    row, action = run(farmers={p.gen2_farmer_id: ("FR-0000000009", p.document_id)},
                      docs={p.document_id: (KEY, "documents")}, by_key={KEY: p.document_id})
    assert row["status"] == LINKED and action == (False, False)


def test_a_document_already_there_only_needs_the_link():
    p = photo()
    row, action = run(docs={p.document_id: (KEY, "documents")}, by_key={KEY: p.document_id})
    assert row["status"] == LINKED and action == (False, True)


def test_cannot_shrink_gets_no_photo():
    row, action = run(photo(key=""))
    assert row["status"] == "no_gen2_photo" and action == (False, False) and row["garage_key"] is None


def test_a_farmer_not_migrated_is_not_linked():
    assert run(migrated={})[0]["status"] == "not_migrated"
    assert run(farmers={})[0]["status"] == "not_migrated"


def test_another_gen2_id_is_not_linked():
    row, _ = run(migrated={9: "someone-else"})
    assert row["status"] == "id_mismatch" and "someone-else" in row["note"]


def test_an_object_missing_or_different_in_garage_is_not_linked():
    assert run(garage={})[0]["status"] == "missing"
    assert run(garage={KEY: (4694, "e" * 32)})[0]["status"] == "differs"
    assert run(garage={KEY: (1, "a" * 32)})[0]["status"] == "differs"


def test_a_photo_set_in_gen2_is_kept():
    p = photo()
    row, action = run(farmers={p.gen2_farmer_id: ("FR-0000000009", "gen2-photo")})
    assert row["status"] == "kept_gen2" and action == (False, False) and "gen2-photo" in row["note"]


def test_a_photo_set_in_gen2_is_kept_whatever_state_ours_is_in():
    """Nothing to resolve for a farmer whose Gen2 photo is kept: ours is never linked."""
    p = photo()
    gen2_photo = {p.gen2_farmer_id: ("FR-0000000009", "gen2-photo")}
    assert run(farmers=gen2_photo, garage={})[0]["status"] == "kept_gen2"
    assert run(farmers=gen2_photo, garage={KEY: (1, "a" * 32)})[0]["status"] == "kept_gen2"
    assert run(farmers=gen2_photo, by_key={KEY: "other"})[0]["status"] == "kept_gen2"
    assert run(farmers=gen2_photo, docs={p.document_id: ("elsewhere.jpg", "documents")})[0]["status"] == "kept_gen2"


def test_a_key_or_id_used_by_another_document_is_not_linked():
    p = photo()
    assert run(by_key={KEY: "other"})[0]["status"] == "key_taken"
    assert run(docs={p.document_id: ("elsewhere.jpg", "documents")})[0]["status"] == "doc_differs"
    assert run(docs={p.document_id: (KEY, "default")})[0]["status"] == "doc_differs"


def test_photos_the_export_could_not_read_are_listed(tmp_path):
    write_csv(tmp_path / "issues.csv", [(104, "FR-104", 7, "checksum_mismatch", "stored 0, read 1"),
                                        (9, "", 172, "cannot_shrink", "in the manifest already"),
                                        (110, "", 8, "cannot_shrink", "")],
              ["partner_id", "farmer_id", "attachment_id", "issue", "detail"])
    rows = from_issues(tmp_path, {9}, "photos-x")
    assert [(r["partner_id"], r["status"], r["note"]) for r in rows] == [(104, "not_exported", "checksum_mismatch: stored 0, read 1")]
    assert rows[0]["gen2_internal_record_id"] == gen2_ids(104)[0]


def test_verify():
    p = photo()
    farmers = {p.gen2_farmer_id: ("FR-0000000009", p.document_id)}
    docs = {p.document_id: (KEY, "documents")}
    garage = {KEY: (4694, "a" * 32)}
    assert verify_one(p, farmers, docs, garage, LINKED, True)["result"] == "PASS"
    bad = verify_one(p, {p.gen2_farmer_id: ("FR", None)}, {}, {}, None, True)
    assert bad["result"] == "FAIL"
    for problem in ("record_image_document_id is empty", "no g2p_registry_documents row", "not in Garage",
                    "photo_map status missing"):
        assert problem in bad["problems"]
    kept = verify_one(p, {p.gen2_farmer_id: ("FR", "gen2-photo")}, {}, garage, "kept_gen2", True)
    assert kept["result"] == "KEPT"
    assert verify_one(p, {p.gen2_farmer_id: ("FR", "gen2-photo")}, docs, garage, LINKED, True)["result"] == "FAIL"
    assert verify_one(photo(key=""), {}, {}, {}, "no_gen2_photo", True)["result"] == "NO_PHOTO"
    assert "2 MB" in verify_one(photo(size=3 * 1024 * 1024), farmers, docs, {KEY: (3 * 1024 * 1024, "a" * 32)},
                                LINKED, True)["problems"]


def test_the_manifest_is_unchanged(tmp_path):
    """link reads manifests written before it existed, and read_manifest needs every column: they stay as they were."""
    assert HEADER == ["partner_id", "farmer_id", "attachment_id", "gen2_farmer_id", "document_id", "object_key", "file",
                      "content_type", "size", "md5", "sha256", "stored_in", "was_base64", "odoo_write_date",
                      "original_key", "original_file", "original_content_type", "original_size", "original_md5",
                      "original_sha256", "width", "height"]
    p = photo()
    write_csv(tmp_path / "manifest.csv", [row_of(p)], HEADER)
    assert read_manifest(tmp_path) == [p]
