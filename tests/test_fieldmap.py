"""The field map names only Gen2 columns that exist, and every column the
transform writes is accounted for in it."""
from farmer_profile import fieldmap as F


def test_every_named_gen2_column_exists(models):
    missing = []
    for (model, field), entry in F.SOURCE.items():
        for target in entry["targets"]:
            register, column = target.split(".")
            cls = getattr(models, f"G2PRegister{register}", None)
            if cls is None or column not in cls.__table__.columns and (register, column) not in F.NEWER:
                missing.append(f"{model}.{field} -> {target}")
    for register, column in F.TARGET:
        if column not in getattr(models, f"G2PRegister{register}").__table__.columns:
            missing.append(f"TARGET {register}.{column}")
    assert not missing, missing


def test_registers_exist(models):
    for register in F.REGISTERS:
        assert hasattr(models, f"G2PRegister{register}")


def test_unknown_field_is_unreviewed_and_odoo_field_is_technical():
    assert F.source_status("res.partner", "brand_new_field", ["g2p_ati"])["status"] == F.UNREVIEWED
    assert F.source_status("res.partner", "color", ["base"])["status"] == F.TECHNICAL
    assert F.source_status("res.partner", "given_name", ["g2p_ati"])["status"] == F.MIGRATED


def test_the_photo_is_set_after_the_load_and_never_written_over():
    """gen1-photos-to-garage's link step sets record_image_document_id after the load. The farmer
    rows a later run prepares hold it empty: delta.plan leaves AFTER columns as the registry has them."""
    sources = F.sources_of("Farmer", "record_image_document_id")
    assert ("res.partner", "image_1920") in sources
    assert F.target_status("Farmer", "record_image_document_id", sources)[0] == F.AFTER
    # migrate.py does not carry the photo: the report says so, and gen1-photos-to-garage's verify says which are linked
    assert F.SOURCE[("res.partner", "image_1920")]["status"] == F.NOT_YET


def test_a_rerun_never_writes_over_the_photo(models):
    from farmer_profile import delta
    assert "record_image_document_id" not in delta.plan(models.G2PRegisterFarmer.__tablename__)
