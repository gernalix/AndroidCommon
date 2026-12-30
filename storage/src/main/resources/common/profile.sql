CREATE TABLE local_identity(
                    singleton INTEGER PRIMARY KEY CHECK(singleton=1), product TEXT NOT NULL,
                    profile TEXT NOT NULL, name TEXT NOT NULL, generation INTEGER NOT NULL CHECK(generation>=0));
CREATE TABLE local_history(
                    id TEXT PRIMARY KEY NOT NULL, recorded_at_ms INTEGER NOT NULL CHECK(typeof(recorded_at_ms)='integer'), description TEXT NOT NULL);
CREATE INDEX history_time ON local_history(recorded_at_ms DESC, id);
CREATE TABLE local_settings(name TEXT PRIMARY KEY NOT NULL, value TEXT NOT NULL);
CREATE TABLE local_documents(
            id TEXT PRIMARY KEY NOT NULL, name TEXT NOT NULL, mime TEXT NOT NULL,
            bytes INTEGER NOT NULL CHECK(bytes>=0), digest BLOB NOT NULL CHECK(length(digest)=32));
CREATE TABLE local_document_parts(
            document TEXT NOT NULL REFERENCES local_documents(id) ON DELETE CASCADE,
            part INTEGER NOT NULL CHECK(part>=0), content BLOB NOT NULL CHECK(length(content) BETWEEN 1 AND 131072),
            PRIMARY KEY(document,part));
