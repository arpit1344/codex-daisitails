CREATE TABLE IF NOT EXISTS video_visitors (
    slug TEXT NOT NULL,
    visitor TEXT NOT NULL,
    views INTEGER NOT NULL DEFAULT 0,
    last_view_day TEXT,
    reaction INTEGER NOT NULL DEFAULT 0 CHECK (reaction IN (-1, 0, 1)),
    PRIMARY KEY (slug, visitor)
) WITHOUT ROWID;

CREATE TABLE IF NOT EXISTS video_activity (
    slug TEXT NOT NULL,
    visitor TEXT NOT NULL,
    opens INTEGER NOT NULL DEFAULT 0,
    play_clicks INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (slug, visitor)
) WITHOUT ROWID;
