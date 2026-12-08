"""
A small, free, hand-authored local document corpus for Milestone 9 — a semantic
search engine built on Milestone 8's local embeddings.

Why hand-authored rather than downloaded: this project needs documents with a
KNOWN ground-truth category label so retrieval quality can be measured against
something real (precision@k against known-relevant documents), without a network
call to download and then separately label a public dataset. This is the same
discipline used for Milestone 8's 30-sentence corpus, scaled up here to 60
short "documents" (1-2 sentences each, more realistic as retrievable search
results than single bare sentences) across 6 topic categories, 10 documents
each.

Each `Document` also carries a handful of `queries` — realistic natural-language
search queries a user might type, paired with this document as the known
"relevant" answer. These power the precision@k / recall@k evaluation in
`scripts/evaluate_search.py` and `tests/test_search_engine.py`, the same way
Milestone 8's category labels powered its nearest-neighbor accuracy check.
"""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Document:
    doc_id: str
    category: str
    text: str
    # Natural-language queries a user might type whose single best answer is
    # this document. Used only for evaluation (ground truth), never for indexing.
    queries: tuple[str, ...] = field(default_factory=tuple)


DOCUMENTS: list[Document] = [
    # --- animals / pets (10) ---
    Document("an01", "animals", "Golden retrievers are friendly, loyal dogs that are easy to train and love spending time with families.", ("What dog breed is good for families?",)),
    Document("an02", "animals", "Cats spend most of the day sleeping, often curling up in sunny spots near windows.", ("Why do cats sleep so much?",)),
    Document("an03", "animals", "A veterinarian examined the injured bird's wing and splinted it before releasing it back into the wild.", ("How do vets treat an injured wild bird?",)),
    Document("an04", "animals", "Puppies need daily walks, socialization, and consistent training during their first year.", ("How much exercise does a new puppy need?",)),
    Document("an05", "animals", "A litter of kittens was born in the barn, and the farmer kept them warm with heating lamps.", ("Where might newborn kittens be found on a farm?",)),
    Document("an06", "animals", "Elephants communicate over long distances using low-frequency rumbles that travel through the ground.", ("How do elephants communicate with each other?",)),
    Document("an07", "animals", "Migratory birds fly thousands of miles each year, navigating using the sun, stars, and Earth's magnetic field.", ("How do birds know where to migrate?",)),
    Document("an08", "animals", "Dolphins use echolocation, emitting clicks and listening for the echoes to find fish in murky water.", ("How do dolphins find food underwater?",)),
    Document("an09", "animals", "Shelters across the country see a surge in abandoned pets after the holidays each year.", ("When do animal shelters get the most abandoned pets?",)),
    Document("an10", "animals", "Horses are social herd animals and can become anxious when separated from their companions.", ("Do horses get stressed when alone?",)),
    # --- cooking / food (10) ---
    Document("co01", "cooking", "Simmering tomato sauce for two hours deepens its flavor far more than a quick ten-minute boil.", ("How long should tomato sauce simmer for the best flavor?",)),
    Document("co02", "cooking", "A pinch of salt added to bread dough before baking strengthens the gluten and improves the crust.", ("Why add salt to bread dough?",)),
    Document("co03", "cooking", "Fresh basil and minced garlic are classic aromatics in Italian tomato-based recipes.", ("What aromatics go well in Italian tomato sauce?",)),
    Document("co04", "cooking", "Grilling vegetables until lightly charred brings out natural sugars and adds smoky flavor.", ("How do you get a smoky flavor on grilled vegetables?",)),
    Document("co05", "cooking", "Resting a steak for five minutes after cooking lets the juices redistribute instead of spilling out when cut.", ("Why should you rest meat after cooking it?",)),
    Document("co06", "cooking", "Sourdough starters rely on wild yeast and bacteria that need daily feeding with flour and water.", ("How do you maintain a sourdough starter?",)),
    Document("co07", "cooking", "Searing a cut of beef at high heat creates a browned crust through the Maillard reaction.", ("What causes browning when you sear meat?",)),
    Document("co08", "cooking", "Blanching vegetables briefly in boiling water then shocking them in ice water preserves their bright color.", ("How do you keep blanched vegetables bright green?",)),
    Document("co09", "cooking", "A roux of butter and flour is the base for many classic sauces like béchamel and gravy.", ("What is a roux used for in cooking?",)),
    Document("co10", "cooking", "Marinating chicken in an acidic mixture like lemon juice or yogurt tenderizes the meat and adds flavor.", ("Why marinate chicken before cooking it?",)),
    # --- space / astronomy (10) ---
    Document("sp01", "space", "The James Webb Space Telescope observes infrared light, letting it see through dust clouds that block visible light.", ("Why can the James Webb telescope see through dust clouds?",)),
    Document("sp02", "space", "Mars has a thin atmosphere composed mostly of carbon dioxide, making it far colder than Earth.", ("What is the atmosphere of Mars made of?",)),
    Document("sp03", "space", "A light-year measures distance, not time: it is how far light travels in one year.", ("Is a light-year a measure of time or distance?",)),
    Document("sp04", "space", "Black holes form when massive stars collapse under their own gravity after running out of nuclear fuel.", ("How do black holes form?",)),
    Document("sp05", "space", "The International Space Station orbits roughly 400 kilometers above Earth, completing an orbit every 90 minutes.", ("How often does the ISS orbit the Earth?",)),
    Document("sp06", "space", "Saturn's rings are made mostly of ice particles ranging from tiny grains to chunks the size of houses.", ("What are Saturn's rings made of?",)),
    Document("sp07", "space", "Solar flares release bursts of radiation that can disrupt satellite communication and power grids on Earth.", ("Can solar flares affect power grids on Earth?",)),
    Document("sp08", "space", "The Moon's gravity is about one-sixth of Earth's, which is why astronauts can jump so much higher there.", ("Why can astronauts jump higher on the Moon?",)),
    Document("sp09", "space", "A supernova is the explosive death of a massive star, briefly outshining an entire galaxy.", ("What happens when a massive star dies?",)),
    Document("sp10", "space", "Exoplanets are often detected indirectly by observing the slight dimming of a star as a planet passes in front of it.", ("How do astronomers detect planets around other stars?",)),
    # --- personal finance (10) ---
    Document("fi01", "finance", "An emergency fund covering three to six months of expenses protects against job loss or unexpected bills.", ("How much should an emergency fund cover?",)),
    Document("fi02", "finance", "Compound interest means your investment returns start earning their own returns over time.", ("What does compound interest mean for investing?",)),
    Document("fi03", "finance", "A diversified portfolio spreads risk across different asset classes like stocks, bonds, and real estate.", ("Why is diversification important in investing?",)),
    Document("fi04", "finance", "Paying off high-interest credit card debt first usually saves more money than investing extra cash.", ("Should I pay off credit card debt before investing?",)),
    Document("fi05", "finance", "A 401(k) employer match is essentially free money and should usually be captured before other investing goals.", ("Should I contribute enough to get my full 401k match?",)),
    Document("fi06", "finance", "Credit scores are influenced by payment history, credit utilization, and the length of credit history.", ("What factors affect your credit score?",)),
    Document("fi07", "finance", "A budget that tracks every dollar of income toward a specific job is often called zero-based budgeting.", ("What is zero-based budgeting?",)),
    Document("fi08", "finance", "Index funds track a market benchmark passively and typically charge much lower fees than actively managed funds.", ("Why do index funds usually have lower fees?",)),
    Document("fi09", "finance", "Renting can make more financial sense than buying in cities where home prices are extremely high relative to rent.", ("Is renting sometimes cheaper than buying a home?",)),
    Document("fi10", "finance", "A Roth IRA is funded with after-tax dollars, so qualified withdrawals in retirement are tax-free.", ("How are Roth IRA withdrawals taxed in retirement?",)),
    # --- sports (10) ---
    Document("sports01", "sports", "Marathon runners often hit a point called 'the wall' around mile twenty when glycogen stores run low.", ("Why do marathon runners hit 'the wall'?",)),
    Document("sports02", "sports", "In soccer, the offside rule prevents attackers from camping near the opponent's goal waiting for a pass.", ("What is the point of the offside rule in soccer?",)),
    Document("sports03", "sports", "Basketball's shot clock forces teams to attempt a shot within a set number of seconds, keeping the pace fast.", ("Why does basketball have a shot clock?",)),
    Document("sports04", "sports", "Tennis players towel off between points partly to reset their rhythm and manage nerves, not only for sweat.", ("Why do tennis players towel off between points?",)),
    Document("sports05", "sports", "Interval training alternates short bursts of intense effort with recovery periods to build both speed and endurance.", ("What is interval training good for?",)),
    Document("sports06", "sports", "Swimmers shave their body hair before major competitions to reduce drag in the water by a small but real amount.", ("Why do competitive swimmers shave before races?",)),
    Document("sports07", "sports", "A baseball pitcher's curveball breaks due to spin creating unequal air pressure on opposite sides of the ball.", ("Why does a curveball curve in baseball?",)),
    Document("sports08", "sports", "Cyclists draft behind one another in a pack to reduce wind resistance and conserve energy for later in a race.", ("Why do cyclists ride close together in a pack?",)),
    Document("sports09", "sports", "Strength training with progressive overload gradually increases weight or reps to keep muscles adapting.", ("What is progressive overload in strength training?",)),
    Document("sports10", "sports", "Proper hydration before, during, and after exercise helps regulate body temperature and prevent cramps.", ("How does hydration help prevent muscle cramps during exercise?",)),
    # --- technology (10) ---
    Document("te01", "technology", "A REST API exposes resources over HTTP using standard verbs like GET, POST, PUT, and DELETE.", ("What HTTP verbs does a REST API typically use?",)),
    Document("te02", "technology", "Containers package an application with its dependencies so it runs the same way across different machines.", ("Why use containers instead of installing dependencies directly?",)),
    Document("te03", "technology", "A vector database indexes high-dimensional embeddings so nearest-neighbor search stays fast even at large scale.", ("What is a vector database used for?",)),
    Document("te04", "technology", "Retrieval-augmented generation grounds a language model's answers in retrieved documents instead of only its training data.", ("What problem does retrieval-augmented generation solve?",)),
    Document("te05", "technology", "Unit tests check small pieces of code in isolation, while integration tests check that components work together.", ("What is the difference between unit tests and integration tests?",)),
    Document("te06", "technology", "A CI pipeline automatically runs tests and checks on every code change before it can be merged.", ("What does a CI pipeline do when code changes?",)),
    Document("te07", "technology", "Caching stores the result of an expensive computation so repeated requests can be served instantly instead of recomputed.", ("Why is caching useful for expensive computations?",)),
    Document("te08", "technology", "Horizontal scaling adds more machines to handle load, while vertical scaling adds more resources to one machine.", ("What is the difference between horizontal and vertical scaling?",)),
    Document("te09", "technology", "Structured logging records events as machine-readable fields instead of free-text strings, making them easier to search.", ("Why use structured logging instead of plain text logs?",)),
    Document("te10", "technology", "A model registry tracks which version of a trained model is deployed and allows rolling back to a previous version.", ("What does a model registry track?",)),
]


def get_documents_by_category(category: str) -> list[Document]:
    return [d for d in DOCUMENTS if d.category == category]


def all_categories() -> list[str]:
    seen: list[str] = []
    for d in DOCUMENTS:
        if d.category not in seen:
            seen.append(d.category)
    return seen


def evaluation_pairs() -> list[tuple[str, str]]:
    """(query, expected_doc_id) pairs flattened from every document's queries."""
    pairs: list[tuple[str, str]] = []
    for d in DOCUMENTS:
        for q in d.queries:
            pairs.append((q, d.doc_id))
    return pairs
