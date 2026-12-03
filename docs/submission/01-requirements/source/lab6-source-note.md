# Where the requirement data comes from

The repository has no complete list of the Lab 6 requirements with their text, priorities and stakeholders, so the
requirements specification (DOC-01) reads them from the files in this folder.

- **`lab6-requirements.yaml`** holds the 55 requirements of the team's Lab 6 file
  `ShopSense_Requirements_Specification.pdf`: "Requirements Specification", version 1.0, dated **14 October 2026**,
  IT314 Group 13, 5 pages (the PDF's own creation date is the same day). The PDF itself is not in the repository.
- How it was copied: the PDF's text was taken out twice with `pdftotext` (plain and `-layout`). Each statement is the
  PDF's line, word for word, with its quote marks as printed. Priority, sprints and stories were copied row by row and
  checked three ways: against the plain text, against the layout text, and against the PDF's own "Requirements by
  sprint" table (every sprint's list must match the rows) and its summary counts (28, 17 and 10; 44 Must, 11 Should).
- The **stakeholders** and **epics** columns are not in the PDF. They come from the team's product document
  (`shopsense-product-document.html`, section 07), which gives the same 55 statements with a "Stakeholders" and an
  "EPIC" column. The stakeholder IDs ST-01 to ST-15 are defined in that document's section 04, copied to
  `stakeholders.yaml`.
- **Where the sources differ:** for FR-28 the PDF and the product document say "the same request, category and
  priorities"; the team's project plan of 20 Sep 2026 says "the same meaning, category and priorities". The YAML keeps
  the PDF's words.
- **`criteria-tests.yaml`** maps each acceptance criterion in `backlog/stories.yaml` to the tests that check it. It was
  built for DOC-01 by reading the tests at tag `sprint-6`; the generator checks that every test it names exists.
- **`refinement.yaml`** and **`use-cases.yaml`** are this specification's own additions (testable parts, fit criteria,
  units and use cases), each tied to story criteria by ID so the generator can check them.
