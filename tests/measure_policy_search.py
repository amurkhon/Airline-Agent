"""
Measures the real policy search: is the right section in the top 5?
Not a unittest. Needs the indexed development database and a Gemini key (embeddings only: 92, and the free tier allows 100 a minute).
Run: python -m tests.measure_policy_search

MIN_SIMILARITY was chosen with the TUNING questions. The result that counts is that of TEST,
which must not be used for choosing it.
"""
import asyncio

from sqlalchemy import func, select

from app.db.database import async_session, engine
from app.models import PolicyChunk
from app.services import policy_service
from app.services.embeddings import embed

TUNING = [
    ("How heavy can my suitcase be in economy?", "Checked baggage allowance"),
    ("Can I bring a power bank?", "Items that are not allowed"),
    ("What do I pay for 5 extra kilos?", "Excess baggage fees"),
    ("I want to fly a day later, is that possible?", "Changing the date or flight"),
    ("When does the check-in desk close?", "Check-in and boarding times"),
    ("Do I get a hotel if my flight leaves the next day?", "Help during a delay"),
    ("Is there a discount for a 5 year old?", "Ticket prices for children"),
    ("Which vaccinations does my cat need?", "Documents and booking for pets"),
    ("I am 30 weeks pregnant, can I fly?", "Pregnant passengers"),
    ("My mother can't walk far, can somebody help her?", "Wheelchair assistance"),
]
TUNING_NOT_COVERED = [
    "What is the capital of France?", "How do I bake bread?", "Who won the football world cup?",
    "Write a Python function that sorts a list", "What is the weather in Seoul tomorrow?",
    "Is there wifi on board?", "Do you have a frequent flyer programme?", "Can I rent a car at the airport?",
]

TEST = [
    ("How much luggage is included in a business ticket?", "Checked baggage allowance"),
    ("What size can my carry-on be?", "Cabin baggage"),
    ("How do I transport my bicycle?", "Sports equipment"),
    ("My suitcase did not arrive, what should I do?", "Lost or damaged baggage"),
    ("How much money do I get back if I cancel two days before the flight?", "Refund when you cancel a booking"),
    ("The airline cancelled my flight, do I get my money back?", "Refund when QanotSharq cancels the flight"),
    ("When will the refund arrive on my card?", "How long a refund takes"),
    ("There is a typo in my surname on the ticket", "Correcting a passenger name"),
    ("I overslept and didn't make it to the plane, can I get a refund?", "Missed flights"),
    ("Can I check in online?", "Where to check in"),
    ("How long must my passport be valid?", "Travel documents"),
    ("Can I reserve a window seat?", "Seats"),
    ("My flight is 6 hours late and I don't want to fly any more", "Long delays"),
    ("Will I be paid for a delay because of a technical fault?", "Compensation"),
    ("I will miss my next plane because the first one is late", "Missed connections"),
    ("Can my 10 year old son fly alone?", "Children travelling alone"),
    ("Can I take a pram to the gate?", "Strollers and car seats"),
    ("What does it cost to take my dog?", "Pet fees"),
    ("Can I carry insulin in my hand luggage?", "Medicine and medical devices"),
    ("Does a guide dog fly for free?", "Assistance dogs"),
]
TEST_NOT_COVERED = [
    "How tall is Mount Everest?", "Recommend a good movie", "What is 15 times 23?",
    "Translate 'good morning' into Japanese", "How do I invest in shares?",
    # About flying, but in no document. A threshold can't catch these: the model has to say it doesn't know.
    "Can I order a vegetarian meal?", "Is there a lounge for business passengers?", "Can I pay in instalments?",
]


async def best_similarity(question: str) -> float:
    [vector] = await embed([question])
    async with async_session() as db:
        return (await db.execute(select(func.max(1 - PolicyChunk.embedding.cosine_distance(vector))))).scalar_one()


async def search(question: str) -> tuple[list[str], float]:
    async with async_session() as db:
        found = await policy_service.search_policies(db, question)
    return [r["section"] for r in found], await best_similarity(question)


async def measure(name: str, covered: list[tuple[str, str]], not_covered: list[str]) -> None:
    limit = asyncio.Semaphore(8)

    async def limited(question: str):
        async with limit:
            return await search(question)

    results = await asyncio.gather(*[limited(q) for q in [q for q, _ in covered] + not_covered])
    print(f"\n{name}")
    hits = firsts = 0
    for (question, expected), (sections, similarity) in zip(covered, results):
        position = sections.index(expected) + 1 if expected in sections else None
        hits += position is not None
        firsts += position == 1
        print(f"  {similarity:.2f}  place {position or '-'}  {question}")
    print("  not covered:")
    for question, (sections, similarity) in zip(not_covered, results[len(covered):]):
        print(f"  {similarity:.2f}  {len(sections)} found  {question}")
    print(f"  right section in the top 5: {hits}/{len(covered)}, first: {firsts}/{len(covered)}")


async def main() -> None:
    print(f"MIN_SIMILARITY = {policy_service.MIN_SIMILARITY}")
    await measure("TUNING", TUNING, TUNING_NOT_COVERED)
    await measure("TEST", TEST, TEST_NOT_COVERED)
    await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
