from notes.editor import read_cues, store_cue_selections
from score.occurrences import index_occurrences


def transfer_cues(db, parent, child):
    if child.parent != parent.id:
        raise ValueError('invalid_revision_parent')
    selections = read_cues(db, parent.id)
    positions = index_occurrences(child.performance)
    for cue in selections:
        if not set(cue.members).issubset(positions):
            raise ValueError('lost_selected_occurrence')
    store_cue_selections(db, child.id, selections)
