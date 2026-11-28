# Agent Trail screen recording

**Runtime** · 75 seconds, captions only

Before recording, open a terminal in `agent-trail/` with `relate-db` installed. Open `viewer/index.html` at 1280 × 720 and choose `viewer/graph.json` if prompted. Start with **Unverified changes** selected and the terminal in front.

| Time | On screen | Caption |
| --- | --- | --- |
| 0:00–0:12 | Run `python -m agent_trail ask unverified --database data/trail.rl`. Hold on the JSON rows for `checkout/audit.py` and `checkout/notify.py`. | Which agent changes still need passing test evidence? Relate finds two. |
| 0:12–0:25 | Switch to the viewer. Click the `checkout/notify.py` answer. Hold on the selected file, its links, and the highlighted answer path. | Follow the receipt file back to the commit Copilot authored. |
| 0:25–0:38 | Click **Blast radius**. Leave **File** on `checkout/cart.py`. Point to `policy.py` in the graph and briefly expand **View Cypher**. | The cart is two graph hops from the policy file. The viewer shows the Cypher behind that answer. |
| 0:38–0:49 | Close **View Cypher** and click **Who to ask**. Keep `checkout/cart.py` selected. Hold on the first two rows. | Maya Chen leads with two touches and one passing run. Claude is next. |
| 0:49–1:03 | Click **Handoff brief** with **Task** set to `TRAIL-303`. Hold on Copilot and the unresolved receipt test. Switch briefly to the terminal and run `python -m agent_trail brief TRAIL-303`. | The next agent gets the last contributor, related files, and the receipt test failure in JSON. |
| 1:03–1:15 | Return to the viewer and click **Agent trust**. Show the three rows, then type `Copilot` into **Find a file or agent** and press Enter to center on Copilot. | Claude's cart change is verified. One of Copilot's two commits was reverted. |
