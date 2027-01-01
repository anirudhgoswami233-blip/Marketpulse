/** One stored signal (engine v1, PANW, 30 December 2026), copied here on purpose: a fixed, dated example, never fetched. */
const SCORE = 38;
const REASONS: { way: "up" | "down" | "flat"; text: string }[] = [
  { way: "down", text: "RSI 76 = overbought (above 70)" },
  { way: "flat", text: "No recent MACD crossover" },
  { way: "up", text: "Price 522.92 above 200-day average (318.87)" },
  { way: "up", text: "Price 522.92 above 50-day average (399.19)" },
  { way: "up", text: "Within 2.4% of its 52-week high" },
  { way: "flat", text: "News tone mixed (121 headlines)" },
];
const MARK = { up: "▲", down: "▼", flat: "●" };
const MEANING = { up: "Bullish: ", down: "Bearish: ", flat: "Neutral: " };

export function SignalExample() {
  return (
    <div className="lp-card lp-grow lp-late-1" data-reveal data-glow>
      <div className="lp-signal">
        <b>PANW</b>
        <em>
          <span aria-hidden className="lp-glyph">
            ▲
          </span>{" "}
          Bullish signals +{SCORE}
        </em>
      </div>
      {/* The score runs from -100 to +100, so zero is in the middle. */}
      <div className="lp-meter" aria-hidden>
        <i style={{ width: `${SCORE / 2}%` }} />
      </div>
      <ul className="lp-reasons">
        {REASONS.map(({ way, text }) => (
          <li key={text}>
            <span aria-hidden className={`lp-glyph lp-${way}`}>
              {MARK[way]}
            </span>
            <span>
              <span className="sr-only">{MEANING[way]}</span>
              {text}
            </span>
          </li>
        ))}
      </ul>
      <p className="lp-note">
        A real signal from the 30 December 2026 close. Educational information based on technical indicators, not
        financial advice.
      </p>
    </div>
  );
}
