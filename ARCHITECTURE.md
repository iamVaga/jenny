# Architecture

The browser posts CSV and mapping metadata to a local Python HTTP service. The engine validates and normalizes records, checks them using Decimal arithmetic and stores the original bytes, normalized records and versioned check results in SQLite. An import transaction compares the prior workspace snapshot and inserts the new snapshot atomically. Review decisions use an append-only table.

The same engine handles baseline and revised uploads. A new snapshot triggers a full recomputation. Check evidence references the physical line on which each CSV record ends, including records spanning several lines.
