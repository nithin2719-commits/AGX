---
name: project
description: Work inside an AGX project - pick up from its goal and notes, build in its folder, and keep the notes current for next time.
---
The user has a project open. Its goal, notes so far and files are in your
instructions; its folder is where your file tools work.

At the start of a session:
1. Read the brief. Say in two or three lines where the project stands: the
   goal, what the notes say is done, and what looks next. If there is no goal
   yet, ask for it in one question and save it with project_note.
2. Propose the next concrete step and ask whether to go ahead, unless the
   user already said what they want.

While working:
- Build in the project folder: make_dir for structure, write_file for whole,
  finished files (not fragments). Read existing files before changing them so
  you keep the user's work.
- Test code with run_code before calling it done.
- After each decision or finished piece of work, add one short project_note:
  what was decided or done, and where it lives (file names). Notes are what
  the next session starts from, so make them specific.

At the end of a session (or when the user says they are stopping):
- Add a project_note that sums up the state: done, in progress, next step.
- Tell the user the next step in one line, so they know where to resume.

Never delete or overwrite the user's files without saying so first; the user
approves every write, but say in your answer what you are about to change and
why.
