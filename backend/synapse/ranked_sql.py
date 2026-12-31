"""Rank only identifiers and scores, then fetch the winning authorized revisions."""

from sqlalchemy import text

RANKED = text("""
    WITH scored AS MATERIALIZED (
        SELECT DISTINCT ON(v.resource_id) v.resource_id, v.revision,
          CASE WHEN :lexical THEN ts_rank_cd(v.terms,to_tsquery('english',:words),32)::double precision
           + CASE WHEN r.issue_number=ANY(CAST(:numbers AS text[])) THEN 1 ELSE 0 END ELSE 0 END AS lexical,
          CASE WHEN :dense THEN 1-(v.embedding <=> CAST(:embedding AS vector)) ELSE 0 END AS semantic
        FROM resource_versions v
        JOIN resources r ON (r.org,r.id)=(v.org,v.resource_id)
        WHERE v.org=:org ORDER BY v.resource_id, v.revision DESC
    ), winners AS MATERIALIZED (
        SELECT *,
          CASE WHEN lexical>0 THEN 1.0::float/(10+row_number() OVER (ORDER BY lexical DESC, resource_id)) ELSE 0 END +
          CASE WHEN semantic>0 THEN 1.0::float/(10+row_number() OVER (ORDER BY semantic DESC NULLS LAST, resource_id)) ELSE 0 END
          AS score FROM scored WHERE lexical>0 OR semantic>0
        ORDER BY score DESC,resource_id LIMIT :k
    )
    SELECT r.id,r.location,r.external_id,r.provider,r.source_uri,
      v.revision,v.title,v.body,v.occurred_at,coalesce(v.source_updated_at,v.occurred_at) AS source_updated_at,
      v.author,v.assertions,w.lexical,w.semantic,w.score
    FROM winners w JOIN resource_versions v USING(resource_id,revision)
      JOIN resources r ON (r.org,r.id)=(v.org,v.resource_id)
    WHERE v.org=:org ORDER BY w.score DESC,r.id
""")
