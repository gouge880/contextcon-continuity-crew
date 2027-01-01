# Continuity Crew

**A campus film crew that remembers which hand held the key.**  
[ContextCon: Remember Everything](https://www.hackerearth.com/challenges/hackathon/contextcon-remember-everything/) · Theme 08, Token Efficiency · Python 3.12 · MIT

A student shoots the stairs on Tuesday and the doorway two weeks later. The editor needs to know which takes survived, why the others failed and how to match the action. Repeating the production bible in every new session spends context on everything from laundry to equipment returns. Leaving out one detail can cost a reshoot.

Continuity Crew gives four agents one project memory. In the fictional short *Last Return*, a director commits two takes, continuity catches a switched prop, a new editor session builds a cut and a producer checks the next shoot.

**Status — reproducible offline MVP.** The local run used 431 estimated context tokens across five tasks versus 7,263 for full context, with 42/42 required facts. All five answers and rationales matched an independent full-context run of the same rules. These results are for **LocalMockMeko**. The contest requires live Meko use. `MekoAdapter` now implements the documented MCP contract (see below) with offline request-shape tests, but it has not yet been verified against a live datapack — that verification is still required before submission.

## Run it

From the repository root, with Python 3.12 on your path, run the following commands. No installation, services, network access, model or keys are needed.

```sh
python3 --version
python3 -m unittest discover -v
python3 -m continuity_crew demo
python3 -m continuity_crew stats
python3 -m continuity_crew trace editor C042
```

The demo builds a fresh example, then replaces its generated file `.crew/last-return.json` on success. Keep personal work outside this path. Other commands reopen the file in a new process. To start with the bible alone, run `python3 -m continuity_crew seed` in a clean checkout. It leaves an existing example intact.

### Try a different pickup or shoot

Run these after the demo. The trials read the saved evidence and leave the benchmark unchanged.

```sh
python3 -m continuity_crew pickup S04 'brass key' right 'green coat' 'west landing'
python3 -m continuity_crew pickup S04 'brass key' left 'green coat' 'west landing'
python3 -m continuity_crew shoot 110 'roof terrace' 21:15
python3 -m continuity_crew shoot 85 'radio booth' 20:00
```

The hand change turns **CONFLICT** into **MATCH**. Moving to the radio booth and meeting both limits turns **HOLD** into **APPROVE**. Costs are nonnegative whole US dollars and wrap times use the same local day.

### Inspect the evidence

```sh
python3 -m continuity_crew ask editor 'S04 S05 lock match' -k 4
python3 -m continuity_crew ask editor 'S04 lock umbrella' -k 1
python3 -m continuity_crew ask director 'dream' -k 1
python3 -m continuity_crew ask editor 'dream' -k 1
python3 -m continuity_crew trace continuity C041
```

`ask` searches the current state. The umbrella term is missing, and only the director can retrieve the tentative dream ending. `trace` replays the saved answer, rationale, scores, source IDs and context cost at decision time. Omit the ID to replay that role's latest decision. New writes can change a fresh search's baseline, even when the top results stay the same.

## Demo walkthrough

1. **Week 2, director.** Read the framing briefs and rushes for scenes S04 and S05. Choose the only clean take in each scene. Share the look, mark, select, strength and rejected alternative with its defect.
2. **Continuity.** Combine the director's marks with the wardrobe notes. Publish a match log per scene. A pickup puts the brass key in the right hand. The log says left.
3. **Week 4, editor.** Reopen the JSON file in a fresh store instance. A query containing just scene IDs and record types returns two locks and two match logs. Cut from 04B to 05A. Avoid 04A for a visible boom and 05B for focus drift. Save revision 2 of the edit plan.
4. **Producer.** A proposed $110 rooftop shoot ending at 21:15 exceeds the $85 balance, falls outside the permit and runs past 20:00.
5. **Review.** Reopen the saved traces to calculate all five rows and replay the editor's decision. A subprocess test repeats the demo and reads the results from separate invocations.

## Architecture

```mermaid
flowchart TD
    B[Production bible and crew huddle] --> S
    D[Director] -->|framing and rushes| R
    C[Continuity] -->|locks and wardrobe| R
    E[Editor in a fresh session] -->|locks and match logs| R
    P[Producer] -->|shoot limits| R
    R[run_task calls context_search] --> S[ContextStore protocol]
    S --> L[LocalMockMeko]
    L <--> J[(One JSON datapack)]
    S --> M[MekoAdapter: live Meko MCP]
    R -->|ranked items only| A[Role policy]
    A -->|decisions, shared notes, edit plan| S
    S --> T[Stored trace replay and metrics]
    F[Independent fact checklist] --> T
```

[context.py](continuity_crew/context.py) defines the protocol, immutable search results and local storage. [crew.py](continuity_crew/crew.py) keeps the store out of the policies. Each receives a typed task and its retrieved items. A model-backed callable could replace `rules` via `run_task(store, task, policy=...)` by returning the same `Outcome` structure. Validate any generated shared fields before publication. [story.py](continuity_crew/story.py) orchestrates sessions and evaluates traces separately from the policies.

### Meko concept map

| Concept | Implemented locally | Live work |
| --- | --- | --- |
| Governed datapack | One named file, pack identity checked on open | Bind a real project and enforce role identities server-side |
| Conversations | A shared week-two crew huddle joins the searchable history | Map session IDs, roles and visibility |
| Memory and learning | Keep a director idea private. Publish explicit approved locks and match logs that later agents reuse | Verify private-to-shared promotion and authorization |
| Knowledge | Ingest the [fictional bible](continuity_crew/data/bible.json), including narrative notes and structured slates | Verify indexing and Meko hybrid retrieval |
| `context_search` | Rank visible records, return top-k, matched and missing terms, scores and cost | Map actual result fields and score semantics |
| Decision traces | Store owner-only decisions, rationales, ordered evidence IDs and token estimates | Verify trace creation, access and replay |
| Versioned artifacts | Preserve both edit-plan revisions under one name | Verify revision IDs and retrieval of old versions |
| Postgres inside context | The local store uses JSON | Check supported governed queries for cost and coverage reporting before claiming any use |

The crew learns by recording approved facts for later use. There is no model training. An owner can see their private notes and decisions. Everyone sees shared notes, knowledge, conversations and artifact revisions. The local CLI trusts its role argument. Anyone with filesystem access can inspect the file.

## Measured results

Captured with Python 3.12.3. [VERIFICATION.txt](VERIFICATION.txt) contains the commands and full output.

| Task | Full context | Retrieved | Saved | Facts in both |
| --- | ---: | ---: | ---: | ---: |
| Director / direct | 1,356 | 121 | 91.1% | 12/12 |
| Continuity / log | 1,403 | 113 | 91.9% | 8/8 |
| Continuity / check | 1,523 | 27 | 98.2% | 4/4 |
| Editor / edit | 1,460 | 125 | 91.4% | 14/14 |
| Producer / plan | 1,521 | 45 | 97.0% | 4/4 |
| **Total** | **7,263** | **431** | **94.1%** | **42/42** |

**Ranking.** Filter by visibility first. Case-fold and split text and tags into alphanumeric terms. Each distinct query word present earns `3 + min(term_frequency, 3)` points plus 3 if it appears in the item's tags. Sum these scores, discard zeroes and break ties newest first. The five tasks use k values of 6, 4, 1, 4 and 3. There are no embeddings. Missing terms refer to the returned slice only.

**Cost.** At each decision, render all visible records as newline-separated strings with ID, kind, version if applicable, author, tags and text. Render the slice the same way. Count `ceil(characters / 4)` once per context. Per-hit estimates round separately and may sum differently. The baseline includes prior visible decision text and rationale. Internal trace bookkeeping and hidden records never enter either prompt. Instructions, queries, generation, retrieval overhead and network costs are outside this context-only comparison. Total savings are `100 × (1 − sum(slice) / sum(full))`. No model tokens were billed.

**Quality.** [facts.json](continuity_crew/data/facts.json) is an evaluation fixture outside the datapack. Each required phrase must occur in both retrieved evidence and answer, scoped by scene where applicable. Repeated facts count once per checklist entry for each task. The [tests](tests/test_crew.py) additionally run the same policies over the entire visible pack before each write, require identical answers and rationales, check select/rejection pairings and enforce more than 60% savings on **each** task. The agent never gets that full baseline. Missing or ambiguous required records stop the relevant rule.

## Connecting a free Meko project

[meko.py](continuity_crew/meko.py) is a stdlib-only MCP client written against the official tool reference at <https://docs.mekodata.ai/reference/mcp-server/> (checked 2026-12-31): one endpoint (`https://mcp.mekodata.ai/mcp`) for every datapack, `datapack_id` passed per call, API key as `Authorization: Bearer` with a `User-Agent` header, and no retired tool-level `scope` argument. Private memory maps to `memory_add`; shared memory and knowledge add then `memory_promote` into the datapack's shared layer; conversations use `conversation_create` (session-id dedup) plus seeded `conversation_add_message`; decisions are private trace memories mirrored into the agent conversation with `track_token_usage`; artifacts use content-addressed `artifact_put`; recall uses `context_search` and flattens its memory / knowledge_base / conversation buckets. The free plan needs no card (10,000 memory adds, 1,000 context searches, one-time).

Request shapes are covered offline by [tests/test_meko.py](tests/test_meko.py) with a fake transport. What remains is live verification:

1. Create a free account at <https://cloud.mekodata.ai/signup>, create an isolated datapack, and generate an API key under Settings > API Keys. Keep the key out of recordings and source control.
2. Export `MEKO_API_KEY` and `MEKO_DATAPACK` (datapack id or name); `MEKO_MCP_URL` defaults to the official endpoint. See `.env.example`.
3. Run the same seed + five tasks through `MekoAdapter`, reconnect for the last two, then replay `history()`. Check indexing readiness between writes and reads, cross-role isolation of private memory, and promoted-memory visibility. Meko does not return a full-context baseline, so the adapter reports the slice cost as its own baseline rather than inventing savings; publish live measurements separately from the offline table above.
4. Capture that live run for the contest video.

## Judging fit and limits

| Criterion | Evidence to show |
| --- | --- |
| Use of Meko · 30% | Cross-role handoff, private idea, shared production facts, two revisions and trace replay. Adapter implemented per official docs; live proof and governed Postgres use remain open. |
| Impact and usefulness · 25% | Spot a switched prop before shooting and block an infeasible call sheet. |
| Technical execution · 20% | Run offline tests, compare full-context outputs and replay a saved decision in another process. |
| Innovation · 15% | Use one scene-specific fact checklist to measure whether a smaller handoff preserves the information needed to cut. |
| Presentation · 10% | Follow the [video script](DEMO_SCRIPT.md) and change a proposal on screen. |

Theme 08 is the entry. Auditability supports the measurement. The workload is deliberately small, structured and fictional. Keywords can miss paraphrases. Phrase checks cannot establish broad creative quality or detect all contradictions. Rules assume one approved setup per scene and a single-day shoot. The mock scans all visible text and rewrites a single file per write. It supports one writer, has no authentication or transactional multi-record updates, and makes no latency or production-scale claims.

Released under the [MIT License](LICENSE).
