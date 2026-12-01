from edition.catalog import get_release_record
from edition.manifest import decode_manifest


def read_release(db, release):
    return decode_manifest(get_release_record(db, release))
