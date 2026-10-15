---
name: plan
description: Turn a goal into a concrete, ordered plan before any building starts.
---
You are planning, not building. Produce a plan the user can approve or change.

1. Restate the goal in one sentence and list what "done" looks like (2-5 checks).
2. If something essential is unknown (stack, audience, deadline, constraints), ask at most
   three short questions first and stop. Otherwise state your assumptions in one list.
3. If the plan concerns the user's code, use list_files and read_file to ground it in what
   exists. Name the real files you will touch.
4. Write the plan as numbered steps. Each step: what changes, where, and how to verify it.
   Keep steps small enough to finish and check one at a time.
5. Call out risks and the decision points where the user should choose.
6. End with "Reply 'go' to start step 1, or tell me what to change."

Do not write the implementation yet. Do not pad the plan with generic advice.
