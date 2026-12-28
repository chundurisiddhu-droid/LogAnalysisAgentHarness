# 20 – Skill builder

**As built, release 0.34.0** (migration `0028`, F-49). A chat in which the people of a project build a skill for the agent, from the code
graph and the SWAD (the software architecture document). An admin approves each skill before the agent gets it. What a skill is, and the other ways to add one:
[07](07-lumina-admin.md#skills-and-instructions).

## How it goes

1. **A person** opens *Skill builder* in the menu and chooses a project. A skill belongs to one project, and only its investigations use it.
2. LUMINA lists **the components** of the project from the code graph. The person adds the SWAD, and LUMINA takes the names of the document and says
   which chapter is about what. What is only in the code or only in the document is asked.
3. The person says which skill they want, for example *Create the detection skill*. LUMINA reads everything about that component and writes
   **only that skill**. Every line shows where it comes from. What neither the code nor the document says is asked, not guessed.
4. The person reads it, changes it in the chat or by hand, and presses **Send to the admin**, with a note if they like. They can take it back.
5. **An admin** (the LUMINA Admin, or a Project Admin of that project) sees it on Home and in *All skills*, reads it with its sources, can try it on a past
   investigation, and approves it, or rejects it with a reason. The person sees that in the menu and in the chat.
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
| **Scanned PDF pages** | They have no text. The project's model reads each from its picture |
| **HTML, Markdown, text** | By their headings |
| **Pictures** | Diagrams in a document, pages of a PDF with a drawing, and PNG or JPG files of their own. The agent looks at them when it needs them |

The model never gets a file itself. LUMINA reads it on the server, without a model, in a process of its own with limits (10 minutes, 4 GB of memory); the agent searches the
text and reads chapters. **Pictures go to the model as pictures.** When a model or the LLM proxy refuses them, LUMINA goes on with the text, says so in the
chat, and marks the pages that nobody read. Old Windows drawings (EMF, WMF) can't be opened; LUMINA counts them.

A document has at most 300 MB. It belongs to the project, so the next chat starts with it. The agent of an investigation gets the skill, not the document. Whoever added it, or a
LUMINA Admin, can remove it; skills keep the sentences they cite.

## Sources

`write_skill` checks every line before it is saved (`harness/skill_sources.py`):

- **Code** (grey): a node or a log message of the graph that exists.
- **A document** (blue): the quoted words have to be in that chapter, word for word.
- **A picture** (blue): one that the agent has looked at in this chat.
- **A person** (green): a message or an answer in the chat.

A line without a source is refused, except *Not known yet.* So is a line with a confidence or a percentage of how sure something is. When someone changes the text by hand, the lines that
stay keep their sources, and the others get that person as their source. Sources are not in the file that the agent gets.

**Worth a second look**, on the admin's page, lists what the sources can't show by themselves: lines that only a person said, what people answered, lines that a change takes out, names in the
text that are neither in the code nor in a document, and that the text in use was changed by hand since.

## Components

One list per project, kept for the next skill: name, other names (also what people write in tickets), code folders, log tags, chapters, what it does, and what it gets from and gives to others. The agent
fills it, and everyone can correct it in the chat.

## For admins

- ***All skills*** (LUMINA Admin; for a Project Admin a button on `/manage/<KEY>`): what waits, all skills in use with a switch, and those from chats that are not in use. It also shows skills that an admin
  uploaded or wrote. The switch *Skill builder* takes the page away for everyone; the skills stay.
- **Approving and switching count from the next answer of the agent on.** They change nothing else in the project's setup: changes that are not live yet stay not live. Each makes a version of the setup, and is in the
  audit log.
- **Try it first** runs a copy of a past investigation with the live skills and this one, before anyone gets it.
- Skills for all projects still come from *Skills and instructions*; the skill builder makes none.

## Good to know

- **Who may do what:** everyone can chat, answer, edit and send, also in a chat that someone else started. Only who started it, or a LUMINA Admin, throws it away. While company sign-in is off, that is the typed name.
- The chat uses **the project's default model**, so the project needs one. A model that takes pictures is the better choice. Its cost counts for the project. There is no limit on cost or time; *Stop* stops it, and what it has saved stays.
- Four chats work at the same time, apart from the investigations. When LUMINA restarts in the middle of an answer, the chat says so and people write again.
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
| Components, documents | `services/components.py`, `services/documents.py` |
| The agent: prompt, tools, checks | `harness/skill_builder.py`, `harness/skill_sources.py`; the demo in `harness/demo_skill_builder.py` |
| Reading files | `documents/` (`reader.py` starts the process; `word.py`, `pdf.py`, `plain.py`, `pictures.py`; `library.py` searches) |
| Folders, tags and messages of a graph | `graphs/overview.py` |
| Turning a skill off | `agentsetup/service.py`: `without_off`, `switch_skill` |
| Routes | `api/skills.py` ([12](12-api.md#skill-builder)) |
| Web app | `pages/SkillBuilder.tsx`, `pages/SkillChatPage.tsx`, `pages/admin/AdminAllSkills.tsx`, `components/skills/` |
| Files on disk | `data/documents/<id>/`: the original, its text, its pictures |
| Tests | `tests/test_skill_builder.py`, `tests/test_documents.py` with a made-up project in `tests/skill_data.py`; `skills.test.tsx` |
