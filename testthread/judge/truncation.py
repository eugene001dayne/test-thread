"""An answer the model stopped writing because it reached its output limit must say so, not look finished."""

CUT_OFF_NOTE = " […cut off: the judge model reached its output limit]"


def mark_if_cut_off(text, cut_off):
    return text.rstrip() + CUT_OFF_NOTE if cut_off else text
