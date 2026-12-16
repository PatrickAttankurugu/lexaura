# LEXAURA: 90-second demo video

Shot list and voice-over for a screen recording. Record against the live deployment, or locally at
`http://localhost:8000` with a Gemini key set so answers are generated, not extractive.

Before recording:

- Clear browser history for the site so the "Recent" list is empty.
- Have a small policy document ready to upload (a one-page PDF or DOCX you wrote yourself, with no
  client or employer content). A two-paragraph onboarding policy with one cash threshold works well.
- Zoom the browser to 125 percent so text is readable at 1080p.
- Ask each question once off camera first, so the answer is in the cache and streams quickly.

| Time | Screen | Voice-over |
|---|---|---|
| 0:00-0:08 | Landing page, cursor still | "LEXAURA answers questions on African financial regulation, and checks every claim against the source it cites." |
| 0:08-0:25 | Click the example "Suspicious transaction reports, Ghana". The answer streams in with [1] [2] markers. | "It searches Acts, central bank rules and FATF standards two ways, by meaning and by exact terms, fuses the results and reranks them. The model may only use the numbered passages, and every factual sentence cites one." |
| 0:25-0:38 | Click a citation number. The page scrolls to the source card: title, page, section, relevance bar. | "Each citation goes to the passage, with its page and section, so a compliance officer can check it in the PDF." |
| 0:38-0:50 | Click "Inspect claims". Show the claim list with supported and partial states. | "After the answer is written, each claim is checked: does a source sentence support it, and does every amount and time limit literally appear in the text. A plausible wrong figure gets flagged." |
| 0:50-0:58 | Click the example "Out of scope: corporate tax". The "Declined to answer" banner appears. | "If nothing relevant is retrieved, it declines. No model call, no guess." |
| 0:58-1:15 | Switch to "Your documents". Drag in the policy file. Ask "When is a cash deposit escalated?" Show the cited answer with the "Your document" tag. | "Upload mode runs the same pipeline on your own PDF, Word or text files, in a private session held in memory for an hour and never saved." |
| 1:15-1:28 | Open "Evaluation". Scroll the ablation table and the hard-question table. | "The scorecard is measured, not claimed: a retrieval ablation over five configurations, a harder question set with multi-hop and negation questions, and abstention rates." |
| 1:28-1:30 | Back to the landing page. | "LEXAURA. Code and scorecard on GitHub." |

Notes:

- Say only numbers that are in `eval/SCORECARD.md` on the day of recording. If the generation section
  still says "Not run yet", do not mention generation scores.
- Keep the cursor still while text streams; viewers read the answer, not the pointer.
- Export at 1080p, 30 fps. Add captions from the voice-over column.
