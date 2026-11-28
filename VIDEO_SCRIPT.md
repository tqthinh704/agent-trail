# Agent Trail Demo

**Runtime** · About 90 seconds

| Time | Screen | Narration |
| --- | --- | --- |
| 0:00–0:12 | Run `python -m agent_trail ask unverified`. Show `checkout/audit.py` and `checkout/notify.py`. | “Three agents worked on this checkout service. Before we ship, which of their latest file changes still needs test evidence? Agent Trail reads the Git history and CI reports into a single Relate file.” |
| 0:12–0:31 | Open the viewer, select `checkout/notify.py`, and select its Copilot commit. Follow the incoming `VERIFIED` link to the failed report. | “The receipt change has an author, a task, and a recorded test run. The run failed. Codex's audit file also needs evidence because no passing test case covers it.” |
| 0:31–0:51 | Click **Blast radius**, choose `checkout/cart.py`, and open **View Cypher**. Then click **Who to ask**. | “Cypher walks from the cart through the commits that touched it to the policy file, the checkout task, the agents, and the policy test. Maya and Claude have both worked on or verified this area.” |
| 0:51–1:10 | Click **Handoff brief** and choose `TRAIL-303`. Show the assertion message and the last agent. Run `python -m agent_trail brief TRAIL-303` in a terminal. | “An agent starting the receipt task gets the relevant file, commit, last contributor, and exact failure in a small JSON brief.” |
| 1:10–1:30 | Click **Agent trust**, then click the Copilot node and follow the billing commit to its revert. Finish on the graph. | “The agent score links back to the evidence. Copilot's billing experiment was reverted. Claude's cart change has passing coverage. The Relate graph keeps those signals attached to the work that produced them.” |
