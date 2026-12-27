# Audit recipes

Use `linx sql` against the Crawl you want to inspect.

## Pages with an exact query parameter

Find Pages whose recorded URL includes `id=7`, anywhere in the query.
The surrounding ampersands match a whole name and value, including the first
or last pair. Replace `id=7` with the pair to find, as it appears in
`url_query`. A parameter removed by the Crawl's `--strip-params` is absent
from the recorded Page address.

```sql
SELECT address
FROM pages
WHERE instr('&' || url_query || '&', '&id=7&') > 0
ORDER BY address
LIMIT 100
```

## Error Pages and their inlinks

```sql
SELECT DISTINCT bad.address, bad.status_code, source.address AS link_from
FROM pages AS bad
LEFT JOIN links AS l ON l.target_url_id = bad.url_id AND l.type = 'hyperlink'
LEFT JOIN pages AS source ON source.url_id = l.source_url_id
WHERE bad.status_code BETWEEN 400 AND 599
ORDER BY bad.address, link_from
LIMIT 100
```

## Indexable Pages missing a title or meta description

```sql
SELECT address, title_1, meta_description_1
FROM pages
WHERE indexability = 'indexable'
  AND (coalesce(title_1, '') = '' OR coalesce(meta_description_1, '') = '')
ORDER BY address
LIMIT 100
```

## Non-Indexable Pages and their reasons

```sql
SELECT address, indexability_status
FROM pages
WHERE indexability = 'non_indexable'
ORDER BY address
LIMIT 100
```

## Largest Pages

```sql
SELECT address, size_bytes
FROM pages
WHERE size_bytes IS NOT NULL
ORDER BY size_bytes DESC, address
LIMIT 20
```

## Internal redirect targets

```sql
SELECT original.url, target.url AS redirect_to
FROM urls AS original
JOIN urls AS target ON target.id = original.redirect_url_id
WHERE original.is_internal = 1
ORDER BY original.url
LIMIT 100
```

## URLs with an X-Robots-Tag response header

```sql
SELECT u.url, json_extract(h.value, '$[1]') AS value
FROM response_headers AS r
JOIN urls AS u ON u.id = r.url_id, json_each(r.headers) AS h
WHERE lower(json_extract(h.value, '$[0]')) = 'x-robots-tag'
ORDER BY u.url, value
LIMIT 100
```

## URLs a Rule affects during a Crawl

Look up the enabled Rule recorded for this Crawl.
`linx sql "SELECT reproduce_sql FROM rules WHERE id = '<rule-id>' AND enabled = 1" --crawl <id>`
If no row is returned, stop. A disabled Rule's SQL can match URLs that Issues omits.
Review the returned query before running it.
Run that query with `linx sql <reviewed-sql> --crawl <id>` using the running Crawl's id.
