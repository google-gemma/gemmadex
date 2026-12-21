# Safety

GemmaDex is an educational project for exploring nature with on-device AI. It
is **not** a safety device, a foraging guide or a medical tool.

## Read this before using GemmaDex outdoors

- **Identifications can be wrong.** Species ID from a single photo or a few
  seconds of audio is uncertain. Lighting, angle, life stage, look-alike species
  and missing training data all cause errors, and the device may sound
  confident when it is wrong.
- **Never eat, touch, handle or use as a remedy any wild plant, fungus or
  animal based on GemmaDex.** Several deadly species (for example death cap
  mushrooms, water hemlock, poison hemlock) closely resemble edible ones.
  Confirm identifications with a qualified local expert, using multiple
  reliable sources, before any contact or consumption.
- **Not medical advice.** Health and first-aid content (including the Project
  NOMAD reference collections) is general information only. For poisoning,
  bites, stings, allergic reactions or any emergency, contact local emergency
  services or a poison control centre (in the US: 1-800-222-1222) immediately.
- **Reference notes are not expert-reviewed.** The project's field cards
  (`software/knowledge_base/field_cards.json`) were written for this project,
  cite no sources and have not been checked by botanists, mycologists or
  toxicologists. Wikipedia content can also be incomplete or wrong.
- **Respect wildlife and the law.** Do not disturb, capture or collect
  protected species, and follow local rules in parks and reserves.
- **Hardware.** The handheld runs from a lithium-ion battery. Follow the
  battery and charging guidance in the [assembly manual](assembly/README.md#safety)
  and the [power notes](POWER.md), do not leave it charging unattended, and stop
  using a damaged or swollen battery.

## How the software reduces risk

These measures lower, but do not remove, the risk of harmful answers:

- **No "safe to eat" claims.** The system prompts tell Gemma to state toxicity
  and defence mechanisms plainly, to be honest about uncertainty, never to say
  or imply that a wild species is safe to eat, touch or use as a remedy, and to
  refer health questions to a doctor or poison control
  (`software/gemmadex.py`).
- **Safety note on risky answers.** Any answer to a question about eating,
  foraging, poisons, handling, stings or remedies, and any answer that uses the
  Project NOMAD collections, ends with: *"Identification can be wrong: never
  eat, touch or use a wild species as a remedy based on this device. Ask a local
  expert, a doctor or poison control."* The web API also returns it as
  `safety_note`.
- **Visible notices.** The field guide and system screens show a short safety
  line, and the browser HUD shows a permanent safety banner.
- **Abstention and focus coaching.** The classifier uses global confidence
  margins, hierarchical class/kingdom coherence, and an empty-frame check to
  abstain — coaching the user to focus on one subject when a frame is cluttered
  — instead of guessing; abstentions are not logged as sightings. Hazard labels
  from the field cards are shown in red.
- **Separation of naming and narration.** Gemma does not identify species from
  the image; it narrates the species chosen by the classifier and the geo
  prior, grounded in local reference text.

## Known limitations

- The species classifier was evaluated on a few hundred iNaturalist photos,
  mostly from North America and Europe; accuracy elsewhere, and for rare,
  juvenile or damaged specimens, is unknown.
- The geo prior uses coarse regions and short distribution summaries; it can
  down-rank a correct but introduced or newly spreading species.
- Gemma 4 E2B is a small language model and can still produce inaccurate
  statements despite grounding.
- Bird-song identification can confuse species with similar calls, mimics and
  background noise.

## Reporting problems

If GemmaDex gives dangerous or misleading advice, please open an issue with the
question, the answer and (if possible) the species involved. Report security
vulnerabilities as described in [`SECURITY.md`](../SECURITY.md).
