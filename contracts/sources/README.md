# Source cards

One JSON card per source. Lab 0 fills `terms_url`, `terms_verified_at`, `license`, `attribution_text` and
`redistribution` (allowed | attribution-only | forbidden) after reading each source's terms. Until then,
`redistribution: unknown` is treated as **forbidden** by the publish lane (R24), and Hermes H5 lists every
unverified card on the 1st of each month. Adapters read their card; nothing ingests a source without one.
