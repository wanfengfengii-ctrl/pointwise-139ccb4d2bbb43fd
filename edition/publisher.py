from edition.catalog import insert_release, set_current_release
from edition.manifest import freeze_manifest
from notes.proof import read_proof
from score.revisions import read_revision


def issue_edition(db, revision):
    draft = read_revision(db, revision)
    manifest = freeze_manifest(draft, read_proof(db, draft.id))
    release = insert_release(db, manifest.encode())
    set_current_release(db, release)
    return release, manifest
