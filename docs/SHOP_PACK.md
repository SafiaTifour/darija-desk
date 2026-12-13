# Shop pack format

One deployment serves one shop pack. A pack is a directory that is validated as
a whole and imported in one transaction.

```
my-shop/
  shop.yaml        # identity, hours, contact, tone, wilayas, categories
  products.csv     # id, name_fr, name_ar, category, price_dzd, stock, description
  deliveries.csv   # wilaya, zone (A/B/C), fee_dzd, eta_days
  faq.yaml         # list of {id, question, answer, tags}
  policies/        # one markdown file per policy (delivery, payment, returns, ...)
```

The two reference packs are `shops/sample-electronics` and
`shops/sample-clothing`; the evals run pack-neutral cases on both.

## shop.yaml

| Field | Rule |
| --- | --- |
| `name`, `hours`, `contact` | required, at most 200 characters except `name` (80) |
| `tone_notes` | required, at most 300 characters |
| `wilayas_served` | 1–100 short labels |
| `categories` | 1–10 unique lowercase slugs (`phones`, `clothing`, ...) |
| `default_delivery` | zone, fee and ETA for wilayas missing from the table |

## Limits

Pydantic rejects the pack when any limit is exceeded, when a control or
zero-width character appears in a text field, when an id is not a lowercase slug
(`^[a-z0-9][a-z0-9:_-]{0,39}$`), when a category is not a lowercase slug, when a
price is outside 0–1 000 000 DZD, or when a file exceeds 1 MB. Policies are
markdown capped at 8 KB each. A pack holds at most 500 products and 200 FAQ
entries.

## Import

```bash
darijadesk import-shop shops/sample-clothing
darijadesk import-shop shops/big-pack --skip-invalid --report rejected.json
```

Strict mode fails on the first invalid row and changes nothing. `--skip-invalid`
imports valid rows atomically, writes the rejected rows with their reasons to the
report path, and prints a summary. `darijadesk seed` is the shortcut that imports
a pack plus the synthetic customers, orders and FAQs.

The import computes a pack hash; turns record it in `shop_pack_hash`, so traces
show which pack answered. `make report` and the evals read the same active pack.

## Search and synonyms

Product text is normalized (Arabic and French diacritics, case, spacing) and
indexed with SQLite FTS5. A small synonym table maps Darija, Arabizi and French
terms (`telephone`, `portable`, `accessoires`, `vêtement`, ...) to pack
categories. A category word with no literal match lists that category instead of
answering "not found".

## Deliberately unsupported

- Uploading or editing a pack from a web UI; import is a CLI operation.
- Multi-tenancy: one database and one active pack per deployment.
- PDF or document ingestion; policies are markdown files.
- Live connection to a real order system; orders are seed data for this demo.
- Product images, variants above one row per product, and per-customer pricing.
