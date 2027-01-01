# Continuity Crew · 4:20 video script

**Recording note.** This script follows the verified offline build. Keep the LocalMockMeko label visible. Before the contest submission, wire and verify Meko, capture the real datapack handoff, and update the commands, IDs and measurements from that run. Keep secrets off screen.

## 0:00–0:20 · Open on the mistake

**Screen** — Show two simple slates reading “Week 2 · left hand” and “Week 4 · right hand”. Highlight the change. Cut to the title and Theme 08.

**Narration** — “Which hand held the key two weeks ago? If we find out in the edit, we might have to book the whole crew again. Can four agents remember what matters without rereading the production bible every time?”

## 0:20–0:50 · Start the shoot

**Screen** — Show the README diagram, then run the demo. Scroll back to the first session and highlight the two director lines.

```sh
python3 -m continuity_crew demo
```

**Narration** — “This is Last Return, a fictional campus film. Four rule-based agents share one project datapack. This build uses LocalMockMeko, an offline stand-in. The director compares the rushes and publishes two choices. Take 04B has a clean eyeline. In 04A, the boom dips into frame.”

## 0:50–1:25 · Catch and correct the pickup

**Screen** — Highlight the shared match log and C041. Show the proposed hand in red, then type the corrected pickup.

```sh
python3 -m continuity_crew pickup S04 'brass key' left 'green coat' 'west landing'
```

**Narration** — “Continuity combines the director’s blocking with the costume and prop notes. The pickup has the key in the right hand. The shared log says left. Change that one field and check again. Now the hand, coat, prop and position all match. The source record appears underneath.”

## 1:25–2:05 · Jump two weeks

**Screen** — Return to SESSION 2 in the demo transcript. Point to the edit plan, then use a fresh terminal in the same directory.

```sh
python3 -m continuity_crew trace editor C042
```

**Narration** — “The editor opened a fresh store instance. Here’s the exact evidence that session received. The query names two scenes and two kinds of notes. It gives away neither the chosen takes nor the reasons. Four records tell the editor to cut from 04B to 05A and avoid 05B because the focus drifts. The editor saves the second revision of the cut. We can replay that decision from disk in another process.”

## 2:05–2:35 · Get a workable booking

**Screen** — Run both proposed shoots and put HOLD beside APPROVE.

```sh
python3 -m continuity_crew shoot 110 'roof terrace' 21:15
python3 -m continuity_crew shoot 85 'radio booth' 20:00
```

**Narration** — “The producer catches three problems. We’re twenty-five dollars over budget, the roof is outside our permit and we’d wrap too late. Switch to the radio booth, spend eighty-five dollars and finish by eight. The same rule approves the revised plan.”

## 2:35–3:20 · Measure the handoff

**Screen** — Enlarge the editor and total rows. Show the editor checklist in `continuity_crew/data/facts.json`.

```sh
python3 -m continuity_crew stats
```

**Narration** — “The baseline gives each agent every record it’s allowed to see at that moment. Retrieval sends only the ranked slice. We estimate context tokens at four characters each. The editor gets 125 instead of 1,460. Across five tasks, the estimate drops from 7,263 to 431. That’s 94.1 percent less context. A fact only counts if it appears in the retrieved evidence and the answer. All 42 checks pass on this fixture.”

## 3:20–3:55 · Challenge the result

**Screen** — Show the missing term and the parity test in `tests/test_crew.py`. Run the suite and highlight OK.

```sh
python3 -m continuity_crew ask editor 'S04 lock umbrella' -k 1
python3 -m unittest discover -v
```

**Narration** — “Ask for an umbrella and the search flags the gap. A small prompt alone proves very little. We also run the same rules with full context and compare every answer and rationale. All five match. Sixteen tests cover the handoff, privacy, replay and more.”

## 3:55–4:20 · Close

**Screen** — Show the adapter TODOs and the README status, then return to the two slates with both hands corrected to left.

**Narration** — “These are local estimates for one scripted workload. The next milestone is to run the same checks against a live Meko datapack. For this crew, success is simple. Two weeks later, the editor knows which take to use, why it won and where the key belongs.”
