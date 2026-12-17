# Field cards (`field_cards.json`)

`field_cards.json` holds 54 short reference cards for common, mostly North American,
plants, fungi, birds, insects and other animals (common and scientific name,
family, status, a toxicity label, safety and foraging notes, field marks, calls).
GemmaDex uses them to ground Gemma's narration and the offline Q&A fallback.

**Provenance.** The cards were written for this project (Apache-2.0) as
reference notes. They use a schema.org `Taxon`-style JSON layout keyed by
lower-case scientific name. They are not an export of any external database.

> [!WARNING]
> **The cards have not been reviewed by a botanist, mycologist, toxicologist or
> other qualified expert, and they cite no sources.** Toxicity and edibility
> notes can be incomplete or wrong, and look-alike species can be deadly. Never
> use these cards, or anything GemmaDex says, to decide whether to eat, touch or
> treat anything. See [`docs/SAFETY.md`](../../docs/SAFETY.md).

Contributions that add citations to authoritative sources (for example regional
poison-control centres, extension services or peer-reviewed field guides) are
welcome; please keep the existing keys:

| Key | Meaning |
|---|---|
| `commonName`, `scientificName`, `family`, `category` | Identity |
| `ecologicalStatus` | Native / introduced / invasive, conservation status |
| `toxicity` | Short hazard label (for example `DEADLY TOXIC`) |
| `safety`, `foragingNote` | Human-safety notes (cautionary; never a "safe to eat" guarantee) |
| `diagnosticTraits`, `vocalTraits`, `survivalLore` | Field marks, calls and natural history |
| `habit` | Coarse growth form or animal group used by the UI filters |

Override the file location with `GEMMADEX_FIELD_CARDS=/path/to/cards.json`.
