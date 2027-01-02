# Ask MarketPulse

A question box for signed-in users, on `/ask` and on stock pages. Our code finds the facts for a question. If AI
answers are on, an AI may write a short answer from them, and our code checks that answer before anyone sees it.
**AI answers are off unless `ASK_AI_PROVIDER` is set.** To turn them on, follow
[DEPLOY.md](../DEPLOY.md#ai-answers-on-ask).

## What happens to a question

1. **Read it with patterns, no AI** (`backend/app/ask/questions.py`): topics, the stock it names, and whether it asks for
   advice or a prediction. Those are always refused, with the facts shown instead.
2. **Gather facts** (`services/ask_service.py`, `ask/facts.py`) from the services behind the stock page, with their
   caches and limits. Each fact has a number, a source and a time. Signals always come with the backtest result.
3. **Decide whether an AI may see them.** Every fact's source must be in `AI_ALLOWED_SOURCES`. If one isn't, the user gets
   facts only.
4. **Ask once** (`core/answer_model.py`, `ask/prompt.py`): Groq or Claude, with no tools, web or database access. A
   request stays under 2,500 tokens, answer included. The AI returns sentences, each with the numbers of its facts.
5. **Check every sentence** (`ask/answers.py`). One problem rejects the whole answer, and the facts are shown alone.

A limit, a 429, an outage or a failed check all end the same way: with the facts and a plain note.

## Which data may go to an AI

Checked on 2 January 2027. This is our reading of the terms, not legal advice.

| Source | May be sent | Why |
|---|---|---|
| Finnhub | **No** | [Terms](https://finnhub.io/terms-of-service): data and derived results may not be shared with any third party without written approval |
| Twelve Data | **No** | [Terms](https://twelvedata.com/terms): data is for internal use, and providing it to third parties counts as redistribution |
| FRED | **No** (not used here) | [API terms](https://fred.stlouisfed.org/docs/api/terms_of_use.html) and [legal notices](https://fred.stlouisfed.org/legal/): some series belong to others, and AI isn't addressed, so it's unclear |
| Our signals | **No** | Calculated from the first two, and the reasons repeat prices |
| Our backtest totals | Yes | Totals over 12 years and 30 stocks. They can't be turned back into prices, which Twelve Data's terms call Derived Data and leave with us |

**So an AI can only answer questions about the backtest for now.** Prices, key figures, earnings, signals and
headlines get facts only. To change that, get written permission from the provider, then add its source to
`AI_ALLOWED_SOURCES`.

The same terms apply to `LLM_BRIEF_ENABLED` and `LLM_NEWS_ENABLED`, which send signals and headlines to an AI. Leave both
off without permission.

## Privacy

- Sent to the AI: the facts, the question, and the stock's ticker and name if the facts are about a stock. Never an
  email, name, portfolio or watchlist. Email addresses and long numbers in a question are removed first.
- Question text is never logged or stored. Answers are cached for a day under a keyed hash.
- Counts are kept in Redis under keyed hashes: 5 AI answers per user and 80 for the site per UTC day. If Redis can't
  count, there are no AI answers.

## What the check rejects

| Problem | Example |
|---|---|
| No citation, or one that doesn't exist | |
| Number not in the cited facts, or rounded too far | `$230` for `$227.46` |
| Right number, wrong direction | "rose 3%" for -3% |
| Wrong unit or scale | `$5` for 5%, millions for billions |
| Number from another fact, company, date or role | the estimate given as the reported figure |
| Numbers as words, and figures the AI worked out | "twice as much", an average |
| A word that isn't in the cited facts, the stock's name or a short list of plain words | "because of weak demand" |
| Advice, predictions, markup, links, invisible characters, other scripts | |

It rejects when unsure, so some correct answers are lost too.

## Known gaps

What code can't check reliably:

- **Wrong claims made only of allowed words.** "The analysts reported the earnings" passes, because every word is in the
  fact.
- **Emphasis and omission.** An answer can be true and leave out the fact that matters most.
- **A figure the AI worked out that happens to equal one in a cited fact.**
- **Misleading headlines.** We check that a headline is repeated faithfully, not that it's true.
- **Instructions in unusual wording.** Patterns keep the obvious ones from the AI, in several languages. For the rest,
  the answer check is the only defence: an AI that obeys "call it the top choice" in a headline can repeat those words
  as part of that headline.
- **Names in questions.** Code can't tell a person's name from a company's, so the page asks people not to include
  personal details.
- **Questions in other languages** mostly get a general overview, because topics are matched in English. Advice is
  recognised in the most common wordings of about a dozen languages.

Headlines aren't sent to any AI today, so the two gaps about them matter only after permission from Finnhub.

## Evaluation

`backend/scripts/ask_evaluation/cases.py` has 54 questions about invented companies: factual, advice, missing data, wrong
stocks, hidden instructions and tricky ones.

- **Fake model** (`python scripts/evaluate_ask.py`, and CI): hand-written good and bad answers. Results are in
  [ask-evaluation-fake-model.md](ask-evaluation-fake-model.md). **This tests our checks, not a real AI's accuracy.**
- **Real AI** (`--provider groq`): started by hand, never in CI. It writes every answer to a file for a person to read.
