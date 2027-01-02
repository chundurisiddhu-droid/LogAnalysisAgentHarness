# 20 – Skill builder

**As built, release 0.48.2** (migrations `0028` and `0030`, F-49 and F-51). A chat in which the people of a project build a skill for the agent, from the code
graph and their documents, such as the SWAD (the software architecture document). An admin approves each skill before the agent gets it. What a skill is, and the other ways to
add one: [07](07-lumina-admin.md#skills-and-instructions).

## How it goes

1. **A person** opens *Skill builder* in the menu, chooses a project, and writes which skill they need, for example *Create the detection skill*. They add files in the same box, as
   many at once as they like, chosen or dropped on the page. A click on a component in the list below starts its skill without writing. A skill belongs to one project, and
   only its investigations use it.
2. LUMINA reads the files and the code, finds out itself which component is meant, and writes **only that skill**. The page shows each step and a file as soon as it is read. People can
   leave the page; it goes on.
3. **The skill opens beside the chat**, and every line says where it comes from. A click on a line shows the words of its source, and *Change this line* takes it into the chat. What
   neither the code nor a document says is asked, not guessed: one question at a time, with answers to click. *Skip, I don't know* leaves it open in the skill.
4. The person has it changed in the chat, adds more files, or changes the text by hand (*…*, *Edit the text by hand*). What an answer changed is marked. Then **Send to the admin**, with a
   note if they like. They can take it back.
5. **An admin** (the LUMINA Admin, or a Project Admin of that project) sees it on Home and in *All skills*, reads it with its sources, can try it on a past
   investigation, and approves it, or rejects it with a reason. The person sees that in the menu and in the chat, where *Do what … says* gives the reason to LUMINA.
6. An approved skill is one of the skills of the project. Admins turn it off and on.

**Changing an approved skill** starts version 2 in the same chat. It needs approval again, and the agent gets version 1 until then. The admin sees
what is different, and can go back to any approved version. An admin can also change the text before approving it.

## The status

| Status | Means |
|--------|-------|
| Not sent yet | Only in the chat |
| Waits for admin approval | An admin has to look at it |
| Approved | The agent uses it |
| Rejected | With the reason in the chat. It can be changed and sent again |
| Turned off | Approved, but an admin turned it off: the agent doesn't get it. Nothing is deleted |
| Taken out by an admin | Deleted in *Skills and instructions*. *Use version N again* brings it back |

A change of a skill that is in use has its own status next to it, such as *A change waits for admin approval*.

## What LUMINA reads

| | How |
|---|---|
| **Code graph** | The live one of the project: folders, files, names, calls and log messages with their tags and levels. **It has no source text**, so values such as time limits come from a document or a person. Log tags that are constants in the code (`TAG`) aren't known from it |
| **Word** (`.docx`) | Chapters with the numbers that Word shows, tables, and the pictures in it. Not `.doc`: save it as `.docx` |
| **PDF** | Text page by page, so that a source names its page. Chapters come from the bookmarks, else from numbered headings, else each page is one |
| **Scanned PDF pages** | They have no text. The model of the chat reads each from its picture, for the first answer that uses the file |
| **HTML, Markdown, text** | By their headings |
| **Pictures** | Diagrams in a document, pages of a PDF with a drawing, and PNG or JPG files of their own. The agent looks at them when it needs them |

The model never gets a file itself. LUMINA reads it on the server, without a model, in a process of its own with limits (10 minutes, 4 GB of memory); the agent searches the
text and reads chapters. **Pictures go to the model as pictures.** When a model or its LLM endpoint refuses them, LUMINA goes on with the text, says so in the
chat, and marks the pages that nobody read. Old Windows drawings (EMF, WMF) can't be opened; LUMINA counts them.

**Several files.** Each is read by itself as soon as it is there, before anyone presses *Build the skill*. A file that can't be read says why, and never holds up the others: the
message goes off without it. A document has at most 300 MB.

**The files belong to the project**, so the next skill starts with them. *Files* shows them all, with what came out of each. The agent of an investigation gets the skill, not the document.
Whoever added a file, or a LUMINA Admin, can remove it; skills keep the sentences they cite.

## Sources

`write_skill` checks every line before it is saved (`harness/skill_sources.py`). The colours are those on the admin's page; in the chat a source is a quiet word at the end of the line.

- **Code** (grey): a node or a log message of the graph that exists.
- **A document** (blue): the quoted words have to be in that chapter, word for word.
- **A picture** (blue): one that the agent has looked at in this chat.
- **A person** (green): a message or an answer in the chat.

A line without a source is refused, except *Not known yet.* So is a line with a confidence or a percentage of how sure something is. When someone changes the text by hand, the lines that
stay keep their sources, and the others get that person as their source. Sources are not in the file that the agent gets.

**Worth a second look**, on the admin's page, lists what the sources can't show by themselves: lines that only a person said, what people answered, lines that a change takes out, names in the
text that are neither in the code nor in a document, and that the text in use was changed by hand since. LUMINA looks the names up each time the page is opened, in one go for all of them. When the code graph or a document
can't be read, the skill opens all the same, and the list says that LUMINA couldn't look up the names.

## Components

One list per project, which nobody has to keep: the folders of the code graph that write log messages, and once LUMINA has read a document, with its names and chapters. For each: name, other names,
code folders, log tags, chapters, what it does, and what it gets from and gives to others. The start page shows the list with the skill of each component and its status. When LUMINA has one
wrong, say so in the chat, and it corrects the list.

## Calls, tokens and cost

**Everyone sees the numbers of a skill**, below its chat: model calls, tokens and cost up to now, and they count up while LUMINA works. A click on the cost opens them per step (*First version*, *Your
answers*, a message with its first words) and per model. The LUMINA Admin sees those of all projects in *All skills*, *Models and cost* ([07](07-lumina-admin.md#all-skills)).

- They count every call of the skill builder, also the ones that read scanned pages, and also the ones of an answer that failed or was stopped.
- The cost is what the model's LLM endpoint reports. With a `*` there was none for at least one call.
- A chat that is thrown away keeps its numbers, because it has cost that money. They also count in the project's cost in `GET /stats`.
- What a chat used before 0.36 is one step, *Before LUMINA counted each step*.

**The model.** People choose it in the start box and below the chat, from the models that are turned on, and it counts from the next answer on. The chat says from where on it is another one. A new skill starts
with the model that the LUMINA Admin set for the project in *Models and cost*, or else with the project's default model. When the chosen model is turned off later, LUMINA goes back to that one.

## For admins

- ***All skills*** (LUMINA Admin; for a Project Admin a button on `/manage/<KEY>`): what waits, all skills in use with a switch, and those from chats that are not in use. It also shows skills that an admin
  uploaded or wrote. The switch *Skill builder* takes the page away for everyone; the skills stay.
- **Approving and switching count from the next answer of the agent on.** They change nothing else in the project's setup: changes that are not live yet stay not live. Each makes a version of the setup, and is in the
  audit log.
- **Models and cost**, a tab of *All skills* for the LUMINA Admin: what the skill builder used, and the model that each project's new skills start with.
- **Try it first** runs a copy of a past investigation with the live skills and this one, before anyone gets it.
- Skills for all projects still come from *Skills and instructions*; the skill builder makes none.

## Good to know

- **Who may do what:** everyone can chat, answer, edit and send, also in a chat that someone else started. Only who started it, or a LUMINA Admin, throws it away. While company sign-in is off, that is the typed name.
- A project needs a model, its default one or one for skills. One that takes pictures is the better choice. There is no limit on cost or time; *Stop* stops an answer, and what it has saved stays.
- A project without a code graph can have skills too, from its files and from what people say. They then have no log messages and no places in the code.
- Four chats or files are worked on at the same time, apart from the investigations. When LUMINA restarts in the middle of an answer, the chat says so and people write again.
- Each answer starts from the stored list, skill and chat, so a chat can go on after weeks, and with another model.
- A locked project's chats can only be read.
- Two chats can't write a skill with the same name: LUMINA says who has it.
- **Demo model:** with a model of the provider *Demo* everything works without an LLM. It puts a skill together from folders and chapters, without understanding them.
- Not over MCP.

## Where it is

| Part | Where |
|------|-------|
| Rules of the chat, versions, sending | `services/skill_chats.py` |
| What admins do, *Worth a second look* | `services/project_skills.py` |
| Components, documents (each is read by a job of its own) | `services/components.py`, `services/documents.py` |
| Calls, tokens and cost: one row for each answer in `skill_usage` | `services/skill_chats.py` (`_begin`, `_count`), `services/skill_numbers.py` |
| The agent: prompt, tools, checks | `harness/skill_builder.py`, `harness/skill_sources.py`; the demo in `harness/demo_skill_builder.py` |
| Reading files | `documents/` (`reader.py` starts the process; `word.py`, `pdf.py`, `plain.py`, `pictures.py`; `library.py` searches) |
| Folders, tags and messages of a graph | `graphs/overview.py` |
| Turning a skill off | `agentsetup/service.py`: `without_off`, `switch_skill` |
| Routes | `api/skills.py` ([12](12-api.md#skill-builder)) |
| Web app | `pages/SkillBuilder.tsx`, `pages/SkillChatPage.tsx`, `pages/admin/AdminAllSkills.tsx`, `components/skills/` (`files.tsx`: files on their way; `SkillPaper.tsx`: the skill beside the chat; `Usage.tsx`: the numbers; `SkillCost.tsx`: *Models and cost*) |
| Files on disk | `data/documents/<id>/`: the original, its text, its pictures |
| Tests | `tests/test_skill_builder.py`, `tests/test_documents.py` with a made-up project in `tests/skill_data.py`; `skills.test.tsx` |
