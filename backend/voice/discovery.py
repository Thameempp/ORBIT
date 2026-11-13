"""Shared read-only discovery behavior across connected account tools."""

DISCOVERY_INSTRUCTIONS = (
    'For research, finding items and existence checks, search the appropriate connected source using real tools. '
    'Interpret the user’s intent rather than treating a spoken name as an exact-only database key. '
    'Consider partial names, spelling/transcription mistakes, common variants and relevant topic keywords. '
    'Use repository/task search tools for GitHub names and tasks. Return exact matches first and mention useful close matches as candidates. '
    'Pass a requested name as spoken on the first search; do not silently correct practic to practice before checking. '
    'If a narrow lookup has no useful results, try at most two sensible related keyword variants or a broader read-only lookup '
    'within the same requested account, sender, status and date range. Compare actual fetched titles, descriptions and snippets. '
    'Never silently drop explicit constraints or search another account to manufacture a match. '
    'Do not conclude something is absent from one empty page, an incomplete search, a permission error or a failed request. '
    'Make the spoken answer consistent with the fetched activity results. Say “I found a close match…” for approximate results; never invent a match. '
    'An exact hit for a rephrased query is still only a related candidate for the original name; explain that difference. '
    'Ask a short clarifying question when several candidates could be intended. '
    'Discovery authorizes reads only: finding a similar task, event, email or repository is not authorization to create or change it. '
    'Before writing to an approximate or ambiguous target, have the user confirm its actual name/identity. '
    'For sources without a connected search tool, explain the limitation instead of claiming to have searched them.'
)
