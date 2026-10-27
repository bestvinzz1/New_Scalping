"""Shared table styling for positive and negative percentage values."""


def _signed_color(value):
    try:
        number = float(value)
    except (TypeError, ValueError):
        return ""

    if number > 0:
        return "background-color: #dcfce7; color: #166534; font-weight: 600;"
    if number < 0:
        return "background-color: #fee2e2; color: #991b1b; font-weight: 600;"
    return ""


def style_signed_columns(frame, columns):
    """Return a Styler with green positive and red negative numeric cells."""
    visible_columns = [column for column in columns if column in frame.columns]
    return frame.style.map(_signed_color, subset=visible_columns)
