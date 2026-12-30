-- Index the opening without copying transcript bodies into a second content store.
CREATE VIEW dialogue_openings AS
SELECT rowid AS rowid, title, substr(content, 1, 4000) AS content, tags
FROM nodes WHERE kind='memory' AND subtype='context'
  AND (content GLOB '[[]user]*' OR content GLOB '[[]assistant]*');

CREATE VIRTUAL TABLE openings_fts USING fts5(
  title, content, tags, content=dialogue_openings, content_rowid=rowid,
  tokenize='porter unicode61'
);

INSERT INTO openings_fts(openings_fts) VALUES ('rebuild');

CREATE INDEX long_dialogues ON nodes(id)
WHERE valid_until IS NULL AND kind='memory' AND subtype='context'
  AND (content GLOB '[[]user]*' OR content GLOB '[[]assistant]*')
  AND length(content)>4000;

CREATE TRIGGER opening_insert AFTER INSERT ON nodes
WHEN new.kind='memory' AND new.subtype='context'
BEGIN
  INSERT INTO openings_fts(rowid,title,content,tags)
  SELECT rowid,title,content,tags FROM dialogue_openings WHERE rowid=new.rowid;
END;

CREATE TRIGGER opening_delete AFTER DELETE ON nodes
WHEN old.kind='memory' AND old.subtype='context'
  AND (old.content GLOB '[[]user]*' OR old.content GLOB '[[]assistant]*')
BEGIN
  INSERT INTO openings_fts(openings_fts,rowid,title,content,tags)
  VALUES('delete',old.rowid,old.title,substr(old.content,1,4000),old.tags);
END;

CREATE TRIGGER opening_update AFTER UPDATE OF title,content,tags,kind,subtype ON nodes
WHEN old.subtype='context' OR new.subtype='context'
BEGIN
  INSERT INTO openings_fts(openings_fts,rowid,title,content,tags)
  SELECT 'delete',old.rowid,old.title,substr(old.content,1,4000),old.tags
  WHERE old.kind='memory' AND old.subtype='context'
    AND (old.content GLOB '[[]user]*' OR old.content GLOB '[[]assistant]*');
  INSERT INTO openings_fts(rowid,title,content,tags)
  SELECT rowid,title,content,tags FROM dialogue_openings WHERE rowid=new.rowid;
END;

-- Bound the mixed-archive check even when all active rows are dialogues.
CREATE INDEX non_dialogues ON nodes(1) WHERE valid_until IS NULL AND
  (kind!='memory' OR subtype IS NOT 'context' OR content IS NULL OR
  (content NOT GLOB '[[]user]*' AND content NOT GLOB '[[]assistant]*'));
