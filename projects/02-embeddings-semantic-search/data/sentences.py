"""
A small, free, hand-authored local text dataset used to test embedding quality.

Why hand-authored rather than downloaded: Milestone 8 only needs a corpus with a
KNOWN ground truth of which sentences are semantically related, so embedding quality
can actually be checked against something (same-category sentences should land close
together; different-category sentences should land far apart). A downloaded dataset
would need its own labeling pass to get that ground truth, so writing ~30 short,
clearly-categorized sentences directly is simpler, free, needs no network call, and
is exactly as "real" a test corpus as a downloaded one for this purpose.

Five topic categories, six sentences each. Within a category, sentences are
paraphrases / closely related statements about the same topic (not identical
wording), so a good embedding has to capture meaning, not just shared vocabulary.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class LabeledSentence:
    text: str
    category: str


CORPUS: list[LabeledSentence] = [
    # --- animals / pets ---
    LabeledSentence("The dog chased the ball across the yard.", "animals"),
    LabeledSentence("My cat sleeps on the windowsill every afternoon.", "animals"),
    LabeledSentence("Puppies need regular walks and plenty of exercise.", "animals"),
    LabeledSentence("The veterinarian examined the injured bird's wing.", "animals"),
    LabeledSentence("A litter of kittens was born in the barn last week.", "animals"),
    LabeledSentence("Golden retrievers are known for being friendly and loyal.", "animals"),
    # --- cooking / food ---
    LabeledSentence("She simmered the tomato sauce for two hours.", "cooking"),
    LabeledSentence("Add a pinch of salt before baking the bread dough.", "cooking"),
    LabeledSentence("The recipe calls for fresh basil and minced garlic.", "cooking"),
    LabeledSentence("He grilled the vegetables until they were slightly charred.", "cooking"),
    LabeledSentence("Whisk the eggs and sugar until the mixture turns pale.", "cooking"),
    LabeledSentence("The chef plated the risotto with a drizzle of olive oil.", "cooking"),
    # --- space / astronomy ---
    LabeledSentence("The telescope captured a faint image of a distant galaxy.", "space"),
    LabeledSentence("Astronauts conducted a spacewalk to repair the solar panel.", "space"),
    LabeledSentence("Mars has two small moons named Phobos and Deimos.", "space"),
    LabeledSentence("The rocket's second stage separated cleanly after launch.", "space"),
    LabeledSentence("Astronomers detected a new exoplanet orbiting a red dwarf star.", "space"),
    LabeledSentence("The space station orbits Earth roughly every ninety minutes.", "space"),
    # --- sports ---
    LabeledSentence("The striker scored a goal in the final minute of the match.", "sports"),
    LabeledSentence("She trains every morning before her tennis tournament.", "sports"),
    LabeledSentence("The marathon runner kept a steady pace through the hills.", "sports"),
    LabeledSentence("The basketball team practiced free throws after the loss.", "sports"),
    LabeledSentence("His serve was clocked at over a hundred miles per hour.", "sports"),
    LabeledSentence("The coach called a timeout to reset the team's defense.", "sports"),
    # --- technology ---
    LabeledSentence("The new laptop ships with a faster processor and more memory.", "technology"),
    LabeledSentence("Engineers deployed a patch to fix the server outage.", "technology"),
    LabeledSentence("The app crashes whenever the camera permission is denied.", "technology"),
    LabeledSentence("A software update improved the phone's battery life.", "technology"),
    LabeledSentence("The startup raised funding to scale its cloud infrastructure.", "technology"),
    LabeledSentence("Developers wrote unit tests to catch the regression early.", "technology"),
]

ALL_TEXTS: list[str] = [s.text for s in CORPUS]
ALL_CATEGORIES: list[str] = [s.category for s in CORPUS]
