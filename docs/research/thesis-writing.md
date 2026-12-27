# How to lay out and write the thesis

Research done on 27 December 2026, before the first chapter was drafted.
It holds what the faculty asks for, what guides on structure and style agree on, and the rules this thesis takes from them.
The resulting outline is in the [skeleton](../thesis/skeleton.md).

## What the faculty asks for

FINKI publishes the procedure for a master's thesis and its application forms, and no rules on layout, length or language.

- The topic is approved by the Teaching and Scientific Council, and the thesis is defended within one year of that approval; an extension of at most one more year can be asked for.
- The mentor uploads the working version, checks it for plagiarism, and proposes a president and a member of the committee; the committee reports within three months, and the report stands at least 15 days before the Council votes on it.
- The title is published in Macedonian and English.

Sources: [procedure](https://magisterski.finki.ukim.mk/), [rules of study, Articles 15-б and 16](https://finki.ukim.mk/wp-content/uploads/2026/06/pravilnik_studii_prv_vtor_ciklus_finki.pdf), [forms](https://finki.ukim.mk/en/studii-2/poddrshka/dokumenti-i-proceduri/dokumenti-i-proceduri-magisterski/).

Other units of the same university do publish rules, and they agree on enough to follow them until the mentor says otherwise:

| Part | What the Faculty of Economics and ISPPI ask for |
|---|---|
| Title page | University, faculty, study program, title, candidate with index number, mentor, month and year |
| Abstract | One page at most: the subject, the aim and question, the methods, the main findings and one implication, no citations; then the same in English, each with keywords |
| Contents | Three numbered levels at most, then a list of figures and a list of tables |
| Introduction | Why the topic matters now, its subject and aim, the method, the plan of the text; written last |
| Body | Earlier research and theory, methodology, results, discussion |
| End | Conclusions, references, appendices |
| Format | 12-point serif or sans serif, line spacing 1.5, justified, tables and notes at 10 points, a wide left margin for binding, page numbers from the Introduction on |
| Length | 60 to 80 pages for a one-year program, 100 to 120 for a two-year one, without the front matter and references |

Sources: [Faculty of Economics, 2019](https://eccf.ukim.edu.mk/wp-content/uploads/2025/05/Odluka_za_izrabotka_na_magisterski-trud-1.pdf), [ISPPI, 2026](https://isppi.ukim.edu.mk/).

**To ask the mentor**: the language of the text, since an English text still needs a Macedonian title and abstract; the length; and whether the faculty wants its own title page.

## What guides on structure agree on

- **Order the text for the reader, not by how the work went.**
  Cochrane (2005) puts the main result first and allows nothing before it that the reader does not need in order to understand it; a thesis is no travelogue of the search.
- **One central contribution, said concretely in the first pages.**
  "Say what you find, not what you look for."
- **A system and a study need both a concept and an evaluation.**
  Guides for computer science (Zurich's HASEL lab, Saarland, Toronto Metropolitan, Oslo) order it as introduction, related work, approach, implementation, method, results, discussion with threats to validity, conclusion.
  They keep the concept apart from its implementation and warn against a user manual.
- **With several research questions, results are written by question, not by method.**
  When each question has its own data, method and result, a chapter per question keeps them together; a single methods chapter followed by a single results chapter would make the reader hold four methods in mind for sixty pages.
- **Descriptive headings carry the finding** once the results exist.

## The order chosen, and why

This thesis asks four questions that build on one another: a network is measured, disclosures are typed, and the two together explain and then forecast returns.
So it opens and closes as every thesis does, and gives each question a chapter with its own method, validation and result in the middle.

1. The introduction shows one real case, asks the question, and gives the answers.
2. The background holds only what the hypotheses need.
3. The hypotheses come before the data, since they were fixed before any outcome was seen.
4. The data chapter comes before every method, because all of them stand on what was known when.
5. Four chapters follow the four questions, each opening with its answer.
6. Robustness is one chapter, since lookahead through the language model threatens all four answers alike.
7. The system comes after the science it delivers, with the app and its delivery as its evaluation.
8. The discussion answers the main question across the chapters, with the limits.

Alternatives considered:

- One methods chapter and one results chapter: usual, and it splits each question's method from its answer by fifty pages.
- Three separate papers bound together: repeats the data three times.
- The system first: it would make the thesis look like a software project, while the main question is an empirical one.

## What makes sentences easy to read

From Cochrane (2005), Gopen and Swan (1990), Williams' *Style*, Pinker's *The Sense of Style* and the plain-language guidelines of the US government:

- **Old before new.** Begin a sentence with what the reader already knows and end it with what is new; the end is where a reader looks for the point.
- **People and things do things.** The subject is who acts, the verb is what they do: "Ford cut production", not "a reduction in production was implemented".
- **Subject and verb stay close**, with the conditions after them.
- **One idea per sentence, one point per paragraph**, with the point in the first sentence.
- **Concrete before abstract.** Every definition comes with a real company and a real number.
- **The same thing keeps the same name** throughout; the [glossary](../../CONTEXT.md) fixes the names.
- **Present tense for what is true of the study, past for what was done.** "I" for the author's choices, "we" for the reader and the author looking at a table.
- **Cut what says nothing**: "it should be noted that", "it is important to", "in order to", "the fact that", "various".
- **Clothe "this"**: "this difference shows", never "this shows".
- **Numbers with two or three significant digits**, in units a reader can picture, each with its uncertainty.
- **Every table and figure stands alone**, with a caption that says what to see, and is discussed in the text.

## What makes text sound generated

Editors who read much generated text name the same habits (Wikipedia, *Signs of AI writing*, December 2026).
They are weak writing whoever does it, so the drafts avoid them for the reader's sake:

| Habit | Instead |
|---|---|
| Puffing up importance: pivotal, crucial, plays a key role, underscores | Say what depends on it, with a number |
| Tacked-on analysis: "..., highlighting the need for ..." | A sentence of its own with a claim that can be wrong, or nothing |
| Not just X but also Y; not X but Y; Y rather than X | State Y |
| Threes by reflex: "accurate, robust and scalable" | As many as there are |
| Additionally, moreover, furthermore at the start | Order the sentences so that none is needed |
| Serves as, stands as, boasts, features | Is, has |
| Delve, landscape, interplay, intricate, foster, enhance, leverage, robust (as praise) | The plain word |
| Vague authorities: "studies show", "experts argue" | The author and the year |
| "Despite these challenges, ..." closings and "In conclusion, ..." | The last finding |
| The same word swapped for synonyms | The same word |
| Bold terms and bullet lists everywhere | Prose, with a list where items are parallel |
| Even rhythm, every sentence the same length | Short ones among long ones |

## How each chapter is drafted

1. Write its answer in two sentences, from the results.
2. Choose the figures and tables that show it, and their captions.
3. List the points as full first sentences of paragraphs; read alone, they must tell the chapter.
4. Fill the paragraphs from the [thesis notes](../thesis/notes.md), which hold the decisions with their reasons and every number with its date.
5. Read it aloud, cut a tenth, and check every number against its table and every claim against its source.
6. Give it to someone who has not seen the work, and fix where they stop.

## Sources

- Cochrane, J. H. (2005). *Writing Tips for Ph.D. Students*. University of Chicago. [PDF](https://static1.squarespace.com/static/5e6033a4ea02d801f37e15bb/t/5eda74919c44fa5f87452697/1591374993570/phd_paper_writing.pdf)
- Gopen, G. D. and Swan, J. A. (1990). The Science of Scientific Writing. *American Scientist* 78(6), 550-558.
- Williams, J. M. and Bizup, J. (2017). *Style: Lessons in Clarity and Grace*, 12th edition. Pearson.
- Pinker, S. (2014). *The Sense of Style*. Viking.
- HASEL, University of Zurich. [Writing Theses and Project Reports](https://hasel.dev/teachings/writing-theses/)
- Peyton Jones, S. [How to write a great research paper](https://www.microsoft.com/en-us/research/academic-program/write-great-research-paper/). Microsoft Research.
- Wikipedia. [Signs of AI writing](https://en.wikipedia.org/wiki/Wikipedia:Signs_of_AI_writing), read on 27 December 2026.
